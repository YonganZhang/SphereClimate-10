"""Compute-bounded SAITS, CSDI, and PatchTST adaptations for the five-slot task."""

import torch
from torch import nn

from . import to_10min_grid
from ..interfaces import BaseImputer, ImputationOutput
from ..physics import project

LEVELS=tuple(i/10 for i in range(1,10))


def grid(batch,scaler):
    values,mask=to_10min_grid(batch)
    start=-batch.hours[0]*6+1
    return scaler.transform(values,mask),mask,slice(start,start+5)


class AttentionBlock(nn.Module):
    def __init__(self,width):
        super().__init__()
        self.attention=nn.MultiheadAttention(width,4,batch_first=True)
        self.norm=nn.LayerNorm(width)
        self.feed=nn.Sequential(nn.Linear(width,width*2),nn.GELU(),nn.Linear(width*2,width),nn.Dropout(.1))
        self.output=nn.LayerNorm(width)

    def forward(self,x,diagonal,need_weights=True):
        h,weights=self.attention(x,x,x,attn_mask=diagonal,need_weights=need_weights)
        h=self.norm(h+x)
        return self.output(h+self.feed(h)),weights


class SAITS(nn.Module):
    """Two diagonal-masked blocks, attention/mask fusion, ORT and MIT losses."""
    def __init__(self,length,width=48):
        super().__init__()
        self.embed=nn.ModuleList(nn.Linear(18,width) for _ in range(2))
        self.blocks=nn.ModuleList(AttentionBlock(width) for _ in range(2))
        self.decode=nn.ModuleList(nn.Linear(width,9) for _ in range(2))
        self.combine=nn.Linear(length+9,9)
        self.pos=nn.Parameter(torch.randn(1,length,width)*.02)
        self.register_buffer("diagonal",torch.eye(length,dtype=torch.bool),persistent=False)

    def forward(self,x,mask):
        current=x
        stages=[]
        for embed,block,decode in zip(self.embed,self.blocks,self.decode):
            hidden,att=block(embed(torch.cat((current,mask.float()),-1))+self.pos,self.diagonal)
            stages.append(decode(hidden))
            current=torch.where(mask,x,stages[-1])
        mix=self.combine(torch.cat((mask.float(),att),-1)).sigmoid()
        return stages[0]*mix+stages[1]*(1-mix),stages


class PatchTST(nn.Module):
    """Channel-independent overlapping patch encoder for bidirectional imputation."""
    def __init__(self,length,width=48):
        super().__init__()
        self.patch=13
        self.stride=6
        self.placement=(length-self.patch)//self.stride+1
        self.embed=nn.Linear(self.patch*2,width)
        layer=nn.TransformerEncoderLayer(width,4,2*width,.1,batch_first=True)
        self.encoder=nn.TransformerEncoder(layer,2,enable_nested_tensor=False)
        self.pos=nn.Parameter(torch.randn(1,self.placement,width)*.02)
        self.head=nn.Linear(self.placement*width,5)

    def forward(self,x,mask):
        values=x.transpose(1,2).unfold(-1,self.patch,self.stride)
        known=mask.transpose(1,2).unfold(-1,self.patch,self.stride)
        token=self.embed(torch.cat((values,known.float()),-1)).flatten(0,1)
        encoded=self.encoder(token+self.pos)
        return self.head(encoded.flatten(1)).reshape(len(x),9,5).transpose(1,2)


class DenoisingBlock(nn.Module):
    def __init__(self,width):
        super().__init__()
        self.time=AttentionBlock(width)
        self.features=AttentionBlock(width)

    def forward(self,x):
        batch,steps,channels,width=x.shape
        x=self.time(x.transpose(1,2).reshape(batch*channels,steps,width),None,False)[0]
        return self.features(x.reshape(batch,channels,steps,width).transpose(1,2)
                             .reshape(batch*steps,channels,width),None,False)[0].reshape(batch,steps,channels,width)


class CSDI(nn.Module):
    """Conditional DDPM epsilon model with temporal and cross-feature attention."""
    def __init__(self,length,width=32,diff_steps=20):
        super().__init__()
        self.condition=nn.Linear(length*2,width*5)
        self.embedding=nn.Embedding(diff_steps,width)
        self.feature=nn.Parameter(torch.randn(1,1,9,width)*.02)
        self.position=nn.Parameter(torch.randn(1,5,1,width)*.02)
        self.input=nn.Linear(1,width)
        self.blocks=nn.Sequential(DenoisingBlock(width),DenoisingBlock(width))
        self.output=nn.Linear(width,1)
        self.register_buffer("beta",torch.linspace(.0001**.5,.5**.5,diff_steps).square())
        self.register_buffer("alpha_bar",(1-self.beta).cumprod(0))

    def condition_on(self,x,mask):
        b,t,c=x.shape
        return self.condition(torch.cat((x,mask.float()),1).transpose(1,2)).reshape(b,c,5,-1).transpose(1,2)

    def forward(self,z,step,condition):
        h=self.input(z[...,None])+condition+self.feature+self.position+self.embedding(step)[:,None,None]
        return self.output(self.blocks(h)).squeeze(-1)

    def sample(self,condition,k,generator):
        batch=len(condition)
        context=condition.repeat_interleave(k,0)
        z=torch.randn((batch*k,5,9),device=context.device,generator=generator)
        for t in reversed(range(len(self.beta))):
            index=torch.full((len(z),),t,device=z.device,dtype=torch.long)
            epsilon=self(z,index,context)
            beta=self.beta[t]
            abar=self.alpha_bar[t]
            z=(z-beta*epsilon/(1-abar).sqrt())/(1-beta).sqrt()
            if t:
                variance=beta*(1-self.alpha_bar[t-1])/(1-abar)
                z=z+variance.sqrt()*torch.randn(z.shape,device=z.device,generator=generator)
        return z.reshape(batch,k,5,9)


NETWORKS={"SAITS":SAITS,"CSDI":CSDI,"PatchTST":PatchTST}


def reduce_masked(values,mask):
    acc=torch.where(mask,values,0.).sum((0,1))/mask.sum((0,1)).clamp_min(1)
    return acc.sum()/mask.any((0,1)).sum().clamp_min(1)


def objective(name,model,scaler,window,labels,valid):
    x,mask,center=grid(window,scaler)
    y=scaler.transform(labels,valid)
    if name=="SAITS":
        fitted,stages=model(x,mask)
        reconstruction=sum(reduce_masked((p-x).abs(),mask) for p in (*stages,fitted))/3
        return reduce_masked((fitted[:,center]-y).abs(),valid)+.2*reconstruction
    if name in ("PatchTST","DLinear","TimesNet"):
        return reduce_masked((model(x,mask)-y).abs(),valid)
    t=torch.randint(len(model.beta),(len(x),),device=x.device)
    noise=torch.randn_like(y)
    abar=model.alpha_bar[t,None,None]
    z=abar.sqrt()*y+(1-abar).sqrt()*noise
    eps=model(z,t,model.condition_on(x,mask))
    return reduce_masked((eps-noise).square(),valid)


class ClassicalImputer(BaseImputer):
    def __init__(self,name,model,scaler,*,constrain=False,seed=143,k=16):
        self.name=name
        self.model=model.eval()
        self.scaler=scaler
        self.constrain=constrain
        self.seed=seed
        self.k=k
        self.reset()

    def reset(self):
        self.generator=None

    def predict(self,batch):
        x,mask,center=grid(batch,self.scaler)
        mean,scale=self.scaler.mean.to(x),self.scaler.scale.to(x)
        b=batch.features
        if self.name=="CSDI":
            if self.generator is None:
                self.generator=torch.Generator(device=x.device).manual_seed(self.seed)
            # Split the scoring batch to bound the K×attention workspace.
            condition=self.model.condition_on(x,mask)
            samples=torch.cat([self.model.sample(c,self.k,self.generator)
                               for c in condition.split(32)],dim=0)*scale+mean
            if self.constrain:
                samples=project(samples,b["clear"][:,None,1:-1],b["cosine"][:,None,1:-1])
            quantiles=torch.quantile(samples,samples.new_tensor(LEVELS),dim=1).permute(1,2,3,0)
            return ImputationOutput(quantiles[...,4],quantiles,LEVELS,samples)
        estimate=self.model(x,mask)[0][:,center] if self.name=="SAITS" else self.model(x,mask)
        estimate=estimate*scale+mean
        if self.constrain:
            estimate=project(estimate,b["clear"][:,1:-1],b["cosine"][:,1:-1])
        return ImputationOutput(estimate)
