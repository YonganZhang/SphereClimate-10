"""Bounded Arrow streaming for retrospective, two-anchor interpolation."""
import numpy as np
import pyarrow as pa
import torch
from torch.utils.data import IterableDataset, get_worker_info

from .gold import CORE, INPUTS, PRIORS, SPHERE, FEATURE_VIEW_VERSION, gold_manifest, gold_root, iter_arrow_batches
from .lake import Lakehouse, read_json, sha256
from .splits import FOLDS, key

STEP_US = 600_000_000
ANCHORS = np.array([0,6])
OFFSETS = np.arange(7)

def values(batch, names):
    return np.column_stack([batch.column(batch.schema.get_field_index(name)).to_numpy(zero_copy_only=False)
                            for name in names]).astype(np.float32,copy=False)

class GoldWindowDataset(IterableDataset):
    """One-hour windows with observations at both endpoints and five held-out labels."""
    def __init__(self, *, snapshot_id, feature_view_version, split_id, fold,
                 lake=None, batch_rows=4096, rank=0, world_size=1, mode="offline_interpolation"):
        super().__init__()
        if mode!="offline_interpolation":
            raise ValueError("s0001 lacks historical available_at; only offline interpolation is supported")
        if fold not in FOLDS or batch_rows<1 or not 0<=rank<world_size:
            raise ValueError("Invalid fold, batch size or shard settings")
        self.lake=lake or Lakehouse()
        self.root=gold_root(self.lake,snapshot_id)
        manifest=gold_manifest(self.lake,snapshot_id)
        split=read_json(self.root/"splits.json")
        if (manifest["feature_view_version"]!=feature_view_version or feature_view_version!=FEATURE_VIEW_VERSION
                or split["snapshot_id"]!=snapshot_id or split["feature_view_version"]!=feature_view_version
                or split["feature_manifest_sha256"]!=sha256(self.root/"feature_manifest.json")):
            raise ValueError("Snapshot, feature view and split do not match")
        entry=next((row for row in split["splits"].values() if row["split_id"]==split_id),None)
        if entry is None:
            raise ValueError(f"Unknown split ID: {split_id}")
        self.task=entry["task"]
        self.input_columns=INPUTS[self.task]
        self.target_column=CORE[self.task]
        self.batch_rows=batch_rows
        self.rank,self.world_size=rank,world_size
        members=set(entry["folds"][fold])
        groups=sorted({entry["groups"][station] for station in members})
        owned={group for idx,group in enumerate(groups) if idx%world_size==rank}
        self.partitions=[part for part in manifest["partitions"] if key(part) in members and entry["groups"][key(part)] in owned]
        self.groups=entry["groups"]

    def __iter__(self):
        info=get_worker_info()
        parts=self.partitions
        if info:
            groups=sorted({self.groups[key(part)] for part in parts})
            owned=set(groups[info.id::info.num_workers])
            parts=[part for part in parts if self.groups[key(part)] in owned]
        masks=tuple(f"{name}_available" for name in self.input_columns)
        columns=["timestamp_utc",*self.input_columns,*masks,*PRIORS,*SPHERE]
        prior_part=None
        carry=None
        for part,batch in iter_arrow_batches(self.root,parts,columns,self.batch_rows):
            identity=key(part)
            times=batch.column(batch.schema.get_field_index("timestamp_utc")).cast(pa.timestamp("us",tz="UTC")).cast("int64").to_numpy()
            current=(times,values(batch,self.input_columns),values(batch,masks).astype(bool),
                     values(batch,PRIORS),values(batch,SPHERE))
            if identity==prior_part and carry is not None:
                current=tuple(np.concatenate((before,after),axis=0) for before,after in zip(carry,current))
            prior_part=identity
            times,features,available,priors,sphere=current
            starts=np.flatnonzero(times[:max(len(times)-6,0)]%(6*STEP_US)==0)
            for start in starts:
                indexes=start+OFFSETS
                if not np.all(np.diff(times[indexes])==STEP_US):
                    continue
                anchor=start+ANCHORS
                target=indexes[1:-1]
                if not available[anchor,0].all() or not available[target,0].any():
                    continue
                x_mask=available[anchor]
                y_mask=available[target,:1]
                # The zero filler is for tensor arithmetic. The masks retain the original missingness.
                arrays=(np.where(x_mask,features[anchor],0),x_mask,
                        np.where(y_mask,features[target,:1],0),y_mask,
                        priors[indexes],sphere[start].copy())
                yield tuple(torch.from_numpy(array) for array in arrays)
            carry=tuple(array[-6:].copy() for array in current)
