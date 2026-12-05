"""Compile protected solar variance tables and replay the exposed BSRN cohort."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd
import torch

from met10min_lakehouse.lake import Lakehouse, sha256, write_json
from .data import prepare
from .evaluator import EvalIdentity, Evaluator, batches, fp32, support
from .interfaces import BaseImputer, ImputationOutput, WindowBatch
from .model import ModelConfig
from .s2_loso import CAPS, SEED, configure, shared, source_fingerprint

HOME = Path(__file__).resolve().parent
RUN = HOME/"runs_cr_agent"
S2 = HOME/"runs_s2"
RASTER = HOME/"runs/v1-text-modal-s0002/Beck_KG_V1_present_0p0083.tif"
PRIOR = .95
MACROS = ("A","B","C","D","E","Unknown")
TRACK = "leave_one_source_out/bsrn"


def state(batch, hours, spread):
    ends = [hours.index(h) for h in (0, 1)]
    clear = batch["hour_clear"][:, ends, 0]
    kt = batch["x"][:, ends, 0] / clear.clamp_min(30.)
    kt = kt.clamp(0, 1.5)
    level = kt.mean(1)
    change = (kt[:,1]-kt[:,0]).abs()
    low = (clear.min(1).values < 60) | (batch["cosine"][:,1:-1].mean(1)<.16)
    regime = torch.where(low, 3, torch.where(change > .20, 1, torch.where(level >= .72, 2, 0)))
    terrain = (batch["static"][:,3] > 0) | (batch["elevation"] > 1000)
    relative = (spread[...,0]/batch["clear"][:,1:-1,0].clamp_min(75)).mean(1)
    return regime, terrain.long(), relative


class Lookup:
    def __init__(self, table, device):
        self.numeric = torch.tensor(table["numeric"], device=device)
        self.macro = torch.tensor([*table["macro"],0.], device=device)
        self.terrain = torch.tensor([0.,table["terrain"]], device=device)
        self.cap = torch.tensor(table["spread_cap"], device=device)

    def __call__(self, regime, macro, terrain, relative, *, climate):
        scale = self.numeric[regime]
        if climate:
            scale = scale * (self.macro[macro] + self.terrain[terrain]).exp()
        # Damp only excessive conditional widths and retain a bounded residual scale.
        damping = (self.cap[regime]/relative.clamp_min(1e-6)).clamp(.50, 1.).sqrt()
        return (scale * damping).clamp(.25, 1.45)


def macro_data(data):
    import rasterio

    ids = data["window_id"][:,0].numpy()
    tokens = set(ids)
    columns = ["source","station_id","lat","lon","surface"]
    metadata = pd.read_csv(Lakehouse().path("s0002")/"stations.csv",usecols=columns,dtype={"station_id":str})
    sites = {}
    for row in metadata.itertuples(index=False):
        token = int.from_bytes(hashlib.sha256(json.dumps((row.source,row.station_id),
                              ensure_ascii=False).encode()).digest()[:8],"little",signed=True)
        if token in tokens:
            sites[token] = row
    if set(sites) != tokens:
        raise ValueError("Missing station metadata")
    with rasterio.open(RASTER) as raster:
        codes = [int(x[0]) for x in raster.sample((row.lon,row.lat) for row in sites.values())]
    group = {}
    for (token, row), code in zip(sites.items(),codes):
        group[token] = (5 if row.surface == "ocean" or not 1<=code<=30 else
                        int(np.searchsorted([3,7,16,28,30],code)))
    return {**data,"cr_macro":torch.tensor([group[token] for token in ids])}


def eb(observations, column, categories, prior):
    """Normal-normal EB on stationary, station-balanced log-scale observations."""
    site = observations.groupby([column,"station"],as_index=False).estimate.mean()
    groups = site.groupby(column).estimate.agg(["mean","var","count"])
    known = groups[groups["count"]>=2]
    if known.empty:
        return [prior] * categories, {"between_variance":0.,"pooled_site_variance":0.}
    pooled = float(np.average(known["var"],weights=known["count"]-1))
    noise = pooled/known["count"]
    between = max(0.,float(np.mean((known["mean"]-prior)**2-noise)))
    values = []
    for index in range(categories):
        if index not in known.index or between <= 0:
            values.append(prior)
            continue
        row = known.loc[index]
        weight = between/(between+pooled/row["count"])
        values.append(float(prior+weight*(row["mean"]-prior)))
    return values, {"between_variance":between,"pooled_site_variance":pooled}


class FrozenTrajectories:
    """Evaluate all calibrators on identical frozen latent draws per batch."""
    def __init__(self, trained, lookup, hours):
        self.trained, self.lookup, self.hours = trained, lookup, hours
        self.batch = self.generator = None

    def reset(self):
        self.batch = self.generator = None

    def compute(self, window):
        if self.batch is window:
            return
        b = window.features
        if self.generator is None:
            self.generator = torch.Generator(device=b["x"].device).manual_seed(143)
        out = self.trained.model(b,flow_context=True)
        self.latent = self.trained.flow.latent(b,out,16,self.generator)
        self.q = out["quantiles"][:,1:-1]
        self.batch = window

    def predict(self, window, mode):
        self.compute(window)
        b = window.features
        median,spread,residual = self.latent
        flow = self.trained.flow
        width = spread*flow.output_scale
        if mode != "global":
            regime, terrain, relative = state(b,self.hours,spread)
            scale = self.lookup(regime,b["cr_macro"],terrain,relative,climate=mode=="climate")
            width = width.clone()
            width[...,0] = spread[...,0]*scale[:,None]
        samples = flow.reconstruct(b,self.trained.model.anchor,median,width,residual)[:,:,1:-1]
        return ImputationOutput(self.q[...,4],self.q,tuple(i/10 for i in range(1,10)),samples)


class Variant(BaseImputer):
    def __init__(self, shared_draws, mode):
        self.shared_draws, self.mode = shared_draws, mode

    def reset(self):
        self.shared_draws.reset()

    def predict(self, window):
        return self.shared_draws.predict(window,self.mode)


@torch.inference_mode()
def compile_table(fold, data, model, hours, device):
    if fold != "validation":
        raise ValueError("Compilation is restricted to the registered protected validation fold")
    rows = []
    draws = FrozenTrajectories(model,None,hours)
    with fp32(device):
        for b in batches(data,256,device):
            window = WindowBatch.from_batch(b,hours)
            draws.compute(window)
            median,spread,resid = draws.latent
            y,valid = support(b,hours,"solar",0)
            edges = (valid[:,1:]&valid[:,:-1]).all(1)
            true = y-median[...,0]
            zeros = torch.zeros_like(resid[:,:,:,0][:,:,:1])
            spread_ramps = torch.cat((zeros,(resid*spread[:,None])[...,0],zeros),dim=2).diff(dim=2)
            expected = spread_ramps.square().mean((1,2)).clamp_min(1.)
            actual = true.diff(dim=1).square().mean(1)
            regime,terrain,relative = state(window.features,hours,spread)
            observed = y.diff(dim=1).abs().amax(1)
            width = (draws.q[...,0,7]-draws.q[...,0,1]).mean(1)
            actual_q = (width/actual.sqrt().clamp_min(1.)).clamp_max(20.)
            frame = torch.stack((regime,terrain,b["cr_macro"],relative,
                                 (.5*(actual.clamp_min(1.).log()-expected.log())).clamp(-1.5,.5),
                                 width,actual_q,observed),1)
            rows.append(pd.DataFrame(frame[edges].cpu().numpy(),columns=["regime","terrain","macro","relative",
                        "estimate","width","width_to_error","observed_window_max"]).assign(
                        station=b["window_id"][edges,0].cpu().numpy()))
    table = pd.concat(rows,ignore_index=True)
    numeric, num_eb = eb(table,"regime",4,float(np.log(PRIOR)))
    numeric = np.clip(numeric,np.log(.35),np.log(1.25))
    table["estimate"] -= numeric[table.regime.astype(int).to_numpy()]
    macro, macro_eb = eb(table[table.macro<5],"macro",5,0.)
    macro = np.clip(macro,-.35,.35)
    table["estimate"] -= np.r_[macro,0.][table.macro.astype(int).to_numpy()]
    terrain, terrain_eb = eb(table,"terrain",2,0.)
    caps = [float(v) for v in table.groupby("regime").relative.quantile(.95).reindex(range(4)).fillna(
            table.relative.quantile(.95)).clip(lower=.05)]
    diagnostics = table.groupby(["regime","macro"]).agg(windows=("station","size"),stations=("station","nunique"),
                    median_q80_q20=("width","median"),median_width_to_realized_ramp_error=("width_to_error","median"),
                    observed_q99_of_window_max=("observed_window_max",lambda x:x.quantile(.99))).reset_index()
    return dict(numeric=np.exp(numeric).tolist(),macro=macro.tolist(),terrain=float(np.clip(terrain[1],-.2,.2)),
                spread_cap=caps,eb=dict(numeric=num_eb,macro=macro_eb,terrain=terrain_eb),
                diagnostics=diagnostics.to_dict("records"))


def scores(data, evaluator, models, config, identity, prefix, expected=None):
    metrics, keys = evaluator.evaluate(data,models,(0,1,2),expected_support=expected)
    evaluator.write_receipt(RUN/f"{prefix}_overall_fp32.json",identity,metrics,keys,config=config)
    groups = {}
    for j,name in enumerate(MACROS):
        keep = data["cr_macro"]==j
        if not keep.any():
            continue
        sub = {k:v[keep] for k,v in data.items()}
        result, support_ids = evaluator.evaluate(sub,models,(0,1,2))
        groups[name] = dict(metrics=result,support=support_ids,windows=int(keep.sum()),
                            stations=len(sub["window_id"][:,0].unique()))
    evaluator.write_receipt(RUN/f"{prefix}_groups_fp32.json",identity,groups,keys,config=config)


def main(device="cuda"):
    torch.set_num_threads(1)
    RUN.mkdir(exist_ok=True)
    commit = subprocess.check_output(["git","rev-parse","HEAD"],cwd=HOME,text=True).strip()
    if subprocess.check_output(["git","status","--porcelain","--untracked-files=no"],cwd=HOME):
        raise ValueError("Calibration code must be frozen before compiling")
    fit = S2/"fit"/"bsrn"
    rec = json.loads((fit/"fit.json").read_text())
    task,_,name = configure("bsrn")
    old = shared.restore(fit,task,device,rec)
    model = old["SphereMet-10 Final"]
    cfg = ModelConfig(**rec["config"])
    val, split = prepare(task,"validation",cfg.hours,np.random.default_rng(SEED),CAPS["validation"],
                         snapshot_id="s0002",split_name=name,protected_fit=True)
    if split!=rec["split_id"]:
        raise ValueError("Fit and protected validation split differ")
    val = macro_data(val)
    table = compile_table("validation",val,model,cfg.hours,device)
    config = dict(git_dirty=False,source_sha256=source_fingerprint(commit),
                  norm_stats_sha256=rec["paths"]["calibration"],flow_start=1,
                  calibration_fold="protected validation only",fit_git_commit=rec["protocol"]["git_commit"],
                  koppen_asof="Beck 2018 1980–2016",koppen_sha256=sha256(RASTER),
                  fit_receipt_sha256=sha256(fit/"fit.json"), split_id=split)
    write_json(RUN/"compiled_tables.json",dict(config=config,**table))
    config["compiled_sha256"] = sha256(RUN/"compiled_tables.json")
    digest = hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()
    identity = EvalIdentity(commit,"s0002",split,digest,rec["paths"]["Final"])
    draws = FrozenTrajectories(model,Lookup(table,device),cfg.hours)
    models = {"Prob-B1":old["Prob-B1"],"Global-Scalar":Variant(draws,"global"),
              "Numeric-Only":Variant(draws,"numeric"),"CR-Agent":Variant(draws,"climate")}
    evaluator = Evaluator(cfg.hours,task,device,shared.BATCH)
    scores(val,evaluator,models,config,identity,"validation")
    with (RUN/"BSRN_REPLAY_STARTED.json").open("x") as marker:
        json.dump(dict(compiled_sha256=config["compiled_sha256"],identity=vars(identity)),marker)
    (RUN/"BSRN_REPLAY_STARTED.json").chmod(0o444)
    frozen = json.loads((S2/"blind"/"bsrn_summary.json").read_text())
    test,test_split = prepare(task,"test",cfg.hours,np.random.default_rng(SEED),snapshot_id="s0002",split_name=name)
    if test_split!=split:
        raise ValueError("Replay split mismatch")
    scores(macro_data(test),evaluator,models,dict(config,cohort="BSRN previously scored, replay only"),
           identity,"bsrn",expected=frozen["support"])


if __name__=="__main__":
    main()
