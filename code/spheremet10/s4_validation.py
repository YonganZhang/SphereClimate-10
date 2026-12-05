"""Protected observed-weather technical and renewable-energy proxy validation."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import torch

from met10min_lakehouse.lake import Lakehouse, sha256, write_json
from .adapters import LinearImputer, SphereMetImputer
from .data import prepare
from .evaluator import Evaluator, EvalIdentity, support
from .final_model import FinalFlow, FinalPoint
from .model import ModelConfig, SphereMet10
from .daily_forecast_10min import commit_id

HOME=Path(__file__).resolve().parent
RUN=HOME/"runs_s4_release"
FAIR=HOME/"runs_fair_text"
ASOF=HOME/"runs/v1-text-modal-s0002/station_numeric_asof.parquet"
SEASON={12:"DJF",1:"DJF",2:"DJF",3:"MAM",4:"MAM",5:"MAM",6:"JJA",7:"JJA",8:"JJA",
        9:"SON",10:"SON",11:"SON"}
CHANNELS={0:"ghi_wm2",1:"dni_wm2",2:"dhi_wm2",3:"wind_speed_ms",4:"wind_u_ms",5:"wind_v_ms",
          6:"temp_c",7:"rh_pct",8:"pressure_hpa"}


def token(source,station):
    return int.from_bytes(hashlib.sha256(json.dumps((source,station),ensure_ascii=False).encode()).digest()[:8],
                          "little",signed=True)


def power(task,values,height):
    if task=="solar":
        radiation=np.maximum(values[...,0],0)
        cell=values[...,6]+.03125*radiation
        return np.clip(radiation/1000*(1-.004*(cell-25)),0,1)
    v=values[...,3]*(100/np.maximum(height,1))**.14
    return np.where((v<3)|(v>=25),0,np.clip((v**3-3**3)/(12**3-3**3),0,1))


class Watch:
    def __init__(self, task,hours,heights):
        self.task,self.hours,self.heights=task,hours,heights
        self.days=[]
        self.circular={}

    def __call__(self,b,outputs,offset):
        x=b["x"][:,self.hours.index(0),None]
        y=torch.cat((x,b["y"]),dim=1)
        anchor_mask=b["x_mask"][:,self.hours.index(0),None]
        mask=torch.cat((anchor_mask,b["y_mask"]),dim=1)
        ids=b["window_id"].cpu().numpy()
        heights=np.asarray([self.heights.get(i,np.nan) for i in ids[:,0]])[:,None,None]
        features=(0,6) if self.task=="solar" else (3,)
        valid=mask[...,list(features)].all(-1).cpu().numpy()
        if self.task=="wind":
            valid &= np.isfinite(heights[:,0])
        observed=power(self.task,y[:,None].cpu().numpy(),heights[...,:1])[:,0]
        times=ids[:,1,None]+np.arange(6)*600_000_000_000
        frame={"site":np.broadcast_to(ids[:,:1],valid.shape)[valid],"time":times[valid],"truth":observed[valid]}
        for name,out in outputs.items():
            mids=out.samples if out.samples is not None else out.point[:,None].expand(-1,16,-1,-1)
            complete=torch.cat((x[:,None].expand(-1,16,-1,-1),mids),dim=2)
            predicted=power(self.task,complete.cpu().numpy(),heights)
            for member in range(16):
                frame[f"{name}:{member}"]=predicted[:,member][valid]
            if self.task=="wind":
                a,bv=b["y"][...,4],b["y"][...,5]
                p,q=out.point[...,4],out.point[...,5]
                keep=b["y_mask"][...,4]&b["y_mask"][...,5]&((a*a+bv*bv)>.01)
                delta=torch.rad2deg(torch.atan2(-p,-q)-torch.atan2(-a,-bv))
                err=((delta+180)%360-180)[keep].cpu().numpy()
                self.circular.setdefault(name,[]).append(err)
        if len(frame["site"]):
            self.days.append(pd.DataFrame(frame))

    def report_energy(self):
        if not self.days:
            return {}
        table=pd.concat(self.days,ignore_index=True).sort_values(["site","time"])
        # Each ten-minute value ends its interval; UTC midnight belongs to the prior day.
        day=pd.to_datetime(table.time-1,unit="ns",utc=True).dt.floor("D")
        table["day"]=day
        keys=["site","day"]
        outputs=[k for k in table.columns if k not in (*keys,"time")]
        size=table.groupby(keys).time.nunique()
        sums=table.groupby(keys)[outputs].sum().div(6)
        good=size.eq(144)
        daily=sums.loc[good].reset_index()
        table=table.merge(daily[keys],on=keys,how="inner")
        truth_diff=table.groupby(keys).truth.diff().abs()
        reserve={}
        for method in ("B0","Final"):
            cols=[f"{method}:{i}" for i in range(16)]
            diffs=table.groupby(keys)[cols].diff().abs()
            estimate=np.quantile(diffs.dropna().to_numpy().ravel(),.95) if diffs.notna().any().any() else None
            actual=float(truth_diff.quantile(.95)) if truth_diff.notna().any() else None
            reserve[method]=dict(observed_p95=actual,predicted_p95=None if estimate is None else float(estimate),
                                 difference=None if actual is None else float(estimate-actual))
        daily["season"]=daily.day.dt.month.map(SEASON)
        sums={}
        for season,rows in daily.groupby("season"):
            seasonal=rows.groupby("site")[outputs].sum()
            sums[season]=dict(days=len(rows),stations=len(seasonal),methods={})
            for name in ("B0","Final"):
                cols=[f"{name}:{i}" for i in range(16)]
                methods={}
                for label,frame in (("daily",rows),("season_sample",seasonal)):
                    ensemble=frame[cols].to_numpy()
                    truth=frame.truth.to_numpy()
                    median=np.median(ensemble,axis=1)
                    q05,q95=np.quantile(ensemble,[.05,.95],axis=1)
                    error=median-truth
                    methods[label]=dict(count=len(truth),
                       signed_error_q25_q50_q75=np.quantile(error,[.25,.5,.75]).tolist(),
                       abs_error_q90_q95_q99=np.quantile(abs(error),[.90,.95,.99]).tolist(),
                       picp90=float(((truth>=q05)&(truth<=q95)).mean()),
                       actual_total=float(truth.sum()),median_total=float(median.sum()))
                sums[season]["methods"][name]=methods
        return dict(seasons=sums,complete_days=len(daily),reserve=reserve,unit="kWh/kW nameplate proxy",
                    scope="only fully matched UTC days; seasonal sampled totals, not annual sums",
                    path_coupling="same member index across independently sampled hourly windows")

    def direction(self):
        results={}
        for name,parts in self.circular.items():
            values=np.concatenate(parts)
            results[name]=dict(targets=len(values),mae=float(np.abs(values).mean()),
                              rmse=float(np.square(values).mean()**.5))
        return results


def screened(data,task,metadata):
    audit=pd.read_parquet(Lakehouse().root/"audit/s0002/quarantine.parquet")
    audit=audit[audit.layer<3]
    members={token(r.source,r.station_id):(r.source,r.station_id) for r in metadata.itertuples()}
    ids=data["window_id"].numpy()
    mask=data["y_mask"].clone()
    times=ids[:,1,None]+np.arange(1,6)*600_000_000_000
    normalized=0
    by_key={key:g for key,g in audit.groupby(["source","station_id"])}
    for station in np.unique(ids[:,0]):
        subset=by_key.get(members[station])
        if subset is None:
            continue
        pos=np.flatnonzero(ids[:,0]==station)
        for row in subset.itertuples():
            indices=[k for k,name in CHANNELS.items() if name==row.variable]
            if row.variable in ("wind_dir_deg","wind_speed_ms"):
                indices.extend((4,5))
            if not indices:
                continue
            affected=(times[pos]>=row.start_utc.value)&(times[pos]<=row.end_utc.value)
            normalized+=int(affected.sum())
            for j in indices:
                mask[pos,:,j]&=~torch.from_numpy(affected)
    return dict(data,y_mask=mask),normalized


def main(task,device):
    torch.set_num_threads(1)
    metadata=pd.read_parquet(ASOF)
    heights={token(r.source,r.station_id):float(r.sensor_height_m) for r in metadata.itertuples()}
    path=FAIR/f"{task}_3.pt"
    fit_record=json.loads(path.with_suffix(".json").read_text())
    if sha256(path)!=fit_record["checkpoint_sha256"]:
        raise ValueError("Frozen Numeric-Geo weight mismatch")
    weights=torch.load(path,map_location="cpu",weights_only=True)
    defaults=ModelConfig.__dataclass_fields__
    cfg=ModelConfig(**{key:value for key,value in weights["config"].items() if key in defaults})
    model=FinalPoint(SphereMet10(cfg),task=="solar").to(device)
    flow=FinalFlow(cfg.width).to(device)
    model.load_state_dict(weights["model"])
    flow.load_state_dict(weights["flow"])
    # Entire admitted station-validation series; no per-station window truncation.
    data,split=prepare(task,"validation",cfg.hours,np.random.default_rng(42),snapshot_id="s0002",
                       cv_fold={"solar":4,"wind":0}[task],dev_only=True,station_sidecar=ASOF)
    if split!=fit_record["fingerprint"]["split_id"]:
        raise ValueError("Protected panel hash mismatch")
    observer=Watch(task,cfg.hours,heights)
    methods={"B0":LinearImputer(),"Final":SphereMetImputer(model,flow)}
    channels=(0,1,2) if task=="solar" else (3,4,5,6,7,8)
    evaluator=Evaluator(cfg.hours,task,device,384)
    normal,support_ids=evaluator.evaluate(data,methods,channels,details=False,observer=observer)
    clean,skipped=screened(data,task,metadata)
    audit,support_clean=evaluator.evaluate(clean,methods,channels,details=False)
    config=dict(snapshot_id="s0002",checkpoint_sha256=sha256(path),site_count=len(data["window_id"][:,0].unique()),
                windows=len(data["x"]),qs_removed_events=skipped,
                mask="Layer 1–2 audit suspect interior labels only; unchanged anchors")
    fingerprint=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()
    evaluator.write_receipt(RUN/f"{task}_validation_fp32.json",
        EvalIdentity(commit_id(),"s0002",split,fingerprint,sha256(path)),normal,support_ids,config=config)
    write_json(RUN/f"{task}_analysis.json",dict(task=task,energy=observer.report_energy(),direction=observer.direction(),
              qc_screened=audit,qc_support=support_clean,config=config))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("task",choices=("solar","wind"))
    p.add_argument("--device",default="cuda")
    args=p.parse_args()
    main(args.task,args.device)
