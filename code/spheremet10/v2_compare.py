"""Paired development-only comparison of matched M3.9 and v2 checkpoints."""
import argparse
import json
from pathlib import Path

import numpy as np
import torch

from met10min_lakehouse.lake import sha256
from .adapters import SphereMetImputer
from .data import prepare
from .evaluator import Evaluator, batches, fp32, support
from .interfaces import WindowBatch
from .model import ModelConfig, SphereMet10
from .v2_features import attach_neighbors


def receipt(path):
    document=json.loads((path/"receipt.json").read_text())
    checkpoint=path/"joint.pt"
    if not document["config"]["dev_only"] or sha256(checkpoint)!=document["checkpoint_sha256"]:
        raise ValueError("Checkpoint does not match a protected development receipt")
    return document, checkpoint


def model(checkpoint,device):
    state=torch.load(checkpoint,map_location="cpu",weights_only=True)
    result=SphereMet10(ModelConfig(**state["identity"]["model"])).to(device)
    result.load_state_dict(state["model"])
    return result.eval()


@torch.inference_mode()
def compare(control_path,new_path,device):
    control, cpt0=receipt(control_path)
    new,cpt1=receipt(new_path)
    if control["support"]!=new["support"] or control["split_id"]!=new["split_id"]:
        raise ValueError("Protected supports differ")
    spec=new["config"]
    task=spec["task"]
    baseline,updated=model(cpt0,device),model(cpt1,device)
    channels=tuple(int(key) for key in new["support"])
    hours=updated.cfg.hours
    args=(hours,np.random.default_rng(spec["seed"]))
    reference,_=prepare(task,"train",*args,dev_only=True)
    data,split=prepare(task,"validation",hours,np.random.default_rng(spec["seed"]),
                       spec["val_per_station"],dev_only=True)
    if split!=new["split_id"]:
        raise ValueError("Protected split receipt does not match reproduced configuration")
    data=attach_neighbors(data,reference,hours)
    del reference
    methods=dict(control=SphereMetImputer(baseline),new=SphereMetImputer(updated))
    _, supports=Evaluator(hours,task,device,spec["batch"]).evaluate(
        data,methods,channels,details=False,expected_support=new["support"])
    totals={j:[] for j in channels}
    with fp32(device):
        for batch in batches(data,spec["batch"],device):
            window=WindowBatch.from_batch(batch,hours)
            p0=methods["control"].predict(window).point
            p1=methods["new"].predict(window).point
            for j in channels:
                y,good=support(batch,hours,task,j)
                errors=[torch.cat((y[:,:1],p[...,j],y[:,-1:]),1)-y for p in (p0,p1)]
                point=good[:,1:-1]
                edges=good[:,:-1]&good[:,1:]
                dp=errors[1][:,1:-1].abs()-errors[0][:,1:-1].abs()
                dr=errors[1].diff(dim=1).abs()-errors[0].diff(dim=1).abs()
                sums=torch.stack((torch.where(point,dp,0.).sum(1),point.sum(1),
                                  torch.where(edges,dr,0.).sum(1),edges.sum(1)),1)
                totals[j].append(sums.cpu().numpy())
    ids=data["window_id"][:,0].numpy()
    sites=np.unique(ids)
    seed=np.random.default_rng(202)
    draws=seed.integers(len(sites),size=(3000,len(sites)))
    result={}
    for j,parts in totals.items():
        metrics=np.concatenate(parts)
        clustered=np.stack([metrics[ids==s].sum(0,dtype=np.float64) for s in sites])
        sums=clustered[draws].sum(1)
        row={}
        for metric,k in (("mae",0),("ramp_mae",2)):
            valid=sums[:,k+1]>0
            values=sums[valid,k]/sums[valid,k+1]
            estimates=clustered.sum(0)
            row[metric]={"delta":float(estimates[k]/estimates[k+1]) if estimates[k+1] else None,
                         "ci95":np.quantile(values,[.025,.975]).tolist() if len(values) else None,
                         "stations":int((clustered[:,k+1]>0).sum())}
        result[str(j)]=row
    return dict(split_id=split,support=supports,comparisons=result,seed=202,reps=3000,
                unit="station cluster",fold="development validation",
                checkpoints={"control":control["checkpoint_sha256"],"v2":new["checkpoint_sha256"]})


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control",type=Path,required=True)
    parser.add_argument("--candidate",type=Path,required=True)
    parser.add_argument("--device",default="cuda")
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    torch.set_num_threads(1)
    report=compare(args.control,args.candidate,args.device)
    with args.output.open("x") as handle:
        json.dump(report,handle,indent=2,allow_nan=False)
