"""Mask-safe thermodynamic inputs and synchronous upwind neighbor features."""
import numpy as np
import torch
from torch import nn


def thermodynamics(batch, hours, stride):
    x, mask = batch["x"], batch["x_mask"]
    right = hours.index(1)
    left = hours.index(0)
    temp = x[:, left, 6].clamp(-80, 65)
    humidity = x[:, left, 7].clamp(1, 100) / 100
    gamma = 17.625 * temp / (243.04 + temp) + humidity.log()
    dewpoint = 243.04 * gamma / (17.625 - gamma)
    wet = mask[:, left, 6] & mask[:, left, 7]
    depression = torch.where(wet, (temp - dewpoint) / 20, 0.)
    vapor = torch.where(wet, 6.1094 * gamma.exp() / 25, 0.)
    pressure = torch.zeros_like(temp)
    if -2 in hours and stride == 1:
        start = hours.index(-2)
        pressure = torch.where(mask[:, start, 8] & mask[:, right, 8],
                               (x[:, right, 8] - x[:, start, 8]) / 5, 0.)
    clear = batch["hour_clear"][..., 0]
    kt_mask = mask[..., 0] & (clear > 25)
    kt = torch.where(kt_mask, (x[..., 0] / clear.clamp_min(25)).clamp(0, 2), 0.)
    ramp = torch.where(kt_mask[:, left] & kt_mask[:, right], (kt[:, left] - kt[:, right]).abs(), 0.)
    return torch.stack((depression, vapor, pressure, ramp, kt.amax(1), batch["static"][:, 1]), -1)


class SynopticFuse(nn.Module):
    def __init__(self, width):
        super().__init__()
        self.encode = nn.Sequential(nn.Linear(23 + width, width), nn.SiLU(), nn.Linear(width, width))
        self.score = nn.Linear(width, 1)

    def forward(self, values, mask, mesh_context):
        merged=torch.cat((values[..., :23],mesh_context),dim=-1)
        h=self.encode(torch.where(mask[...,None],merged,0.))
        logits = self.score(h).squeeze(-1).masked_fill(~mask, -1e4)
        weight = logits.softmax(1) * mask
        return (h * weight[..., None]).sum(1)


def attach_neighbors(data, reference, hours):
    """Only synchronous public anchor inputs from development training stations."""
    dims = 26
    ids = data["window_id"].numpy()
    ref_ids = reference["window_id"].numpy()
    values = np.zeros((len(ids), 4, dims), dtype=np.float32)
    valid = np.zeros((len(ids), 4), dtype=bool)
    x, mask = reference["x"].numpy(), reference["x_mask"].numpy()
    cuts = [hours.index(i) for i in (-1, 0, 1, 2)]
    ref_sphere = reference["sphere"].numpy()
    sphere = data["sphere"].numpy()
    scales = np.array([500, 500, 200, 10, 10, 10, 30, 100, 30], dtype=np.float32)
    ref_groups = {key: np.flatnonzero(ref_ids[:, 0] == key) for key in np.unique(ref_ids[:, 0])}
    for key in np.unique(ids[:, 0]):
        rows = np.flatnonzero(ids[:, 0] == key)
        target = sphere[rows[0]]
        features, available, scores = [], [], []
        for candidate, ref_rows in ref_groups.items():
            if candidate == key:
                continue
            neighbor = ref_sphere[ref_rows[0]]
            angle = np.arccos(np.clip(target @ neighbor, -1, 1))
            dist = angle * 6371
            if not 1e-6 < dist <= 1500:
                continue
            pos = np.searchsorted(ref_ids[ref_rows, 1], ids[rows, 1]).clip(max=len(ref_rows)-1)
            match = ref_rows[pos]
            obs = x[match][:, cuts].copy()
            observed = mask[match][:, cuts]
            present = (ref_ids[match, 1] == ids[rows, 1]) & observed.any((1, 2))
            obs[..., 8] -= 1013.25
            norm = np.where(observed, obs / scales, 0.)
            mean = norm.sum(1) / observed.sum(1).clip(min=1)
            delta = np.where(observed[:, 0] & observed[:, -1], norm[:, -1] - norm[:, 0], 0.)
            east = np.array([-neighbor[1], neighbor[0], 0.])
            east = east / np.linalg.norm(east) if np.linalg.norm(east)>1e-8 else np.array([0.,1.,0.])
            north = np.cross(neighbor, east)
            bearing = (target - (neighbor @ target) * neighbor) / np.sin(angle)
            e, n = east @ bearing, north @ bearing
            adv = (mean[:, 4] * e + mean[:, 5] * n) * 10
            lag = (dist / (np.maximum(adv, 1) * 3.6)).clip(max=168)
            edge = np.column_stack((np.full(len(rows), dist/1500), np.full(len(rows), e),
                                    np.full(len(rows), n), adv/20, lag/168))
            features.append(np.column_stack((mean, delta, edge, np.broadcast_to(neighbor,(len(rows),3)))))
            available.append(present)
            scores.append(np.where(present, dist / (1 + np.maximum(adv,0)/10), np.inf))
        if scores:
            best = np.argsort(np.stack(scores,1),axis=1,kind="stable")[:, :4]
            ii = np.arange(len(rows))[:, None]
            ok = np.stack(available,1)[ii,best]
            values[rows,:best.shape[1]] = np.where(ok[...,None],np.stack(features,1)[ii,best],0.)
            valid[rows,:best.shape[1]] = ok
    return dict(data, neighbors=torch.from_numpy(values), neighbor_mask=torch.from_numpy(valid))
