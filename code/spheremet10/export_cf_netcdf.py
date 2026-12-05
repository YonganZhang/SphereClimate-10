"""Export immutable station snapshots to per-source CF ragged time series."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

FIELDS={
 "ghi_wm2":("surface_downwelling_shortwave_flux_in_air","W m-2","global horizontal irradiance"),
 "dni_wm2":("","W m-2","direct normal irradiance"),
 "dhi_wm2":("surface_diffuse_downwelling_shortwave_flux_in_air","W m-2","diffuse horizontal irradiance"),
 "wind_speed_ms":("wind_speed","m s-1","wind speed"),
 "wind_dir_deg":("wind_from_direction","degree","wind from direction"),
 "temp_c":("air_temperature","degree_Celsius","air temperature"),
 "rh_pct":("relative_humidity","%","relative humidity"),
 "pressure_hpa":("surface_air_pressure","hPa","surface air pressure"),
 "wind_u_ms":("eastward_wind","m s-1","eastward wind"),
 "wind_v_ms":("northward_wind","m s-1","northward wind"),
}
OBS=tuple(FIELDS)[:8]
SOURCES = ("asos","dwd","jma","ndbc","surfrad","uscrn")
LICENSE = {"dwd":"CC-BY-4.0 / GeoNutzV","jma":"PDL-1.0",
           **{name:"CC0-1.0 (US federal source)" for name in ("asos","ndbc","surfrad","uscrn")}}
SOURCE_NOTICE = {
 "dwd":"Source: Deutscher Wetterdienst. Modified by unit conversions (including accumulated radiation to flux), UTC and QC normalization.",
 "jma":"Source: Japan Meteorological Agency. Modified by JST-to-UTC alignment, wind direction conversion and QC. This product is not compiled or endorsed by JMA.",
 **{s:"Source: NOAA "+s.upper()+". Standardized to the 10-minute snapshot. NOAA does not endorse this derived product."
    for s in ("asos","ndbc","surfrad","uscrn")},
}
QC = {"no_recorded_source_support":1,"missing_or_rejected_unresolved":2,"layer1_physical_suspect":4,
      "layer2_temporal_suspect":8,"layer3_cohort_context":16}
POINT = {"dwd":{"temp_c","rh_pct","pressure_hpa"},"jma":{"temp_c","rh_pct","pressure_hpa"}}
TIME="seconds since 1970-01-01 00:00:00 UTC"
FILL=np.float32(-9999)


def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda:handle.read(1024*1024),b""):
            h.update(block)
    return h.hexdigest()


def attributes(nc,title,summary,source,license):
    nc.setncatts(dict(Conventions="CF-1.8, ACDD-1.3",title=title,summary=summary,source=source,
        license=license,institution="SphereMet-10 research project",creator_name="SphereMet-10 research project",
        creator_type="group",keywords="EARTH SCIENCE > ATMOSPHERE > ATMOSPHERIC RADIATION, wind, surface meteorology",
        naming_authority="org.spheremet10",id=title.replace(" ","-"),
        date_created=pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
        history="Exported from frozen stated source; NaNs retained as fill values.",
        processing_level="Research standardized product",standard_name_vocabulary="CF Standard Name Table"))


def temporal(nc,times,dim="time",indices=None):
    indices=slice(None) if indices is None else indices
    var=nc.variables.get("time")
    if var is None:
        nc.createDimension("bnds",2)
        var=nc.createVariable("time","f8",(dim,))
        var.setncatts(dict(standard_name="time",long_name="time of right label in UTC",units=TIME,calendar="proleptic_gregorian",bounds="time_bnds"))
        nc.createVariable("time_bnds","f8",(dim,"bnds"))
    secs=(pd.DatetimeIndex(times).asi8//1_000_000_000).astype("int64")
    var[indices]=secs
    nc.variables["time_bnds"][indices]=np.column_stack((secs-600,secs))


def physical_attrs(var,name,cell_method):
    standard,units,long_name=FIELDS[name]
    var.setncatts(dict(units=units,long_name=long_name,coverage_content_type="physicalMeasurement",cell_methods=cell_method))
    if standard:
        var.standard_name=standard


def heights(meta):
    meta=meta.copy()
    meta["height_status"]=np.where(meta.sensor_height_m.notna(),"snapshot documented","unknown")
    # Do not assign current buoy configurations to the 2020 deployment.
    meta["nominal_network_wind_height_m"]=np.where(meta.source.eq("asos"),10.,np.nan)
    return meta


def ocean_audit_flags(frame,variable,records,source_available,existing):
    values=frame[variable].to_numpy(dtype=np.float32)
    bits=np.where(np.isfinite(values),0,np.where(source_available,2,1)).astype(np.uint8)
    existing=np.asarray(existing,dtype=bool)
    present=np.isfinite(values)&existing
    index=pd.DatetimeIndex(frame.timestamp_utc)
    for row in records.itertuples():
        if row.variable!=variable:
            continue
        lo=index.searchsorted(row.start_utc,side="left")
        hi=index.searchsorted(row.end_utc,side="right")
        mask=present[lo:hi]
        bits[lo:hi] |= np.where(mask,1<<(int(row.layer)+1),0).astype(np.uint8)
    return values,bits


def station_file(snap,meta,parts,by_station,source,out):
    from netCDF4 import Dataset

    total=sum(p["rows"] for p in parts)
    stations=meta.set_index(["source","station_id"])
    selected=stations.loc[[(source,r["station_id"]) for r in parts]].reset_index()
    temporary=out.with_suffix(".nc.tmp")
    counts={var:dict(valid=0,missing=0,suspect_slots=0,clean_valid=0) for var in OBS}
    with Dataset(temporary,"w",format="NETCDF4") as nc:
        attributes(nc,f"s0002 {source} station observations","Ten-minute standardized measured weather; indexed ragged time series.",
                   SOURCE_NOTICE[source],LICENSE[source])
        nc.featureType="timeSeries"
        nc.time_coverage_start=min(r["start"] for r in parts)
        nc.time_coverage_end=max(r["end"] for r in parts)
        nc.time_coverage_resolution="PT10M"
        nc.geospatial_lat_min=float(selected.lat.min())
        nc.geospatial_lat_max=float(selected.lat.max())
        nc.geospatial_lon_min=float(selected.lon.min())
        nc.geospatial_lon_max=float(selected.lon.max())
        nc.createDimension("station",len(parts))
        nc.createDimension("obs",total)
        idvar=nc.createVariable("station_id",str,("station",))
        idvar.cf_role="timeseries_id"
        idvar[:]=selected.station_id.to_numpy(dtype=object)
        height=nc.createVariable("sensor_height_m","f4",("station",),fill_value=FILL)
        height.setncatts(dict(units="m",standard_name="height",positive="up",coverage_content_type="referenceInformation",long_name="documented wind anemometer height above local surface"))
        height[:]=np.ma.masked_invalid(selected.sensor_height_m.to_numpy(dtype=float))
        for k,unit,name in (("lat","degrees_north","latitude"),("lon","degrees_east","longitude"),
                            ("elevation_m","m","height_above_mean_sea_level")):
            var=nc.createVariable(k,"f4",("station",),fill_value=FILL)
            var.setncatts(dict(standard_name=name,long_name=name.replace("_"," "),units=unit))
            if k=="elevation_m":
                var.positive="up"
            var[:]=np.ma.masked_invalid(selected[k].to_numpy(dtype=float))
        ids=nc.createVariable("station_index","i4",("obs",),zlib=True)
        ids.instance_dimension="station"
        observed={var:any(p["valid"][var]>0 for p in parts) for var in OBS}
        for name in OBS:
            v=nc.createVariable(name,"f4",("obs",),zlib=True,complevel=3,fill_value=FILL)
            method="time: point" if name in POINT.get(source,set()) else "time: mean"
            physical_attrs(v,name,method)
            v.coordinates="time lat lon elevation_m"
            v.ancillary_variables=name+"_qc"
            q=nc.createVariable(name+"_qc","i1",("obs",),zlib=True)
            q.setncatts(dict(long_name="quality flags for "+name,flag_masks=np.array(list(QC.values()),dtype=np.int8),
                            flag_meanings=" ".join(QC),coordinates="time lat lon"))
        offset=0
        for i,part in enumerate(parts):
            raw=snap/part["path"]
            if digest(raw)!=part["sha256"]:
                raise ValueError(f"Frozen partition hash differs for {source}/{part['station_id']}")
            frame=pd.read_parquet(raw,columns=["timestamp_utc",*OBS])
            bound=slice(offset,offset+len(frame))
            temporal(nc,frame.timestamp_utc,"obs",bound)
            ids[bound]=i
            events=by_station.get((source,part["station_id"]))
            if events is None:
                events=pd.DataFrame(columns=["variable","start_utc","end_utc","layer"])
            for name in OBS:
                vals,bits=ocean_audit_flags(frame,name,events,observed[name],np.ones(len(frame),bool))
                nc.variables[name][bound]=np.ma.masked_invalid(vals)
                nc.variables[name+"_qc"][bound]=bits
                valid=np.isfinite(vals)
                counts[name]["valid"]+=int(valid.sum())
                counts[name]["missing"]+=int((~valid).sum())
                counts[name]["suspect_slots"]+=int((bits&28!=0).sum())
                counts[name]["clean_valid"]+=int((valid&(bits&28==0)).sum())
            offset+=len(frame)
    temporary.replace(out)
    return dict(rows=total,stations=len(parts),variables=counts,sha256=digest(out))


def export(warehouse,out,sample=False):
    snapshot=warehouse/"snapshots/s0002"
    manifest=json.loads((snapshot/"snapshot_manifest.json").read_text())
    bronze=json.loads((snapshot/"bronze/manifest.json").read_text())
    audit=pd.read_parquet(warehouse/"audit/s0002/quarantine.parquet")
    by_station={key:values for key,values in audit.groupby(["source","station_id"])}
    meta=heights(pd.read_csv(snapshot/"stations.csv",dtype={"station_id":str}))
    out.mkdir(parents=True,exist_ok=True)
    records={}
    retained=[]
    for source in SOURCES:
        parts=[p for p in manifest["partitions"] if p["source"]==source]
        if sample:
            parts=parts[:1]
        records[source]=station_file(snapshot,meta,parts,by_station,source,out/f"{source}.nc")
        retained.extend((source,p["station_id"]) for p in parts)
    official={(row["source"],row["station_id"]):[] for row in bronze["files"] if row["source"] in SOURCES}
    for row in bronze["files"]:
        key=row["source"],row["station_id"]
        if key in official:
            official[key].append(row["url"])
    open_meta=meta[meta.set_index(["source","station_id"]).index.isin(retained)].copy()
    open_meta["license"]=open_meta.source.map(LICENSE)
    open_meta["source_url"]=open_meta.apply(lambda r:" ".join(sorted(set(official[(r.source,r.station_id)]))),axis=1)
    open_meta.drop(columns=["url"],errors="ignore").to_csv(out/"stations.csv",index=False)
    (out/"technical_validation.json").write_text(json.dumps(dict(snapshot_id="s0002",sample=sample,
        utc_reference="right edge, interval fields sampled over previous 600 seconds; point fields timestamped",
        qc_caveat="Missing stages merged where immutable native flags are unavailable. Level 3 is context, not individual failure.",
        source_notice=SOURCE_NOTICE,records=records),indent=2))
    return records


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--warehouse",type=Path,required=True)
    cli.add_argument("--out",type=Path,required=True)
    cli.add_argument("--sample",action="store_true")
    opts=cli.parse_args()
    export(opts.warehouse,opts.out,opts.sample)
