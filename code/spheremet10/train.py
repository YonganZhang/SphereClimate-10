"""First GPU benchmark. Fit on train, select checkpoint on validation, score fixed test once."""
import argparse
from dataclasses import asdict
import time

import numpy as np
import torch

from met10min_lakehouse.lake import write_json,sha256
from .data import prepare,TASK_INDEX,add_split_args,split_kwargs
from pathlib import Path
from .model import ModelConfig,SphereMet10
from .climate import OUT
from .physics import DAYTIME_COSINE

TAUS=torch.arange(1,10,dtype=torch.float32)/10

def mask_mean(x,mask):
    return torch.where(mask,x,0.).sum()/mask.sum().clamp_min(1)

def loss(batch,result,model,task):
    y=batch["y"]
    valid=batch["y_mask"].clone()
    valid[...,:3] &= batch["cosine"][:,1:-1,None]>DAYTIME_COSINE
    target=TASK_INDEX[task]
    scale=model.scale
    anchor_values=torch.where(batch["x_mask"],batch["x"],0.)
    y7=torch.cat((anchor_values[:,model.left,None],y,anchor_values[:,model.right,None]),1)
    ramp=y7.diff(dim=1)
    prev_valid=torch.cat((batch["x_mask"][:,model.left,None],valid,batch["x_mask"][:,model.right,None]),1)
    prev_valid[...,:3] &= batch["cosine"][...,None]>DAYTIME_COSINE
    adjacent=prev_valid[:,1:]&prev_valid[:,:-1]
    quant=result["quantiles"][:,1:-1]
    taus=TAUS.to(y.device)
    def pinball(q,idx=None):
        err=(y[...,None]-q)/scale[None,None,:,None]
        score=torch.maximum(taus*err,(taus-1)*err).mean(-1)
        return mask_mean(score if idx is None else score[...,idx],valid if idx is None else valid[...,idx])
    med=quant[...,4]
    quant_score=pinball(quant,target)+.3*pinball(quant)+.2*pinball(result["numeric"],target)
    median_score=mask_mean(((med[...,target]-y[...,target])/scale[target]).abs(),valid[...,target])
    pred_ramp=result["quantiles"][...,4].diff(dim=1)
    ramp_score=mask_mean(((pred_ramp-ramp)/scale).abs(),adjacent)
    closure=mask_mean((med[...,0]-med[...,1]*batch["cosine"][:,1:-1].clamp_min(0)-med[...,2]).abs()/scale[0],
                      valid[...,:3].all(-1)&(batch["cosine"][:,1:-1]>.05))
    wind=mask_mean((med[...,3]-torch.linalg.vector_norm(med[...,4:6],dim=-1)).abs()/scale[3],valid[...,3:6].all(-1))
    return quant_score+.5*median_score+.12*ramp_score+.015*(closure+wind)+.01*result.get("null",0.)

from .adapters import LinearImputer, SphereMetImputer
from .evaluator import Evaluator, batches


def score(data,model,task,device,include_model=True,details=True,index=None):
    channel = TASK_INDEX[task] if index is None else index
    core = model
    while not hasattr(core, "cfg"):
        core = core.model
    methods = {"B0": LinearImputer(), "B1": LinearImputer(clear_sky=True,
               linear_dni_dhi=True)}
    if include_model:
        methods["SphereMet-10"] = SphereMetImputer(model)
    results, _ = Evaluator(core.cfg.hours, task, device).evaluate(data, methods, (channel,), details=details)
    return {name: rows[str(channel)] for name, rows in results.items()}


def fit(task,args,device):
    start=time.monotonic()
    torch.manual_seed(args.seed)
    torch.cuda.manual_seed_all(args.seed)
    cfg=ModelConfig(width=args.width,depth=args.depth,linear_dni_dhi=False)
    rng=np.random.default_rng(args.seed)
    train,split=prepare(task,"train",cfg.hours,rng,args.train_per_station,**split_kwargs(args))
    val,_=prepare(task,"validation",cfg.hours,rng,args.val_per_station,**split_kwargs(args))
    print(task,"train",len(train["x"]),"val",len(val["x"]),flush=True)
    scales=[300,300,150,3,3,3,10,20,8]
    for i in range(3,9):
        values=train["x"][...,i]
        if i==8:
            values=values-1013.25*torch.exp(-train["elevation"][:,None]/8434.5)
        values=values[train["x_mask"][...,i]]
        if len(values)>1:
            scales[i]=max(float(values.std()),1.)
    model=SphereMet10(cfg,scales).to(device)
    initial=score(val,model,task,device,include_model=False,details=False)
    optimizer=torch.optim.AdamW(model.parameters(),lr=args.lr,weight_decay=1e-4)
    args.output_root.mkdir(parents=True,exist_ok=True)
    checkpoint=args.output_root/f"spheremet10_{task}_{args.snapshot_id}.pt"
    if checkpoint.exists():
        raise FileExistsError(checkpoint)
    curve=[]
    best=float("inf")
    gpu_start=time.monotonic()
    for epoch in range(1,args.epochs+1):
        model.train()
        totals=torch.zeros((),device=device)
        steps=0
        for batch in batches(train,args.batch,device,torch.randperm(len(train["x"]))):
            optimizer.zero_grad(set_to_none=True)
            objective=loss(batch,model(batch,auxiliary=True),model,task)
            objective.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),1.,error_if_nonfinite=True)
            optimizer.step()
            totals+=objective.detach()
            steps+=1
        metrics=score(val,model,task,device,details=False)["SphereMet-10"]
        row=dict(epoch=epoch,train_loss=float(totals/steps),validation_mae=metrics["mae"],steps=steps)
        curve.append(row)
        print(task,row,flush=True)
        if metrics["mae"]<best:
            best=metrics["mae"]
            torch.save(dict(weights=model.state_dict(),config=asdict(cfg),snapshot=args.snapshot_id,split_id=split,
                            epoch=epoch,feature_view_version="gold-core-v1",seed=args.seed),checkpoint)
    torch.cuda.synchronize()
    fit_seconds=time.monotonic()-gpu_start
    model.load_state_dict(torch.load(checkpoint,map_location=device,weights_only=True)["weights"])
    test,_=prepare(task,args.eval_fold,cfg.hours,rng,**split_kwargs(args))
    results=score(test,model,task,device)
    summary=dict(task=task,split_id=split,train_windows=len(train["x"]),validation_windows=len(val["x"]),
                 test_windows=len(test["x"]),validation_baselines=initial,curve=curve,checkpoint=checkpoint.name,
                 checkpoint_sha256=sha256(checkpoint),fit_seconds=fit_seconds,wall_seconds=time.monotonic()-start,
                 metrics=results,config=asdict(cfg),device=torch.cuda.get_device_name(device),seed=args.seed)
    write_json(args.output_root/f"{task}_benchmark.json",summary)
    print(task,results,flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--task",choices=["solar","wind","both"],default="both")
    parser.add_argument("--epochs",type=int,default=3)
    parser.add_argument("--batch",type=int,default=128)
    parser.add_argument("--width",type=int,default=32)
    parser.add_argument("--depth",type=int,default=1)
    parser.add_argument("--lr",type=float,default=.0005)
    parser.add_argument("--seed",type=int,default=42)
    parser.add_argument("--train-per-station",type=int,default=1200)
    parser.add_argument("--val-per-station",type=int,default=500)
    add_split_args(parser)
    parser.add_argument("--output-root",type=Path,default=OUT/"runs_m3_9"/"m2")
    args=parser.parse_args()
    torch.set_num_threads(1)
    if not torch.cuda.is_available():
        raise RuntimeError("GPU benchmark needs CUDA")
    for task in ("solar","wind") if args.task=="both" else (args.task,):
        fit(task,args,torch.device("cuda:0"))
