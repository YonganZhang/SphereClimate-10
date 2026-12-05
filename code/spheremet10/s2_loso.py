"""Protected s0002 fitting and separately armed single-shot scoring."""
import argparse
from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path
import subprocess

import numpy as np
import torch

from met10min_lakehouse.gold import gold_root
from met10min_lakehouse.lake import Lakehouse, sha256, write_json
from . import m4_loso as shared
from .adapters import ChannelScaler, ProbabilisticB1, SphereMetImputer
from .adapters.s2 import DLinear, TimesNet
from .data import prepare
from .evaluator import EvalIdentity, Evaluator
from .model import ModelConfig
from .interfaces import BaseImputer
from .physics import project

SNAPSHOT = "s0002"
FIT_COMMIT = "179825c9e562c68bfc15255e34396bb0ebf8fa72"
TRACKS = {"bsrn": ("solar", (0, 1, 2), 36), "jma": ("wind", (3,), 22),
          "ndbc": ("wind", (3,), 64)}
NETWORKS = dict(shared.NETWORKS, DLinear=DLinear, TimesNet=TimesNet)
CAPS = {"train": 320, "validation": 450}
SEED = 42


def protocol():
    package = Path(__file__).resolve().parent
    git = lambda *args: subprocess.check_output(["git",*args], cwd=package, text=True).strip()
    if git("branch", "--show-current") != "applied-energy-resubmission":
        raise ValueError("Use the dedicated benchmark branch")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("Commit benchmark code before running")
    gold = gold_root(Lakehouse(), SNAPSHOT)
    snapshot = Lakehouse().path(SNAPSHOT)
    hashes = {filename: sha256(folder / filename) for folder, filename in (
        (gold, "splits.json"), (gold, "feature_manifest.json"),
        (snapshot, "snapshot_manifest.json"), (snapshot, "station_koppen_s0002.parquet"),
        (package, "mesh_climate.npy"))}
    manifest = json.loads((gold/"splits.json").read_text())
    sealed = set(manifest["sealed_station_keys"])
    for station_source, (task, _, count) in TRACKS.items():
        folds = manifest["splits"][f"{task}/leave_one_source_out/{station_source}"]["folds"]
        training, validation, test = (set(folds[f]) for f in ("train","validation","test"))
        if (not sealed or (training | validation) & sealed or training & validation
                or len(test) != count or not test <= sealed
                or any(k.split("/")[0] != station_source for k in test)):
            raise ValueError(f"Invalid registered split for {station_source}")
    return dict(snapshot_id=SNAPSHOT, git_commit=git("rev-parse","HEAD"),
                input_sha256=hashes, caps=CAPS, seed=SEED, batch=shared.BATCH,
                epochs=shared.EPOCHS, torch=str(torch.__version__))


def configure(track):
    task, channels, _ = TRACKS[track]
    split = "leave_one_source_out/" + track
    shared.TASKS = {task: (split, channels)}
    shared.NETWORKS = NETWORKS
    return task, channels, split


def calibrate(final, flow, val, channels, evaluator):
    history = []
    for channel in channels:
        best = (float("inf"), float("inf"), 1.)
        for scale in (.35, .5, .65, .8, .95, 1.1, 1.3, 1.55):
            flow.output_scale[channel] = scale
            results, _ = evaluator.evaluate(val, {"final": SphereMetImputer(final, flow)}, (channel,))
            row = results["final"][str(channel)]
            if not row["energy_windows"]:
                raise ValueError(f"Validation has no complete channel {channel} trajectories")
            error = sum(abs(row["flow"][q] - row["observed"][q]) / max(row["observed"][q], 1e-6)
                        for q in ("q95", "q99"))
            best = min(best, (error, row["energy"], scale))
            history.append(dict(stage="validation_tail_calibration", channel=channel, scale=scale,
                                tail_error=error, energy=row["energy"]))
        flow.output_scale[channel] = best[2]
    return history


def fit(root, track, device):
    pro = protocol()
    task, channels, name = configure(track)
    cfg = ModelConfig(width=64, depth=3)
    torch.manual_seed(SEED)
    data = {}
    splits = set()
    for fold, cap in CAPS.items():
        data[fold], split = prepare(task,fold,cfg.hours,np.random.default_rng(SEED),cap,
                                    snapshot_id=SNAPSHOT,split_name=name,protected_fit=True)
        splits.add(split)
    if len(splits) != 1:
        raise ValueError("Inconsistent split in protected fit")
    train, val = data.values()
    folder = root/"fit"/track
    folder.mkdir(parents=True, exist_ok=False)
    scaler = ChannelScaler.fit(train["x"],train["x_mask"],fold="train")
    prob = ProbabilisticB1.fit(train,cfg.hours,fold="train")
    payload = dict(mean=scaler.mean,scale=scaler.scale,quantiles=prob.residual_quantiles,
                   residual_paths=prob.residual_paths)
    torch.save(payload,folder/"calibration.pt")
    paths = {"calibration":sha256(folder/"calibration.pt")}
    evaluator = Evaluator(cfg.hours,task,device,shared.BATCH)
    base, point_curve = shared.point_base(cfg,scaler,train,val,task,device,evaluator)
    final, flow, curve = shared.fit_final(base,train,val,task,device,epochs=4,batch_size=shared.BATCH)
    curve += calibrate(final, flow, val, channels, evaluator)
    torch.save(dict(point=final.state_dict(),flow=flow.state_dict()),folder/"Final.pt")
    paths["Final"] = sha256(folder/"Final.pt")
    write_json(folder/"final_curve.json",dict(point=point_curve, heads_flow=curve))
    for method in NETWORKS:
        torch.manual_seed(SEED)
        model, curve = shared.train_classic(method,train,val,scaler,cfg,task,device,evaluator)
        torch.save(model.state_dict(),folder/f"{method}.pt")
        paths[method] = sha256(folder/f"{method}.pt")
        write_json(folder/f"{method}_curve.json",curve)
    rec = dict(protocol=pro,config=asdict(cfg),split_id=splits.pop(),paths=paths,
               windows={key: len(d["x"]) for key,d in data.items()})
    models = shared.restore(folder,task,device,rec)
    evaluator.evaluate({key:v[:32] for key,v in val.items()},models,channels)
    write_json(folder/"fit.json",rec)


class ProjectedPointBaseline(BaseImputer):
    """Apply the common physical projection to an otherwise raw point forecast."""
    def __init__(self, baseline):
        self.baseline = baseline

    def predict(self, batch):
        result = self.baseline.predict(batch)
        return replace(result, point=project(result.point, batch.features["clear"][:, 1:-1],
                                             batch.features["cosine"][:, 1:-1]))


def source_fingerprint(commit):
    package = Path(__file__).resolve().parent
    tree = subprocess.check_output(["git", "ls-tree", "-r", commit, "--", ".", "../met10min_lakehouse"],
                                   cwd=package)
    return hashlib.sha256(tree).hexdigest()


def blind(root, device, gate):
    pro = protocol()
    if not gate.is_file():
        raise ValueError("The Stage 2 gate document is required before opening blind data")
    receipt_paths = {track: root/"fit"/track/"fit.json" for track in TRACKS}
    records = {track: json.loads(path.read_text()) for track,path in receipt_paths.items()}
    changes = subprocess.check_output(
        ["git", "diff", "--name-only", FIT_COMMIT, pro["git_commit"]],
        cwd=Path(__file__).resolve().parent, text=True).splitlines()
    if any(not name.endswith("/spheremet10/s2_loso.py") for name in changes):
        raise ValueError("The scoring commit may only change the S2 scoring entry point")
    fit_protocol = dict(pro, git_commit=FIT_COMMIT)
    source_sha = source_fingerprint(pro["git_commit"])
    for track, rec in records.items():
        if rec["protocol"] != fit_protocol:
            raise ValueError(f"Fit protocol mismatch on {track}")
        task, _, _ = configure(track)
        # Verify every checkpoint and its restorable model before claiming the run.
        shared.restore(receipt_paths[track].parent,task,"cpu",rec)
    target = root/"blind"
    target.mkdir(exist_ok=True)
    started = target/"ONE_SHOT_STARTED.json"
    gate_sha = sha256(gate)
    with started.open("x") as handle:
        json.dump(dict(protocol=pro,fit_commit=FIT_COMMIT,source_sha256=source_sha,gate_sha256=gate_sha,
                       fits={key:sha256(path) for key,path in receipt_paths.items()}),handle)
        handle.flush()
        os.fsync(handle.fileno())
        started.chmod(0o444)
    for track, rec in records.items():
        task, channels, name = configure(track)
        cfg = ModelConfig(**rec["config"])
        models = shared.restore(receipt_paths[track].parent,task,device,rec)
        models.pop("PatchTST raw")
        for name_raw in ("B0", "B2"):
            models[name_raw] = ProjectedPointBaseline(models[name_raw])
        data, split = prepare(task,"test",cfg.hours,np.random.default_rng(SEED),
                             snapshot_id=SNAPSHOT,split_name=name)
        if split != rec["split_id"]:
            raise ValueError(f"Blind split differs from fit for {track}")
        evaluator = Evaluator(cfg.hours,task,device,shared.BATCH)
        metrics, support = evaluator.evaluate(data,models,channels)
        config = dict(protocol=pro,fit_sha256=sha256(receipt_paths[track]),track=track,
                      split=name,windows=len(data["x"]),model=rec["config"],gate_sha256=gate_sha,
                      fit_git_commit=FIT_COMMIT,git_dirty=False,source_sha256=source_sha,
                      norm_stats_sha256=rec["paths"]["calibration"], flow_start=1, flow_epochs=4,
                      baseline_projection="canonical physical projection for B0/B2")
        for method, result in metrics.items():
            ck = {"SphereMet-10 Final":"Final","Prob-B1":"calibration"}.get(method,method)
            method_config = dict(config,method=method)
            digest = hashlib.sha256(json.dumps(method_config,sort_keys=True).encode()).hexdigest()
            evaluator.write_receipt(target/f"{track}_{method.replace(' ','_')}.json",
                EvalIdentity(pro["git_commit"],SNAPSHOT,split,digest,rec["paths"].get(ck)),
                {method:result},support,config=method_config)
        write_json(target/f"{track}_summary.json",dict(config=config,support=support,metrics=metrics))
    write_json(target/"ONE_SHOT_COMPLETE.json",dict(protocol=pro,tracks=list(TRACKS)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("preflight","fit","blind"))
    parser.add_argument("--track",choices=TRACKS)
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parent/"runs_s2")
    parser.add_argument("--device",default="cuda")
    parser.add_argument("--gate",type=Path)
    opts = parser.parse_args()
    torch.set_num_threads(1)
    if opts.stage == "preflight":
        print(json.dumps(protocol(),indent=2))
    elif opts.stage == "fit":
        if opts.track is None:
            parser.error("--track is required")
        fit(opts.root,opts.track,opts.device)
    else:
        if opts.gate is None:
            parser.error("--gate is required")
        blind(opts.root,opts.device,opts.gate)
