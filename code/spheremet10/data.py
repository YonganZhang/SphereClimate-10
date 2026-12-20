"""Snapshot-pinned 10-minute windows. Only whole-hour observations enter x."""
import hashlib
import json
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import torch

from met10min_lakehouse.audit import solar_cosine
from met10min_lakehouse.gold import gold_manifest, gold_root
from met10min_lakehouse.lake import Lakehouse, read_json, sha256

from .climate import OUT, xyz
from .evaluator import CHANNELS
from met10min_lakehouse.splits import distance, key as station_key, ordered

FEATURES=CHANNELS
STEP=600_000_000_000
TASK_INDEX={"solar":0,"wind":3}

def analytical(times,lat,lon,elevation):
    dt=pd.DatetimeIndex(times.reshape(-1),tz="UTC")-pd.Timedelta(minutes=5)
    cos=solar_cosine(dt,lat,lon).clip(-1,1)
    pressure=np.exp(-elevation/8434.5)
    day=cos>0
    sun=np.rad2deg(np.arcsin(cos.clip(0,1)))
    distance=1+.033*np.cos(2*np.pi*dt.dayofyear.to_numpy()/365)
    air=pressure/(cos.clip(min=.01)+.50572*(sun+6.07995)**-1.6364)
    ghi=np.where(day,1098*distance*cos*np.exp(-.059*pressure/cos.clip(min=.02)),0)
    dni=np.where(day,1361*distance*.7**air**.678,0)
    # DHI uses the GHI reference for kt and its physical projection.
    return cos.reshape(times.shape).astype("float32"),np.stack((ghi,dni,ghi),axis=-1).reshape((*times.shape,3)).astype("float32")

def indexes(time,requested):
    indices=np.searchsorted(time,requested).clip(max=len(time)-1)
    return indices,time[indices]==requested

def station_arrays(values,time,station,hours,task,stride_slots=1,neutral_clear=False):
    if stride_slots not in (1,3,6):
        raise ValueError("stride_slots must be 1, 3 or 6")
    step=STEP*stride_slots
    if not len(time) or (np.diff(time) <= 0).any():
        raise ValueError("Station timestamps must be nonempty, sorted and unique")
    core=TASK_INDEX[task]
    t0=time[(time%(6*step)==0)]
    target=t0[:,None]+np.arange(7)*step
    anchors=t0[:,None]+np.asarray(hours)*6*step
    anchor_i,anchor_exists=indexes(time,anchors)
    target_i,target_exists=indexes(time,target)
    x=values[anchor_i].copy()
    mask=np.isfinite(x)&anchor_exists[...,None]
    y=values[target_i[:,1:-1]].copy()
    outer=[hours.index(h) for h in (-1,0,1,2)]
    ym=np.isfinite(y)&target_exists[:,1:-1,None]&mask[:,outer,:].all(1)[:,None]
    keep=target_exists.all(1)&mask[:,outer,core].all(1)
    x,mask,y,ym,t0,target,anchors=(z[keep] for z in (x,mask,y,ym,t0,target,anchors))
    elevation=float(station.elevation_m) if np.isfinite(station.elevation_m) else 0.
    h=float(station.sensor_height_m) if np.isfinite(station.sensor_height_m) else 0.
    cos,clear=analytical(target,station.lat,station.lon,elevation)
    _,hour_clear=analytical(anchors,station.lat,station.lon,elevation)
    dt=pd.DatetimeIndex(target[:,1:-1].reshape(-1),tz="UTC")
    local=2*np.pi*(dt.hour.to_numpy()/24+dt.minute.to_numpy()/1440+station.lon/360)
    annual=2*np.pi*dt.dayofyear.to_numpy()/365.25
    a=np.broadcast_to(np.arange(1,6)/6,(len(x),5))
    phase=np.stack((cos[:,1:-1],np.diff(cos,axis=1)[:,:5],(cos[:,1:-1]>0).astype(float),a,4*a*(1-a),
                    np.sin(np.pi*a),np.sin(local).reshape(-1,5),np.cos(local).reshape(-1,5),
                    np.sin(2*local).reshape(-1,5),np.cos(2*local).reshape(-1,5),
                    np.sin(annual).reshape(-1,5),np.cos(annual).reshape(-1,5)),-1)
    def constant(row):
        return np.repeat(np.asarray(row,dtype="float32")[None],len(x),axis=0)
    climate=[getattr(station,f"margin_{i}") for i in range(9)]+[station.koppen_entropy]
    neutral = {}
    if neutral_clear:
        _,neutral["neutral_clear"] = analytical(target,station.lat,station.lon,0.)
        _,neutral["neutral_hour_clear"] = analytical(anchors,station.lat,station.lon,0.)
    return {**neutral,"center_utc":t0,"x":np.where(mask,x,0).astype("float32"),"x_mask":mask,
            "y":np.where(ym,y,0).astype("float32"),"y_mask":ym,
            "clear":clear,"cosine":cos,"hour_clear":hour_clear,"phase":phase.astype("float32"),
            "sphere":constant(xyz(station.lat,station.lon)),
            "static":constant([np.log1p(max(elevation,0))/9,np.log1p(max(h,0))/3,
                               float(station.surface=="ocean"),float(station.surface=="coastal")]),
            "climate":constant(climate),"class_id":np.full(len(x),station.koppen_id if station.koppen_id>=0 else 31),
            "elevation":np.full(len(x),elevation,dtype="float32")}

def select_split(splits, parts, task, split_name, cv_fold=None):
    if split_name != "spatial_block_10deg" and cv_fold is not None:
        raise ValueError("cv_fold requires spatial_block_10deg")
    selected = splits["splits"][f"{task}/{split_name}"]
    if cv_fold is None:
        return selected
    if not 0 <= cv_fold < 5:
        raise ValueError("cv_fold must be 0 through 4")
    frozen=splits["splits"].get(f"{task}/{split_name}/fold_{cv_fold}")
    if frozen is not None:
        return frozen
    groups = selected["groups"]
    pool = ordered(set(groups.values()))
    if len(pool) < 5:
        raise ValueError("Spatial five-fold CV requires at least five station groups")
    test = set(pool[cv_fold::5])
    val = set(pool[(cv_fold + 1) % 5::5])
    folds = {"train": [], "validation": [], "test": [], "buffer_excluded": []}
    metadata = {station_key(row): row for row in parts}
    test_rows = [metadata[key] for key in groups if groups[key] in test]
    val_keys = [key for key in groups if groups[key] in val]
    radius = selected["buffer_km"]

    def near(key, others):
        return any(distance(metadata[key], row) < radius for row in others)

    excluded = {groups[key] for key in val_keys if near(key, test_rows)}
    retained_val = [metadata[key] for key in val_keys if groups[key] not in excluded]
    excluded.update(groups[key] for key in groups if groups[key] not in test | val
                    and near(key, test_rows + retained_val))
    for key, group in sorted(groups.items()):
        fold = ("buffer_excluded" if group in excluded else "test" if group in test
                else "validation" if group in val else "train")
        folds[fold].append(key)
    if any(not folds[fold] for fold in ("train", "validation", "test")):
        raise ValueError(f"Spatial CV fold {cv_fold} has empty support after buffer exclusions")
    identity = dict(parent=selected["split_id"], protocol="spatial-cv5-v1", index=cv_fold, folds=folds)
    return dict(folds=folds, split_id=hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest())


def blind_station_ids(splits):
    """Metadata only. Protections include co-located cross-network entities."""
    return set().union(*(splits["splits"][track]["folds"]["test"] for track in
                         ("solar/leave_one_source_out/bsrn","wind/leave_one_source_out/jma")))


def prepare(task,fold,hours,rng,cap=None,*,snapshot_id="s0001",split_name="spatial_block_10deg",
            cv_fold=None,lake=None,station_sidecar=None,stride_slots=1,dev_only=False,protected_fit=False,neutral_clear=False,
            split_document=None,station_only=None):
    lake=Lakehouse() if lake is None else lake
    snapshot=snapshot_id
    manifest=gold_manifest(lake,snapshot)
    root=gold_root(lake,snapshot)
    splits=split_document if split_document is not None else read_json(root/"splits.json")
    if splits["feature_manifest_sha256"]!=sha256(root/"feature_manifest.json"):
        raise ValueError("Split not pinned to Gold feature manifest")
    selected=select_split(splits,manifest["partitions"],task,split_name,cv_fold)
    members=set(selected["folds"][fold])
    split_id=selected["split_id"]
    if dev_only:
        if fold not in ("train","validation") or split_name!="spatial_block_10deg" or (snapshot == "s0001" and cv_fold is not None):
            raise ValueError("v2 development permits spatial train and validation only")
        if snapshot == "s0001":
            excluded=blind_station_ids(splits)
            networks=("bsrn","jma")
            members={key for key in members if key not in excluded and key.split("/",1)[0] not in networks}
            provenance=dict(parent=split_id, policy="zero-touch-v2", excluded=sorted(excluded),
                            networks=list(networks))
        else:
            if not splits.get("sealed_station_keys"):
                raise ValueError("Protected development requires a sealed station inventory")
            excluded=set(splits["sealed_station_keys"])
            networks=("bsrn","jma","ndbc")
            if members & excluded or any(key.split("/",1)[0] in networks for key in members):
                raise ValueError("Protected development contains sealed stations")
            provenance=dict(parent=split_id, policy="zero-touch-s0002", excluded=sorted(excluded),
                            networks=list(networks))
        split_id=hashlib.sha256(json.dumps(provenance,sort_keys=True).encode()).hexdigest()
    if protected_fit and snapshot == "s0002":
        allowed = {"solar": {"leave_one_source_out/bsrn"},
                   "wind": {"leave_one_source_out/jma", "leave_one_source_out/ndbc"}}
        sealed = set(splits["sealed_station_keys"])
        networks = set(splits["sealed_sources"])
        if (fold not in ("train", "validation") or split_name not in allowed[task]
                or networks != {"bsrn", "jma", "ndbc"} or not sealed
                or members & sealed or any(key.split("/", 1)[0] in networks for key in members)):
            raise ValueError("Protected s0002 fit attempted to access an inadmissible fold")
    elif protected_fit:
        if fold not in ("train","validation") or split_name != (
                "leave_one_source_out/bsrn" if task=="solar" else "leave_one_source_out/jma"):
            raise ValueError("Protected LOSO fit allows its designated train/validation fold only")
        members.difference_update(blind_station_ids(splits))
        members={key for key in members if key.split("/",1)[0] not in ("bsrn","jma")}
    if station_sidecar is None:
        name = f"station_koppen_{snapshot}.parquet"
        station_sidecar = OUT/name if snapshot == "s0001" else lake.path(snapshot)/name
    stations=pd.read_parquet(station_sidecar)
    sidecar={(r.source,r.station_id):r for r in stations.itertuples()}
    silver={(p["source"],p["station_id"]):p for p in lake.manifest(snapshot)["partitions"]}
    parts=[]
    tokens=set()
    for part in manifest["partitions"]:
        key=part["source"],part["station_id"]
        if "/".join(key) not in members:
            continue
        gold_path=root/part["path"]
        silver_entry=silver[key]
        silver_path=lake.path(snapshot)/silver_entry["path"]
        if sha256(gold_path)!=part["sha256"] or sha256(silver_path)!=silver_entry["sha256"]:
            raise ValueError(f"Partition checksum mismatch at {key}")
        gol=pq.ParquetFile(gold_path).read(columns=["timestamp_utc","wind_u_ms","wind_v_ms"]).to_pandas()
        obs=pq.ParquetFile(silver_path).read(
            columns=["timestamp_utc",*[v for v in FEATURES if v not in {"wind_u_ms","wind_v_ms"}]]).to_pandas()
        if not obs.timestamp_utc.equals(gol.timestamp_utc):
            raise ValueError("Gold and Silver timestamps differ")
        obs[["wind_u_ms","wind_v_ms"]]=gol[["wind_u_ms","wind_v_ms"]]
        station=sidecar[key]
        packed=station_arrays(obs.loc[:,FEATURES].to_numpy(dtype="float32"),
                              pd.DatetimeIndex(obs.timestamp_utc).asi8,station,hours,task,stride_slots,neutral_clear)
        token=int.from_bytes(hashlib.sha256(json.dumps(key, ensure_ascii=False).encode()).digest()[:8],
                             "little", signed=True)
        if token in tokens:
            raise ValueError("Station identity collision")
        tokens.add(token)
        centers=packed.pop("center_utc")
        packed["window_id"]=np.column_stack((np.full(len(centers),token,dtype=np.int64),centers))
        if cap:
            selected_i=np.sort(rng.choice(len(packed["x"]),min(len(packed["x"]),cap),replace=False))
            packed={name:array[selected_i] for name,array in packed.items()}
        parts.append(packed)
    if not parts or not any(len(part["x"]) for part in parts):
        raise ValueError(f"No windows in {task}/{split_name}/{fold}")
    return {name:torch.from_numpy(np.concatenate([part[name] for part in parts])) for name in parts[0]},split_id


def add_split_args(parser):
    parser.add_argument("--snapshot-id", default="s0001")
    parser.add_argument("--split-name", default="spatial_block_10deg",
                        help="spatial_block_10deg or leave_one_source_out/<source>")
    parser.add_argument("--cv-fold", type=int, choices=range(5))
    parser.add_argument("--station-sidecar")
    parser.add_argument("--eval-fold", choices=("validation", "test"), default="validation")


def split_kwargs(args):
    return {key:getattr(args,key) for key in ("snapshot_id","split_name","cv_fold","station_sidecar")}
