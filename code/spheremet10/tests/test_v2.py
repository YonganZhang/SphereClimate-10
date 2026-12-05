from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import numpy as np
import torch

from spheremet10.adapters import ChannelScaler, ProbabilisticB1, to_10min_grid
from spheremet10.data import STEP, station_arrays
from spheremet10.evaluator import variogram_score
from spheremet10.flow import HeunBridgeFlow
from spheremet10.interfaces import WindowBatch
from spheremet10.model import ModelConfig, SphereMet10
from spheremet10.pretrain import augment, v2_loss
from spheremet10.v2_features import attach_neighbors, thermodynamics
from test_spheremet10 import fixture


class V2Tests(TestCase):
    def setUp(self):
        self.cfg=ModelConfig(width=32,depth=1,v2=True)
        self.model=SphereMet10(self.cfg)

    def test_cross_scale_targets_and_grid_do_not_alias_inputs(self):
        station=SimpleNamespace(lat=20.,lon=0.,elevation_m=1.,sensor_height_m=10.,
                                surface="land",koppen_id=2,koppen_entropy=0.,
                                **{f"margin_{i}":0. for i in range(9)})
        time=np.arange(1200)*STEP
        values=np.repeat(np.arange(len(time),dtype=np.float32)[:,None],9,axis=1)
        for stride in (1,3,6):
            result=station_arrays(values,time,station,self.cfg.hours,"wind",stride)
            left=self.cfg.hours.index(0)
            np.testing.assert_equal(result["y"][:,:,3],
                                    result["x"][:,left,3,None]+stride*np.arange(1,6))
            np.testing.assert_equal(result["x"][:,left+1,3]-result["x"][:,left,3],6*stride)
        data=fixture()
        window=WindowBatch.from_batch(data,self.cfg.hours)
        grid,known=to_10min_grid(window)
        self.assertEqual(grid.shape[1],79)
        torch.testing.assert_close(grid[:,::6],window.features["x"])
        self.assertFalse(known[:,1::6].any())
        with self.assertRaises(ValueError):
            ChannelScaler.fit(data["x"],data["x_mask"],fold="validation")
        with self.assertRaises(ValueError):
            ProbabilisticB1.fit(data,self.cfg.hours,fold="validation")

    def test_level3_and_zero_gate_blocks_neighbor_influence(self):
        model=self.model.eval()
        self.assertEqual(len(model.mesh.points),642)
        with torch.no_grad():
            for head in model.prob_head.output:
                head.weight.normal_(0,.2)
            model.fuse.film_net[-1].weight.normal_(0,.2)
            first=dict(fixture(),neighbors=torch.zeros(4,4,26),neighbor_mask=torch.ones(4,4,dtype=torch.bool))
            changed=dict(first,neighbors=torch.randn(4,4,26)*3,climate=first["climate"]+2)
            self.assertFalse(torch.equal(model(first)["quantiles"],model(changed)["quantiles"]))
            with patch.object(model.fuse.gate_net,"forward",side_effect=lambda z:
                              z.new_full((*z.shape[:-1],1),-torch.inf)):
                self.assertTrue(torch.equal(model(first)["quantiles"],model(changed)["quantiles"]))

    def test_heun_uses_predictor_corrector_and_joint_gradient(self):
        data=fixture()
        out=self.model(data,flow_context=True)
        flow=HeunBridgeFlow(32,hidden=16)
        with patch.object(flow,"velocity",side_effect=lambda x,t,m,c: t[...,None].expand(len(x),5,9)):
            _,_,draw=flow.latent(data,out,2,torch.Generator().manual_seed(2))
        expected=torch.randn((8,5,9),generator=torch.Generator().manual_seed(2)).reshape(4,2,5,9)+.5
        torch.testing.assert_close(draw,expected)
        data["cosine"][:,3]=-1
        paths=flow.draw(data,out,self.model.anchor,k=3)
        torch.testing.assert_close(paths[:,:,0],out["quantiles"][:,None,0,:,4].expand(-1,3,-1))
        self.assertEqual(paths[:,:,3,:3].count_nonzero().item(),0)
        objective=flow.objective(data,out,self.model,(3,))
        objective.backward()
        self.assertTrue(torch.isfinite(objective))
        self.assertGreater(self.model.thermo.weight.grad.abs().sum().item(),0)
        self.assertTrue(torch.isfinite(self.model.thermo.weight.grad).all())
        target=torch.arange(6,dtype=torch.float32)[None]
        torch.testing.assert_close(variogram_score(target[:,None].expand(-1,3,-1),target),torch.zeros(1))

    def test_thermal_mask_and_reversal(self):
        data=fixture()
        masked=dict(data,x=torch.where(data["x_mask"],data["x"],torch.full_like(data["x"],float("nan"))))
        torch.testing.assert_close(thermodynamics(data,self.cfg.hours,1),
                                   thermodynamics(masked,self.cfg.hours,1))
        with patch("torch.rand",side_effect=lambda shape,device: torch.zeros(shape,device=device)):
            flipped=augment(data,(0,1,2))
        torch.testing.assert_close(flipped["y"],data["y"].flip(1))
        torch.testing.assert_close(flipped["phase"][...,1],flipped["cosine"].diff(dim=1)[:,:5])

    def test_neighbors_are_synchronous_and_label_independent(self):
        base=fixture()
        base["window_id"]=torch.tensor([[1,5],[2,5],[3,6],[4,5]])
        base["sphere"]=torch.tensor([[1.,0,0],[1.,.02,0],[1.,.03,0],[1.,.04,0]])
        base["sphere"]=torch.nn.functional.normalize(base["sphere"],dim=-1)
        augmented=attach_neighbors(base,base,self.cfg.hours)
        self.assertEqual(augmented["neighbor_mask"].sum(1).tolist(),[2,2,0,2])
        changed=dict(base,y=base["y"]+100,y_mask=~base["y_mask"])
        torch.testing.assert_close(attach_neighbors(base,changed,self.cfg.hours)["neighbors"],
                                   augmented["neighbors"])

    def test_development_excludes_blind_partitions_before_read(self):
        from pathlib import Path
        from spheremet10.data import prepare
        from spheremet10 import data as loader

        splits={"feature_manifest_sha256":"good","splits":{
            "solar/spatial_block_10deg":{"folds":{"train":["bsrn/held","jma/held","other/alias"]},
                                         "split_id":"original"},
            "solar/leave_one_source_out/bsrn":{"folds":{"test":["bsrn/held","other/alias"]}},
            "wind/leave_one_source_out/jma":{"folds":{"test":["jma/held"]}},
        }}
        parts=[dict(source=a,station_id=b) for a,b in
               (("bsrn","held"),("jma","held"),("other","alias"))]
        lake=SimpleNamespace(manifest=lambda _:{"partitions":parts})
        with patch.object(loader,"gold_manifest",return_value={"partitions":parts}), \
             patch.object(loader,"gold_root",return_value=Path(".")), \
             patch.object(loader,"read_json",return_value=splits), \
             patch.object(loader,"sha256",return_value="good") as checksum, \
             patch.object(loader.pd,"read_parquet",return_value=SimpleNamespace(itertuples=lambda: ())), \
             patch.object(loader.pq,"ParquetFile") as parquet:
            with self.assertRaisesRegex(ValueError,"No windows"):
                prepare("solar","train",self.cfg.hours,np.random.default_rng(42),lake=lake,dev_only=True)
            self.assertEqual(checksum.call_count,1)
            parquet.assert_not_called()
