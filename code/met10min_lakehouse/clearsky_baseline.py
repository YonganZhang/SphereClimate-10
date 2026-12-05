"""Compare paired clear-sky-index and raw linear interpolation on complete station days."""
from collections import defaultdict
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd

from .gold import gold_manifest, gold_root, iter_arrow_batches
from .lake import Lakehouse, sync_directory

COLS=["timestamp_utc","ghi_wm2","cos_zenith","ghi_clear_wm2"]

def days(root, parts):
    tail=pd.DataFrame()
    previous=None
    for part,batch in iter_arrow_batches(root,parts,COLS,4096):
        identity=part["source"],part["station_id"]
        if identity!=previous and not tail.empty:
            yield previous[0],tail
            tail=pd.DataFrame()
        previous=identity
        frame=pd.concat([tail,batch.to_pandas()],ignore_index=True) if not tail.empty else batch.to_pandas()
        # Mean local solar date. Keep actual UTC labels for the hourly-anchor rule.
        local=(frame.timestamp_utc+pd.Timedelta(seconds=part["lon"]*240)).dt.floor("D")
        last=local.iloc[-1]
        for _,day in frame.loc[local.lt(last)].groupby(local,sort=False):
            yield identity[0],day
        tail=frame.loc[local.eq(last)]
    if not tail.empty:
        yield previous[0],tail

def scores(day):
    times=pd.DatetimeIndex(day.timestamp_utc)
    ghi=day.ghi_wm2.to_numpy()
    if len(day)!=144 or not np.all(np.diff(times.asi8)==600_000_000_000) or not np.isfinite(ghi).all():
        return None
    clear=day.ghi_clear_wm2.to_numpy()
    daylit=(day.cos_zenith.to_numpy()>.05) & (clear>0)
    starts=np.flatnonzero((times.minute==0) & (np.arange(len(day))+6<len(day)))
    indexes=starts[:,None]+np.arange(7)
    keep=daylit[indexes].all(axis=1)
    indexes=indexes[keep]
    if not len(indexes):
        return np.zeros(5)
    frac=np.arange(1,6)/6
    start,end=ghi[indexes[:,0]],ghi[indexes[:,-1]]
    truth=ghi[indexes[:,1:-1]]
    raw=start[:,None]*(1-frac)+end[:,None]*frac
    kt=ghi[indexes[:,[0,-1]]]/clear[indexes[:,[0,-1]]]
    phys=(kt[:,0,None]*(1-frac)+kt[:,1,None]*frac)*clear[indexes[:,1:-1]]
    residual,corrected=raw-truth,phys-truth
    return np.array([truth.size,np.abs(residual).sum(),np.abs(corrected).sum(),
                     np.square(residual).sum(),np.square(corrected).sum()])

def run(lake, snapshot="s0001"):
    manifest=gold_manifest(lake,snapshot)
    root=gold_root(lake,snapshot)
    parts=[x for x in manifest["partitions"] if x["targets"]["solar"]]
    totals=defaultdict(lambda:np.zeros(5))
    full=defaultdict(int)
    for source,day in days(root,parts):
        row=scores(day)
        if row is not None:
            full[source]+=1
            totals[source]+=row
    totals["合计"]=sum(totals.values())
    full["合计"]=sum(full.values())
    report=[
        "# 晴空指数插值与原值线性插值",
        "",
        f"快照 `{snapshot}`，特征视图 `{manifest['feature_view_version']}`。这是全覆盖探索性基线，无拟合参数。",
        "",
        "每个完整的地方平太阳日必须有连续 144 个有效 GHI 观测。太阳日按 UTC 加经度 × 4 分钟划分。"
        "整点锚按 UTC 选择，整小时的两个锚和五个目标须在同一日且均满足 cos(天顶角) > 0.05、晴空 GHI > 0。"
        "两种方法使用完全相同的观测锚和目标。晴空法线性插值 GHI / 晴空 GHI，再乘回目标时刻晴空 GHI。未裁剪比值。",
        "",
        "| 来源 | 完整站日 | 评分目标 | 普通 MAE | 晴空 MAE | 普通 RMSE | 晴空 RMSE | MAE 相对改善 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for source,stats in sorted(totals.items(),key=lambda item:(item[0]=="合计",item[0])):
        n,raw,physics,squared_raw,squared_physics=stats
        report.append(f"| {source} | {full[source]:,} | {int(n):,} | {raw/n:.3f} | {physics/n:.3f} | "
                      f"{np.sqrt(squared_raw/n):.3f} | {np.sqrt(squared_physics/n):.3f} | {(1-physics/raw):.2%} |")
    report.extend(["","MAE 和 RMSE 单位均为 W/m²。全日覆盖和白天限制会改变样本组成，不能与前版全天插值表直接横比。"])
    with NamedTemporaryFile(mode="w",dir=root,delete=False) as stream:
        stream.write("\n".join(report)+"\n")
        path=stream.name
    from pathlib import Path
    Path(path).replace(root/"clearsky_baseline.md")
    sync_directory(root)
    return totals["合计"]

if __name__=="__main__":
    print(run(Lakehouse()))
