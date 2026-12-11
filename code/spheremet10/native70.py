"""Fit independently and score a single frozen native 10-minute test set."""
import argparse
from collections import defaultdict
from dataclasses import asdict
import json
from pathlib import Path
import time

import numpy as np
import torch
from torch import nn

from met10min_lakehouse.gold import gold_root
from met10min_lakehouse.lake import Lakehouse, sha256
from . import m4_loso as shared
from .adapters import ChannelScaler, ProbabilisticB1, SphereMetImputer
from .adapters.classical import grid, reduce_masked
from .data import prepare
from .evaluator import CHANNELS, Evaluator, support
from .interfaces import WindowBatch
from .model import ModelConfig
from .native70_split import NAME, SEEDS, SNAPSHOT, TASKS
from .s2_loso import NETWORKS, ProjectedPointBaseline, calibrate


class MLP(nn.Module):
    def __init__(self, length):
        super().__init__()
        self.layers=nn.Sequential(nn.Flatten(),nn.Linear(length*2*len(CHANNELS),128),nn.GELU(),
                                  nn.Linear(128,128),nn.GELU(),nn.Linear(128,5*len(CHANNELS)))

    def forward(self,x,mask):
        anchors = torch.cat((x,mask.float()),-1)
        return self.layers(anchors).reshape(len(x),5,len(CHANNELS))


class ITransformer(nn.Module):
    def __init__(self,length):
        super().__init__()
        self.embed=nn.Linear(2*length,48)
        layer=nn.TransformerEncoderLayer(48,4,96,0.,batch_first=True,norm_first=True)
        self.encoder=nn.TransformerEncoder(layer,2,enable_nested_tensor=False)
        self.head=nn.Linear(48,5)

    def forward(self,x,mask):
        tokens=torch.cat((x.transpose(1,2),mask.transpose(1,2).float()),-1)
        return self.head(self.encoder(self.embed(tokens))).transpose(1,2)


def extended_objective(name, model, scaler, window, labels, valid):
    if name in EXTRA:
        x,mask,_=grid(window,scaler)
        return reduce_masked((model(x,mask)-scaler.transform(labels,valid)).abs(),valid)
    return ORIGINAL_OBJECTIVE(name,model,scaler,window,labels,valid)


EXTRA={"MLP":MLP,"iTransformer":ITransformer}
ORIGINAL_OBJECTIVE=shared.objective
shared.NETWORKS={**NETWORKS,**EXTRA}
shared.objective=extended_objective
CAPS={"train":320,"validation":240}


def read_protocol(root):
    doc=json.loads((root/"split.json").read_text())
    lake=Lakehouse()
    gold=gold_root(lake,SNAPSHOT)
    snapshot=lake.path(SNAPSHOT)
    for key,path in {
        "feature_manifest_sha256":gold/"feature_manifest.json",
        "parent_splits_sha256":gold/"splits.json",
        "snapshot_sha256":snapshot/"snapshot_manifest.json",
        "station_sidecar_sha256":snapshot/"station_koppen_s0002.parquet",
    }.items():
        if doc[key]!=sha256(path):
            raise ValueError(f"Pinned input changed: {path}")
    forbidden=set(doc["fit_forbidden_legacy_sealed"])
    for task in TASKS:
        f=doc["splits"][f"{task}/{NAME}"]["folds"]
        tr,va,te=(set(f[k]) for k in ("train","validation","test"))
        if tr & va or tr & te or va & te or (tr|va)&forbidden:
            raise ValueError("Fold overlap or previously sealed station in development")
    return doc


def evaluator_config(task):
    shared.TASKS[task]=(NAME,TASKS[task])
    return ModelConfig(width=64,depth=3)


def load_data(doc, task, fold, cfg, seed, cap=None, station=None):
    return prepare(task,fold,cfg.hours,np.random.default_rng(seed),cap,
                   snapshot_id=SNAPSHOT,split_name=NAME,split_document=doc,station_only=station)[0]


def write(path,data):
    path.write_text(json.dumps(data,indent=2,allow_nan=False)+"\n")


def fit(root,task,seed,device):
    start=time.monotonic()
    doc=read_protocol(root)
    cfg=evaluator_config(task)
    channels=TASKS[task]
    out=root/"fit"/task/str(seed)
    out.mkdir(parents=True,exist_ok=False)
    torch.manual_seed(seed)
    train,val=(load_data(doc,task,fold,cfg,seed,cap) for fold,cap in CAPS.items())
    scaler=ChannelScaler.fit(train["x"],train["x_mask"],fold="train")
    prob=ProbabilisticB1.fit(train,cfg.hours,fold="train")
    torch.save(dict(mean=scaler.mean,scale=scaler.scale,quantiles=prob.residual_quantiles,
                    residual_paths=prob.residual_paths),out/"calibration.pt")
    evaluator=Evaluator(cfg.hours,task,device,shared.BATCH)
    base,point_curve=shared.point_base(cfg,scaler,train,val,task,device,evaluator)
    final,flow,flow_curve=shared.fit_final(base,train,val,task,device,epochs=4,batch_size=shared.BATCH)
    calibration=calibrate(final,flow,val,channels,evaluator)
    torch.save(dict(point=final.state_dict(),flow=flow.state_dict()),out/"Final.pt")
    write(out/"final_curve.json",dict(point=point_curve,flow=flow_curve,validation_calibration=calibration))
    for method in shared.NETWORKS:
        torch.manual_seed(seed)
        model,curve=shared.train_classic(method,train,val,scaler,cfg,task,device,evaluator)
        torch.save(model.state_dict(),out/f"{method}.pt")
        write(out/f"{method}_curve.json",curve)
    record=dict(config=asdict(cfg), paths={p.stem:sha256(p) for p in sorted(out.glob("*.pt"))},
                split_sha256=sha256(root/"split.json"),seed=seed,task=task,
                train_windows=len(train["x"]),validation_windows=len(val["x"]),
                seconds=round(time.monotonic()-start,2))
    shared.restore(out,task,device,record)
    write(out/"fit.json",record)


def outputs(root,task,seed,device):
    folder=root/"fit"/task/str(seed)
    record=json.loads((folder/"fit.json").read_text())
    if record["split_sha256"]!=sha256(root/"split.json"):
        raise ValueError("Fit and evaluation manifests differ")
    models=shared.restore(folder,task,device,record)
    models.pop("PatchTST raw")
    for name in ("B0","B2"):
        models[name]=ProjectedPointBaseline(models[name])
    return {("SphereClimate-10" if k=="SphereMet-10 Final" else "B2 Cubic" if k=="B2"
             else "B1 Clear-sky linear" if k=="B1" else "B0 Linear" if k=="B0" else k):v
            for k,v in models.items()},record


@torch.inference_mode()
def score(root,task,seed,device):
    start=time.monotonic()
    doc=read_protocol(root)
    cfg=evaluator_config(task)
    models,record=outputs(root,task,seed,device)
    armed=json.loads((root/"BLIND_ARMED.json").read_text())
    if (armed["split_sha256"]!=record["split_sha256"]
            or armed["checkpoints"][f"{task}/{seed}"]!=record["paths"]
            or any(sha256(Path(__file__).with_name(name))!=digest
                   for name,digest in armed["code_sha256"].items())):
        raise ValueError("Scoring code or fit differs from the frozen blind authorization")
    out=root/"blind"/task/str(seed)
    out.mkdir(parents=True,exist_ok=False)
    fold=doc["splits"][f"{task}/{NAME}"]["folds"]["test"]
    channel=TASKS[task][0]
    evaluator=Evaluator(cfg.hours,task,device,128)
    rows=[]
    for i,station in enumerate(fold,1):
        try:
            data=load_data(doc,task,"test",cfg,seed,station=station)
        except ValueError as exc:
            if not str(exc).startswith("No windows"):
                raise
            rows.append(dict(station=station,status="no_valid_windows"))
            continue
        intervals=defaultdict(lambda: np.zeros(5))
        def observer(batch,predictions,offset):
            truth,valid=support(batch,cfg.hours,task,channel)
            target=truth[:,1:-1]
            mask=valid[:,1:-1]
            for method,prediction in predictions.items():
                est=prediction.point[...,channel]
                if task=="solar":
                    night=(batch["cosine"][:,1:-1]<=0)&batch["y_mask"][...,channel]
                    intervals[method][2:4]+=float(est[night].abs().sum()),int(night.sum())
                intervals[method][4]+=float((est-target)[mask].sum())
                if prediction.samples is not None:
                    lo,hi=torch.quantile(prediction.samples[...,channel],
                                         target.new_tensor([.05,.95]),dim=1)
                    intervals[method][:2]+=int(((target>=lo)&(target<=hi)&mask).sum()),float((hi-lo)[mask].sum())
        scores,keys=evaluator.evaluate(data,models,(channel,),observer=observer)
        for method,m in scores.items():
            row=m[str(channel)]
            count=row["targets"]
            prob=row["flow_crps"] is not None
            hits,width,night_abs,night_count,bias=intervals[method]
            rows.append(dict(station=station,method=method, task=task,seed=seed,
                             mae=row["mae"],rmse=row["rmse"],targets=count,ramps=row["ramps"],
                             observed=row["observed"],point_ramp=row["point_ramp"],flow_ramp=row["flow"],
                             crps=row["flow_crps"] if prob else row["mae"],
                             coverage90=float(hits/count) if count and prob else None,
                             interval_width=float(width/count) if count and prob else None,
                             night_abs=float(night_abs/night_count) if night_count else None,
                             bias=float(bias/count) if count else None,
                             support=keys[str(channel)]))
        if i%10==0:
            print(task,seed,i,len(fold),flush=True)
    write(out/"metrics.json",dict(rows=rows,split_sha256=record["split_sha256"],
                                  checkpoint_hashes=record["paths"],seconds=round(time.monotonic()-start,2)))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("fit","score"))
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--task",choices=TASKS,required=True)
    parser.add_argument("--seed",type=int,choices=SEEDS,required=True)
    parser.add_argument("--device",default="cuda")
    args=parser.parse_args()
    torch.set_num_threads(2)
    if args.stage=="score" and not (args.root/"BLIND_ARMED.json").is_file():
        parser.error("Preflight must arm the frozen test before scoring")
    (fit if args.stage=="fit" else score)(args.root,args.task,args.seed,args.device)


if __name__=="__main__":
    main()
