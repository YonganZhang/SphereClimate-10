"""Train and score only the corrected TimesNet on the frozen native70 split."""
import argparse
import json
from pathlib import Path
import time

import numpy as np
import torch

from met10min_lakehouse.lake import sha256
from .adapters import ChannelScaler
from .adapters.classical import ClassicalImputer
from .adapters.s2 import TimesNet
from .evaluator import Evaluator, support
from .native70 import CAPS, evaluator_config, load_data, read_protocol, shared, write
from .native70_split import NAME, SEEDS, TASKS
from .native70_report import summarize


def source_hash():
    return sha256(Path(__file__).with_name("adapters") / "s2.py")


def fit(root, task, seed, device):
    t = time.monotonic()
    doc = read_protocol(root)
    cfg = evaluator_config(task)
    out = root / "timesnet_correction" / "fit" / task / str(seed)
    out.mkdir(parents=True, exist_ok=False)
    torch.manual_seed(seed)
    train, val = (load_data(doc, task, fold, cfg, seed, cap) for fold, cap in CAPS.items())
    scaler = ChannelScaler.fit(train["x"], train["x_mask"], fold="train")
    shared.NETWORKS["TimesNet"] = TimesNet
    evaluator = Evaluator(cfg.hours, task, device, shared.BATCH)
    model, curve = shared.train_classic("TimesNet", train, val, scaler, cfg, task, device, evaluator)
    checkpoint = out / "TimesNet.pt"
    torch.save(dict(weights=model.state_dict(), mean=scaler.mean, scale=scaler.scale), checkpoint)
    write(out / "fit.json", dict(split=sha256(root / "split.json"), source=source_hash(),
          checkpoint=sha256(checkpoint), torch=str(torch.__version__), curve=curve,
          seconds=time.monotonic()-t))


def arm(root):
    doc = read_protocol(root)
    out = root / "timesnet_correction"
    fit_hashes = {}
    for task in TASKS:
        for seed in SEEDS:
            folder = out / "fit" / task / str(seed)
            rec = json.loads((folder / "fit.json").read_text())
            if (rec["source"] != source_hash() or rec["split"] != sha256(root / "split.json")
                    or rec["checkpoint"] != sha256(folder / "TimesNet.pt")):
                raise ValueError("Fit integrity check failed")
            fit_hashes[f"{task}/{seed}"] = sha256(folder / "fit.json")
    with (out / "ARMED.json").open("x") as f:
        json.dump(dict(split_id=doc["split_id"], fits=fit_hashes, scorer=sha256(Path(__file__))), f, indent=2)


@torch.inference_mode()
def score(root, task, seed, device):
    t = time.monotonic()
    doc = read_protocol(root)
    cfg = evaluator_config(task)
    correction = root / "timesnet_correction"
    frozen = json.loads((correction / "ARMED.json").read_text())
    fit_dir = correction / "fit" / task / str(seed)
    rec = json.loads((fit_dir / "fit.json").read_text())
    ck = fit_dir / "TimesNet.pt"
    if (frozen["split_id"] != doc["split_id"] or frozen["scorer"] != sha256(Path(__file__))
            or frozen["fits"][f"{task}/{seed}"] != sha256(fit_dir / "fit.json")
            or rec["checkpoint"] != sha256(ck) or rec["source"] != source_hash()):
        raise ValueError("Correction authorization does not match scoring inputs")
    oldfile = root / "blind" / task / str(seed) / "metrics.json"
    old = json.loads(oldfile.read_text())
    if old["split_sha256"] != rec["split"]:
        raise ValueError("Original blind support used a different split")
    old_rows = {r["station"]: r for r in old["rows"] if r.get("method") == "TimesNet"}
    out = correction / "blind" / task / str(seed)
    out.mkdir(parents=True, exist_ok=False)
    state = torch.load(ck, map_location="cpu", weights_only=True)
    net = TimesNet((cfg.hours[-1] - cfg.hours[0]) * 6 + 1).to(device)
    net.load_state_dict(state["weights"])
    adapter = ClassicalImputer("TimesNet", net, ChannelScaler(state["mean"],state["scale"]),constrain=True)
    evaluator = Evaluator(cfg.hours,task,device,128)
    channel = TASKS[task][0]
    revised = {}
    for i, station in enumerate(doc["splits"][f"{task}/{NAME}"]["folds"]["test"],1):
        if station not in old_rows:
            continue
        data = load_data(doc,task,"test",cfg,seed,station=station)
        sums = np.zeros(3)
        def observer(batch, outputs, offset):
            truth, mask = support(batch,cfg.hours,task,channel)
            point = outputs["TimesNet"].point[...,channel]
            sums[0] += float((point-truth[:,1:-1])[mask[:,1:-1]].sum())
            if task == "solar":
                night = (batch["cosine"][:,1:-1]<=0) & batch["y_mask"][...,channel]
                sums[1:] += float(point[night].abs().sum()), int(night.sum())
        stats, keys = evaluator.evaluate(data,{"TimesNet":adapter},(channel,),observer=observer)
        row = stats["TimesNet"][str(channel)]
        prior = old_rows[station]
        if keys[str(channel)] != prior["support"] or row["observed"] != prior["observed"]:
            raise ValueError(f"Scoring support or observed ramps changed at {station}")
        revised[station] = dict(prior,mae=row["mae"],rmse=row["rmse"],crps=row["crps"],
                                point_ramp=row["point_ramp"],bias=float(sums[0]/row["targets"]),
                                night_abs=float(sums[1]/sums[2]) if sums[2] else None)
        if i % 20 == 0:
            print(task, seed, i, flush=True)
    if revised.keys() != old_rows.keys():
        raise ValueError("Missing original TimesNet station")
    rows = [revised[r["station"]] if r.get("method") == "TimesNet" else r for r in old["rows"]]
    write(out / "metrics.json", dict(old,rows=rows, correction=dict(
        original_sha256=sha256(oldfile), timesnet_sha256=rec["checkpoint"],
        timesnet_score_seconds=time.monotonic()-t, timesnet_fit_seconds=rec["seconds"])))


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
        summarize(args.root/"timesnet_correction")
    else:
        if args.task is None or args.seed is None:
            parser.error("fit and score require --task and --seed")
        (fit if args.stage=="fit" else score)(args.root,args.task,args.seed,args.device)


if __name__=="__main__":
    main()
