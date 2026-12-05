"""Development-only cross-scale bridge training for SphereMet-10 v2."""
import argparse
from copy import deepcopy
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import subprocess
import time

import numpy as np
import torch

from met10min_lakehouse.lake import sha256
from .adapters import ChannelScaler, LinearImputer, ProbabilisticB1, SphereMetImputer
from .data import prepare
from .evaluator import EvalIdentity, Evaluator, batches
from .flow import BridgeFlowTrajectoryHead, HeunBridgeFlow
from .model import ModelConfig, SphereMet10
from .m35 import training_scale
from .physics import DAYTIME_COSINE
from .train import loss, mask_mean, TAUS
from .v2_features import attach_neighbors


def augment(batch, channels):
    batch=dict(batch)
    reverse=torch.rand(len(batch["x"]),device=batch["x"].device)<.5
    for field in ("x","x_mask","hour_clear","clear","cosine","phase","y","y_mask"):
        value=batch[field]
        shape=(len(value),)+(1,)*(value.ndim-1)
        batch[field]=torch.where(reverse.reshape(shape),value.flip(1),value)
    batch["phase"][...,1]=batch["cosine"].diff(dim=1)[:,:5]
    if "neighbors" in batch:
        neighbors=batch["neighbors"].clone()
        neighbors[...,9:18]*=torch.where(reverse[:,None,None],-1.,1.)
        batch["neighbors"]=neighbors
        batch["neighbor_mask"]=batch["neighbor_mask"] & (torch.rand_like(batch["neighbor_mask"],dtype=torch.float32)>.3)
    drop=torch.rand((len(reverse),1,9),device=reverse.device)<.22
    active=torch.rand((len(reverse),1,1),device=reverse.device)<.3
    drop[...,list(channels)]=False
    batch["x_mask"]=batch["x_mask"] & ~(drop & active)
    return batch


def v2_loss(batch,output,model,channels):
    y=batch["y"]
    valid=batch["y_mask"].clone()
    valid[...,:3]&=batch["cosine"][:,1:-1,None]>DAYTIME_COSINE
    prediction=output["quantiles"].float()
    q=prediction[:,1:-1]
    error=(y[...,None]-q)/model.scale[None,None,:,None]
    taus=TAUS.to(q)
    pin=torch.maximum(taus*error,(taus-1)*error).mean(-1)
    weights=(1.,.5,.5) if len(channels)==3 else (1.,)
    med=prediction[...,4]
    obs=torch.cat((batch["x"][:,model.left,None],y,batch["x"][:,model.right,None]),1)
    ok=torch.cat((batch["x_mask"][:,model.left,None],valid,batch["x_mask"][:,model.right,None]),1)
    ok[...,:3]&=batch["cosine"][...,None]>DAYTIME_COSINE
    full_error=(med-obs)/model.scale
    result=med.new_zeros(())
    for channel,weight in zip(channels,weights):
        selected=valid[...,channel]
        edge=ok[:,1:,channel]&ok[:,:-1,channel]
        curv=edge[:,1:]&edge[:,:-1]
        delta=full_error[...,channel].diff(dim=1)
        result+=weight*(mask_mean(pin[...,channel],selected)
                        +.5*mask_mean(full_error[:,1:-1,channel].abs(),selected)
                        +.18*mask_mean(delta.abs(),edge)
                        +.08*mask_mean(delta.diff(dim=1).abs(),curv))
    return result/sum(weights)


def configure(args):
    return ModelConfig(width=args.width,depth=args.depth,v2=not args.m39)


def run(args):
    start=time.monotonic()
    package=Path(__file__).resolve().parent
    sources=sorted((*package.glob("*.py"),*package.glob("adapters/*.py")))

    def fingerprint():
        return hashlib.sha256("".join(sha256(source) for source in sources).encode()).hexdigest()
    source_hash=fingerprint()
    commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=package,text=True).strip()
    git_dirty=bool(subprocess.check_output(["git","status","--porcelain","--","."],
                                           cwd=package,text=True).strip())
    if args.replay:
        if (args.output/"receipt.json").exists():
            raise FileExistsError(args.output/"receipt.json")
    else:
        args.output.mkdir(parents=True)
    torch.set_num_threads(1)
    torch.manual_seed(args.seed)
    device=torch.device(args.device)
    cfg=configure(args)
    channels=(0,1,2) if args.task=="solar" else (3,)

    def load(fold,stride=1,cap=None):
        return prepare(args.task,fold,cfg.hours,np.random.default_rng(args.seed),cap,
                       dev_only=True,stride_slots=stride)

    train,split=load("train",cap=args.train_per_station)
    val,_=load("validation",cap=args.val_per_station)
    prob=ProbabilisticB1.fit(train,cfg.hours,fold="train")
    scaler=ChannelScaler.fit(train["x"],train["x_mask"],fold="train")
    scales=scaler.scale.clamp_min(1.)
    if cfg.v2:
        # The full development reference windows ensure synchronized lookups
        # remain independent of the training sample cap.
        reference=train if args.train_per_station is None else load("train")[0]
        train=attach_neighbors(train,reference,cfg.hours)
        val=attach_neighbors(val,reference,cfg.hours)
        del reference

    model=SphereMet10(cfg,scales).to(device)
    flow=(HeunBridgeFlow(cfg.width,reference=training_scale(train,model)) if cfg.v2
          else BridgeFlowTrajectoryHead(cfg.width)).to(device)
    ema_model=deepcopy(model).eval().requires_grad_(False)
    ema_flow=deepcopy(flow).eval().requires_grad_(False)
    modules=(model,flow)
    reference_modules=(ema_model,ema_flow)
    curve=[]
    evaluator=Evaluator(cfg.hours,args.task,device,batch_size=args.batch)

    def train_epoch(data,stride,flow_enabled,optimizer):
        for module in modules:
            module.train()
        total=0.
        for steps,b in enumerate(batches(data,args.batch,device,torch.randperm(len(data["x"]))),1):
            if cfg.v2:
                b=augment(b,channels)
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast(device.type,dtype=torch.bfloat16,enabled=device.type=="cuda"):
                out=model(b,auxiliary=not cfg.v2,flow_context=flow_enabled,stride_slots=stride)
                objective=v2_loss(b,out,model,channels) if cfg.v2 else loss(b,out,model,args.task)
                if flow_enabled:
                    targets=channels if cfg.v2 else channels[0]
                    objective=objective+.15*flow.objective(b,out,model,targets)
            objective.backward()
            torch.nn.utils.clip_grad_norm_([p for m in modules for p in m.parameters()],1.,error_if_nonfinite=True)
            optimizer.step()
            if cfg.v2:
                with torch.no_grad():
                    for shadow,live in zip(reference_modules,modules):
                        torch._foreach_lerp_(list(shadow.parameters()),list(live.parameters()),.005)
            total+=objective.detach()
        return float(total/steps)

    identity=dict(snapshot="s0001",split_id=split,model=asdict(cfg),flow_start=args.flow_start,
                  dev_only=True,seed=args.seed,with_flow=True)
    check=args.output/"joint.pt"
    if args.replay:
        curve=json.loads((args.output/"curve.json").read_text())
        if curve[-1]["stage"]!="finetune" or curve[-1]["epoch"]!=args.epochs:
            raise ValueError("Replay requires the completed training curve")
    else:
        parameters=[p for m in modules for p in m.parameters()]
        optimizer=torch.optim.AdamW(parameters,lr=args.lr)
        if cfg.v2:
            for stride in (6,3):
                if args.pretrain_epochs==0:
                    break
                coarse,_=load("train",stride,args.train_per_station)
                # Pretraining is site-local; synchronous neighborhood dynamics
                # train at the operational one-hour scale.
                for ep in range(1,args.pretrain_epochs+1):
                    row=dict(stage="pretrain",stride=stride,epoch=ep,
                             loss=train_epoch(coarse,stride,False,optimizer))
                    curve.append(row)
                    print(json.dumps(row),flush=True)
                del coarse
            head_params=list(model.prob_head.parameters())+list(flow.parameters())
            head_ids={id(p) for p in head_params}
            optimizer=torch.optim.AdamW([dict(params=[p for p in parameters if id(p) not in head_ids],lr=args.lr*.3),
                                         dict(params=head_params,lr=args.lr)])
        scheduler=torch.optim.lr_scheduler.CosineAnnealingLR(optimizer,T_max=args.epochs)
        best=float("inf")
        for ep in range(1,args.epochs+1):
            flow_enabled=ep>=args.flow_start
            train_loss=train_epoch(train,1,flow_enabled,optimizer)
            point_model=ema_model if cfg.v2 else model
            sample_flow=ema_flow if cfg.v2 else flow
            core=channels[0]
            rows,_=evaluator.evaluate(val,{"model":SphereMetImputer(point_model,sample_flow if flow_enabled else None,
                                                                   seed=args.seed,sample_count=8)},(core,))
            metrics=rows["model"][str(core)]
            quality=metrics["mae"]+.5*metrics["ramp_mae"]+.1*(metrics["energy"] or 0.)
            if flow_enabled and quality<best:
                best=quality
                torch.save(dict(model=point_model.state_dict(),flow=sample_flow.state_dict(),identity=identity,epoch=ep),check)
            row=dict(stage="finetune",epoch=ep,loss=train_loss,validation=metrics,criterion=quality,
                     elapsed_s=time.monotonic()-start)
            curve.append(row)
            print(json.dumps(row),flush=True)
            (args.output/"curve.json").write_text(json.dumps(curve,indent=2,allow_nan=False))
            scheduler.step()
    checkpoint=torch.load(check,map_location=device,weights_only=True)
    if checkpoint["identity"]!=identity or checkpoint["epoch"]<args.flow_start:
        raise ValueError("Joint checkpoint identity or Flow start differs")
    model.load_state_dict(checkpoint["model"])
    flow.load_state_dict(checkpoint["flow"])
    methods={"B0":LinearImputer(),"B1":LinearImputer(clear_sky=True),"Prob-B1":prob,
             "M3.9" if args.m39 else "SphereMet-10-v2":SphereMetImputer(model,flow,seed=args.seed)}
    rows,support=evaluator.evaluate(val,methods,channels)
    config={key:str(value) if isinstance(value,Path) else value for key,value in vars(args).items()}
    config.update(identity)
    config.update(windows=dict(train=len(train["x"]),validation=len(val["x"])),checkpoint_epoch=checkpoint["epoch"],
                  runtime_seconds=curve[-1]["elapsed_s"], receipt_seconds=time.monotonic()-start)
    if fingerprint()!=source_hash:
        raise ValueError("Experiment source changed during training")
    config.update(source_hash=source_hash,git_dirty=git_dirty)
    if args.replay:
        config["training_source_hash"]=args.training_source_hash
        config["receipt_origin"]="re-evaluation of existing development checkpoint"
    config_hash=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()
    evaluator.write_receipt(args.output/"receipt.json",EvalIdentity(commit,"s0001",split,config_hash,sha256(check)),
                            rows,support,config=config)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task",choices=("solar","wind"),required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--device",default="cuda")
    parser.add_argument("--seed",type=int,default=42)
    parser.add_argument("--epochs",type=int,default=8)
    parser.add_argument("--pretrain-epochs",type=int,default=3,help="Epochs per coarse scale")
    parser.add_argument("--flow-start",type=int,default=3)
    parser.add_argument("--train-per-station",type=int)
    parser.add_argument("--val-per-station",type=int)
    parser.add_argument("--width",type=int,default=48)
    parser.add_argument("--depth",type=int,default=2)
    parser.add_argument("--batch",type=int,default=384)
    parser.add_argument("--lr",type=float,default=.001)
    parser.add_argument("--m39",action="store_true")
    parser.add_argument("--replay",action="store_true",help="Write receipt for a completed development run")
    parser.add_argument("--training-source-hash",help="Recorded source SHA256 for a replayed run")
    args=parser.parse_args()
    if not 1<=args.flow_start<=args.epochs:
        parser.error("Require 1 <= flow_start <= epochs")
    run(args)
