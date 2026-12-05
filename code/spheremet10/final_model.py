"""Frozen M3.9 numeric point model with independent solar heads and Heun flow."""
import torch
from torch import nn
from torch.nn import functional as F

from .flow import HeunBridgeFlow
from .physics import project_channel


class FinalPoint(nn.Module):
    def __init__(self, backbone, solar):
        super().__init__()
        self.backbone=backbone.eval().requires_grad_(False)
        self.heads=nn.ModuleList(nn.Linear(backbone.cfg.width,9) for _ in range(2)) if solar else nn.ModuleList()
        for head in self.heads:
            nn.init.zeros_(head.weight)
            nn.init.zeros_(head.bias)

    @property
    def cfg(self):
        return self.backbone.cfg

    @property
    def anchor(self):
        return self.backbone.anchor

    @property
    def scale(self):
        return self.backbone.scale

    def forward(self,batch,*,flow_context=False):
        self.backbone.eval()
        with torch.no_grad():
            output=self.backbone(batch,flow_context=True)
        if self.heads:
            q=output["quantiles"].clone()
            alpha=self.anchor.alpha[1:-1]
            bridge=4*alpha*(1-alpha)
            for channel,head in zip((1,2),self.heads):
                raw=head(output["flow_context"][...,channel,:]).float()
                center=raw[...,4:5]
                left,right=(.05*F.softplus(t)+.002 for t in (raw[...,:4],raw[...,5:]))
                residual=torch.cat((center-left.flip(-1).cumsum(-1).flip(-1),center,
                                    center+right.cumsum(-1)),-1)
                middle=output["b1"][:,1:-1,channel,None]+bridge[None,:,None]*self.scale[channel]*residual
                q[:,1:-1,channel]=project_channel(middle,batch["clear"][:,1:-1,channel,None],
                                                 batch["cosine"][:,1:-1,None],channel)
            output["quantiles"]=q
        return output


class FinalFlow(HeunBridgeFlow):
    def __init__(self,width,reference=None):
        super().__init__(width,reference=reference)
        self.register_buffer("output_scale",torch.ones(9))

    def conditioning(self,batch,result):
        return super().conditioning(batch,{name:tensor.detach() for name,tensor in result.items()})

    def draw(self,batch,result,anchor,*,k=16,steps=2,generator=None):
        median,spread,residual=self.latent(batch,result,k,generator,steps)
        return self.reconstruct(batch,anchor,median,spread*self.output_scale,residual)
