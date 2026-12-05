"""Full-capacity M3 training with resumable per-epoch receipts."""
import argparse
from dataclasses import asdict
import os
import time

import numpy as np
import torch

from met10min_lakehouse.lake import sha256,write_json,read_json
from .climate import OUT
from .data import prepare,add_split_args,split_kwargs,TASK_INDEX
from .flow import BridgeFlowTrajectoryHead
from .model import ModelConfig,SphereMet10
from .train import batches,loss,score
from .m3_metrics import distributions
from .evaluator import Evaluator
from .adapters import SphereMetImputer

M3=OUT/"m3"
SEED=42

def atomic_save(state,path):
    tmp=path.with_suffix(".part")
    torch.save(state,tmp)
    os.replace(tmp,path)

def fit(args):
    device=torch.device("cuda:0")
    if not torch.cuda.is_available():
        raise RuntimeError("M3 requires CUDA")
    torch.set_num_threads(1)
    torch.set_float32_matmul_precision("high")
    torch.manual_seed(SEED)
    torch.cuda.manual_seed_all(SEED)
    rng=np.random.default_rng(SEED)
    cfg=ModelConfig(width=128,depth=4,heads=4)
    root=args.output_root/args.task
    root.mkdir(parents=True,exist_ok=True)
    train,sid=prepare(args.task,"train",cfg.hours,rng,**split_kwargs(args))
    validation,_=prepare(args.task,"validation",cfg.hours,rng,**split_kwargs(args))
    print(f"{args.task}: {len(train['x']):,} train and {len(validation['x']):,} validation windows; {sid}",flush=True)
    identity=dict(snapshot=args.snapshot_id,split_name=args.split_name,cv_fold=args.cv_fold,eval_fold=args.eval_fold,view="gold-core-v1",split_id=sid,task=args.task,model=asdict(cfg),
                  epochs=args.epochs,min_epochs=args.min_epochs,batch=args.batch,seed=SEED,
                  train_windows=len(train["x"]),validation_windows=len(validation["x"]),
                  flow_start=1+int(args.epochs*.7),logical_gpu=args.physical_gpu,
                  device=torch.cuda.get_device_name(device))
    if (root/"config.json").exists() and read_json(root/"config.json")!=identity:
        raise ValueError("Resume config differs from saved protocol")
    write_json(root/"config.json",identity)
    if (root/"results.json").is_file():
        print(f"{args.task}: retained completed evaluation",flush=True)
        return
    scale=[]
    for i in range(9):
        x=train["x"][...,i]
        if i==8:
            x=x-1013.25*torch.exp(-train["elevation"][:,None]/8434.5)
        selected=x[train["x_mask"][...,i]]
        scale.append(max(float(selected.std()),1.) if len(selected)>1 else 1.)
    model=SphereMet10(cfg,scale).to(device)
    flow=BridgeFlowTrajectoryHead(cfg.width).to(device)
    params=list(model.parameters())+list(flow.parameters())
    optimizer=torch.optim.AdamW(params,lr=8e-4,weight_decay=1e-4,fused=True)
    scheduler=torch.optim.lr_scheduler.CosineAnnealingLR(optimizer,T_max=args.epochs,eta_min=1e-5)
    curve=[]
    best,last_best=float("inf"),0
    best_flow,best_flow_epoch=float("inf"),0
    resume=root/"resume.pt"
    if resume.exists():
        state=torch.load(resume,map_location="cpu",weights_only=True)
        model.load_state_dict(state["model"])
        flow.load_state_dict(state["flow"])
        optimizer.load_state_dict(state["optimizer"])
        scheduler.load_state_dict(state["scheduler"])
        torch.set_rng_state(state["rng_cpu"])
        torch.cuda.set_rng_state(state["rng_cuda"])
        curve,best,last_best,best_flow,best_flow_epoch=(state[k] for k in
            ("curve","best","last_best","best_flow","best_flow_epoch"))
    target=TASK_INDEX[args.task]
    stopped=bool(curve and len(curve)>=args.min_epochs and len(curve)-last_best>=5)
    for epoch in range(len(curve)+1,args.epochs+1) if not stopped else ():
        start=time.monotonic()
        model.train()
        flow.train()
        totals=torch.zeros(2,device=device)
        steps=0
        flow_enabled=epoch>=identity["flow_start"]
        for batch in batches(train,args.batch,device,torch.randperm(len(train["x"]))):
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast("cuda",dtype=torch.bfloat16):
                output=model(batch,auxiliary=True,flow_context=flow_enabled)
                objective=loss(batch,output,model,args.task)
                flow_loss=flow.objective(batch,output,model,target) if flow_enabled else objective.new_zeros(())
            (objective+.25*flow_loss).backward()
            torch.nn.utils.clip_grad_norm_(params,1.,error_if_nonfinite=True)
            optimizer.step()
            steps+=1
            totals+=torch.stack((objective.detach(),flow_loss.detach()))
            if steps==1 or steps%250==0:
                print(f"{args.task} epoch={epoch} step={steps} seconds={time.monotonic()-start:.1f}",flush=True)
        val=score(validation,model,args.task,device,details=False)["SphereMet-10"]["mae"]
        val_energy=None
        if flow_enabled:
            scores,_=Evaluator(cfg.hours,args.task,device).evaluate(
                validation,{"Flow":SphereMetImputer(model,flow)},(target,))
            val_energy=scores["Flow"][str(target)]["energy"]
            if val_energy is None:
                raise ValueError("No complete validation ramp windows")
        scheduler.step()
        torch.cuda.synchronize()
        row=dict(epoch=epoch,train_loss=float(totals[0]/steps),flow_loss=float(totals[1]/steps),
                 val_mae=val,val_energy=val_energy,seconds=time.monotonic()-start,steps=steps,flow_enabled=flow_enabled)
        curve.append(row)
        checkpoint={"model":model.state_dict(),"flow":flow.state_dict(),"identity":identity,"epoch":epoch}
        if val<best:
            best,last_best=val,epoch
            atomic_save(checkpoint,root/"best_point.pt")
        if val_energy is not None and val_energy<best_flow:
            best_flow,best_flow_epoch=val_energy,epoch
            atomic_save(checkpoint,root/"best_flow.pt")
        atomic_save({**checkpoint,"optimizer":optimizer.state_dict(),"scheduler":scheduler.state_dict(),
                     "curve":curve,"best":best,"last_best":last_best,"best_flow":best_flow,
                     "best_flow_epoch":best_flow_epoch,"rng_cpu":torch.get_rng_state(),
                     "rng_cuda":torch.cuda.get_rng_state()},resume)
        write_json(root/"curve.json",curve)
        print(row,flush=True)
        if (epoch>=args.min_epochs and epoch-last_best>=5
                and best_flow_epoch and epoch-best_flow_epoch>=3):
            break
    state=torch.load(root/"best_point.pt",map_location=device,weights_only=True)
    model.load_state_dict(state["model"])
    test,_=prepare(args.task,args.eval_fold,cfg.hours,rng,**split_kwargs(args))
    indexes=(0,1,2) if args.task=="solar" else (3,)
    metrics={str(idx):score(test,model,args.task,device,index=idx) for idx in indexes}
    dist=distributions(test,model,flow,root,args.task,device,indexes)
    write_json(root/"results.json",dict(identity=identity,curve=curve,median_epoch=last_best,flow_epoch=best_flow_epoch,
                                        test_windows=len(test["x"]),metrics=metrics,distribution=dist,
                                        checkpoint_sha256=sha256(root/"best_point.pt"),flow_sha256=sha256(root/"best_flow.pt")))
    print(f"{args.task}: completed evaluation",flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--task",choices=["solar","wind"],required=True)
    parser.add_argument("--physical-gpu",type=int,required=True)
    parser.add_argument("--batch",type=int,default=384)
    parser.add_argument("--epochs",type=int,default=35)
    parser.add_argument("--min-epochs",type=int,default=30)
    from pathlib import Path
    add_split_args(parser)
    parser.add_argument("--output-root",type=Path,default=OUT/"runs_m3_9"/"m3")
    fit(parser.parse_args())
