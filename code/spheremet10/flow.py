"""Conditional rectified flow over the five interior Brownian bridge residuals."""
import torch
from torch import nn
from .evaluator import energy_score
from .physics import DAYTIME_COSINE

class BridgeFlowTrajectoryHead(nn.Module):
    def __init__(self, width, hidden=96):
        super().__init__()
        self.context=nn.Linear(width,8)
        self.input=nn.Conv1d(9*10,hidden,1)
        self.clock=nn.Sequential(nn.Linear(1,hidden),nn.SiLU(),nn.Linear(hidden,2*hidden))
        self.blocks=nn.ModuleList(nn.Sequential(nn.Conv1d(hidden,hidden,3,padding=1,groups=hidden),
                                                nn.Conv1d(hidden,hidden,1),nn.SiLU()) for _ in range(2))
        self.out=nn.Conv1d(hidden,9,1)

    def conditioning(self,batch,result):
        q=result["quantiles"].detach().float()
        # Input-derived support, never a function of target availability.
        mask=batch["x_mask"].any(dim=1)[:,None,:].expand(-1,5,-1)
        context=self.context(result["flow_context"]).float()
        spread=(q[:,1:-1,:,7]-q[:,1:-1,:,1]).clamp_min(.05)
        return q[...,4],spread,mask,context

    def velocity(self,residual,time,mask,context):
        x=torch.cat((torch.where(mask,residual,0.)[...,None],mask[...,None].float(),context),dim=-1)
        x=self.input(x.flatten(2).transpose(1,2))
        gamma,beta=self.clock(time).chunk(2,-1)
        x=x*(1+gamma[...,None])+beta[...,None]
        for block in self.blocks:
            x=x+block(x)
        return torch.where(mask,self.out(x).transpose(1,2).float(),0.)

    def latent(self,batch,result,k,generator,steps=8):
        if k<1 or steps<1:
            raise ValueError("Flow requires positive sample and step counts")
        median,spread,mask,context=self.conditioning(batch,result)
        b=len(median)
        residual=torch.randn((b*k,5,9),device=median.device,generator=generator)
        mask=mask.repeat_interleave(k,0)
        context=context.repeat_interleave(k,0)
        for step in range(steps):
            t=residual.new_full((b*k,1),step/steps)
            residual=residual+self.velocity(residual,t,mask,context)/steps
        return median,spread,residual.reshape(b,k,5,9)

    def draw(self,batch,result,anchor,*,k=16,steps=8,generator=None):
        median,spread,residual=self.latent(batch,result,k,generator,steps)
        return self.reconstruct(batch,anchor,median,spread,residual)

    def reconstruct(self,batch,anchor,median,spread,residual):
        values=median[:,None,1:-1]+spread[:,None]*residual
        middle=anchor.project(values,batch["clear"][:,None,1:-1],batch["cosine"][:,None,1:-1])
        first,last=(median[:,None,slot:slot+1].expand(-1,residual.shape[1],-1,-1) for slot in (0,6))
        return torch.cat((first,middle,last),dim=2)

    def objective(self,batch,result,model,target):
        median,spread,mask,context=self.conditioning(batch,result)
        valid=batch["y_mask"]&mask
        valid=valid.clone()
        valid[...,:3] &= batch["cosine"][:,1:-1,None]>DAYTIME_COSINE
        truth_mid=torch.where(valid,batch["y"],median[:,1:-1])
        true=(truth_mid-median[:,1:-1])/spread
        noise=torch.randn_like(true)
        t=torch.rand((len(noise),1),device=noise.device)
        v=self.velocity((1-t[...,None])*noise+t[...,None]*true,t,mask,context)
        cfm=torch.where(valid,(v-(true-noise)).square(),0.).sum()/valid.sum().clamp_min(1)
        if not self.training:
            return cfm
        # Two short independent draws train the joint six-ramp distribution.
        sample=self.draw(batch,result,model.anchor,k=2,steps=2)[...,target]
        x=torch.where(batch["x_mask"],batch["x"],0.)
        truth=torch.cat((x[:,model.left,None,target],batch["y"][...,target],x[:,model.right,None,target]),1)
        full=valid[...,target].all(1)&batch["x_mask"][:,[model.left,model.right],target].all(1)
        if target<3:
            full &= (batch["cosine"][:,[0,-1]]>DAYTIME_COSINE).all(1)
        ramps=sample.diff(dim=-1)
        es=energy_score(ramps[full],truth[full].diff(dim=-1))
        return cfm+.1*(es/model.scale[target]).sum()/full.sum().clamp_min(1)


class HeunBridgeFlow(BridgeFlowTrajectoryHead):
    """Joint point-and-trajectory training with a two-step Heun solver."""
    def __init__(self,width,hidden=96,reference=None):
        super().__init__(width,hidden)
        self.register_buffer("reference",torch.as_tensor(reference if reference is not None else [1.]*9))

    def conditioning(self,batch,result):
        median,spread,mask,context=super().conditioning(batch,result)
        alpha=torch.arange(1,6,device=spread.device)/6
        # Quantile width already contains the bridge; only the independent
        # training-residual floor is tapered here.
        floor=.35*self.reference[None,None,:]*(4*alpha*(1-alpha))[None,:,None]
        return median,spread.maximum(floor),mask,context

    def latent(self,batch,result,k,generator,steps=2):
        median,spread,mask,context=self.conditioning(batch,result)
        b=len(median)
        residual=torch.randn((b*k,5,9),device=median.device,generator=generator)
        mask=mask.repeat_interleave(k,0)
        context=context.repeat_interleave(k,0)
        for step in range(steps):
            t=residual.new_full((b*k,1),step/steps)
            first=self.velocity(residual,t,mask,context)
            second=self.velocity(residual+first/steps,t+1/steps,mask,context)
            residual=residual+(first+second)/(2*steps)
        return median,spread,residual.reshape(b,k,5,9)

    def draw(self,batch,result,anchor,*,k=16,steps=2,generator=None):
        median,spread,residual=self.latent(batch,result,k,generator,steps)
        return self.reconstruct(batch,anchor,median,spread,residual)

    def objective(self,batch,result,model,channels):
        from .evaluator import support, variogram_score

        median,spread,mask,context=self.conditioning(batch,result)
        valid=batch["y_mask"]&mask
        valid[...,:3] &= batch["cosine"][:,1:-1,None]>DAYTIME_COSINE
        selected=torch.zeros(9,dtype=torch.bool,device=valid.device)
        selected[list(channels)]=True
        valid &= selected
        actual=torch.where(valid,batch["y"],median[:,1:-1])
        true=(actual-median[:,1:-1])/spread
        noise=torch.randn_like(true)
        t=torch.rand((len(noise),1),device=noise.device)
        velocity=self.velocity((1-t[...,None])*noise+t[...,None]*true,t,mask,context)
        cfm=torch.where(valid,(velocity-(true-noise)).square(),0.).sum((0,1))/valid.sum((0,1)).clamp_min(1)
        paths=self.draw(batch,result,model.anchor,k=3)
        joint=cfm.new_zeros(())
        for j in channels:
            truth,ok=support(batch,model.cfg.hours,None,j)
            full=ok.all(1)
            samples=paths[full,...,j].diff(dim=-1)/model.scale[j]
            target=truth[full].diff(dim=-1)/model.scale[j]
            scores=.25*energy_score(samples,target)+.15*variogram_score(samples,target)
            joint=joint+scores.sum()/full.sum().clamp_min(1)
        return cfm[list(channels)].mean()+joint/len(channels)
