from dataclasses import asdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import torch

from spheremet10.adapters import LinearImputer, SphereMetImputer, SplineImputer
from spheremet10.data import select_split
from spheremet10.evaluator import EvalIdentity, Evaluator, energy_score
from spheremet10.flow import BridgeFlowTrajectoryHead
from spheremet10.interfaces import BaseImputer, ImputationOutput
from spheremet10.m35 import StableFlow, training_scale
from spheremet10.model import ModelConfig, SphereMet10
from spheremet10.physics import project
from test_spheremet10 import fixture


class M39Tests(TestCase):
    def setUp(self):
        self.model = SphereMet10(ModelConfig(width=32, depth=1)).eval()
        self.data = fixture()
        self.data["window_id"] = torch.tensor([[101, i] for i in range(4)])

    def test_daytime_scale_and_single_envelope(self):
        data = fixture()
        data["x"].zero_()
        data["y"].fill_(0.)
        data["y_mask"].fill_(True)
        data["cosine"].zero_()
        data["cosine"][:, 3] = .2
        data["y"][:, 2, :4] = 30
        scale = training_scale(data, self.model)
        torch.testing.assert_close(scale[:4], torch.tensor([30., 30., 30., .05]))
        flow = BridgeFlowTrajectoryHead(32)
        result = self.model(data, flow_context=True)
        q = result["quantiles"].clone()
        q[..., 7] = q[..., 1] + 10
        result["quantiles"] = q
        _, spread, _, _ = flow.conditioning(data, result)
        torch.testing.assert_close(spread, torch.full_like(spread, 10))
        stable = StableFlow(32, torch.ones(9))
        torch.testing.assert_close(stable.conditioning(data, result)[1], spread)

    @torch.no_grad()
    def test_zero_climate_gate_has_no_spherical_or_climate_bypass(self):
        model = self.model
        # Activate all paths that could otherwise hide a bypass at initialization.
        model.prob_head.output.weight.normal_(0, .2)
        model.fuse.film_net[-1].weight.normal_(0, .2)
        other = dict(self.data, sphere=self.data["sphere"].roll(1, 0),
                     climate=self.data["climate"] + 2, static=self.data["static"] + 1,
                     class_id=self.data["class_id"] + 1)
        self.assertFalse(torch.equal(model(self.data)["quantiles"], model(other)["quantiles"]))
        with patch.object(model.fuse.gate_net, "forward", side_effect=lambda z:
                          z.new_full((*z.shape[:-1], model.cfg.width), -torch.inf)):
            self.assertTrue(torch.equal(model(self.data)["quantiles"], model(other)["quantiles"]))

    @torch.no_grad()
    def test_solar_caps_for_point_and_trajectory(self):
        data = self.data
        data["clear"].fill_(1000.)
        data["cosine"][:, 3] = -.001
        self.model.prob_head.output.bias.fill_(500.)
        output = self.model(data, flow_context=True)
        flow = BridgeFlowTrajectoryHead(32)
        residual = torch.randn(4, 16, 5, 9, generator=torch.Generator().manual_seed(8)) * 1e5
        paths = flow.reconstruct(data, self.model.anchor, output["quantiles"][..., 4],
                                 torch.ones(4, 5, 9), residual)
        for values in (output["quantiles"][:, 1:-1, :3].transpose(-1, -2), paths[:, :, 1:-1, :3]):
            self.assertTrue((values >= 0).all())
            self.assertLessEqual(values.max().item(), 1361.)
            self.assertGreater(values.max().item(), 0.)
        self.assertEqual(paths[:, :, 3, :3].count_nonzero().item(), 0)
        self.assertEqual(output["quantiles"][:, 3, :3].count_nonzero().item(), 0)
        clear = torch.tensor([[100., 200., 300.]])
        torch.testing.assert_close(project(torch.full((1, 9), 1e5), clear, torch.ones(1))[0, :3],
                                   torch.tensor([150., 280., 300.]))

    def test_fp32_fair_energy_and_support_receipt(self):
        samples = torch.tensor([[[0.], [2.], [4.]]], dtype=torch.bfloat16, requires_grad=True)
        with torch.autocast("cpu", dtype=torch.bfloat16):
            score = energy_score(samples, torch.tensor([[1.]]))
        self.assertEqual(score.dtype, torch.float32)
        torch.testing.assert_close(score, torch.tensor([1/3]))
        score.sum().backward()
        self.assertTrue(torch.isfinite(samples.grad).all())

        class TwoPaths(BaseImputer):
            def predict(self, batch):
                assert "y" not in batch.features and "y_mask" not in batch.features
                assert not torch.is_autocast_enabled("cpu")
                point = LinearImputer().predict(batch).point
                samples = torch.stack((point - 1., point + 1.), 1)
                return ImputationOutput(point, samples=samples)

        data = self.data
        evaluator = Evaluator(self.model.cfg.hours, "solar")
        methods = dict(B0=LinearImputer(), B1=LinearImputer(clear_sky=True), B2=SplineImputer(),
                       Sphere=SphereMetImputer(self.model), joint=TwoPaths())
        with torch.autocast("cpu", dtype=torch.bfloat16):
            metrics, identities = evaluator.evaluate(data, methods, (0, 1, 2))
        self.assertEqual(metrics["Sphere"]["0"]["mae"], metrics["B1"]["0"]["mae"])
        self.assertEqual(metrics["joint"]["0"]["mae"], metrics["B0"]["0"]["mae"])
        left, right = self.model.left, self.model.right
        rows = data["y_mask"][..., 0].all(1)
        inputs = data["x"][rows, :, 0]
        end0, end1 = inputs[:, left, None], inputs[:, right, None]
        alpha = torch.arange(1, 6) / 6
        point = end0 * (1-alpha) + end1 * alpha
        truth = torch.cat((end0, data["y"][rows, :, 0], end1), 1)
        paths = torch.cat((end0[:, None].expand(-1, 2, -1),
                           torch.stack((point-1, point+1), 1), end1[:, None].expand(-1, 2, -1)), 2)
        self.assertAlmostEqual(metrics["joint"]["0"]["energy"],
                               energy_score(paths.diff(dim=-1), truth.diff(dim=-1)).mean().item(), places=5)
        with TemporaryDirectory() as temp:
            out = Path(temp) / "receipt.json"
            expected = EvalIdentity("commit", "s0001", "split", "config", "checkpoint")
            evaluator.write_receipt(out, expected, metrics, identities)
            receipt = json.loads(out.read_text())
            self.assertEqual({key: receipt[key] for key in asdict(expected)}, asdict(expected))
        wrong = dict(data, window_id=data["window_id"] + 1)
        with self.assertRaisesRegex(ValueError, "support differs"):
            evaluator.evaluate(wrong, methods, (0, 1, 2), expected_support=identities)

    def test_spatial_cv_holds_out_each_group_once(self):
        rows = [{"source":"src", "station_id":str(i), "lat":0., "lon":i*10.} for i in range(10)]
        groups = {f"src/{i}":str(i) for i in range(10)}
        splits = {"splits":{"solar/spatial_block_10deg":{
            "groups":groups, "buffer_km":25, "split_id":"parent"}}}
        seen = set()
        for i in range(5):
            chosen = select_split(splits, rows, "solar", "spatial_block_10deg", i)["folds"]
            train, val, test = (set(chosen[name]) for name in ("train","validation","test"))
            self.assertFalse((train & val) or (train & test) or (val & test) or (seen & test))
            seen |= test
        self.assertEqual(seen, set(groups))

    def test_missing_mesh_asset_is_explicit(self):
        with patch("spheremet10.model.np.load", side_effect=FileNotFoundError("mesh_climate.npy")):
            with self.assertRaisesRegex(FileNotFoundError, "mesh_climate"):
                SphereMet10(ModelConfig(width=32, depth=1))

    def test_empty_mask_and_bad_prediction(self):
        evaluator = Evaluator(self.model.cfg.hours, "solar")
        no_labels = dict(self.data, y_mask=torch.zeros_like(self.data["y_mask"]))
        metrics, identities = evaluator.evaluate(no_labels, {"B0": LinearImputer()}, (0,))
        self.assertIsNone(metrics["B0"]["0"]["mae"])
        self.assertEqual(metrics["B0"]["0"]["reason"], "no_valid_targets")
        self.assertEqual(identities["0"]["points"]["count"], 0)

        class BadImputer(BaseImputer):
            def predict(self, batch):
                return ImputationOutput(LinearImputer().predict(batch).point.fill_(float("nan")))

        with self.assertRaisesRegex(ValueError, "Non-finite point"):
            evaluator.evaluate(self.data, {"bad": BadImputer()}, (0,))
