"""Downscale one NOAA GFS cycle into traceable 10-minute FP32 scenarios."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
from shutil import rmtree
import subprocess
import tempfile
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd

from .export_cf_netcdf import FIELDS, attributes, digest, physical_attrs, temporal

GFS = "https://noaa-gfs-bdp-pds.s3.amazonaws.com"
REQUESTED = {("TMP","2 m above ground"):"temp_c",("RH","2 m above ground"):"rh_pct",
             ("PRES","surface"):"pressure_hpa",("UGRD","10 m above ground"):"wind_u_ms",
             ("VGRD","10 m above ground"):"wind_v_ms",("HGT","surface"):"height",
             ("DSWRF","surface"):"ghi_wm2"}


def payload(url,range_start=None,range_end=None):
    headers = {"User-Agent":"SphereMet research reproducibility"}
    if range_start is not None:
        headers["Range"]=f"bytes={range_start}-{range_end}"
    last=None
    for _ in range(3):
        try:
            with urlopen(Request(url,headers=headers),timeout=50) as response:
                if range_start is not None and (response.status!=206 or not
                        response.headers.get("Content-Range","").startswith(f"bytes {range_start}-{range_end}/")):
                    raise ValueError("GFS source returned an unexpected byte range")
                return response.read()
        except (OSError,ValueError) as exc:
            last=exc
    raise RuntimeError("GFS download failed") from last


def read_gfs_hour(init, lead, locations):
    from eccodes import codes_grib_find_nearest, codes_new_from_message, codes_release

    key = f"gfs.{init:%Y%m%d}/{init:%H}/atmos/gfs.t{init:%H}z.pgrb2.0p25.f{lead:03d}"
    url=f"{GFS}/{key}"
    index=payload(url+".idx").decode().strip().splitlines()
    fields={}
    checks=[]
    span=None
    for row,next_row in zip(index,index[1:]):
        bits=row.split(":")
        name=REQUESTED.get(tuple(bits[3:5]))
        if not name:
            continue
        start,end=int(bits[1]),int(next_row.split(":")[1])-1
        if name=="ghi_wm2":
            interval=re.fullmatch(r"(\d+)-(\d+) hour ave fcst",bits[5])
            if interval is None:
                continue
            span=tuple(map(int,interval.groups()))
        raw=payload(url+f"?record={start}",start,end)
        checks.append(hashlib.sha256(raw).hexdigest())
        handle=codes_new_from_message(raw)
        try:
            grid=tuple(codes_grib_find_nearest(handle,lat,lon)[0] for lat,lon in locations)
            fields[name]=np.array([point.value for point in grid],dtype=np.float32)
        finally:
            codes_release(handle)
    if fields.keys()!=set(REQUESTED.values()) or span is None or span[1]!=lead:
        raise ValueError(f"Incomplete GFS fields for lead {lead}")
    return fields,span,checks


def gfs_inputs(init,times,locations):
    leads=[int((t-init).total_seconds()//3600) for t in times]
    if min(leads)<1 or max(leads)>120:
        raise ValueError("Single-cycle hourly GFS input requires leads 1 through 120, including padding")
    with ThreadPoolExecutor(max_workers=10) as pool:
        records=dict(zip(leads,pool.map(lambda lead:read_gfs_hour(init,lead,locations),leads)))
    h=hashlib.sha256()
    fields={key:[] for key in REQUESTED.values()}
    for lead in leads:
        row, (start,end), checks=records[lead]
        h.update("".join(checks).encode())
        for key,value in row.items():
            if key=="ghi_wm2" and end-start!=1:
                if lead-1 not in records:
                    prev,span,checks=read_gfs_hour(init,lead-1,locations)
                    h.update("".join(checks).encode())
                else:
                    prev,span,_=records[lead-1]
                if span!=(start,end-1):
                    raise ValueError("Cannot isolate the hourly shortwave flux interval")
                value=(end-start)*value-(end-start-1)*prev[key]
            fields[key].append(value)
    return {key:np.stack(data,axis=1) for key,data in fields.items()},h.hexdigest()


def fixture_inputs(times,locations):
    hours=times.hour.to_numpy()
    n=len(locations)
    series={"ghi_wm2":(700*np.maximum(0,np.sin((hours-6)*np.pi/12))).astype("float32"),
            "wind_u_ms":6+.3*np.sin(hours),"wind_v_ms":1+.2*np.cos(hours),
            "temp_c":289+3*np.sin(hours/4),"rh_pct":70+3*np.cos(hours/4),
            "pressure_hpa":np.full(len(times),100800.),"height":np.full(len(times),125.)}
    values={name:np.tile(arr.astype("float32"),(n,1)) for name,arr in series.items()}
    return values,hashlib.sha256(b"spheremet-fixture-v1").hexdigest()


def inputs_for_location(fields,index,times,lat,lon,centers,hours):
    from .data import analytical
    from .climate import xyz

    elevation=float(fields["height"][index,0])
    hourly_cos,hourly_clear=analytical(times.asi8,lat,lon,elevation)
    ghi=np.maximum(fields["ghi_wm2"][index],0.)
    kt=np.clip(ghi/hourly_clear[:,0].clip(20),0,1.5)
    diffuse_fraction=np.clip(1.0-.82*kt,.12,1.)
    dhi=ghi*diffuse_fraction
    dni=np.where(hourly_cos>.05,(ghi-dhi)/hourly_cos.clip(.05),0.)
    ghi=np.where(hourly_cos>0,ghi,0.)
    dhi=np.where(hourly_cos>0,dhi,0.)
    u,v=(fields[name][index] for name in ("wind_u_ms","wind_v_ms"))
    stacked=np.stack((ghi,dni,dhi,np.hypot(u,v),u,v,fields["temp_c"][index]-273.15,
                      fields["rh_pct"][index],fields["pressure_hpa"][index]/100),-1).astype("float32")
    target=centers.asi8[:,None]+600_000_000_000*np.arange(7)
    c,clear=analytical(target,lat,lon,elevation)
    grid=times.get_indexer(pd.DatetimeIndex((centers.asi8[:,None]+3_600_000_000_000*np.asarray(hours)).ravel(),tz="UTC"))
    if (grid<0).any():
        raise ValueError("Missing a required GFS padding hour")
    grid=grid.reshape(len(centers),len(hours))
    local=pd.DatetimeIndex(target[:,1:-1].ravel(),tz="UTC")
    geo=2*np.pi*(local.hour.to_numpy()/24+local.minute.to_numpy()/1440+lon/360)
    year=2*np.pi*local.dayofyear.to_numpy()/365.25
    alpha=np.broadcast_to(np.arange(1,6)/6,(len(centers),5))
    phase=np.stack((c[:,1:-1],np.diff(c,axis=1)[:,:5],c[:,1:-1]>0,alpha,4*alpha*(1-alpha),np.sin(np.pi*alpha),
                   np.sin(geo).reshape(-1,5),np.cos(geo).reshape(-1,5),np.sin(2*geo).reshape(-1,5),
                   np.cos(2*geo).reshape(-1,5),np.sin(year).reshape(-1,5),np.cos(year).reshape(-1,5)),-1)
    count=len(centers)
    tile=lambda vector:np.repeat(np.asarray(vector,dtype="float32")[None],count,axis=0)
    return dict(x=stacked[grid],x_mask=np.ones_like(stacked[grid],dtype=bool),clear=clear,cosine=c,
                hour_clear=hourly_clear[grid],phase=phase.astype("float32"),sphere=tile(xyz(lat,lon)),
                static=tile([np.log1p(max(elevation,0))/9,0,0,0]),climate=tile(np.zeros(10)),
                class_id=np.full(count,31),elevation=np.full(count,elevation,dtype="float32"))


def models(args,seed):
    import torch

    from .adapters import SphereMetImputer
    from .final_model import FinalFlow, FinalPoint
    from .model import ModelConfig, SphereMet10

    results, fingerprints={},{}
    for task in ("solar","wind"):
        if args.fixture:
            cfg=ModelConfig(width=16,depth=1,spherical=False,climate=False)
            model=FinalPoint(SphereMet10(cfg),task=="solar")
            flow=FinalFlow(cfg.width)
            fingerprints[task]="fixture-seeded-untrained"
        else:
            local=getattr(args,task+"_checkpoint")
            expected=getattr(args,task+"_sha256")
            if local is None or not expected or digest(local)!=expected:
                raise ValueError(f"Frozen {task} checkpoint and matching SHA256 required")
            cfg=ModelConfig(width=64,depth=3)
            checkpoint=torch.load(local,map_location="cpu",weights_only=True)
            model=FinalPoint(SphereMet10(cfg),task=="solar")
            flow=FinalFlow(cfg.width)
            model.load_state_dict(checkpoint["point"])
            flow.load_state_dict(checkpoint["flow"])
            fingerprints[task]=expected
        results[task]=SphereMetImputer(model.to(args.device),flow.to(args.device),seed=seed)
    return results,fingerprints


def infer(args,sources,times,latitudes,longitudes,centers,seed):
    import torch

    from .evaluator import fp32
    from .interfaces import WindowBatch
    from .physics import project

    torch.set_num_threads(1)
    torch.manual_seed(seed)
    loaded,hashes=models(args,seed)
    hours=loaded["solar"].model.cfg.hours
    merged=[]
    with torch.inference_mode(),fp32(args.device):
        for i,(lat,lon) in enumerate((a,b) for a in latitudes for b in longitudes):
            args_in=inputs_for_location(sources,i,times,lat,lon,centers,hours)
            if not np.isfinite(args_in["x"]).all():
                raise ValueError("Nonfinite GFS hourly input")
            tensors={name:torch.as_tensor(arr,device=args.device) for name,arr in args_in.items()}
            batch=WindowBatch(tensors,hours)
            sol,wind=(loaded[name].predict(batch).samples for name in ("solar","wind"))
            paths=torch.cat((sol[...,:3],wind[...,3:]),dim=-1)
            paths=project(paths,batch.features["clear"][:,None,1:-1],batch.features["cosine"][:,None,1:-1])
            endpoint=project(batch.features["x"][:,hours.index(0),None],batch.features["clear"][:,:1],
                             batch.features["cosine"][:,:1])
            endpoint=endpoint[:,None].expand(-1,16,1,-1)
            both=torch.cat((endpoint,paths),dim=2)
            if not torch.isfinite(both).all():
                raise ValueError("Nonfinite forecast output")
            merged.append(both.transpose(0,1).flatten(1,2).cpu().numpy())
    output=np.stack(merged,axis=-2).reshape(16,len(centers)*6,len(latitudes),len(longitudes),9)
    return output,hashes


def output_files(path,grid,times,lat,lon,init):
    import pyarrow as pa
    import pyarrow.parquet as pq
    from netCDF4 import Dataset

    names=("ghi_wm2","dni_wm2","dhi_wm2","wind_speed_ms","wind_u_ms","wind_v_ms","temp_c","rh_pct","pressure_hpa")
    nc_file=path/"forecast.nc"
    with Dataset(nc_file,"w",format="NETCDF4") as nc:
        attributes(nc,"SphereMet-10 GFS forecast downscaling","Independent grid-point stochastic 10-minute scenarios.",
                   "NOAA GFS", "CC0-1.0 (NOAA source); derived research demonstration")
        nc.time_coverage_start=times[0].isoformat()
        nc.time_coverage_end=times[-1].isoformat()
        nc.time_coverage_resolution="PT10M"
        nc.forecast_reference_time=init.isoformat()
        for name,items,units,std in (("lat",lat,"degrees_north","latitude"),("lon",lon,"degrees_east","longitude"),
                                     ("realization",range(1,17),"1","realization")):
            nc.createDimension(name,len(items))
            v=nc.createVariable(name,"i4" if name=="realization" else "f8",(name,))
            v[:]=items
            v.setncatts(dict(units=units,standard_name=std,long_name=std))
        nc.createDimension("time",len(times))
        temporal(nc,times)
        crs=nc.createVariable("crs","i4")
        crs.setncatts(dict(grid_mapping_name="latitude_longitude",longitude_of_prime_meridian=0.,
                           semi_major_axis=6378137.,inverse_flattening=298.257223563,epsg_code="EPSG:4326"))
        for i,name in enumerate(names):
            v=nc.createVariable(name,"f4",("realization","time","lat","lon"),zlib=True,fill_value=-9999.)
            physical_attrs(v,name,"time: point")
            v.coverage_content_type="modelResult"
            v.grid_mapping="crs"
            v[:]=grid[...,i]
    arrays=np.meshgrid(np.arange(1,17),np.arange(len(times)),lat,lon,indexing="ij")
    columns={k:pa.array(value.ravel()) for k,value in zip(("realization","time","lat","lon"),arrays)}
    columns["time"]=pa.array(times[columns["time"].to_numpy()])
    metadata={}
    for i,name in enumerate(names):
        columns[name]=pa.array(grid[...,i].ravel())
        metadata[name]=pa.field(name,pa.float32(),metadata={b"units":FIELDS[name][1].encode()})
    table=pa.table(columns)
    schema=pa.schema([metadata.get(field.name,field) for field in table.schema])
    pq.write_table(table.cast(schema),path/"forecast.parquet",compression="zstd")
    return {f.name:dict(sha256=digest(f),bytes=f.stat().st_size) for f in (nc_file,path/"forecast.parquet")}


def commit_id():
    return subprocess.check_output(["git","rev-parse","HEAD"],cwd=Path(__file__).resolve().parent,text=True).strip()


def atomic_run(args):
    if args.fixture != args.dry_run:
        raise ValueError("--fixture and --dry-run must be used together")
    init=pd.Timestamp(args.init).tz_convert("UTC") if args.init else (pd.Timestamp.now(tz="UTC")-pd.Timedelta(hours=5)).floor("6h")
    start=pd.Timestamp(args.start).tz_convert("UTC") if args.start else init+pd.Timedelta(hours=18)
    if init != init.floor("6h") or start!=start.floor("h") or args.horizon<1:
        raise ValueError("Use a synoptic GFS cycle, full-hour start and positive duration")
    lat,lon=tuple(map(float,args.lat.split(","))),tuple(map(float,args.lon.split(",")))
    if sorted(set(lat))!=list(lat) or sorted(set(lon))!=list(lon):
        raise ValueError("Latitude and longitude axes must be increasing and unique")
    out=args.out
    out.mkdir(parents=True,exist_ok=True)
    config=dict(init=init.isoformat(),start=start.isoformat(),horizon=args.horizon,lat=lat,lon=lon,
                checkpoint_sha256=[args.solar_sha256,args.wind_sha256],fixture=args.fixture,
                provider="NOAA GFS")
    key=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()
    seed=int(key[:8],16)&0x7fffffff
    path=out/key
    log=out/"predict_log.jsonl"
    with (out/".publish.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        rows=log.read_bytes().splitlines() if log.is_file() else []
        prev=None
        for row in rows:
            item=json.loads(row)
            if item["prev_log_sha256"]!=prev:
                raise ValueError("Forecast hash chain is corrupt")
            prev=hashlib.sha256(row).hexdigest()
        if path.exists():
            record_file=path/"receipt.json"
            record=json.loads(record_file.read_text())
            for name, expected in record["outputs"].items():
                if digest(path/name)!=expected["sha256"]:
                    raise ValueError("Published forecast checksum mismatch")
            if not any(json.loads(row)["idempotency_key"]==key for row in rows):
                if record["prev_log_sha256"]!=prev:
                    raise ValueError("Interrupted forecast does not extend current log")
                append(log,record)
            print(json.dumps(dict(status="unchanged",idempotency_key=key)))
            return
        hours=pd.date_range(start-pd.Timedelta(hours=6),start+pd.Timedelta(hours=args.horizon+7),freq="h")
        centers=pd.date_range(start,periods=args.horizon,freq="h")
        locations=[(a,b) for a in lat for b in lon]
        if not args.fixture and pd.Timestamp.now(tz="UTC")>=start:
            raise ValueError("Prospective GFS inference must start before the first valid time")
        values,upstream=(fixture_inputs if args.fixture else lambda times,loc:gfs_inputs(init,times,loc))(hours,locations)
        fetch=pd.Timestamp.now(tz="UTC")
        grid,hashes=infer(args,values,hours,lat,lon,centers,seed)
        done=pd.Timestamp.now(tz="UTC")
        if not args.fixture and done>=start:
            raise ValueError("Prospective publication failed: inference completed after the first valid time")
        temp=Path(tempfile.mkdtemp(prefix=".staging-",dir=out))
        try:
            times=pd.date_range(start,periods=args.horizon*6,freq="10min")
            files=output_files(temp,grid,times,lat,lon,init)
            row=dict(schema_version=1,idempotency_key=key,config_hash=key,flow_seed=seed,
                forecast_init_utc=init.isoformat(),valid_start_utc=start.isoformat(),fetch_utc=fetch.isoformat(),
                inference_done_utc=done.isoformat(),upstream_payload_sha256=upstream,git_commit=commit_id(),
                prev_log_sha256=prev,provider="fixture" if args.fixture else "NOAA GFS",checkpoint_sha256=hashes,
                padding_hours=[-6,args.horizon+7],outputs=files,artifact_directory=key,
                status="offline_fixture" if args.fixture else "success")
            (temp/"receipt.json").write_text(json.dumps(row,sort_keys=True)+"\n")
            for file in temp.iterdir():
                with file.open("rb") as stream:
                    os.fsync(stream.fileno())
            temp.rename(path)
            append(log,row)
        finally:
            if temp.exists():
                rmtree(temp)
        print(json.dumps(row))


def append(log,row):
    with tempfile.NamedTemporaryFile(dir=log.parent, delete=False) as tmp:
        staged = Path(tmp.name)
        try:
            if log.exists():
                tmp.write(log.read_bytes())
            tmp.write((json.dumps(row, sort_keys=True, separators=(",", ":"))+"\n").encode())
            tmp.flush()
            os.fsync(tmp.fileno())
            staged.replace(log)
            directory = os.open(log.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            staged.unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--provider",choices=("gfs",),default="gfs")
    parser.add_argument("--init")
    parser.add_argument("--start")
    parser.add_argument("--horizon",type=int,default=24)
    parser.add_argument("--lat",default="32.20")
    parser.add_argument("--lon",default="82.07")
    parser.add_argument("--device",default="cpu")
    parser.add_argument("--dry-run",action="store_true")
    parser.add_argument("--fixture",action="store_true")
    for name in ("solar","wind"):
        parser.add_argument(f"--{name}-checkpoint",type=Path)
        parser.add_argument(f"--{name}-sha256")
    atomic_run(parser.parse_args())


if __name__=="__main__":
    main()
