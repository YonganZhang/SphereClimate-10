"""Adapters for the frozen common interpolation protocol."""
import torch

from ..interfaces import BaseImputer, ImputationOutput
from ..model import PhysicsAnchorModule


class LinearImputer(BaseImputer):
    def __init__(self, *, clear_sky=False, linear_dni_dhi=True):
        self.clear_sky = clear_sky
        self.linear_dni_dhi = linear_dni_dhi

    def predict(self, batch):
        b = batch.features
        anchor = PhysicsAnchorModule(self.linear_dni_dhi).to(b["x"].device)
        clear, raw = anchor(b["x"], b["x_mask"], b["clear"], b["cosine"],
                            batch.hours.index(0), batch.hours.index(1))
        return ImputationOutput((clear if self.clear_sky else raw)[:, 1:-1])


class SplineImputer(BaseImputer):
    """Natural cubic spline through each channel's observed hourly knots."""
    def predict(self, batch):
        from scipy.interpolate import CubicSpline

        x = batch.features["x"].cpu().numpy()
        mask = batch.features["x_mask"].cpu().numpy()
        hours = torch.tensor(batch.hours).numpy()
        interior = torch.arange(1, 6).numpy() / 6
        output = LinearImputer().predict(batch).point.clone()
        import numpy as np

        for col in range(x.shape[-1]):
            patterns, membership = np.unique(mask[:, :, col], axis=0, return_inverse=True)
            for pattern, good in enumerate(patterns):
                knots = hours[good]
                if len(knots) >= 3 and knots[0] <= 0 and knots[-1] >= 1:
                    rows = np.flatnonzero(membership == pattern)
                    values = x[rows, :, col][:, good]
                    output[rows, :, col] = output.new_tensor(
                        CubicSpline(knots, values, axis=1, bc_type="natural")(interior))
        return ImputationOutput(output)


class SphereMetImputer(BaseImputer):
    def __init__(self, model, flow=None, *, seed=143, sample_count=16):
        self.model = model.eval()
        self.flow = flow.eval() if flow is not None else None
        self.seed = seed
        self.sample_count = sample_count
        self.generator = None

    def reset(self):
        self.generator = None

    def predict(self, batch):
        b = batch.features
        if self.flow is None:
            result = self.model(b)
            samples = None
        else:
            result = self.model(b, flow_context=True)
            if self.generator is None:
                self.generator = torch.Generator(device=b["x"].device).manual_seed(self.seed)
            samples = self.flow.draw(b, result, self.model.anchor, k=self.sample_count,
                                     generator=self.generator)[:, :, 1:-1]
        q = result["quantiles"][:, 1:-1]
        return ImputationOutput(q[..., 4], q, tuple(i / 10 for i in range(1, 10)), samples)


def to_10min_grid(batch):
    """Return a zero-filled regular grid and its observation mask."""
    x,mask=batch.features["x"],batch.features["x_mask"]
    offsets=torch.tensor(batch.hours,device=x.device)
    locations=(offsets-offsets[0])*6
    values=x.new_zeros((len(x), (batch.hours[-1]-batch.hours[0])*6+1, x.shape[-1]))
    known=torch.zeros_like(values,dtype=torch.bool)
    values[:,locations]=x
    known[:,locations]=mask
    return values,known


class ChannelScaler:
    def __init__(self, mean, scale):
        self.mean=mean
        self.scale=scale

    @classmethod
    def fit(cls, values, mask, *, fold):
        if fold!="train":
            raise ValueError("Scaler may only be fitted on the training fold")
        clean=torch.where(mask,values,0.)
        dims=tuple(range(values.ndim-1))
        count=mask.sum(dims).clamp_min(1)
        mean=clean.sum(dims)/count
        centered=torch.where(mask,clean-mean,0.)
        scale=(centered.square().sum(dims)/count).sqrt().clamp_min(1e-3)
        return cls(mean,torch.where(mask.any(dims),scale,1.))

    def transform(self,values,mask):
        return torch.where(mask,(values-self.mean.to(values))/self.scale.to(values),0.)


class ProbabilisticB1(BaseImputer):
    """Empirical train-only B1 residual quantiles stratified by input regime."""
    levels=tuple(i/10 for i in range(1,10))

    def __init__(self, residual_quantiles, residual_paths, *, seed=143, sample_count=16):
        self.residual_quantiles=residual_quantiles
        self.residual_paths=residual_paths
        self.baseline=LinearImputer(clear_sky=True)
        self.seed=seed
        self.sample_count=sample_count
        self.reset()

    def reset(self):
        self.generator=None

    @staticmethod
    def bins(batch,point,j):
        if j<3:
            return (batch.features["cosine"][:,1:-1,None]*4).long().clamp(0,3).squeeze(-1)
        return (point[...,j]/3).long().clamp(0,3)

    @classmethod
    def fit(cls,data,hours,*,fold):
        from ..evaluator import batches
        from ..physics import DAYTIME_COSINE
        from ..interfaces import WindowBatch
        if fold!="train":
            raise ValueError("Prob-B1 may only be fitted on training")
        levels=torch.tensor(cls.levels)
        grouped=[[[] for _ in range(4)] for _ in range(data["x"].shape[-1])]
        adapter=LinearImputer(clear_sky=True)
        paths=[[[] for _ in range(4)] for _ in grouped]
        for part in batches(data,2048,"cpu"):
            windows=WindowBatch.from_batch(part,hours)
            point=adapter.predict(windows).point
            residual=part["y"]-point
            for j in range(residual.shape[-1]):
                good=part["y_mask"][...,j]
                if j<3:
                    good=good & (part["cosine"][:,1:-1]>DAYTIME_COSINE)
                index=cls.bins(windows,point,j)
                for bin_id in range(4):
                    grouped[j][bin_id].append(residual[...,j][good & (index==bin_id)])
                    complete=good.all(1) & (index[:,2]==bin_id)
                    if j<3:
                        complete &= (part["cosine"][:,[0,-1]]>DAYTIME_COSINE).all(1)
                    paths[j][bin_id].append(residual[complete,:,j])
        result=[]
        for bins in grouped:
            bins=[torch.cat(parts) for parts in bins]
            pooled=torch.cat(bins)
            default=torch.quantile(pooled,levels) if len(pooled) else torch.zeros_like(levels)
            result.append(torch.stack([torch.quantile(v,levels) if len(v)>=32 else default for v in bins]))
        banks=[]
        for bins in paths:
            combined=[torch.cat(parts) for parts in bins]
            pooled=torch.cat(combined)
            fallback=pooled if len(pooled) else torch.zeros(1,5)
            banks.append(tuple(v if len(v)>=32 else fallback for v in combined))
        return cls(torch.stack(result),tuple(banks))

    def predict(self,batch):
        from ..physics import project
        point=self.baseline.predict(batch).point
        table=self.residual_quantiles.to(point)
        q=torch.stack([point[...,j,None]+table[j][self.bins(batch,point,j)] for j in range(point.shape[-1])],2)
        b=batch.features
        q=project(q.transpose(-1,-2),b["clear"][:,1:-1,None],b["cosine"][:,1:-1,None]).transpose(-1,-2)
        if self.generator is None:
            self.generator=torch.Generator(device=point.device).manual_seed(self.seed)
        samples=point[:,None].expand(-1,self.sample_count,-1,-1).clone()
        for j,banks in enumerate(self.residual_paths):
            index=self.bins(batch,point,j)[:,2]
            for bin_id, bank in enumerate(banks):
                rows=torch.where(index==bin_id)[0]
                draw=torch.randint(len(bank),(len(rows),self.sample_count),device=point.device,generator=self.generator)
                samples[rows,:,:,j]+=bank.to(point)[draw]
        samples=project(samples,b["clear"][:,None,1:-1],b["cosine"][:,None,1:-1])
        return ImputationOutput(q[...,4],q,self.levels,samples)
