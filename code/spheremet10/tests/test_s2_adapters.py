from unittest import TestCase

import torch

from spheremet10.adapters import ChannelScaler
from spheremet10.adapters.classical import ClassicalImputer, objective
from spheremet10.adapters.s2 import DLinear, TimesNet
from spheremet10.interfaces import WindowBatch
from spheremet10.model import ModelConfig
from spheremet10.tests.test_spheremet10 import fixture


class TestS2Adapters(TestCase):
    def test_adapters_fit_and_score_with_the_shared_grid(self):
        data = fixture()
        hours = ModelConfig().hours
        window = WindowBatch.from_batch(data, hours)
        scaler = ChannelScaler.fit(data["x"], data["x_mask"], fold="train")
        for cls in (DLinear, TimesNet):
            with self.subTest(cls=cls.__name__):
                model = cls(79)
                loss = objective(cls.__name__, model, scaler, window, data["y"], data["y_mask"])
                self.assertTrue(torch.isfinite(loss))
                loss.backward()
                result = ClassicalImputer(cls.__name__, model, scaler).predict(window)
                self.assertEqual(result.point.shape, data["y"].shape)
                self.assertEqual(result.point.dtype, torch.float32)
