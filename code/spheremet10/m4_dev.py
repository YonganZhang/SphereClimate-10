"""Fit separated solar heads and a stop-gradient trajectory model on admitted data."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

import numpy as np
import torch

from met10min_lakehouse.lake import sha256
from .adapters import SphereMetImputer
from .data import prepare
from .evaluator import Evaluator,batches,support
from .final_model import FinalFlow,FinalPoint
from .m35 import training_scale
from .model import ModelConfig,SphereMet10
from .train import TAUS,mask_mean


def base_model(path,device):
    state=torch.load(path,map_location="cpu",weights_only=True)
    cfg=ModelConfig(**state["identity"]["model"])
    if cfg.v2:
        raise ValueError("Final requires M3.9, with no synoptic branch")
    base=SphereMet10(cfg).to(device).eval()
    base.load_state_dict(state["model"])
    return base


def fit_final(base,train,val,task,device,*,epochs=6,batch_size=384,solar_scales=None):
    solar=task=="solar"
    channels=(0,1,2) if solar else (3,)
    model=FinalPoint(base,solar).to(device)
    evaluator=Evaluator(base.cfg.hours,task,device,batch_size)
    curve=[]
    if solar:
        optimizer=torch.optim.AdamW(model.heads.parameters(),lr=.0007)
        best=float("inf")
        best_heads=None
        for epoch in range(epochs+1):
            if epoch:
                for b in batches(train,batch_size,device,torch.randperm(len(train["x"]))):
                    optimizer.zero_grad(set_to_none=True)
                    q=model(b)["quantiles"][:,1:-1]
                    terms=[]
                    for j in (1,2):
                        y,valid=support(b,base.cfg.hours,task,j)
                        error=(y[:,1:-1,None]-q[...,j,:])/base.scale[j]
                        taus=TAUS.to(q)
                        term=torch.maximum(taus*error,(taus-1)*error).mean(-1)+.5*error[...,4].abs()
                        terms.append(mask_mean(term,valid[:,1:-1]))
                    sum(terms).backward()
                    optimizer.step()
            rows,_=evaluator.evaluate(val,{"aux":SphereMetImputer(model)},(1,2),details=False)
            measured=[entry["mae"] for entry in rows["aux"].values() if entry["mae"] is not None]
            rank=sum(measured)
            curve.append(dict(stage="solar_heads",epoch=epoch,metrics=rows["aux"]))
            if rank<best:
                best=rank
                best_heads=deepcopy(model.heads.state_dict())
        model.heads.load_state_dict(best_heads)
    model.eval().requires_grad_(False)
    flow=FinalFlow(base.cfg.width,training_scale(train,base)).to(device)
    optimizer=torch.optim.AdamW(flow.parameters(),lr=.0007)
    best=float("inf")
    best_flow=None
    core=channels[0]
    observed=evaluator.evaluate(val,{"point":SphereMetImputer(model)},(core,))[0]["point"][str(core)]["observed"]
    for epoch in range(1,epochs+1):
        flow.train()
        for b in batches(train,batch_size,device,torch.randperm(len(train["x"]))):
            optimizer.zero_grad(set_to_none=True)
            with torch.no_grad():
                out=model(b,flow_context=True)
            objective=flow.objective(b,out,base,channels)
            objective.backward()
            torch.nn.utils.clip_grad_norm_(flow.parameters(),1.,error_if_nonfinite=True)
            optimizer.step()
        rows,_=evaluator.evaluate(val,{"flow":SphereMetImputer(model,flow)},(core,))
        row=rows["flow"][str(core)]
        if row["energy"] is None:
            raise ValueError("No complete validation ramp windows")
        rank=row["energy"]+.1*abs(row["flow"]["q99"]-observed["q99"])
        curve.append(dict(stage="flow",epoch=epoch,metrics=row))
        if rank<best:
            best=rank
            best_flow=deepcopy(flow.state_dict())
    flow.load_state_dict(best_flow)
    if solar:
        # One global residual scale selected on validation. No tail mixing.
        scales=solar_scales or (.45,.55,.65,.75,.85,.95,1.05,1.15,1.25)
        best_rank=None
        for multiplier in scales:
            flow.output_scale[0]=multiplier
            rows,_=evaluator.evaluate(val,{"flow":SphereMetImputer(model,flow)},(0,))
            row=rows["flow"]["0"]
            target=observed["q99"]
            rank=(not (target<=row["flow"]["q99"]<=target+25), abs(row["flow"]["q99"]-(target+10)),
                  row["energy"])
            curve.append(dict(stage="flow_scale",multiplier=multiplier,metrics=row))
            if best_rank is None or rank<best_rank:
                best_rank=rank
                chosen=multiplier
        flow.output_scale[0]=chosen
    return model,flow,curve


def dev(task,root,device):
    torch.set_num_threads(1)
    torch.manual_seed(42)
    source=Path(__file__).resolve().parent/"runs_m3_9"/"v2-protected"/f"m39-{task}"
    checkpoint=source/"joint.pt"
    prior=json.loads((source/"receipt.json").read_text())
    if sha256(checkpoint)!=prior["checkpoint_sha256"] or not prior["config"]["dev_only"]:
        raise ValueError("Unverified protected M3.9 checkpoint")
    model=base_model(checkpoint,device)
    train,split=prepare(task,"train",model.cfg.hours,np.random.default_rng(42),2000,dev_only=True)
    val,_=prepare(task,"validation",model.cfg.hours,np.random.default_rng(42),1500,dev_only=True)
    if split!=prior["split_id"]:
        raise ValueError("Protected split has changed")
    output=root/task
    output.mkdir(parents=True,exist_ok=False)
    final,flow,curve=fit_final(model,train,val,task,device)
    channels=(0,1,2) if task=="solar" else (3,)
    evaluator=Evaluator(model.cfg.hours,task,device,384)
    values,ids=evaluator.evaluate(val,{"Final":SphereMetImputer(final,flow)},channels,
                                 expected_support=prior["support"])
    metrics=values["Final"]
    if task=="solar":
        checks={"ghi":metrics["0"]["mae"]<=43.1,"dhi":metrics["2"]["mae"]<=20.5,
                "ghi_q99":370<=metrics["0"]["flow"]["q99"]<=395}
    else:
        checks={"wind":metrics["3"]["mae"]<=prior["metrics"]["M3.9"]["3"]["mae"]+1e-7}
    checkpoint_path=output/"joint.pt"
    torch.save({"point":final.state_dict(),"flow":flow.state_dict(),"config":prior["config"]["model"]},checkpoint_path)
    result=dict(task=task,split_id=split,snapshot_id="s0001",checks=checks,
                passed=all(checks.values()),metrics=metrics,support=ids,
                base_sha256=sha256(checkpoint),checkpoint_sha256=sha256(checkpoint_path))
    (output/"gate.json").write_text(json.dumps(result,indent=2,allow_nan=False))
    (output/"curve.json").write_text(json.dumps(curve,indent=2,allow_nan=False))
    print(json.dumps(result),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task",required=True,choices=("solar","wind"))
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--device",default="cuda")
    args=parser.parse_args()
    dev(args.task,args.root,args.device)
