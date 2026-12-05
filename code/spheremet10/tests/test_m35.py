from copy import deepcopy
from unittest import TestCase
import torch

from test_spheremet10 import fixture
from spheremet10.m35 import BalancedPoint, HeadOverride, StableFlow
from spheremet10.model import SphereMet10,ModelConfig

class M35Tests(TestCase):
    def test_auxiliary_zero_gate_retains_b1_and_ghi(self):
        model=SphereMet10(ModelConfig(width=32,depth=1))
        b=fixture()
        heads=torch.nn.ModuleList(deepcopy(model.prob_head.output) for _ in range(2))
        for head in heads:
            head.bias.data[4]=1.
        prior=model(b)
        result=BalancedPoint(HeadOverride(model,heads),[0.,0.])(b)
        self.assertTrue(torch.equal(prior["quantiles"][...,0,:],result["quantiles"][...,0,:]))
        torch.testing.assert_close(result["quantiles"][:,1:-1,1:3,4],prior["b1"][:,1:-1,1:3])

    def test_frozen_flow_lock_and_scale(self):
        model=SphereMet10(ModelConfig(width=32,depth=1)).requires_grad_(False)
        b=fixture()
        b["clear"][:,1:-1]=0.
        b["cosine"][:,1:-1]=-.5
        out=model(b,flow_context=True)
        f=StableFlow(32,torch.ones(9))
        q=f.draw(b,out,model.anchor)
        self.assertEqual(q.shape,(4,16,7,9))
        self.assertFalse(q[:,:,1:-1,:3].any())
        self.assertTrue(torch.equal(q[:,:,0],out["quantiles"][:,None,0,:,4].expand(-1,16,-1)))
        self.assertTrue(torch.equal(q[:,:,6],out["quantiles"][:,None,6,:,4].expand(-1,16,-1)))
        f.objective(b,out,model,3).backward()
        self.assertTrue(all(p.grad is None for p in model.parameters()))
        self.assertTrue(any(p.grad is not None for p in f.parameters()))
