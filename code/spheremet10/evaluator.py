"""Canonical FP32 metrics and immutable support identities."""
import hashlib
import json
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch

from .interfaces import WindowBatch
from .physics import DAYTIME_COSINE, PROJECTION_VERSION

METRIC_VERSION = "m3.9-fp32-v1"
CHANNELS = ("ghi_wm2", "dni_wm2", "dhi_wm2", "wind_speed_ms", "wind_u_ms",
            "wind_v_ms", "temp_c", "rh_pct", "pressure_hpa")
UNITS = ("W/m²",) * 3 + ("m/s",) * 3 + ("°C", "%", "hPa")


@contextmanager
def fp32(device):
    previous = torch.get_float32_matmul_precision()
    try:
        torch.set_float32_matmul_precision("highest")
        with torch.autocast(torch.device(device).type, enabled=False):
            yield
    finally:
        torch.set_float32_matmul_precision(previous)


def energy_score(samples, truth):
    """Fair ensemble Energy Score, with deterministic distance for K=1."""
    with fp32(samples.device):
        samples, truth = samples.float(), truth.float()
        k = samples.shape[1]
        if k == 0:
            raise ValueError("Energy Score requires at least one trajectory")
        error = torch.linalg.vector_norm(samples - truth[:, None], dim=-1).mean(1)
        if k == 1:
            return error
        i, j = torch.triu_indices(k, k, 1, device=samples.device)
        distance = torch.linalg.vector_norm(samples[:, i] - samples[:, j], dim=-1)
        return error - distance.sum(1) / (k * (k - 1))


def ensemble_crps(samples, truth, *, fair=True):
    samples, truth = samples.float(), truth.float()
    k = samples.shape[1]
    weights = 2 * torch.arange(1, k + 1, device=samples.device) - k - 1
    pair = (samples.sort(dim=1).values * weights[None, :, None]).sum(dim=1)
    return (samples - truth[:, None]).abs().mean(1) - pair / max(1, k * (k - 1) if fair else k * k)


def batches(data, size, device, indices=None):
    order = torch.arange(len(data["x"])) if indices is None else indices
    for index in order.split(size):
        yield {name: values[index].to(device) for name, values in data.items()}


def support(batch, hours, task, channel):
    left, right = hours.index(0), hours.index(1)
    ends = batch["x"][:, [left, right], channel].float()
    truth = torch.cat((ends[:, :1], batch["y"][..., channel].float(), ends[:, 1:]), 1)
    mask = batch["x_mask"][:, [left, right], channel]
    valid = torch.cat((mask[:, :1], batch["y_mask"][..., channel], mask[:, 1:]), 1)
    if channel < 3:
        valid &= batch["cosine"] > DAYTIME_COSINE
    return torch.where(valid, truth, 0.), valid


def _summary(parts, *, quantiles=False):
    values = np.concatenate(parts) if parts else np.array([])
    if not len(values):
        return {"q95": None, "q99": None} if quantiles else None
    if quantiles:
        return dict(zip(("q95", "q99"), map(float, np.quantile(values, (.95, .99)))))
    return float(values.mean())


class ChannelMetrics:
    def __init__(self, details=True):
        self.parts = {}
        self.details = details

    def add(self, truth, valid, point, *, quantiles=None, levels=(), samples=None):
        def collect(name, values):
            self.parts.setdefault(name, []).append(values.detach().cpu().numpy())

        error = point - truth
        mid = valid[:, 1:-1]
        if not torch.isfinite(error[:, 1:-1][mid]).all():
            raise ValueError("Non-finite point prediction on scoring support")
        collect("mae", error[:, 1:-1][mid].abs())
        collect("mse", error[:, 1:-1][mid].square())
        if not self.details:
            return
        adjacent = valid[:, :-1] & valid[:, 1:]
        full = adjacent.all(1)
        actual = truth.diff(dim=1)
        predicted = point.diff(dim=1)
        ramp_error = (predicted - actual).abs()[adjacent]
        collect("ramp_mae", ramp_error)
        collect("observed", actual[adjacent].abs())
        collect("point_ramp", predicted[adjacent].abs())
        collect("point_energy", energy_score(predicted[full, None], actual[full]))
        if quantiles is None:
            collect("crps", error[:, 1:-1][mid].abs())
        else:
            q = quantiles[mid]
            if not torch.isfinite(q).all() or (q.diff(dim=-1) < 0).any():
                raise ValueError("Invalid or crossing quantiles on scoring support")
            delta = truth[:, 1:-1][mid][:, None] - q
            delta = torch.cat((delta[:, :1], delta, delta[:, -1:]), 1)
            tau = q.new_tensor((0., *levels, 1.))
            collect("crps", 2 * torch.trapezoid(torch.maximum(tau * delta, (tau - 1) * delta), tau))
        if samples is not None:
            if not torch.isfinite(samples[:, :, 1:-1].transpose(1, 2)[mid]).all():
                raise ValueError("Non-finite trajectory on scoring support")
            ramps = samples.diff(dim=2)
            collect("flow", ramps.abs().transpose(1, 2)[adjacent].reshape(-1))
            collect("flow_error", (ramps - actual[:, None]).abs().transpose(1, 2)[adjacent].reshape(-1))
            collect("flow_crps", ensemble_crps(samples, truth)[:, 1:-1][mid])
            collect("ramp_crps", ensemble_crps(ramps, actual)[adjacent])
            collect("energy", energy_score(ramps[full], actual[full]))
            collect("variogram", variogram_score(ramps[full], actual[full]))

    def result(self):
        def mean(key):
            return _summary(self.parts.get(key, []))

        def count(key):
            return sum(map(len, self.parts.get(key, [])))

        mse = mean("mse")
        result = dict(targets=count("mae"), mae=mean("mae"), rmse=None if mse is None else mse ** .5)
        if self.details:
            result.update(ramps=count("ramp_mae"), ramp_mae=mean("ramp_mae"), crps=mean("crps"),
                          point_energy=mean("point_energy"), energy_windows=count("point_energy"))
            for key in ("ramp_mae", "observed", "point_ramp", "flow", "flow_error"):
                q = _summary(self.parts.get(key, []), quantiles=True)
                if key == "ramp_mae":
                    result.update(q)
                else:
                    result[key] = q
            result.update({key: mean(key) for key in ("flow_crps", "ramp_crps", "energy", "variogram")})
        if not result["targets"]:
            result["reason"] = "no_valid_targets"
        return result


@dataclass(frozen=True)
class EvalIdentity:
    git_commit: str
    snapshot_id: str
    split_id: str
    config_hash: str
    checkpoint_sha256: str | None = None


class Evaluator:
    def __init__(self, hours, task, device="cpu", batch_size=256):
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        self.hours = tuple(hours)
        self.task = task
        self.device = device
        self.batch_size = batch_size

    @torch.inference_mode()
    def evaluate(self, data, imputers, channels, *, details=True, expected_support=None, observer=None):
        if "window_id" not in data:
            raise ValueError("Stable window_id is required")
        channels = tuple(channels)
        if not imputers or not channels or len(set(channels)) != len(channels) or not all(
                0 <= channel < len(CHANNELS) for channel in channels):
            raise ValueError("Evaluation requires imputers and distinct canonical channels")
        ids = data["window_id"].cpu().numpy()
        if ids.shape != (len(data["x"]), 2) or len(np.unique(ids, axis=0)) != len(ids):
            raise ValueError("Window identities are malformed or duplicated")
        accum = {name: {i: ChannelMetrics(details) for i in channels} for name in imputers}
        keys = {i: {k: [] for k in ("points", "ramps", "trajectories")} for i in channels}
        for imputer in imputers.values():
            if hasattr(imputer, "reset"):
                imputer.reset()
        if not len(ids):
            raise ValueError("Evaluation fold has no windows")
        offset = 0
        with fp32(self.device):
            for batch in batches(data, self.batch_size, self.device):
                inputs = WindowBatch.from_batch(batch, self.hours)
                outputs = {name: imputer.predict(inputs) for name, imputer in imputers.items()}
                for out in outputs.values():
                    shape = batch["y"].shape
                    if out.point.shape != shape or out.point.dtype != torch.float32:
                        raise ValueError("Point prediction must match the FP32 window shape")
                    if out.quantiles is not None and (out.quantiles.dtype != torch.float32 or out.quantiles.shape != (*shape, len(out.levels))
                            or not out.levels or tuple(sorted(set(out.levels))) != out.levels
                            or not 0 < out.levels[0] <= out.levels[-1] < 1):
                        raise ValueError("Invalid quantile shape or levels")
                    if out.samples is not None and (out.samples.dtype != torch.float32 or out.samples.ndim != 4
                            or out.samples.shape[0] != shape[0] or out.samples.shape[2:] != shape[1:]
                            or out.samples.shape[1] == 0):
                        raise ValueError("Invalid trajectory shape")
                if observer is not None:
                    observer(batch, outputs, offset)
                offset += len(inputs.features["x"])
                for channel in channels:
                    truth, valid = support(batch, self.hours, self.task, channel)
                    if not torch.isfinite(truth[valid]).all():
                        raise ValueError("Non-finite target on scoring support")
                    adjacent = valid[:, :-1] & valid[:, 1:]
                    for key, mask in zip(keys[channel], (valid[:, 1:-1], adjacent, adjacent.all(1)[:, None])):
                        row, slot = mask.nonzero(as_tuple=True)
                        keys[channel][key].append(torch.cat((batch["window_id"][row], slot[:, None]), 1).cpu().numpy())
                    for name, out in outputs.items():
                        point = torch.cat((truth[:, :1], out.point[..., channel], truth[:, -1:]), 1)
                        q = None if out.quantiles is None else out.quantiles[..., channel, :].float()
                        samples = None
                        if out.samples is not None:
                            mid = out.samples[..., channel].float()
                            ends = truth[:, None, [0, 6]].expand(-1, mid.shape[1], -1)
                            samples = torch.cat((ends[..., :1], mid, ends[..., 1:]), dim=-1)
                        accum[name][channel].add(truth, valid, point, quantiles=q, levels=out.levels, samples=samples)
        support_ids = {}
        for channel, groups in keys.items():
            support_ids[str(channel)] = {}
            for key, parts in groups.items():
                values = np.concatenate(parts)
                ordered = values[np.lexsort((values[:, 2], values[:, 1], values[:, 0]))]
                digest = hashlib.sha256(ordered.astype("<i8").tobytes()).hexdigest()
                support_ids[str(channel)][key] = {"count": len(values), "sha256": digest}
        if expected_support is not None and expected_support != support_ids:
            raise ValueError("Scoring support differs from reference")
        return {name: {str(i): met.result() for i, met in metrics.items()}
                for name, metrics in accum.items()}, support_ids

    def write_receipt(self, path, identity, metrics, support_ids, *, config=None):
        from dataclasses import asdict

        payload = dict(schema_version=1, metric_version=METRIC_VERSION, physics_version=PROJECTION_VERSION,
                       **asdict(identity), task=self.task, hours=self.hours, dtype="float32",
                       device=str(self.device), torch_version=str(torch.__version__),
                       batch_size=self.batch_size,
                       score_definitions=dict(energy="fair_off_diagonal_k_times_k_minus_1",
                                              flow_crps="fair_empirical",
                                              crps="point_mass_or_quantile_trapezoid_constant_tails"),
                       config=config, support=support_ids, metrics=metrics,
                       channels={key: dict(name=CHANNELS[int(key)], unit=UNITS[int(key)])
                                 for key in support_ids})
        target = Path(path)
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")
        temporary.replace(target)


def variogram_score(samples, truth, p=.5):
    """Average pairwise variogram score over trajectory coordinates."""
    with fp32(samples.device):
        samples,truth=samples.float(),truth.float()
        i,j=torch.triu_indices(truth.shape[-1],truth.shape[-1],1,device=truth.device)
        # Smooth only the gradient at zero, retaining an exact zero value.
        def increment(a):
            absolute=a.abs()
            safe=absolute.clamp_min(1e-8).pow(p)
            return torch.where(absolute>0,safe,0.)
        predicted=increment(samples[...,i]-samples[...,j]).mean(1)
        observed=increment(truth[...,i]-truth[...,j])
        return (predicted-observed).square().mean(-1)
