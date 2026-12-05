import time
from unittest import TestCase

import torch

from spheremet10.model import ModelConfig, SphereMet10
from spheremet10.train import loss

torch.set_num_threads(1)

def fixture(device="cpu"):
    gen=torch.Generator().manual_seed(59)
    base=torch.tensor([330,430,110,5,1,-2,20,55,960.])
    x=base+torch.rand((4,14,9),generator=gen)*.7
    mask=torch.ones_like(x,dtype=torch.bool)
    for i,observed in enumerate(((3,4,5),(0,3,6,7),(0,1,2,6,7,8),tuple(range(9)))):
        mask[i]=False
        mask[i,:,list(observed)]=True
    clear=torch.tensor([700.,900.,700.]).expand(4,7,-1).clone()
    cosine=torch.full((4,7),.8)
    batch=dict(x=x,x_mask=mask,clear=clear,cosine=cosine,hour_clear=clear[:,:1].expand(-1,14,-1),
               sphere=torch.nn.functional.normalize(torch.randn(4,3,generator=gen),dim=-1),
               static=torch.rand((4,4),generator=gen),phase=torch.rand((4,5,12),generator=gen),
               climate=torch.rand((4,10),generator=gen),class_id=torch.arange(4),
               elevation=torch.zeros(4),y=x[:,:5],y_mask=mask[:,:5])
    return {name:t.to(device) for name,t in batch.items()}

class VerifiedArchitecture(TestCase):
    def setUp(self):
        self.model=SphereMet10(ModelConfig(width=32,depth=1))

    def test_step_zero_exact_b1(self):
        x=fixture()
        out=self.model(x)
        self.assertTrue(torch.equal(out["quantiles"][:,1:-1,:,4],out["b1"][:,1:-1]))

    def test_exact_hourly_observed_anchors(self):
        x=fixture()
        with torch.no_grad():
            self.model.prob_head.output.weight.normal_()
        q=self.model(x)["quantiles"]
        for i,slot in ((0,6),(6,7)):
            actual=x["x_mask"][:,slot]
            expected=x["x"][:,slot,None].transpose(1,2).expand(-1,-1,9)
            self.assertTrue(torch.equal(q[:,i][actual],expected[actual]))

    def test_zero_radiation_night(self):
        x=fixture()
        x["clear"][:,1:-1]=0
        x["cosine"][:,1:-1]=-.5
        with torch.no_grad():
            self.model.prob_head.output.weight.normal_()
        q=self.model(x)["quantiles"][:,1:-1]
        self.assertEqual(q[...,:3,:].abs().max().item(),0.)
        self.assertTrue((q[...,3,:]>=0).all())
        self.assertTrue(((q[...,7,:]>=0)&(q[...,7,:]<=100)).all())

    def test_strict_quantiles_on_unclamped_interior(self):
        x=fixture()
        x["x_mask"].fill_(True)
        q=self.model(x)["quantiles"][:,1:-1]
        self.assertTrue((q.diff(dim=-1)>0).all())

    def test_mask_invariance_and_finite_gradients(self):
        x=fixture()
        base=self.model(x)["quantiles"]
        for filler in (float("nan"),1e9):
            contaminated={**x,"x":torch.where(x["x_mask"],x["x"],filler)}
            self.assertTrue(torch.equal(base,self.model(contaminated)["quantiles"]))
        loss(contaminated,self.model(contaminated,auxiliary=True),self.model,"wind").backward()
        self.assertTrue(all(p.grad is None or torch.isfinite(p.grad).all() for p in self.model.parameters()))

    def test_five_second_forward_backward_cpu_and_gpu(self):
        for device in ["cpu"]+(["cuda"] if torch.cuda.is_available() else []):
            # CUDA context creation and device transfer precede the timed model step.
            x=fixture(device)
            model=SphereMet10(ModelConfig(width=32,depth=1)).to(device)
            start=time.perf_counter()
            loss(x,model(x,auxiliary=True),model,"wind").backward()
            if device=="cuda":
                torch.cuda.synchronize()
            elapsed=time.perf_counter()-start
            print(f"{device} forward/backward: {elapsed:.4f} s",flush=True)
            self.assertLess(elapsed,5)

    def test_null_loss_has_no_backbone_gradient(self):
        x=fixture()
        with torch.no_grad():
            self.model.fuse.film_net[-1].weight.normal_(std=.01)
        self.model(x,null_only=True).backward()
        for path in (self.model.st_backbone,self.model.fuse.phase_enc,self.model.fuse.base_norm,self.model.prob_head):
            self.assertTrue(all(p.grad is None or p.grad.abs().max()<1e-12 for p in path.parameters()))
        for path in (self.model.fuse.cond_enc,self.model.fuse.gate_net,self.model.fuse.film_net,self.model.fuse.out_norm):
            self.assertTrue(any(p.grad is not None and p.grad.abs().max()>0 for p in path.parameters()))

    def test_dni_dhi_daylight_anchor_uses_linear(self):
        x=fixture()
        x["x_mask"].fill_(True)
        # The linear anchor differs from kt interpolation without hitting the cap.
        x["clear"][:,1:-1,1:]=500.
        out=self.model(x)
        b1=out["b1"][:,1:-1]
        b0=out["b0"][:,1:-1]
        torch.testing.assert_close(b1[...,1:3],b0[...,1:3].clamp_min(0),rtol=0,atol=0)
        self.assertTrue(torch.equal(b1,out["quantiles"][:,1:-1,:,4]))

    def test_flow_locked_ends_and_night(self):
        from spheremet10.flow import BridgeFlowTrajectoryHead
        x=fixture()
        x["cosine"][:,1:-1]=-.5
        x["clear"][:,1:-1]=0.
        flow=BridgeFlowTrajectoryHead(32)
        out=self.model(x,flow_context=True)
        generated=flow.draw(x,out,self.model.anchor,k=16,steps=8)
        self.assertEqual(generated.shape,(4,16,7,9))
        for i,slot in ((0,6),(6,7)):
            expected=torch.where(x["x_mask"][:,slot],x["x"][:,slot],0.)[:,None].expand(-1,16,-1)
            self.assertTrue(torch.equal(expected,generated[:,:,i]))
        self.assertFalse(generated[:,:,1:6,:3].any())
        self.assertTrue(torch.isfinite(generated).all())
        flow.objective(x,out,self.model,3).backward()
        self.assertTrue(all(p.grad is None for p in self.model.parameters()))
        self.assertTrue(any(p.grad is not None and p.grad.abs().max()>0 for p in flow.parameters()))

    def test_ensemble_crps_at_point_mass(self):
        from spheremet10.m3_metrics import ensemble_crps
        truth=torch.tensor([[1.,2.]])
        samples=torch.tensor([[[2.,4.]]]).expand(1,16,2)
        torch.testing.assert_close(ensemble_crps(samples,truth),torch.tensor([[1.,2.]]))
