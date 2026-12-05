"""Verify contiguous latitude shards and atomically publish the global GFS issue."""
import argparse
import hashlib
import json
from pathlib import Path
from shutil import copyfile
import tempfile

from netCDF4 import Dataset
import numpy as np
import pandas as pd

from .daily_forecast_10min import append, commit_id, digest
from .global_5day import LAT, LON, NAMES, now, output_file


def assemble(shards, out, checker):
    import fcntl
    import subprocess
    import time

    entries=[]
    for location in shards:
        issue=json.loads((location/"receipt.json").read_text())
        for name,meta in issue["outputs"].items():
            if digest(location/name)!=meta["sha256"]:
                raise ValueError(f"Corrupted shard payload: {name}")
        summary=json.loads((location/"summary.json").read_text())
        entries.append((issue,summary,location))
    entries.sort(key=lambda entry:entry[0]["config"]["crop"])
    config={name:value for name,value in entries[0][0]["config"].items() if name!="crop"}
    manifest=entries[0][0]["outputs"]["source_manifest.json"]["sha256"]
    verify_sha=entries[0][0]["checkpoint_sha256"]
    next_row=0
    for receipt,summary,_ in entries:
        settings=receipt["config"].copy()
        first,last=settings.pop("crop")
        if (first!=next_row or last<=first or settings!=config or receipt["checkpoint_sha256"]!=verify_sha or
                receipt["outputs"]["source_manifest.json"]["sha256"]!=manifest or
                summary["cell_count"]!=(last-first)*len(LON)):
            raise ValueError("Gaps, overlaps or conflicting shard provenance")
        next_row=last
    if next_row!=len(LAT):
        raise ValueError("Shards do not cover the globe")
    key=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()
    out.mkdir(parents=True,exist_ok=True)
    with (out/".publish.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        final=out/key
        if final.exists():
            raise FileExistsError("Global issue already published")
        log=out/"predict_log.jsonl"
        prev=None
        if log.exists():
            for row in log.read_bytes().splitlines():
                if json.loads(row)["prev_log_sha256"]!=prev:
                    raise ValueError("Forecast hash chain is corrupt")
                prev=hashlib.sha256(row).hexdigest()
        staging=Path(tempfile.mkdtemp(prefix=".global-",dir=out))
        init,start=map(pd.Timestamp,(config["init"],config["start"]))
        start_clock=time.perf_counter()
        times=pd.date_range(start,periods=config["horizon"]*6,freq="10min")
        ncfile=staging/"globalmet10_rec.nc"
        with output_file(ncfile,times,init) as product:
            for receipt,summary,location in entries:
                first,last=receipt["config"]["crop"]
                with Dataset(location/"globalmet10_rec.nc") as shard:
                    for row in range(first,last):
                        for name in NAMES:
                            data=shard[name][:,:,row,:]
                            ramps=shard[name+"_median_ramp"][:,row,:]
                            if (np.ma.getmaskarray(data).any() or np.ma.getmaskarray(ramps).any()
                                    or not np.isfinite(data).all() or not np.isfinite(ramps).all()):
                                raise ValueError("Nonfinite or missing data in global output")
                            product[name][:,:,row,:]=data
                            product[name+"_median_ramp"][:,row,:]=ramps
        merge_seconds=time.perf_counter()-start_clock
        with (staging/"cf_check.log").open("w") as diagnostics:
            subprocess.run([str(checker),"-t","cf:1.8","-c","strict",str(ncfile)],
                           stdout=diagnostics,stderr=subprocess.STDOUT,check=True)
        end=max(pd.Timestamp(receipt["inference_done_utc"]) for receipt,_,_ in entries)
        begin=min(pd.Timestamp(receipt["begin_utc"]) for receipt,_,_ in entries)
        finished=now()
        if end>=start or pd.Timestamp(finished)>=start:
            raise ValueError("Global issue missed the prospective deadline")
        summaries=[summary for _,summary,_ in entries]
        gpu_wall=(end-begin).total_seconds()
        summary=dict(
            shape=[len(times),len(LAT),len(LON)], cell_count=len(LAT)*len(LON),
            parallel_window_wall_seconds=gpu_wall, cells_per_second=len(LAT)*len(LON)/gpu_wall,
            gpu_synchronized_seconds=sum(s["gpu_seconds"] for s in summaries),
            merge_seconds=merge_seconds,
            variables=list(NAMES),
            global_grid_cell_time_mean=np.average([s["global_time_mean"] for s in summaries],
                    weights=[s["cell_count"] for s in summaries],axis=0).tolist(),
            global_min=np.min([s["global_min"] for s in summaries],axis=0).tolist(),
            global_max=np.max([s["global_max"] for s in summaries],axis=0).tolist(),
            regions={name:info for s in summaries for name,info in s["regions"].items()})
        (staging/"summary.json").write_text(json.dumps(summary,indent=2))
        copyfile(entries[0][2]/"source_manifest.json",staging/"source_manifest.json")
        receipt=dict(schema_version=1,idempotency_key=key,prev_log_sha256=prev,
            forecast_init_utc=init.isoformat(),valid_start_utc=start.isoformat(),inference_done_utc=end.isoformat(),
            verified_utc=finished,git_commit=commit_id(),provider="NOAA GFS",config=config,
            checkpoint_sha256=verify_sha,artifact_directory=key,
            shards=[dict(crop=item["config"]["crop"],flow_seed=item["flow_seed"],
                    receipt_sha256=digest(location/"receipt.json")) for item,_,location in entries],
            outputs={file.name:dict(sha256=digest(file),bytes=file.stat().st_size) for file in staging.iterdir()})
        (staging/"receipt.json").write_text(json.dumps(receipt,indent=2))
        staging.rename(final)
        append(log,receipt)
        print(json.dumps(receipt))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--checker",type=Path,required=True)
    parser.add_argument("shards",type=Path,nargs="+")
    args=parser.parse_args()
    assemble(args.shards,args.out,args.checker)
