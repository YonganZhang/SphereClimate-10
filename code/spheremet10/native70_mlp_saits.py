"""Train and score only corrected MLP and SAITS on the frozen native70 split."""
import argparse
import json
from pathlib import Path
import time

import numpy as np
import torch
from torch import nn

from met10min_lakehouse.lake import sha256
from .adapters import ChannelScaler
from .adapters.classical import ClassicalImputer, SAITS
from .adapters.s2 import linear_anchor_grid
from .evaluator import Evaluator, support
from .native70 import CAPS, MLP, evaluator_config, load_data, read_protocol, shared, write
from .native70_split import NAME, SEEDS, TASKS
from .native70_report import summarize


class ResidualMLP(MLP):
    def __init__(self, length):
        super().__init__(length)
        self.layers.insert(2, nn.LayerNorm(128))
        nn.init.zeros_(self.layers[-1].weight)
        nn.init.zeros_(self.layers[-1].bias)

    def forward(self, x, mask):
        anchor = linear_anchor_grid(x,mask)
        center = (x.shape[1]-7)//2+1
        return anchor[:,center:center+5] + super().forward(anchor,mask)


class ResidualSAITS(SAITS):
    def __init__(self, length, width=48):
        super().__init__(length,width)
        self.norms = nn.ModuleList(nn.LayerNorm(width) for _ in self.embed)
        for head in self.decode:
            nn.init.zeros_(head.weight)
            nn.init.zeros_(head.bias)

    def forward(self,x,mask):
        anchor = linear_anchor_grid(x,mask)
        current = anchor
        stages = []
        for embed,norm,block,decode in zip(self.embed,self.norms,self.blocks,self.decode):
            latent = norm(embed(torch.cat((current,mask.float()),-1))+self.pos)
            hidden,att = block(latent,self.diagonal)
            stages.append(anchor+decode(hidden))
            current = torch.where(mask,anchor,stages[-1])
        mix = self.combine(torch.cat((mask.float(),att),-1)).sigmoid()
        return torch.lerp(stages[1],stages[0],mix),stages


METHODS = {"MLP": ResidualMLP, "SAITS": ResidualSAITS}
FOLDER = "mlp_saits_correction"


def source_hash():
    return {str(p):sha256(Path(__file__).parent / p) for p in
            ("adapters/s2.py","adapters/classical.py","native70.py",
             "native70_mlp_saits.py","m4_loso.py","data.py","evaluator.py")}


def fit(root, task, seed, device):
    t = time.monotonic()
    doc = read_protocol(root)
    cfg = evaluator_config(task)
    out = root / FOLDER / "fit" / task / str(seed)
    out.mkdir(parents=True, exist_ok=False)
    torch.manual_seed(seed)
    train, val = (load_data(doc, task, fold, cfg, seed, cap) for fold, cap in CAPS.items())
    scaler = ChannelScaler.fit(train["x"], train["x_mask"], fold="train")
    shared.NETWORKS.update(METHODS)
    evaluator = Evaluator(cfg.hours, task, device, shared.BATCH)
    curves = {}
    checkpoints = {}
    for name in METHODS:
        torch.manual_seed(seed)
        model, curve = shared.train_classic(name, train, val, scaler, cfg, task, device, evaluator)
        checkpoint = out / f"{name}.pt"
        torch.save(dict(weights=model.state_dict(), mean=scaler.mean, scale=scaler.scale), checkpoint)
        curves[name] = curve
        checkpoints[name] = sha256(checkpoint)
    write(out / "fit.json", dict(split=sha256(root / "split.json"), source=source_hash(),
          checkpoints=checkpoints, torch=str(torch.__version__), curves=curves,
          seconds=time.monotonic()-t))


def arm(root):
    doc = read_protocol(root)
    out = root / FOLDER
    fit_hashes = {}
    for task in TASKS:
        for seed in SEEDS:
            folder = out / "fit" / task / str(seed)
            rec = json.loads((folder / "fit.json").read_text())
            if (rec["source"] != source_hash() or rec["split"] != sha256(root / "split.json")
                    or any(rec["checkpoints"][name] != sha256(folder / f"{name}.pt") for name in METHODS)):
                raise ValueError("Fit integrity check failed")
            fit_hashes[f"{task}/{seed}"] = sha256(folder / "fit.json")
    with (out / "ARMED.json").open("x") as f:
        json.dump(dict(split_id=doc["split_id"], fits=fit_hashes, scorer=sha256(Path(__file__))), f, indent=2)


@torch.inference_mode()
def score(root, task, seed, device):
    t = time.monotonic()
    doc = read_protocol(root)
    cfg = evaluator_config(task)
    correction = root / FOLDER
    frozen = json.loads((correction / "ARMED.json").read_text())
    fit_dir = correction / "fit" / task / str(seed)
    rec = json.loads((fit_dir / "fit.json").read_text())
    if (frozen["split_id"] != doc["split_id"] or frozen["scorer"] != sha256(Path(__file__))
            or frozen["fits"][f"{task}/{seed}"] != sha256(fit_dir / "fit.json")
            or any(rec["checkpoints"][name] != sha256(fit_dir / f"{name}.pt") for name in METHODS)
            or rec["source"] != source_hash()):
        raise ValueError("Correction authorization does not match scoring inputs")
    oldfile = root / "timesnet_correction" / "blind" / task / str(seed) / "metrics.json"
    old = json.loads(oldfile.read_text())
    if old["split_sha256"] != rec["split"]:
        raise ValueError("Original blind support used a different split")
    old_rows = {(r["station"],r["method"]): r for r in old["rows"] if r.get("method") in METHODS}
    out = correction / "blind" / task / str(seed)
    out.mkdir(parents=True, exist_ok=False)
    adapters = {}
    for name, cls in METHODS.items():
        state = torch.load(fit_dir / f"{name}.pt", map_location="cpu", weights_only=True)
        net = cls((cfg.hours[-1] - cfg.hours[0]) * 6 + 1).to(device)
        net.load_state_dict(state["weights"])
        adapters[name] = ClassicalImputer(name,net,ChannelScaler(state["mean"],state["scale"]),constrain=True)
    evaluator = Evaluator(cfg.hours,task,device,128)
    channel = TASKS[task][0]
    revised = {}
    for i, station in enumerate(doc["splits"][f"{task}/{NAME}"]["folds"]["test"],1):
        names = [name for name in METHODS if (station,name) in old_rows]
        if not names:
            continue
        data = load_data(doc,task,"test",cfg,seed,station=station)
        sums = {name:np.zeros(3) for name in names}
        def observer(batch, outputs, offset):
            truth, mask = support(batch,cfg.hours,task,channel)
            for name,prediction in outputs.items():
                point = prediction.point[...,channel]
                sums[name][0] += float((point-truth[:,1:-1])[mask[:,1:-1]].sum())
                if task == "solar":
                    night = (batch["cosine"][:,1:-1]<=0) & batch["y_mask"][...,channel]
                    sums[name][1:] += float(point[night].abs().sum()), int(night.sum())
        stats, keys = evaluator.evaluate(data,{n:adapters[n] for n in names},(channel,),observer=observer)
        for name in names:
            row = stats[name][str(channel)]
            key = (station,name)
            prior = old_rows[key]
            if keys[str(channel)] != prior["support"] or row["observed"] != prior["observed"]:
                raise ValueError(f"Scoring support or observed ramps changed at {station}")
            bias,night_abs,night_count = sums[name]
            revised[key] = dict(prior,mae=row["mae"],rmse=row["rmse"],crps=row["crps"],
                                point_ramp=row["point_ramp"],bias=float(bias/row["targets"]),
                                night_abs=float(night_abs/night_count) if night_count else None)
        if i % 20 == 0:
            print(task, seed, i, flush=True)
    if revised.keys() != old_rows.keys():
        raise ValueError("Missing original scoring support")
    rows = [revised.get((r["station"],r.get("method")),r) for r in old["rows"]]
    write(out / "metrics.json", dict(old,rows=rows, mlp_saits_correction=dict(
        prior_sha256=sha256(oldfile), checkpoints=rec["checkpoints"],
        score_seconds=time.monotonic()-t, fit_seconds=rec["seconds"])))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("fit","arm","score","summarize"))
    parser.add_argument("root",type=Path)
    parser.add_argument("--task",choices=TASKS)
    parser.add_argument("--seed",type=int,choices=SEEDS)
    parser.add_argument("--device",default="cuda")
    args=parser.parse_args()
    torch.set_num_threads(2)
    if args.stage=="arm":
        arm(args.root)
    elif args.stage=="summarize":
        summarize(args.root/FOLDER)
    else:
        if args.task is None or args.seed is None:
            parser.error("fit and score require --task and --seed")
        (fit if args.stage=="fit" else score)(args.root,args.task,args.seed,args.device)


if __name__=="__main__":
    main()
