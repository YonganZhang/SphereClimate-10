"""Stream a prospective single-cycle GlobalMet-10-Rec product."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path
import time

import numpy as np
import pandas as pd

from .daily_forecast_10min import append, commit_id, models
from .export_cf_netcdf import FIELDS, attributes, digest, physical_attrs, temporal
from .global_gfs_inputs import LAT, LON
from .s4_demo_energy import REGIONS

NAMES = ("ghi_wm2","dni_wm2","dhi_wm2","wind_speed_ms","wind_u_ms","wind_v_ms",
         "temp_c","rh_pct","pressure_hpa")
HOUR=3_600_000_000_000
SLOT=HOUR//6
SOLAR_SHA="bc23d84a66efd4befc4c832498d58888ecaab4a556f16f7fa57223f960b209e8"
WIND_SHA="1449e1530de2c2312cc6b24ce0db6d70639a49295221ac6127119c842cf1b3aa"
TABLE_SHA="3133738e2382aefeadd0fea5f397e74b428a7bd2dbd43ed3a06396ea8cb61e1d"


def now():
    return datetime.now(timezone.utc).isoformat()


def load_inputs(cache, first, last, allow_tail):
    if first < 1 or (last > 120 and not allow_tail):
        raise ValueError("Native GFS hourly support is forecast lead 1 through 120")
    leads=range(first-(first-1)%6,last+1 if last<=120 else (last+2)//3*3+1)
    rows={}
    windows={}
    provenance={}
    for h in leads:
        if h>120 and h%3:
            continue
        filename=cache/f"f{h:03d}.npz"
        with np.load(filename,allow_pickle=False) as item:
            row={key:item[key] for key in item.files if key not in {"span","provenance"}}
            interval=tuple(item["span"])
            original=row["ghi_wm2"]
            start,end=interval
            cadence=1 if h<=120 else 3
            if end != h or (end-start)%cadence:
                raise ValueError(f"Invalid GFS radiation period {interval}")
            if end-start!=cadence:
                previous_span,previous = windows[h-cadence]
                if previous_span != (start,end-cadence):
                    raise ValueError(f"Invalid adjacent GFS radiation period {previous_span}")
                row["ghi_wm2"] = ((end-start)*original-(end-start-cadence)*previous)/cadence
            windows[h]=(interval,original)
            rows[h]=row
            provenance[h]=dict(**json.loads(str(item["provenance"])), cache_sha256=digest(filename))
    series={}
    for key in rows[first]:
        parts=[]
        for h in range(first,last+1):
            if h in rows:
                parts.append(rows[h][key])
            else:
                lo,hi=h//3*3,(h//3+1)*3
                if key=="ghi_wm2":
                    # The same source three-hour mean applies to each of its three constituent hours.
                    parts.append(rows[hi][key])
                else:
                    parts.append(rows[lo][key]+(h-lo)/3*(rows[hi][key]-rows[lo][key]))
        series[key]=np.stack(parts)
    return series,provenance


def setup_grid(raster_path):
    import rasterio

    with rasterio.open(raster_path) as raster:
        codes=np.asarray([v[0] for v in raster.sample((lo,la) for la in LAT for lo in LON)])
    macro=np.where((codes>=1)&(codes<=30),np.searchsorted([3,7,16,28,30],codes),5)
    lat,lon=[x.ravel() for x in np.meshgrid(LAT,LON,indexing="ij")]
    a,b=np.deg2rad(lat),np.deg2rad(lon)
    xyz=np.stack((np.cos(a)*np.cos(b),np.cos(a)*np.sin(b),np.sin(a)),axis=-1)
    return lat,lon,xyz,macro


def block_features(fields, hours_utc, start, horizon, offset, count, grid, hours):
    from .data import analytical

    selectors=np.arange(offset,offset+count)
    lat,lon,xyz,macro=[value[selectors] for value in grid]
    v={k:value.reshape(len(value),-1)[:,selectors].T for k,value in fields.items()}
    elev=v["height"][:,0]
    available=hours_utc.asi8
    target=start.value+HOUR*np.arange(horizon)[:,None]+SLOT*np.arange(7)
    window_idx=((target[:,:1]+np.array(hours)*HOUR-available[0])//HOUR)
    # Vectorize the legacy solar geometry over all instants and cells through broadcasting.
    instants=np.r_[available,target.ravel()]
    m=len(instants)
    cosine,clear=analytical(np.tile(instants,count),np.repeat(lat,m),np.repeat(lon,m),np.repeat(elev,m))
    cosine=cosine.reshape(count,m)
    clear=clear.reshape(count,m,3)
    hourly_cos=cosine[:,:len(available)]
    hourly_clear=clear[:,:len(available)]
    c=cosine[:,len(available):].reshape(count,horizon,7)
    cs=clear[:,len(available):].reshape(count,horizon,7,3)
    ghi=np.maximum(v["ghi_wm2"],0)
    kt=np.clip(ghi/hourly_clear[:,:,0].clip(20),0,1.5)
    dhi=ghi*np.clip(1-.82*kt,.12,1.)
    dni=np.where(hourly_cos>.05,(ghi-dhi)/hourly_cos.clip(.05),0.)
    ghi=np.where(hourly_cos>0,ghi,0.)
    dhi=np.where(hourly_cos>0,dhi,0.)
    u,w=v["wind_u_ms"],v["wind_v_ms"]
    data=np.stack((ghi,dni,dhi,np.hypot(u,w),u,w,v["temp_c"]-273.15,v["rh_pct"],v["pressure_hpa"]/100),-1)
    x=data[:,window_idx]
    t=pd.DatetimeIndex(target[:,1:-1].ravel(),tz="UTC")
    geo=2*np.pi*(t.hour.to_numpy()/24+t.minute.to_numpy()/1440+lon[:,None]/360)
    geo=geo.reshape(count,horizon,5)
    year=np.broadcast_to((2*np.pi*t.dayofyear.to_numpy()/365.25).reshape(horizon,5),geo.shape)
    alpha=np.broadcast_to(np.arange(1,6)/6,geo.shape)
    phase=np.stack((c[:,:,1:-1],np.diff(c,axis=-1)[:,:,:5],c[:,:,1:-1]>0,alpha,4*alpha*(1-alpha),
                    np.sin(np.pi*alpha),np.sin(geo),np.cos(geo),np.sin(2*geo),np.cos(2*geo),
                    np.sin(year),np.cos(year)),-1)
    static=np.zeros((count,4),np.float32)
    static[:,0]=np.log1p(elev.clip(0))/9
    def repeated(value):
        return np.repeat(value[:,None],horizon,axis=1)
    pack=dict(x=x,x_mask=np.ones_like(x,dtype=bool),clear=cs,cosine=c,hour_clear=hourly_clear[:,window_idx],
              phase=phase,sphere=repeated(xyz),static=repeated(static),climate=np.zeros((count,horizon,10)),
              class_id=np.full((count,horizon),31),elevation=repeated(elev),cr_macro=repeated(macro))
    return {k:array.reshape(count*horizon,*array.shape[2:]) for k,array in pack.items()}


def infer(fields, grid, hours_utc, start, args, seed, nc):
    import torch

    from .cr_agent import Lookup, state
    from .evaluator import fp32
    from .interfaces import WindowBatch
    from .physics import project

    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    torch.backends.cudnn.allow_tf32=False
    torch.set_float32_matmul_precision("highest")
    loaded,hashes=models(args,seed)
    hours=loaded["solar"].model.cfg.hours
    generator=torch.Generator(device=args.device).manual_seed(seed)
    lookup=Lookup(json.loads(args.table.read_text()),args.device)
    gpu_seconds=0.
    regions={name: ((np.abs(LAT-a)).argmin()*len(LON)+(np.abs(LON-b)).argmin())
             for name,(a,b) in REGIONS.items()}
    region_output={}
    all_sums=np.zeros((3,9),np.float64)
    limits=(np.full((3,9),np.inf),np.full((3,9),-np.inf))
    with torch.inference_mode(),fp32(args.device):
        for row in range(args.first_row,args.last_row):
            offset=row*len(LON)
            features=block_features(fields,hours_utc,start,args.horizon,offset,len(LON),grid,hours)
            blocks=[]
            for lo in range(0,len(features["x"]),args.batch):
                hi=min(lo+args.batch,len(features["x"]))
                b=WindowBatch({k:torch.as_tensor(v[lo:hi],device=args.device)
                               for k,v in features.items()},hours).features
                torch.cuda.synchronize()
                tick=time.perf_counter()
                s=loaded["solar"]
                w=loaded["wind"]
                sun=s.model(b,flow_context=True)
                wind=w.model(b)["quantiles"]
                q=torch.cat((sun["quantiles"][:,:,:3],wind[:,:,3:]),dim=2)[...,[0,4,8]]
                q=torch.stack([project(q[...,j],b["clear"],b["cosine"]) for j in range(3)],-1)
                daylight=(b["cosine"][:,1:-1]>0).any(1)
                if daylight.any():
                    b_day={key:value[daylight] for key,value in b.items()}
                    s_day={key:value[daylight] for key,value in sun.items()}
                    median,spread,residual=s.flow.latent(b_day,s_day,16,generator)
                    regime,terrain,relative=state(b_day,hours,spread)
                    scale=lookup(regime,b_day["cr_macro"],terrain,relative,climate=True)
                    width=spread*s.flow.output_scale
                    width[...,0]=spread[...,0]*scale[:,None]
                    paths=s.flow.reconstruct(b_day,s.model.anchor,median,width,residual)
                    tails=torch.quantile(paths[:,:,1:-1,0].contiguous(),torch.tensor([.1,.9],device=args.device),dim=1)
                    center=q[daylight,1:-1,0,1]
                    q[daylight,1:-1,0,0]=tails[0].minimum(center)
                    q[daylight,1:-1,0,2]=tails[1].maximum(center)
                torch.cuda.synchronize()
                gpu_seconds+=time.perf_counter()-tick
                blocks.append(q.cpu().numpy())
            full=np.concatenate(blocks).reshape(len(LON),args.horizon,7,9,3)
            values=full[:,:,:6].reshape(len(LON),args.horizon*6,9,3)
            if not np.isfinite(values).all() or (np.diff(values,axis=-1)<0).any():
                raise ValueError(f"Invalid quantile grid at row {row}")
            # Use exactly the 719 consecutive median ramps within the published time range.
            ramp=np.quantile(np.abs(np.diff(values[:,:,:,1],axis=1)),[.95,.99],axis=1)
            for j,name in enumerate(NAMES):
                nc[name][:,:,row,:]=values[:,:,j,:].transpose(2,1,0)
                nc[name+"_median_ramp"][:,row,:]=ramp[:,:,j]
            all_sums+=values.sum(axis=(0,1),dtype=np.float64).T
            np.minimum(limits[0],values.min(axis=(0,1)).T,out=limits[0])
            np.maximum(limits[1],values.max(axis=(0,1)).T,out=limits[1])
            for region,cell in regions.items():
                if offset<=cell<offset+len(LON):
                    j=cell-offset
                    region_output[region]=dict(lat=float(LAT[row]),lon=float(LON[j]),
                        time_mean_p10_median_p90=values[j].mean(0).tolist(),median_ramp_q95_q99=ramp[:,j].T.tolist())
            if row%5==0:
                print(f"rows done {row-args.first_row+1}; synchronized GPU seconds {gpu_seconds:.2f}",flush=True)
    shape=(args.last_row-args.first_row,len(LON),args.horizon*6)
    return dict(gpu_seconds=gpu_seconds,global_time_mean=(all_sums/np.prod(shape)).tolist(),variables=list(NAMES),
                global_min=limits[0].tolist(),global_max=limits[1].tolist(),regions=region_output,
                cell_count=shape[0]*shape[1],windows=shape[0]*shape[1]*args.horizon),hashes


def output_file(path, times, init):
    from netCDF4 import Dataset

    nc=Dataset(path,"w",format="NETCDF4")
    attributes(nc,"GlobalMet-10-Rec",
        "Prospective NOAA GFS downscaling on one-degree global grid cells.", "NOAA GFS 0.25 degree", "CC0-1.0 (NOAA source)")
    nc.time_coverage_start=times[0].isoformat()
    nc.time_coverage_end=times[-1].isoformat()
    nc.time_coverage_resolution="PT10M"
    nc.forecast_reference_time=init.isoformat()
    nc.cr_agent="Validation-frozen GHI flow interval; interval contains frozen point median"
    nc.ramp_definition="Quantiles of absolute consecutive 10-minute median differences over the published period"
    dims={"quantile":3,"ramp_quantile":2,"time":len(times),"lat":len(LAT),"lon":len(LON)}
    for name,size in dims.items():
        nc.createDimension(name,size)
    temporal(nc,times)
    for name,levels,units in (("lat",LAT,"degrees_north"),("lon",LON,"degrees_east")):
        v=nc.createVariable(name,"f8",(name,))
        v.setncatts(dict(units=units,standard_name={"lat":"latitude","lon":"longitude"}[name],bounds=name+"_bnds"))
        v[:]=levels
        bounds=nc.createVariable(name+"_bnds","f8",(name,"bnds"))
        bounds[:]=np.column_stack((levels-.5,levels+.5))
    for name,values in (("quantile",[.1,.5,.9]),("ramp_quantile",[.95,.99])):
        v=nc.createVariable(name,"f4",(name,))
        v.long_name="probability associated with "+name.replace("_"," ")
        v.units="1"
        v[:]=values
    flag=nc.createVariable("gfs_input_cadence_flag","i1",("time",))
    flag.flag_values=np.array([0,1,2],dtype=np.int8)
    flag.flag_meanings="native_hourly_context resampled_context resampled_anchor"
    flag.long_name="Input cadence of the anchor and fourteen-hour model context"
    issue_lead=(times.asi8-init.value)//HOUR
    flag[:]=np.where(issue_lead>=120,2,np.where(issue_lead+7>120,1,0))
    for name in NAMES:
        v=nc.createVariable(name,"f4",("quantile","time","lat","lon"),zlib=True,complevel=1,
                            chunksizes=(1,min(120,len(times)),1,360),fill_value=-9999.)
        physical_attrs(v,name,"time: point")
        v.coverage_content_type="modelResult"
        v.ancillary_variables="gfs_input_cadence_flag"
        ramp=nc.createVariable(name+"_median_ramp","f4",("ramp_quantile","lat","lon"),zlib=True,complevel=1)
        ramp.setncatts(dict(units=FIELDS[name][1],long_name="absolute 10-minute median ramp quantile of "+FIELDS[name][2]))
    return nc


def run(args):
    start=pd.Timestamp(args.start).tz_convert("UTC")
    init=pd.Timestamp(args.init).tz_convert("UTC")
    if init!=init.floor("6h") or start!=start.floor("h") or pd.Timestamp.now(tz="UTC")>=start:
        raise ValueError("Need a synoptic cycle and a future hourly valid start")
    if not 0<=args.first_row<args.last_row<=len(LAT) or not 1<=args.horizon<=120:
        raise ValueError("Invalid inference dimensions")
    for path,expected in ((args.table,TABLE_SHA),(args.solar_checkpoint,args.solar_sha256),
                          (args.wind_checkpoint,args.wind_sha256)):
        if digest(path)!=expected:
            raise ValueError(f"Frozen input checksum mismatch: {path.name}")
    table=json.loads(args.table.read_text())
    raster_sha=digest(args.raster)
    if raster_sha!=table["config"]["koppen_sha256"]:
        raise ValueError("Climate classification raster does not match the calibration fingerprint")
    lead=int((start-init)/pd.Timedelta(hours=1))
    low,high=lead-6,lead+args.horizon+7
    config=dict(init=init.isoformat(),start=start.isoformat(),horizon=args.horizon,padding=[-6,args.horizon+7],
        crop=[args.first_row,args.last_row],batch=args.batch,allow_tail=args.allow_resampled_tail,
        solar=args.solar_sha256,wind=args.wind_sha256,cr_agent_sha256=TABLE_SHA,raster_sha256=raster_sha)
    key=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()
    seed=int(key[:8],16)&0x7fffffff
    args.out.mkdir(parents=True,exist_ok=True)
    with (args.out/".publish.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        final=args.out/key
        if final.exists():
            raise FileExistsError("This issue has already been published")
        clock=time.perf_counter()
        began=now()
        fields,provenance=load_inputs(args.cache/init.strftime("%Y%m%d%H"),low,high,args.allow_resampled_tail)
        hours=pd.date_range(init+pd.Timedelta(hours=low),init+pd.Timedelta(hours=high),freq="h")
        times=pd.date_range(start,periods=args.horizon*6,freq="10min")
        staging=args.out/("."+key+".staging")
        staging.mkdir(exist_ok=False)
        ncpath=staging/"globalmet10_rec.nc"
        grid=setup_grid(args.raster)
        inference_start=time.perf_counter()
        with output_file(ncpath,times,init) as nc:
            summary,hashes=infer(fields,grid,hours,start,args,seed,nc)
        completed=now()
        summary["inference_wall_seconds"]=time.perf_counter()-inference_start
        summary["cells_per_second"]=summary["cell_count"]/summary["inference_wall_seconds"]
        if pd.Timestamp(completed)>=start:
            raise ValueError("Prospective gate failed: inference did not complete before valid start")
        (staging/"summary.json").write_text(json.dumps(summary,indent=2))
        (staging/"source_manifest.json").write_text(json.dumps(provenance,indent=2))
        log=args.out/"predict_log.jsonl"
        prev=None
        if log.exists():
            for entry in log.read_bytes().splitlines():
                if json.loads(entry)["prev_log_sha256"]!=prev:
                    raise ValueError("Invalid prior issue hash chain")
                prev=hashlib.sha256(entry).hexdigest()
        receipt=dict(schema_version=1,idempotency_key=key,flow_seed=seed,git_commit=commit_id(),
            config=config,provider="NOAA GFS",forecast_init_utc=init.isoformat(),valid_start_utc=start.isoformat(),
            begin_utc=began,inference_done_utc=completed,elapsed_wall_seconds=time.perf_counter()-clock,
            artifact_directory=key,prev_log_sha256=prev,checkpoint_sha256=hashes,
            outputs={p.name:dict(sha256=digest(p),bytes=p.stat().st_size) for p in staging.iterdir()})
        (staging/"receipt.json").write_text(json.dumps(receipt,indent=2))
        staging.rename(final)
        append(log,receipt)
        print(json.dumps(receipt),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("cache","out","table","raster","solar_checkpoint","wind_checkpoint"):
        parser.add_argument("--"+name.replace("_","-"),type=Path,required=True)
    parser.add_argument("--solar-sha256",default=SOLAR_SHA)
    parser.add_argument("--wind-sha256",default=WIND_SHA)
    parser.add_argument("--init",required=True)
    parser.add_argument("--start",required=True)
    parser.add_argument("--horizon",type=int,default=120)
    parser.add_argument("--first-row",type=int,default=0)
    parser.add_argument("--last-row",type=int,default=len(LAT))
    parser.add_argument("--batch",type=int,default=512)
    parser.add_argument("--device",default="cuda")
    parser.add_argument("--allow-resampled-tail",action="store_true")
    args=parser.parse_args()
    args.fixture=False
    run(args)


if __name__=="__main__":
    main()
