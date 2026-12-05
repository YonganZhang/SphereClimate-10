"""SphereMet-10 retrospective interpolation model, Stage 1."""
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from .physics import project
from .koppen_primitives import build_icosahedral_multimesh

@dataclass(frozen=True)
class ModelConfig:
    width: int = 128
    depth: int = 4
    heads: int = 4
    context_hours: int = 14
    physical: bool = True
    linear_dni_dhi: bool = True
    grouped: bool = True
    multivariable: bool = True
    temporal: bool = True
    rings: bool = True
    rope: bool = True
    relative_bias: bool = True
    latitude_bias: bool = True
    adaln: bool = True
    spherical: bool = True
    climate: bool = True
    fusion: bool = True
    null_alignment: bool = True
    v2: bool = False
    synoptic: bool = True

    @property
    def hours(self):
        if self.context_hours==14:
            return tuple(range(-6,8))
        if self.context_hours==4:
            return (-1,0,1,2)
        raise ValueError("context_hours must be 4 or 14")

class PhysicsAnchorModule(nn.Module):
    def __init__(self, linear_dni_dhi=True):
        super().__init__()
        self.linear_dni_dhi=linear_dni_dhi
        self.register_buffer("alpha",torch.arange(7)/6)
        self.register_buffer("kt_max",torch.tensor([1.5,1.4,1.]))

    def forward(self,x,mask,clear,cosine,left,right,physical=True):
        clean=torch.where(mask,x,0.)
        a=self.alpha[None,:,None]
        raw=clean[:,left,None]*(1-a)+clean[:,right,None]*a
        if not physical:
            baseline=self.project(raw[:,1:-1],clear[:,1:-1],cosine[:,1:-1])
            return torch.cat((raw[:,:1],baseline,raw[:,-1:]),1),raw
        endpoint=clear[:,[0,-1]]
        good=(endpoint>torch.tensor([15.,20.,15.],device=x.device)) & mask[:,[left,right],:3]
        k=clean[:,[left,right],:3]/endpoint.clamp_min(1.)
        k0=torch.where(good[:,0],k[:,0],torch.where(good[:,1],k[:,1],0.))
        k1=torch.where(good[:,1],k[:,1],k0)
        index=k0[:,None]*(1-a)+k1[:,None]*a
        # DHI ratio uses GHI clear reference per channel contract.
        radiative=index*clear
        if self.linear_dni_dhi:
            radiative=torch.cat((radiative[...,:1],raw[...,1:3]),-1)
        baseline=self.project(torch.cat((radiative[:,1:-1],raw[:,1:-1,3:]),-1),clear[:,1:-1],cosine[:,1:-1])
        return torch.cat((raw[:,:1],baseline,raw[:,-1:]),1),raw

    project = staticmethod(project)

class MaskedPhysicsEncoder(nn.Module):
    GROUPS=(slice(0,3),slice(3,6),slice(6,8),slice(8,9))

    def __init__(self,cfg):
        super().__init__()
        self.grouped=cfg.grouped
        self.towers=nn.ModuleList(nn.Sequential(nn.Linear(5,cfg.width),nn.LayerNorm(cfg.width),nn.GELU())
                                  for _ in range(4 if self.grouped else 1))
        self.identity=nn.Parameter(torch.randn(9,cfg.width)*.02)
        self.slot=nn.Embedding(2,cfg.width)

    def forward(self,observations,mask,baseline,scale,pressure,solar_scale,interior_clear,left,right):
        center=pressure[:,None,None]
        def normalize(values):
            translated=torch.cat((values[...,:8],values[...,8:9]-center),-1)
            return translated/scale
        x=normalize(torch.where(mask,observations,0.))
        b=normalize(baseline)
        x=torch.cat((x[...,:3]/solar_scale.clamp_min(15)*scale[:3],x[...,3:]),-1)
        b=torch.cat((b[...,:3]/interior_clear.clamp_min(15)*scale[:3],b[...,3:]),-1)
        slope=torch.where(mask[:,right]&mask[:,left],x[:,right]-x[:,left],0.)
        values=torch.cat((x,b),1)
        present=mask[:,left]&mask[:,right]
        local_mean=(x[:,left]+x[:,right])*.5
        local_mean=torch.where(present,local_mean,0.)
        valid=torch.cat((mask,present[:,None].expand(-1,b.shape[1],-1)),1)
        slot=(torch.arange(values.shape[1],device=values.device)>=x.shape[1]).long()
        vector=torch.stack((values,valid.to(x.dtype),slot[None,:,None].expand_as(values).to(x.dtype),
                            slope[:,None].expand_as(values),(values-local_mean[:,None]).abs()),dim=-1)
        if self.grouped:
            tokens=torch.cat([tower(vector[:,:,group]) for group,tower in zip(self.GROUPS,self.towers)],2)
        else:
            tokens=self.towers[0](vector)
        return torch.where(valid[...,None],tokens+self.identity+self.slot(slot)[None,:,None],0.),valid

class ScaledAttention(nn.Module):
    def __init__(self,cfg,temporal):
        super().__init__()
        self.h=cfg.heads
        self.d=cfg.width//self.h
        if cfg.width%self.h or self.d%2:
            raise ValueError("width/head must be an even integer")
        self.qkv=nn.Linear(cfg.width,3*cfg.width)
        self.output=nn.Linear(cfg.width,cfg.width)
        self.scale=nn.Parameter(torch.full((self.h,1,1),math.log(8.)))
        self.rotary=temporal and cfg.rope
        self.cpb=nn.Sequential(nn.Linear(1,16),nn.SiLU(),nn.Linear(16,self.h)) if temporal and cfg.relative_bias else None
        self.latitude=nn.Embedding(12,self.h) if temporal and cfg.latitude_bias else None
        if self.latitude is not None:
            nn.init.zeros_(self.latitude.weight)
        self.norm=nn.LayerNorm(cfg.width)
        nn.init.constant_(self.norm.weight,1e-3)

    def forward(self,x,valid,positions=None):
        b,t,width=x.shape
        q,k,v=self.qkv(x).reshape(b,t,3,self.h,self.d).permute(2,0,3,1,4).unbind(0)
        if self.rotary:
            angle=positions[:,None]/torch.pow(10000,torch.arange(0,self.d,2,device=x.device)/self.d)
            def rotate(a):
                a0,a1=a[...,::2],a[...,1::2]
                return torch.stack((a0*angle.cos()-a1*angle.sin(),a0*angle.sin()+a1*angle.cos()),-1).flatten(-2)
            q,k=rotate(q),rotate(k)
        logits=(F.normalize(q,dim=-1)@F.normalize(k,dim=-1).transpose(-1,-2))*self.scale.clamp(max=math.log(100)).exp()
        if self.cpb is not None or self.latitude is not None:
            delta=positions[:,None]-positions
            delta=delta.sign()*torch.log2(1+delta.abs())
            if self.cpb is not None:
                logits=logits+self.cpb(delta[...,None]).permute(2,0,1)
            if self.latitude is not None:
                # Retain the legacy checkpoint tensor, but make this bias
                # spatially constant. Geography enters only through the fuse.
                logits=logits+self.latitude.weight.mean(0)[None,:,None,None]*delta.abs()
        can_attend=valid[:,None,None,:]|torch.eye(t,device=x.device,dtype=torch.bool)[None,None]
        probs=logits.masked_fill(~can_attend,-torch.inf).softmax(-1)
        out=(probs@v).transpose(1,2).reshape(b,t,width)
        return torch.where(valid[...,None],x+self.norm(self.output(out)),0.)

class EarthAwareSTBackbone(nn.Module):
    def __init__(self,cfg):
        super().__init__()
        self.cfg=cfg
        self.temporal=nn.ModuleList(ScaledAttention(cfg,True) for _ in range(cfg.depth if cfg.temporal else 0))
        self.cross=nn.ModuleList(ScaledAttention(cfg,False) for _ in range(cfg.depth if cfg.multivariable else 0))
        self.ffn=nn.ModuleList(nn.Sequential(nn.Linear(cfg.width,2*cfg.width),nn.GELU(),
                                            nn.Linear(2*cfg.width,cfg.width),nn.LayerNorm(cfg.width))
                               for _ in range(cfg.depth))
        self.ring=nn.Linear(3*cfg.width,cfg.width,bias=False) if cfg.rings else None
        self.adaln=nn.Linear(cfg.width,2*cfg.width) if cfg.adaln else None
        if self.adaln is not None:
            nn.init.normal_(self.adaln.weight,std=1e-4)
            nn.init.zeros_(self.adaln.bias)
        for feed in self.ffn:
            nn.init.constant_(feed[-1].weight,1e-3)

    def forward(self,x,valid,positions):
        b,t,v,d=x.shape
        n=len(self.cfg.hours)
        if self.ring is not None:
            def pool(hours):
                idx=[i for i,h in enumerate(self.cfg.hours) if h in hours]
                if not idx:
                    return torch.zeros_like(x[:,0])
                return x[:,idx].sum(dim=1)/valid[:,idx].sum(dim=1).clamp_min(1)[...,None]
            r0=pool((0,1))
            r1=pool((-1,2))-r0
            r2=pool(tuple(range(-6,-1))+tuple(range(3,8)))-r0 if n==14 else torch.zeros_like(r0)
            x=torch.cat((x[:,:n],x[:,n:]+.15*self.ring(torch.cat((r0,r1,r2),-1))[:,None]),1)
        if self.adaln is not None:
            summary=x.sum(dim=(1,2))/valid.sum(dim=(1,2)).clamp_min(1)[:,None]
            gamma,beta=self.adaln(summary).chunk(2,-1)
            x=x*(1+gamma[:,None,None])+beta[:,None,None]
        x=torch.where(valid[...,None],x,0.)
        for i,feed in enumerate(self.ffn):
            if self.temporal:
                step=self.temporal[i](x.transpose(1,2).reshape(b*v,t,d),valid.transpose(1,2).reshape(b*v,t),
                                      positions)
                x=step.reshape(b,v,t,d).transpose(1,2)
            if self.cross:
                x=self.cross[i](x.reshape(b*t,v,d),valid.reshape(b*t,v)).reshape(b,t,v,d)
            x=torch.where(valid[...,None],x+feed(x),0.)
        return x[:,n:]

class SphericalMultiMeshGNN(nn.Module):
    """Static prior bank with receiver-local edge features and degree-normalized scatter."""
    def __init__(self,width,level=2):
        super().__init__()
        vertices,edges,features=build_icosahedral_multimesh(level)
        home=Path(__file__).resolve().parent
        climate=np.load(home/"mesh_climate.npy",allow_pickle=False)
        if level!=2:
            coarse,*_=build_icosahedral_multimesh(2)
            climate=climate[(vertices@coarse.T).argmax(axis=1)]
        self.register_buffer("points",torch.from_numpy(vertices))
        self.register_buffer("edges",torch.from_numpy(edges))
        self.register_buffer("edge_features",torch.from_numpy(features))
        self.register_buffer("static",torch.tensor(np.column_stack((vertices,climate)),dtype=torch.float32))
        self.register_buffer("degree",torch.bincount(self.edges[:,1],minlength=len(vertices)).clamp_min(1)[:,None])
        self.embed=nn.Linear(12,width)
        self.msg=nn.ModuleList(nn.Sequential(nn.Linear(2*width+5,width),nn.SiLU(),nn.Linear(width,width)) for _ in range(2))
        self.norm=nn.ModuleList(nn.LayerNorm(width) for _ in range(2))
        self.readout=nn.Sequential(nn.Linear(width+5,width),nn.SiLU(),nn.Linear(width,width))

    def forward(self,sphere):
        h=self.embed(self.static)
        source,target=self.edges.T
        for layer,norm in zip(self.msg,self.norm):
            message=layer(torch.cat((h[source],h[target],self.edge_features),-1))
            update=torch.zeros_like(h).index_add_(0,target,message.to(h.dtype))
            h=norm(h+update/self.degree)
        dots,idx=(sphere@self.points.T).topk(4)
        displacement=self.points[idx]-sphere[:,None]
        east=torch.stack((-sphere[:,1],sphere[:,0],torch.zeros_like(sphere[:,0])),-1)
        east=torch.where(east.norm(dim=-1,keepdim=True)>1e-8,F.normalize(east,dim=-1),
                         torch.tensor([0.,1.,0.],device=sphere.device))
        north=torch.linalg.cross(sphere,east)
        chord=displacement.norm(dim=-1)
        local=torch.stack(((displacement*sphere[:,None]).sum(-1),(displacement*east[:,None]).sum(-1),
                           (displacement*north[:,None]).sum(-1),chord,2*torch.asin((chord/2).clamp(0,1))),-1)
        return (self.readout(torch.cat((h[idx],local),-1))*torch.softmax(16*dots,dim=-1)[...,None]).sum(1)

class ClimateAnchorFuse(nn.Module):
    def __init__(self,width):
        super().__init__()
        self.phase_enc=nn.Sequential(nn.Linear(12,width),nn.SiLU(),nn.Linear(width,width))
        self.base_norm=nn.LayerNorm(width)
        self.cond_enc=nn.Sequential(nn.Linear(width,width),nn.SiLU(),nn.Linear(width,width))
        self.gate_net=nn.Sequential(nn.Linear(5*width,width),nn.SiLU(),nn.Linear(width,1))
        self.film_net=nn.Sequential(nn.Linear(4*width,width),nn.SiLU(),nn.Linear(width,2*width))
        self.out_norm=nn.LayerNorm(width)
        nn.init.zeros_(self.gate_net[-1].weight)
        nn.init.constant_(self.gate_net[-1].bias,-1.)
        nn.init.normal_(self.film_net[-1].weight,std=.01)
        nn.init.zeros_(self.film_net[-1].bias)

    def conditioned(self,h,p,c):
        c=self.cond_enc(c)[:,None,None].expand_as(h)
        p=p.expand_as(h)
        g=self.gate_net(torch.cat((c,p,h,c*p,c*h),-1)).sigmoid()
        gamma,beta=self.film_net(torch.cat((c,p,c*p,h),-1)).chunk(2,-1)
        return self.out_norm(h*(1+g*gamma)+g*beta)

    def forward(self,numeric,phase,condition,enabled):
        p=self.phase_enc(phase)[:,:,None]
        base=self.base_norm(numeric+p)
        return (self.conditioned(base,p,condition) if enabled else self.out_norm(base)),base,p

class Prob9BridgeHead(nn.Module):
    def __init__(self,width,grouped=False):
        super().__init__()
        self.output=(nn.ModuleList(nn.Linear(width,9) for _ in MaskedPhysicsEncoder.GROUPS)
                     if grouped else nn.Linear(width,9))
        for head in self.output if grouped else (self.output,):
            nn.init.zeros_(head.weight)
            nn.init.zeros_(head.bias)

    def forward(self,hidden,baseline,clear,cosine,scale,anchor):
        raw=(torch.cat([head(hidden[:,:,group]) for head,group in
                        zip(self.output,MaskedPhysicsEncoder.GROUPS)],dim=2)
             if isinstance(self.output,nn.ModuleList) else self.output(hidden))
        left,right=(.05*F.softplus(v)+.002 for v in (raw[...,:4],raw[...,5:]))
        mid=raw[...,4:5]
        residual=torch.cat((mid-left.flip(-1).cumsum(-1).flip(-1),mid,mid+right.cumsum(-1)),-1)
        a=anchor.alpha[1:-1]
        offset=4*a*(1-a)
        radiative_scale=clear[:,1:-1]*.25
        if anchor.linear_dni_dhi:
            radiative_scale=torch.cat((radiative_scale[...,:1],scale[None,None,1:3].expand(len(hidden),5,-1)),dim=-1)
        physical_scale=torch.cat((radiative_scale,scale[None,None,3:].expand(len(hidden),5,-1)),dim=-1)
        q=baseline[:,1:-1,:,None]+offset[None,:,None,None]*physical_scale[...,None]*residual
        q=anchor.project(q.transpose(-1,-2),clear[:,1:-1,None],cosine[:,1:-1,None]).transpose(-1,-2)
        return q

class SphereMet10(nn.Module):
    def __init__(self,cfg=ModelConfig(),scale=None):
        super().__init__()
        self.cfg=cfg
        self.anchor=PhysicsAnchorModule(cfg.linear_dni_dhi)
        self.encoder=MaskedPhysicsEncoder(cfg)
        self.st_backbone=EarthAwareSTBackbone(cfg)
        self.mesh=SphericalMultiMeshGNN(cfg.width,3 if cfg.v2 else 2) if cfg.spherical else None
        self.climate=nn.Linear(10,cfg.width,bias=False) if cfg.climate else None
        self.class_embed=nn.Embedding(32,cfg.width) if cfg.climate else None
        self.geo=nn.Linear(7,cfg.width,bias=False)
        self.fuse=ClimateAnchorFuse(cfg.width)
        self.prob_head=Prob9BridgeHead(cfg.width,grouped=cfg.v2)
        if cfg.v2:
            from .v2_features import SynopticFuse
            self.thermo=nn.Linear(6,cfg.width,bias=False)
            self.synoptic=SynopticFuse(cfg.width) if cfg.synoptic else None
        self.register_buffer("scale",torch.as_tensor(scale if scale is not None else [300,300,150,3,3,3,10,20,8],dtype=torch.float32))
        self.register_buffer("positions",torch.tensor([6*h for h in cfg.hours]+list(range(1,6)),dtype=torch.float32))
        self.left,self.right=cfg.hours.index(0),cfg.hours.index(1)

    def forward(self,batch,*,null_only=False,auxiliary=False,flow_context=False,stride_slots=1):
        x,mask=batch["x"],batch["x_mask"]
        clear,cosine=batch["clear"],batch["cosine"]
        baseline,raw=self.anchor(x,mask,clear,cosine,self.left,self.right,self.cfg.physical)
        sphere=batch["sphere"]
        condition=self.geo(torch.cat((sphere,batch["static"]),-1))
        synoptic = self.cfg.v2 and self.synoptic is not None and "neighbors" in batch
        if self.mesh is not None:
            # One mesh propagation for the target sites and their reference sites.
            positions=torch.cat((sphere,batch["neighbors"][...,23:].reshape(-1,3)),0) if synoptic else sphere
            embedded=self.mesh(positions)
            condition=condition+embedded[:len(sphere)]
        if synoptic:
            context=(embedded[len(sphere):].reshape(len(sphere),4,-1) if self.mesh is not None
                     else sphere.new_zeros(len(sphere),4,self.cfg.width))
            condition=condition+self.synoptic(batch["neighbors"],batch["neighbor_mask"],context)
        if self.climate is not None:
            condition=condition+self.climate(batch["climate"])+self.class_embed(batch["class_id"])
        pressure=1013.25*torch.exp(-batch["elevation"]/8434.5)
        h,valid=self.encoder(x,mask,baseline[:,1:-1],self.scale,pressure,batch["hour_clear"],clear[:,1:-1],self.left,self.right)
        if self.cfg.v2:
            from .v2_features import thermodynamics
            h=torch.where(valid[...,None],h+self.thermo(thermodynamics(batch,self.cfg.hours,stride_slots))[:,None,None],0.)
            if self.training:
                condition=torch.where(torch.rand((len(h),1),device=h.device)<.15,0.,condition)
        numeric=self.st_backbone(h,valid,self.positions*stride_slots)
        fused,base,phase=self.fuse(numeric,batch["phase"],condition,self.cfg.fusion)
        if null_only:
            return self.null_loss(base,phase,condition,batch)
        q=self.prob_head(fused,baseline,clear,cosine,self.scale,self.anchor)
        first=torch.where(mask[:,self.left],x[:,self.left],0.)[:,None,:,None].expand(-1,1,-1,9)
        last=torch.where(mask[:,self.right],x[:,self.right],0.)[:,None,:,None].expand(-1,1,-1,9)
        result={"quantiles":torch.cat((first,q,last),1),"b1":baseline,"b0":raw}
        if flow_context:
            result["flow_context"]=fused if self.cfg.v2 else fused.detach()
        if auxiliary:
            result["numeric"]=self.prob_head(self.fuse.out_norm(base),baseline,clear,cosine,self.scale,self.anchor)
            if self.cfg.fusion and self.cfg.null_alignment:
                result["null"]=self.null_loss(base,phase,condition,batch)
        return result

    def null_loss(self,base,phase,condition,batch):
        if "window_id" in batch:
            stations=batch["window_id"][:,0,None]
        else:
            stations=batch["sphere"]
        # Use the next distinct station in the cyclic order, including when
        # consecutively packed windows come from the same station.
        unique,inverse=torch.unique(stations,dim=0,return_inverse=True)
        if len(unique)<2:
            return base.new_zeros(())
        indexes=torch.arange(len(stations),device=base.device)
        representatives=torch.full((len(unique),),len(stations),device=base.device,dtype=torch.long)
        representatives.scatter_reduce_(0,inverse,indexes,reduce="amin",include_self=True)
        donor=representatives[(inverse+1)%len(unique)]
        detached=base.detach()
        swapped=condition.detach()[donor]
        delta=self.fuse.conditioned(detached,phase.detach(),swapped)-self.fuse.out_norm(detached)
        return delta.square().mean()
