"""Deterministic, non-destructive quality screening for a published snapshot."""
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from .lake import sync_directory, sync_tree, write_json, read_json

EVENT_COLUMNS = ["snapshot_id","rule_version","layer","reason","source","station_id","variable",
                 "start_utc","end_utc","affected_count","score","value","peer_count","statistic"]

def solar_cosine(times, lat, lon):
    """Approximate UTC solar zenith cosine using NOAA's fractional-year equations."""
    fraction=times.hour.to_numpy()*60+times.minute.to_numpy()+times.second.to_numpy()/60
    year_length=np.where(times.is_leap_year,366,365)
    gamma=2*np.pi/year_length*(times.dayofyear.to_numpy()-1+(fraction/60-12)/24)
    equation=229.18*(.000075+.001868*np.cos(gamma)-.032077*np.sin(gamma)
                     -.014615*np.cos(2*gamma)-.040849*np.sin(2*gamma))
    decl=(.006918-.399912*np.cos(gamma)+.070257*np.sin(gamma)-.006758*np.cos(2*gamma)
          +.000907*np.sin(2*gamma)-.002697*np.cos(3*gamma)+.00148*np.sin(3*gamma))
    latitude=np.deg2rad(lat)
    hour_angle=np.deg2rad((fraction+equation+4*lon)/4-180)
    return np.sin(latitude)*np.sin(decl)+np.cos(latitude)*np.cos(decl)*np.cos(hour_angle)

def per_partition(frame, station, rules, emit):
    times=pd.DatetimeIndex(frame.timestamp_utc)
    # Use the center of the right-labelled observation window.
    cosine=solar_cosine(times-pd.Timedelta(minutes=5),station.lat,station.lon)
    contiguous=np.r_[False,np.diff(times.asi8)==600_000_000_000]
    threshold=rules["audit"]
    metrics=[]
    arrays={name:frame[name].to_numpy(dtype=float) for name in rules["fields"] if name in frame}

    def at(index, layer, reason, variable, values, scores):
        for i in np.flatnonzero(index):
            emit(layer,reason,variable,times[i],times[i],1,float(scores[i]),float(values[i]),None,None)

    for name, values in arrays.items():
        spec=rules["fields"][name]
        valid=np.isfinite(values)
        low,high=spec["bounds"]
        exceeds=values>=high if spec.get("upper_exclusive",False) else values>high
        physical=np.isinf(values) | (valid & ((values<low)|exceeds))
        at(physical,1,"PHYSICAL_BOUND",name,values,np.maximum(low-values,values-high))
        diff=np.r_[np.nan,np.diff(values)]
        if name=="wind_dir_deg":
            diff=(diff+180)%360-180
        jumps=np.abs(diff)
        if "max_jump" in spec:
            at(contiguous & (jumps>spec["max_jump"]),2,"EXTREME_10MIN_JUMP",name,values,jumps)
        runs=np.flatnonzero(~(contiguous & valid & (diff==0)))
        ends=np.r_[runs[1:],len(values)]
        for a,b in zip(runs,ends):
            if b-a>=threshold["stuck_slots"] and valid[a] and values[a]!=0:
                emit(2,"STUCK_NONZERO",name,times[a],times[b-1],int(b-a),float(b-a),float(values[a]),None,None)
        if name=="wind_dir_deg":
            continue
        for month in np.unique(times.month):
            month_mask=times.month==month
            cohort=month_mask & valid & ~physical
            if cohort.sum()<threshold["cohort_min_station_values"]:
                continue
            observed=values[cohort]
            ramp=jumps[month_mask & contiguous & np.isfinite(jumps) & ~physical & ~np.r_[True,physical[:-1]]]
            q05,q95=np.quantile(observed,[.05,.95])
            metrics.append(dict(source=station.source,station_id=station.station_id,variable=name,month=int(month),
                                lat_band=int((min(station.lat,89.999)+90)//rules["spatial"]["lat_band_degrees"]),
                                surface=station.surface,n=int(cohort.sum()),start=times[cohort][0],
                                end=times[cohort][-1],mean=observed.mean(),q05=q05,q95=q95,
                                ramp_q95=np.quantile(ramp,.95) if len(ramp) else np.nan))
    if "ghi_wm2" in arrays:
        ghi=arrays["ghi_wm2"]
        night=cosine<np.sin(np.deg2rad(threshold["nighttime_sun_elevation_max_deg"]))
        at(night & (ghi>threshold["nighttime_ghi_min_wm2"]),1,"NIGHTTIME_GHI","ghi_wm2",ghi,ghi)
        if {"dni_wm2","dhi_wm2"}<=arrays.keys():
            expected=arrays["dni_wm2"]*np.maximum(cosine,0)+arrays["dhi_wm2"]
            residual=np.abs(ghi-expected)
            tolerance=threshold["closure_absolute_tolerance_wm2"]+threshold["closure_relative_tolerance"]*np.maximum(ghi,expected)
            at((cosine>=np.sin(np.deg2rad(threshold["closure_sun_elevation_min_deg"]))) & (residual>tolerance),
               1,"SOLAR_CLOSURE","ghi_wm2",ghi,residual)
    return metrics

def cohort_flags(profiles, threshold):
    facets=["month","lat_band","surface","variable"]
    comparisons=[]
    for _, group in profiles.groupby(facets,sort=False):
        for row in group.itertuples():
            peers=group.loc[group.source.ne(row.source)]
            for stat in ("mean","q05","q95","ramp_q95"):
                samples=peers[stat].dropna()
                value=getattr(row,stat)
                if not np.isfinite(value) or len(samples)<threshold["cohort_min_peers"]:
                    continue
                center,spread=samples.mean(),samples.std()
                if not np.isfinite(spread) or spread <= 1e-8*max(1,abs(center)):
                    continue
                score=(value-center)/spread
                comparisons.append(dict(source=row.source,station_id=row.station_id,variable=row.variable,
                    month=row.month,statistic=stat,start=row.start,end=row.end,peer_count=len(samples),value=value,
                    peer_mean=center,peer_std=spread,z_score=score,flag=bool(abs(score)>threshold["cohort_z"])))
    return pd.DataFrame(comparisons)

def run_audit(lake, snapshot):
    manifest=lake.manifest(snapshot)
    # Freeze QA interpretation to the published snapshot's rules.
    from .lake import config
    rules=config(lake.path(snapshot)/"canonical_config.yaml")
    rule_version=rules["audit"]["version"]+"-r2"
    root=lake.root/"audit"/snapshot
    with lake.writer():
        if (root/"summary.json").is_file():
            return read_json(root/"summary.json")
        root.parent.mkdir(parents=True,exist_ok=True)
        with lake.connection(snapshot) as conn:
            metadata=conn.execute("SELECT source,station_id,lat,lon,surface FROM station_metadata").df()
        indexed={(row.source,row.station_id):row for row in metadata.itertuples(index=False)}
        events,profiles=[],[]
        for part in manifest["partitions"]:
            station=indexed[part["source"],part["station_id"]]
            frame=pq.read_table(lake.path(snapshot)/part["path"],partitioning=None).to_pandas()
            frame=frame.sort_values("timestamp_utc")
            def emit(layer,reason,variable,start,end,count,score,value,peer_count,stat):
                events.append((snapshot,rule_version,layer,reason,station.source,station.station_id,variable,
                               start,end,count,score,value,peer_count,stat))
            profiles.extend(per_partition(frame,station,rules,emit))
        profiles=pd.DataFrame(profiles)
        comparisons=cohort_flags(profiles,rules["audit"])
        if not comparisons.empty:
            for row in comparisons.loc[comparisons.flag].itertuples():
                events.append((snapshot,rule_version,3,"CROSS_SOURCE_COHORT_Z",row.source,row.station_id,
                               row.variable,row.start,row.end,0,row.z_score,row.value,row.peer_count,
                               f"{row.month:02d}:{row.statistic}"))
        flags=pd.DataFrame(events,columns=EVENT_COLUMNS)
        flags["affected_count"]=flags.affected_count.astype("int64")
        flags["start_utc"]=pd.to_datetime(flags.start_utc,utc=True)
        flags["end_utc"]=pd.to_datetime(flags.end_utc,utc=True)
        reason_counts={str(k):int(v) for k,v in flags.reason.value_counts().items()}
        summary=dict(snapshot_id=snapshot,rule_version=rule_version,rows_scanned=manifest["rows"],
                     quarantine_events=len(flags),by_reason=reason_counts,
                     cohort_comparisons=len(comparisons),report=str(root/"audit_report.md"),
                     quarantine=str(root/"quarantine.parquet"))
        with TemporaryDirectory(dir=root.parent,prefix=".audit-") as directory:
            stage=Path(directory)
            flags.to_parquet(stage/"quarantine.parquet",index=False)
            profiles.to_parquet(stage/"station_month_profiles.parquet",index=False)
            comparisons.to_parquet(stage/"cohort_comparisons.parquet",index=False)
            write_json(stage/"summary.json",summary)
            report=[
                f"# {snapshot} 三层观测质量审计", "",
                f"规则版本 `{rule_version}`。扫描 {manifest['rows']:,} 行，记录 {len(flags):,} 条候选异常和 {len(comparisons):,} 项跨来源比较。",
                "标记保存在独立表，Silver 原值全部保留。不同规则可能标记同一观测；事件数不能直接相加为受影响的唯一观测数。", "",
                "| 规则 | 事件数 | 观测标记数（可重叠） |", "|---|---:|---:|"]
            for reason in ("PHYSICAL_BOUND","NIGHTTIME_GHI","SOLAR_CLOSURE","STUCK_NONZERO",
                           "EXTREME_10MIN_JUMP","CROSS_SOURCE_COHORT_Z"):
                subset=flags.loc[flags.reason.eq(reason)]
                report.append(f"| {reason} | {len(subset):,} | {subset.affected_count.sum():,} |")
            report.extend(["", "## 可回查的样本", "",
                "| 规则 | 来源 | 站点 | 变量 | UTC 开始 | UTC 结束 | 数值 | 分数 |",
                "|---|---|---|---|---|---|---:|---:|"])
            for _,values in flags.groupby("reason"):
                for row in values.loc[values.score.abs().nlargest(3).index].itertuples():
                    report.append(f"| {row.reason} | {row.source} | {row.station_id} | {row.variable} | {row.start_utc} | {row.end_utc} | {row.value:.3f} | {row.score:.3f} |")
            report.extend(["", "## 规则和解释边界", "",
                "- 物理层使用配置界限。以标签前 5 分钟估算太阳位置，太阳低于 −6° 且 GHI 大于 5 W/m² 才标记夜间；闭合式用 GHI 与 DNI × cos(天顶角) + DHI 的差，太阳高度至少 10°、三分量均有效时检查。",
                "- 时间层要求相邻记录实际相差 10 分钟；非零精确常量连续 36 个时间槽报告为一段。RH 封顶、低温稳定和仪器取整都可能触发。跳变超过各变量配置阈值时标记。",
                "- 跨来源用 2020 年同月、同 15° 纬带及相同陆地、沿岸或海洋类型的其他来源站点。比较站月平均、5/95 分位和相邻绝对变化的 95 分位。至少三站且离散度高于数值容差，记录 |z| > 3 的站月统计。只标记站月统计，观测标记数为零。单年资料无独立多年历史基线。海洋仅有 NDBC，缺跨来源对照；包含 7 天与全月混采、高度差和不同仪器，需复核再判定。",
                "- 该版 Silver 已通过上游范围质控。物理界限零事件时仍可能有上游剔除。上游计数没有完整逐行原因码，无法追溯每个既有空值。BSRN 时间标签与仪器积分窗的对应仍未逐站确认。",
                "", "太阳位置和闭合依据 [NOAA 公式](https://www.gml.noaa.gov/grad/solcalc/solareqns.PDF) 和 [BSRN 检查原则](https://epic.awi.de/30083/1/BSRN_recommended_QC_tests_V2.pdf)。阈值为本版筛查配置。"])
            (stage/"audit_report.md").write_text("\n".join(report)+"\n")
            sync_tree(stage)
            stage.rename(root)
            sync_directory(root.parent)
        return summary
