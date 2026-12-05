"""Validation-only repair experiments. M3 artifacts are read-only."""
import argparse
import time

import numpy as np
import torch

from .climate import OUT
from .data import prepare
from .flow import BridgeFlowTrajectoryHead
from .adapters import SphereMetImputer
from .evaluator import Evaluator
from .interfaces import ImputationOutput
from .physics import DAYTIME_COSINE, project_channel
from .model import ModelConfig,SphereMet10
from .train import batches,mask_mean,score,TAUS
from .m3 import atomic_save
from met10min_lakehouse.lake import read_json,sha256,write_json

HISTORICAL_ROOT=OUT/"m3_5"
ROOT=OUT/"runs_m3_9"/"m35"
SCALES=(.15,.24,.34,.46,.58,.7,.85,1.)
IDX={"solar":(0,1,2),"wind":(3,)}

def frozen(task,device,backbone_root=OUT/"m3"):
    path=backbone_root/task/"best_point.pt"
    record=read_json(path.parent/"results.json")
    expected=record["checkpoint_sha256"]
    if sha256(path)!=expected:
        raise ValueError("M3 checkpoint hash mismatch")
    saved=torch.load(path,map_location=device,weights_only=True)
    model=SphereMet10(ModelConfig(**saved["identity"]["model"])).to(device)
    model.load_state_dict(saved["model"])
    return model.eval().requires_grad_(False),expected,saved["epoch"],saved["identity"]

class StableFlow(BridgeFlowTrajectoryHead):
    def __init__(self,width,reference):
        super().__init__(width)
        self.register_buffer("reference",reference)

    def conditioning(self,batch,result):
        median,spread,mask,context=super().conditioning(batch,result)
        alpha=torch.arange(1,6,device=median.device)/6
        bridge=4*alpha*(1-alpha)
        floor=.35*self.reference*bridge[None,:,None]
        return median,spread.maximum(floor),mask,context

def training_scale(data,model):
    y=data["y"]
    alpha=torch.arange(1,6)[None,:,None]/6
    baseline=data["x"][:,model.left,None]*(1-alpha)+data["x"][:,model.right,None]*alpha
    errors=(y-baseline).abs()
    valid=data["y_mask"].clone()
    valid[...,:3] &= data["cosine"][:,1:-1,None]>DAYTIME_COSINE
    return torch.stack([errors[...,j][valid[...,j]].median().clamp_min(.05)
                        if valid[...,j].any() else errors.new_tensor(1.) for j in range(9)])


class ScaledFlowImputer(SphereMetImputer):
    def __init__(self, model, flow, multiplier, seed):
        super().__init__(model, flow, seed=seed)
        self.multiplier = multiplier

    def predict(self, batch):
        b = batch.features
        if self.generator is None:
            self.generator = torch.Generator(device=b["x"].device).manual_seed(self.seed)
        out = self.model(b, flow_context=True)
        median, spread, latent = self.flow.latent(b, out, self.sample_count, self.generator)
        paths = self.flow.reconstruct(b, self.model.anchor, median, spread * self.multiplier, latent)
        q = out["quantiles"][:, 1:-1]
        return ImputationOutput(q[..., 4], samples=paths[:, :, 1:-1])


def trajectory_scores(data,model,flow,task,device,scales,seed=2026,channels=None):
    channels = IDX[task] if channels is None else channels
    evaluator = Evaluator(model.cfg.hours, task, device, batch_size=384)
    support_ids = None
    result = {}
    for channel in channels:
        result[channel] = []
        for scale in scales[channel]:
            if isinstance(scale, (list, tuple)):
                raise ValueError("Historical hand-tuned tail mixtures are not part of M3.9")
            scores, support_ids = evaluator.evaluate(data, {"flow": ScaledFlowImputer(model, flow, scale, seed)},
                                                     (channel,), expected_support=support_ids
                                                     if support_ids and str(channel) in support_ids else None)
            row = scores["flow"][str(channel)]
            obs = row["observed"]
            q = row["flow"]
            if row["energy"] is None:
                continue
            tail = np.mean([abs(np.log(max(q[k], 1e-9)/max(obs[k], 1e-9))) for k in ("q95", "q99")])
            # Additive penalty keeps the ranking meaningful even for a negative fair score.
            criterion = row["energy"] + tail * max(obs["q99"], 1e-9)
            result[channel].append(dict(scale=scale, energy=row["energy"], **q,
                                        observed_q95=obs["q95"], observed_q99=obs["q99"],
                                        crps=row["flow_crps"], criterion=float(criterion),
                                        energy_windows=row["energy_windows"]))
        if not result[channel]:
            raise ValueError(f"No complete trajectory support for channel {channel}")
    return result

def train_flow(task,device,selection,backbone_root,eval_fold):
    target=ROOT/task
    model,digest,epoch,identity=frozen(task,device,backbone_root)
    rng=np.random.default_rng(43)
    train,sid=prepare(task,"train",model.cfg.hours,rng,**selection)
    val,_=prepare(task,"validation",model.cfg.hours,rng,**selection)
    if identity["split_id"] != sid or identity["snapshot"] != selection["snapshot_id"]:
        raise ValueError("Frozen backbone was trained on a different snapshot or split")
    reference=training_scale(train,model).to(device)
    flow=StableFlow(model.cfg.width,reference).to(device)
    opt=torch.optim.AdamW(flow.parameters(),lr=.0007,fused=True)
    curve=[]
    best=float("inf")
    grid={j:((.5,.75,1.,1.25,1.5,1.8,2.2,2.7,3.3,4.) if task=="solar" else SCALES) for j in IDX[task]}
    for ep in range(1,4):
        start=time.monotonic()
        flow.train()
        total=0.
        for i,b in enumerate(batches(train,384,device,torch.randperm(len(train["x"]))),1):
            opt.zero_grad(set_to_none=True)
            with torch.autocast("cuda",dtype=torch.bfloat16):
                with torch.no_grad():
                    out=model(b,flow_context=True)
                obj=sum(flow.objective(b,out,model,j) for j in IDX[task])/len(IDX[task])
            obj.backward()
            torch.nn.utils.clip_grad_norm_(flow.parameters(),1.,error_if_nonfinite=True)
            opt.step()
            total+=obj.detach()
        scores=trajectory_scores(val,model,flow,task,device,grid)
        selected={j:min(scores[j],key=lambda r:r["criterion"]) for j in IDX[task]}
        criterion=np.mean([r["criterion"]/max(r["observed_q99"],1e-9) for r in selected.values()])
        curve.append(dict(epoch=ep,loss=float(total/i),seconds=time.monotonic()-start,selected=selected,
                          grid=scores,criterion=criterion))
        write_json(target/"curve.json",curve)
        print(task,ep,"loss",float(total/i),"validation",selected,flush=True)
        if criterion<best:
            best=criterion
            atomic_save(dict(flow=flow.state_dict(),backbone_sha256=digest,backbone_epoch=epoch,
                             split_id=sid,scale={j:r["scale"] for j,r in selected.items()},epoch=ep),target/"flow.pt")
    ck=torch.load(target/"flow.pt",map_location=device,weights_only=True)
    flow.load_state_dict(ck["flow"])
    test,test_id=prepare(task,eval_fold,model.cfg.hours,rng,**selection)
    if test_id!=sid:
        raise ValueError("Evaluation split differs from training split")
    scores=trajectory_scores(test,model,flow,task,device,{j:(s,) for j,s in ck["scale"].items()})
    write_json(target/"results.json",dict(split_id=sid,train=len(train["x"]),val=len(val["x"]),
               test=len(test["x"]),flow_epoch=ck["epoch"],backbone_epoch=epoch,backbone_sha256=digest,
               validation_selected=curve[ck["epoch"]-1]["selected"],scores={j:s[0] for j,s in scores.items()}))

def select_gates(model,validation,device):
    grid=(0.,.125,.25,.5,.75,1.)
    methods={str(gate):SphereMetImputer(BalancedPoint(model,(gate,gate))) for gate in grid}
    evaluator=Evaluator(model.model.cfg.hours,"solar",device)
    scores,_=evaluator.evaluate(validation,methods,(1,2),details=False)
    means=[[scores[str(gate)][str(channel)]["mae"] for gate in grid] for channel in (1,2)]
    if any(value is None for row in means for value in row):
        raise ValueError("Missing validation support for DNI or DHI")
    return [grid[int(np.argmin(row))] for row in means],means

class BalancedPoint(torch.nn.Module):
    def __init__(self,model,gates):
        super().__init__()
        self.model=model
        self.left,self.right=model.left,model.right
        self.gates=gates
    def forward(self,b):
        out=self.model(b)
        q=out["quantiles"].clone()
        # Only translate the auxiliary quantile centers, retaining learned uncertainty.
        for i,j in enumerate((1,2)):
            middle=q[:,1:-1,j]
            base=out["b1"][:,1:-1,j]
            correction=(1-self.gates[i])*(base-middle[...,4])
            q[:,1:-1,j]=project_channel(middle+correction[...,None],b["clear"][:,1:-1,j,None],
                                        b["cosine"][:,1:-1,None],j)
        return {**out,"quantiles":q}

def train_balanced(device,selection,backbone_root,eval_fold):
    task="solar"
    target=ROOT/"balanced"
    model,digest,epoch,identity=frozen(task,device,backbone_root)
    # One separate head for each affected variable. GHI and all backbone parameters stay byte-identical.
    from copy import deepcopy
    original=deepcopy(model.prob_head.output)
    heads=torch.nn.ModuleList(deepcopy(original).requires_grad_(True) for _ in (1,2))
    opt=torch.optim.AdamW(heads.parameters(),lr=.00025,fused=True)
    rng=np.random.default_rng(44)
    train,sid=prepare(task,"train",model.cfg.hours,rng,**selection)
    val,_=prepare(task,"validation",model.cfg.hours,rng,**selection)
    if identity["split_id"] != sid or identity["snapshot"] != selection["snapshot_id"]:
        raise ValueError("Frozen backbone was trained on a different snapshot or split")
    results=[]
    best=float("inf")
    baseline=float("inf")
    for ep in range(1,5):
        start=time.monotonic()
        for b in batches(train,384,device,torch.randperm(len(train["x"]))):
            opt.zero_grad(set_to_none=True)
            with torch.autocast("cuda",dtype=torch.bfloat16):
                with torch.no_grad():
                    out=model(b,flow_context=True)
                h=out["flow_context"]
                res=[]
                for index,j in enumerate((1,2)):
                    valid=b["y_mask"][...,j]&(b["cosine"][:,1:-1]>.05)
                    raw=heads[index](h[...,j,:])[...,4].float()
                    alpha=model.anchor.alpha[1:-1]
                    pred=project_channel(out["b1"][:,1:-1,j]+4*alpha*(1-alpha)*model.scale[j]*raw,
                                         b["clear"][:,1:-1,j],b["cosine"][:,1:-1],j)
                    err=(pred-b["y"][...,j]).abs()/model.scale[j]
                    res.append(mask_mean(err,valid))
                objective=sum(res)/2
            objective.backward()
            opt.step()
        # Build a wrapper that uses the candidate heads without modifying original weights.
        wrapped=HeadOverride(model,heads)
        gates,mae=select_gates(wrapped,val,device)
        if ep==1:
            baseline=float(np.mean([rows[0] for rows in mae]))
        val_score=float(np.mean([min(rows)/max(rows[0],1e-6) for rows in mae]))
        results.append(dict(epoch=ep,gates=gates,validation_mae=mae,score=val_score,seconds=time.monotonic()-start))
        write_json(target/"curve.json",results)
        print("balanced",results[-1],flush=True)
        if val_score<best:
            best=val_score
            atomic_save(dict(heads=heads.state_dict(),gates=gates,epoch=ep,split_id=sid,backbone_sha256=digest),
                        target/"point.pt")
        if ep>=3 and ep-torch.load(target/"point.pt",map_location="cpu",weights_only=True)["epoch"]>=2:
            break
    ck=torch.load(target/"point.pt",map_location=device,weights_only=True)
    heads.load_state_dict(ck["heads"])
    final=BalancedPoint(HeadOverride(model,heads),ck["gates"])
    final.eval()
    test,_=prepare(task,eval_fold,model.cfg.hours,rng,**selection)
    metrics={j:score(test,final,task,device,index=j) for j in (0,1,2)}
    write_json(target/"results.json",dict(split_id=sid,epochs=results,selected_epoch=ck["epoch"],gates=ck["gates"],metrics=metrics))

class HeadOverride(torch.nn.Module):
    def __init__(self,model,heads):
        super().__init__()
        self.model=model
        self.heads=heads
        self.left,self.right=model.left,model.right
    def forward(self,b):
        out=self.model(b,flow_context=True)
        q=out["quantiles"].clone()
        bridge=4*self.model.anchor.alpha[1:-1]*(1-self.model.anchor.alpha[1:-1])
        for i,j in enumerate((1,2)):
            raw=self.heads[i](out["flow_context"][...,j,:])[...,4].float()
            proposed=out["b1"][:,1:-1,j]+bridge*self.model.scale[j]*raw
            current=q[:,1:-1,j]
            q[:,1:-1,j]=project_channel(current+(proposed-current[...,4])[...,None],
                                        b["clear"][:,1:-1,j,None],b["cosine"][:,1:-1,None],j)
        return {**out,"quantiles":q}

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("job",choices=["solar","wind","balanced"])
    from .data import add_split_args, split_kwargs
    from pathlib import Path
    add_split_args(parser)
    parser.add_argument("--output-root", type=Path, default=ROOT)
    parser.add_argument("--backbone-root", type=Path, default=OUT/"m3")
    args=parser.parse_args()
    ROOT=args.output_root
    if (ROOT/args.job/"results.json").exists():
        raise FileExistsError("Use a new output root for this run")
    torch.set_num_threads(1)
    torch.set_float32_matmul_precision("high")
    torch.manual_seed(211)
    device=torch.device("cuda")
    (ROOT/args.job).mkdir(parents=True,exist_ok=True)
    if args.job=="balanced":
        train_balanced(device,split_kwargs(args),args.backbone_root,args.eval_fold)
    else:
        train_flow(args.job,device,split_kwargs(args),args.backbone_root,args.eval_fold)
