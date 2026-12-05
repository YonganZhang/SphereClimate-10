from unittest import TestCase

import torch

from spheremet10.adapters import ChannelScaler
from spheremet10.adapters.classical import ClassicalImputer,NETWORKS,objective
from spheremet10.final_model import FinalFlow,FinalPoint
from spheremet10.interfaces import WindowBatch
from spheremet10.model import ModelConfig,SphereMet10
from test_spheremet10 import fixture


class M4Tests(TestCase):
    def test_final_does_not_change_ghi_or_wind_and_detaches(self):
        cfg=ModelConfig(width=32,depth=1)
        base=SphereMet10(cfg).eval()
        data=fixture()
        final=FinalPoint(base,True)
        result=final(data,flow_context=True)
        prior=base(data)["quantiles"]
        torch.testing.assert_close(result["quantiles"][...,[0,3],:],prior[...,[0,3],:],rtol=0,atol=0)
        result["quantiles"][...,2,:].sum().backward()
        self.assertTrue(all(p.grad is None for p in base.parameters()))
        flow=FinalFlow(cfg.width)
        loss=flow.objective(data,result,base,(3,))
        loss.backward()
        self.assertTrue(all(p.grad is None for p in base.parameters()))
        self.assertTrue(any(p.grad is not None and p.grad.abs().max()>0 for p in flow.parameters()))

    def test_compact_baselines_train_and_predict(self):
        data=fixture()
        cfg=ModelConfig()
        window=WindowBatch.from_batch(data,cfg.hours)
        self.assertNotIn("y",window.features)
        scaler=ChannelScaler.fit(data["x"],data["x_mask"],fold="train")
        for name,network in NETWORKS.items():
            with self.subTest(model=name):
                model=network(79)
                loss=objective(name,model,scaler,window,data["y"],data["y_mask"])
                loss.backward()
                self.assertTrue(torch.isfinite(loss))
                adapter=ClassicalImputer(name,model,scaler,constrain=True)
                with torch.inference_mode():
                    result=adapter.predict(window)
                self.assertEqual(result.point.shape,(4,5,9))
                self.assertTrue(torch.isfinite(result.point).all())
                if name=="CSDI":
                    self.assertEqual(result.samples.shape,(4,16,5,9))
