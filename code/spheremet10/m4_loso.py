"""M4 one-shot protocol. Fit has no path to target test partitions."""
import argparse
from copy import deepcopy
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np
import torch

from met10min_lakehouse.gold import gold_root
from met10min_lakehouse.lake import Lakehouse, sha256, write_json
from .adapters import ChannelScaler, LinearImputer, ProbabilisticB1, SphereMetImputer, SplineImputer
from .adapters.classical import NETWORKS, ClassicalImputer, objective
from .data import prepare
from .evaluator import EvalIdentity, Evaluator, batches
from .final_model import FinalFlow, FinalPoint
from .interfaces import WindowBatch
from .m4_dev import fit_final
from .model import ModelConfig, SphereMet10
from .physics import DAYTIME_COSINE
from .train import loss

TASKS={"solar":("leave_one_source_out/bsrn",(0,1,2)),
       "wind":("leave_one_source_out/jma",(3,))}
SEED=42
BATCH=256
EPOCHS=10
TRAIN_CAP=2000
VAL_CAP=1500
PACKAGE=Path(__file__).resolve().parent


def frozen_commit(root):
    current=subprocess.check_output(["git","rev-parse","HEAD"],cwd=PACKAGE,text=True).strip()
    if subprocess.check_output(["git","status","--porcelain","--",".","../met10min_lakehouse"],
                               cwd=PACKAGE,text=True).strip():
        raise ValueError("The M4 package must be committed before LOSO")
    gate={}
    for task in TASKS:
        folder=root/"dev"/task
        path=folder/"gate.json"
        receipt=json.loads(path.read_text())
        if not receipt["passed"] or not all(receipt["checks"].values()):
            raise ValueError(f"Development gate failed for {task}")
        if sha256(folder/"joint.pt")!=receipt["checkpoint_sha256"]:
            raise ValueError("Development checkpoint hash mismatch")
        gate[task]=sha256(path)
    config=dict(git_commit=current,git_dirty=False,development_gate=gate,batch=BATCH,
                epochs=EPOCHS,train_cap=TRAIN_CAP,val_cap=VAL_CAP,torch=str(torch.__version__),
                seed=SEED,dds="stochastic DDPM 20 steps",k=16)
    lake=Lakehouse()
    gold=gold_root(lake,"s0001")
    config.update(silver_manifest_sha256=sha256(lake.path("s0001")/"snapshot_manifest.json"),
                  gold_manifest_sha256=sha256(gold/"feature_manifest.json"),
                  split_manifest_sha256=sha256(gold/"splits.json"),
                  station_sidecar_sha256=sha256(PACKAGE/"station_koppen_s0001.parquet"),
                  mesh_sha256=sha256(PACKAGE/"mesh_climate.npy"))
    return current, config


def masked_target(b):
    valid=b["y_mask"].clone()
    valid[...,:3] &= b["cosine"][:,1:-1,None]>DAYTIME_COSINE
    return valid


def point_base(cfg,scaler,train,val,task,device,evaluator):
    model=SphereMet10(cfg,scaler.scale.clamp_min(1.)).to(device)
    optimizer=torch.optim.AdamW(model.parameters(),lr=.001)
    scheduler=torch.optim.lr_scheduler.CosineAnnealingLR(optimizer,T_max=EPOCHS)
    core=TASKS[task][1][0]
    best=float("inf")
    saved=None
    curve=[]
    for epoch in range(1,EPOCHS+1):
        model.train()
        for b in batches(train,BATCH,device,torch.randperm(len(train["x"]))):
            optimizer.zero_grad(set_to_none=True)
            objective=loss(b,model(b,auxiliary=True),model,task)
            objective.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),1.,error_if_nonfinite=True)
            optimizer.step()
        row=evaluator.evaluate(val,{"model":SphereMetImputer(model)},(core,),details=False)[0]["model"][str(core)]
        curve.append(dict(epoch=epoch,mae=row["mae"]))
        if row["mae"]<best:
            best=row["mae"]
            saved=deepcopy(model.state_dict())
        scheduler.step()
    model.load_state_dict(saved)
    return model,curve


def train_classic(name,train,val,scaler,cfg,task,device,evaluator):
    length=(cfg.hours[-1]-cfg.hours[0])*6+1
    net=NETWORKS[name](length).to(device)
    opt=torch.optim.AdamW(net.parameters(),lr=.001)
    scheduler=torch.optim.lr_scheduler.CosineAnnealingLR(opt,T_max=EPOCHS)
    core=TASKS[task][1][0]
    best=float("inf")
    state=None
    curve=[]
    for epoch in range(1,EPOCHS+1):
        net.train()
        for b in batches(train,BATCH,device,torch.randperm(len(train["x"]))):
            opt.zero_grad(set_to_none=True)
            window=WindowBatch.from_batch(b,cfg.hours)
            value=objective(name,net,scaler,window,b["y"],masked_target(b))
            value.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(),1.,error_if_nonfinite=True)
            opt.step()
        # Smaller fixed validation panel for diffusion model selection.
        data=val
        if name=="CSDI":
            data={k:v[::12] for k,v in val.items()}
        adapter=ClassicalImputer(name,net,scaler,constrain=True,k=4)
        rows,_=evaluator.evaluate(data,{name:adapter},(core,),details=False)
        rank=rows[name][str(core)]["mae"]
        if rank<best:
            best=rank
            state=deepcopy(net.state_dict())
        curve.append(dict(epoch=epoch,mae=rank))
        scheduler.step()
        print(task,name,epoch,rank,flush=True)
    net.load_state_dict(state)
    return net,curve


def fit(root,task,device):
    commit,protocol=frozen_commit(root)
    cfg=ModelConfig(width=64,depth=3)
    name,channels=TASKS[task]
    torch.manual_seed(SEED)
    train,split=prepare(task,"train",cfg.hours,np.random.default_rng(SEED),TRAIN_CAP,
                        split_name=name,protected_fit=True)
    val,_=prepare(task,"validation",cfg.hours,np.random.default_rng(SEED),VAL_CAP,
                  split_name=name,protected_fit=True)
    root=root/"fit"/task
    root.mkdir(parents=True,exist_ok=False)
    scaler=ChannelScaler.fit(train["x"],train["x_mask"],fold="train")
    prob=ProbabilisticB1.fit(train,cfg.hours,fold="train")
    paths={}
    torch.save(dict(mean=scaler.mean,scale=scaler.scale,quantiles=prob.residual_quantiles,
                    residual_paths=prob.residual_paths),root/"calibration.pt")
    paths["calibration"]=sha256(root/"calibration.pt")
    evaluator=Evaluator(cfg.hours,task,device,BATCH)
    base,point_curve=point_base(cfg,scaler,train,val,task,device,evaluator)
    final,flow,final_curve=fit_final(base,train,val,task,device,batch_size=BATCH)
    torch.save(dict(point=final.state_dict(),flow=flow.state_dict()),root/"Final.pt")
    paths["Final"]=sha256(root/"Final.pt")
    write_json(root/"final_curve.json",dict(point=point_curve,heads_flow=final_curve))
    for method in NETWORKS:
        torch.manual_seed(SEED)
        net,curve=train_classic(method,train,val,scaler,cfg,task,device,evaluator)
        torch.save(net.state_dict(),root/f"{method}.pt")
        paths[method]=sha256(root/f"{method}.pt")
        write_json(root/f"{method}_curve.json",curve)
    fit_receipt=dict(git_commit=commit,git_dirty=False,config=asdict(cfg),split_id=split,paths=paths,
                     rows=dict(train=len(train["x"]),validation=len(val["x"])),
                     protocol=protocol,task=task)
    # Smoke all adapters on the validation fold before any irreversible action.
    methods=restore(root,task,device,fit_receipt)
    evaluator.evaluate({key:value[:12] for key,value in val.items()},methods,channels)
    write_json(root/"fit.json",fit_receipt)


def restore(root,task,device,record):
    for method,digest in record["paths"].items():
        if sha256(root/f"{method}.pt")!=digest:
            raise ValueError(f"Checkpoint checksum mismatch for {task}/{method}")
    load=lambda name: torch.load(root/f"{name}.pt",map_location="cpu",weights_only=True)
    scalers=load("calibration")
    scaler=ChannelScaler(scalers["mean"],scalers["scale"])
    cfg=ModelConfig(**record["config"])
    joint=load("Final")
    final=FinalPoint(SphereMet10(cfg),task=="solar").to(device)
    flow=FinalFlow(cfg.width).to(device)
    final.load_state_dict(joint["point"])
    flow.load_state_dict(joint["flow"])
    methods={"B0":LinearImputer(),"B1":LinearImputer(clear_sky=True),
             "Prob-B1":ProbabilisticB1(scalers["quantiles"],scalers["residual_paths"]),
             "B2":SplineImputer(),"SphereMet-10 Final":SphereMetImputer(final,flow)}
    length=(cfg.hours[-1]-cfg.hours[0])*6+1
    for method,cls in NETWORKS.items():
        net=cls(length).to(device)
        net.load_state_dict(load(method))
        methods[method]=ClassicalImputer(method,net,scaler,constrain=True)
        if method=="PatchTST":
            methods["PatchTST raw"]=ClassicalImputer(method,net,scaler)
    return methods


def blind(root,device):
    commit,frozen=frozen_commit(root)
    fit_paths={task:root/"fit"/task for task in TASKS}
    records={task:json.loads((path/"fit.json").read_text()) for task,path in fit_paths.items()}
    if any(r["git_commit"]!=commit or r["protocol"]!=frozen for r in records.values()):
        raise ValueError("Both trained tasks must match the frozen protocol")
    restores={task:restore(path,task,device,records[task]) for task,path in fit_paths.items()}
    target=root/"blind"
    target.mkdir(exist_ok=True)
    claim=target/"ONE_SHOT_STARTED.json"
    with claim.open("x") as handle:
        json.dump(dict(git_commit=commit,fit_sha256={k:sha256(v/"fit.json") for k,v in fit_paths.items()}),handle)
    for task,(name,channels) in TASKS.items():
        record=records[task]
        cfg=ModelConfig(**record["config"])
        data,split=prepare(task,"test",cfg.hours,np.random.default_rng(SEED),split_name=name)
        if split!=record["split_id"]:
            raise ValueError("Blind support split differs from registered fit")
        evaluator=Evaluator(cfg.hours,task,device,BATCH)
        metrics,support=evaluator.evaluate(data,restores[task],channels)
        config=dict(**frozen,fold="test",split_name=name,fit_sha256=sha256(fit_paths[task]/"fit.json"),
                    checkpoint_sha256_by_method=record["paths"],model=record["config"],
                    baselines="compact task-specific adaptations",
                    windows=len(data["x"]),support_version="canonical M3.9")
        digest=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()
        for method,rows in metrics.items():
            ck={"SphereMet-10 Final":"Final","PatchTST raw":"PatchTST","Prob-B1":"calibration"}.get(method,method)
            path=target/f'{task}_{method.replace(" ","_")}.json'
            evaluator.write_receipt(path,EvalIdentity(commit,"s0001",split,digest,record["paths"].get(ck)),
                                    {method:rows},support,config=config)
        write_json(target/f"{task}_summary.json",dict(config=config,metrics=metrics,support=support,split_id=split))
    write_json(target/"ONE_SHOT_COMPLETE.json",dict(git_commit=commit,tracks=list(TASKS)))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("fit","blind"))
    parser.add_argument("--task",choices=tuple(TASKS))
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--device",default="cuda")
    args=parser.parse_args()
    torch.set_num_threads(1)
    if args.stage=="fit":
        if args.task is None:
            parser.error("--task required for fit")
        fit(args.root,args.task,args.device)
    else:
        blind(args.root,args.device)
