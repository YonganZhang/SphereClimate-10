"""Inference contract. Ground-truth values and target masks stay in the evaluator."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

import torch

INPUT_FIELDS = ("x", "x_mask", "clear", "cosine", "hour_clear", "sphere", "static",
                "phase", "climate", "class_id", "elevation")


OPTIONAL_INPUT_FIELDS = ("neighbors", "neighbor_mask", "cr_macro")


@dataclass(frozen=True)
class WindowBatch:
    features: Mapping[str, torch.Tensor]
    hours: tuple[int, ...]

    def __post_init__(self):
        if not set(INPUT_FIELDS) <= set(self.features) <= set(INPUT_FIELDS + OPTIONAL_INPUT_FIELDS):
            raise ValueError("WindowBatch requires exactly the public inference features")
        values = self.features["x"]
        mask = self.features["x_mask"]
        if values.ndim != 3 or values.shape[1] != len(self.hours) or values.shape != mask.shape:
            raise ValueError("Hourly input shape does not match mask or hour offsets")
        if mask.dtype != torch.bool or tuple(sorted(set(self.hours))) != self.hours or not {0, 1} <= set(self.hours):
            raise ValueError("Invalid observation mask or hour offsets")
        features = {key: value.float() if value.is_floating_point() else value
                    for key, value in self.features.items()}
        features["x"] = torch.where(mask, values.float(), 0.)
        if not torch.isfinite(features["x"]).all():
            raise ValueError("Non-finite observed hourly input")
        object.__setattr__(self, "features", MappingProxyType(features))

    @classmethod
    def from_batch(cls, batch, hours):
        return cls({key: batch[key] for key in INPUT_FIELDS + OPTIONAL_INPUT_FIELDS if key in batch}, tuple(hours))


@dataclass(frozen=True)
class ImputationOutput:
    point: torch.Tensor                # [B,5,V]
    quantiles: torch.Tensor | None = None  # [B,5,V,Q]
    levels: tuple[float, ...] = ()
    samples: torch.Tensor | None = None    # [B,K,5,V]


class BaseImputer(ABC):
    @abstractmethod
    def predict(self, batch: WindowBatch) -> ImputationOutput:
        """Impute the five interior slots using only the visible hourly observations."""
