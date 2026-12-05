"""Bounded, snapshot-aware CLI for a local meteorological lakehouse."""
import argparse
from datetime import date, datetime
import json
from pathlib import Path
import sys
from uuid import uuid4

import duckdb

from .audit import run_audit
from .lake import ROOT, CONFIG, Lakehouse, quote, sha256, read_json

MAX_INLINE_BYTES=8192
MAX_INLINE_ROWS=50
MAX_EXPORT_ROWS=1_000_000

def catalog(lake,snapshot):
    manifest=lake.manifest(snapshot)
    fields=lake.rules(snapshot)["fields"]
    sources={}
    for part in manifest["partitions"]:
        info=sources.setdefault(part["source"],{"stations":0,"rows":0,"variables":set()})
        info["stations"]+=1
        info["rows"]+=part["rows"]
        info["variables"].update(name for name,n in part["valid"].items() if n and name in fields)
    for info in sources.values():
        info["variables"]=sorted(info["variables"])
    return dict(snapshot_id=snapshot,batch_id=manifest["batch_id"],schema_version=lake.rules(snapshot)["schema_version"],
                rows=manifest["rows"],stations=len(manifest["partitions"]),sources=sources,
                variables=list(fields),admission_rejections=len(manifest["rejected"]))

def profile(lake,snapshot,source,variable):
    fields=lake.rules(snapshot)["fields"]
    if variable not in fields:
        raise ValueError(f"Unknown variable: {variable}")
    spec=fields[variable]
    col=f'"{variable}"'
    with lake.connection(snapshot) as conn:
        total,valid,stations,valid_stations,start,end,quantiles=conn.execute(f"""
            SELECT count(*), count({col}), count(DISTINCT station_id),
                   count(DISTINCT station_id) FILTER (WHERE {col} IS NOT NULL),
                   min(timestamp_utc), max(timestamp_utc),quantile_cont({col},[0.05,0.5,0.95])
            FROM observations WHERE source=?""",[source]).fetchone()
        if not total:
            raise ValueError(f"Unknown source: {source}")
        bounds=conn.execute("""SELECT min(lat),max(lat),min(lon),max(lon)
            FROM station_metadata WHERE source=?""",[source]).fetchone()
        surfaces=dict(conn.execute("SELECT surface,count(*) FROM station_metadata WHERE source=? GROUP BY surface",[source]).fetchall())
        audit_present=conn.execute("SELECT count(*) FROM duckdb_views() WHERE view_name='quarantine'").fetchone()[0]>0
        flags=[]
        if audit_present:
            flags=conn.execute("""SELECT reason,count(*),sum(affected_count)
                FROM quarantine WHERE source=? AND variable=? GROUP BY reason ORDER BY reason""",[source,variable]).fetchall()
    return dict(snapshot_id=snapshot,source=source,variable=variable,field_id=spec["id"],unit=spec["unit"],
                rows=total,valid=valid,missing=total-valid,coverage=valid/total,stations=stations,
                valid_stations=valid_stations,time_range=[start,end],quantiles=dict(zip(["p05","p50","p95"],quantiles or [None]*3)),
                spatial=dict(lat_min=bounds[0],lat_max=bounds[1],lon_min=bounds[2],lon_max=bounds[3],surface=surfaces),
                qa_audit_available=audit_present,qa={reason:{"events":events,"observation_flags":marked}
                    for reason,events,marked in flags},
                missingness={"undifferentiated_upstream_or_structural":total-valid})

def serial(value):
    if isinstance(value,(date,datetime)):
        return value.isoformat()
    raise TypeError(type(value).__name__)

def query(lake,snapshot,variables,sources,intersection,limit,artifact=False):
    fields=lake.rules(snapshot)["fields"]
    if not variables or len(set(variables))!=len(variables) or not set(variables)<=fields.keys():
        raise ValueError("Use unique canonical variables")
    if len(variables)>24:
        raise ValueError("Choose at most 24 variables per query")
    max_rows=MAX_EXPORT_ROWS if artifact else MAX_INLINE_ROWS
    if not 1<=limit<=max_rows:
        raise ValueError(f"limit must be 1–{max_rows}; use --artifact for a larger bounded result")
    with lake.connection(snapshot) as conn:
        selected=list(dict.fromkeys(sources or []))
        if selected:
            known={row[0] for row in conn.execute("SELECT DISTINCT source FROM station_metadata").fetchall()}
            if unknown:=set(selected)-known:
                raise ValueError(f"Unknown sources: {', '.join(sorted(unknown))}")
        if intersection:
            lake.intersection(conn,variables)
        relation="gold_intersection" if intersection else "observations"
        names=", ".join(f'"{name}"' for name in variables)
        where="WHERE source IN ("+",".join("?" for _ in selected)+")" if selected else ""
        params=selected
        sql=f"SELECT timestamp_utc,source,station_id,{names} FROM {relation} {where} ORDER BY timestamp_utc,source,station_id"
        reply=dict(snapshot_id=snapshot,sources=selected,intersection=intersection,variables=variables,limit=limit)
        if artifact:
            directory=lake.root/"artifacts"/snapshot
            directory.mkdir(parents=True,exist_ok=True)
            target=directory/f"query-{uuid4().hex}.parquet"
            temporary=target.with_suffix(".part")
            count=conn.execute(f"SELECT count(*) FROM ({sql} LIMIT {limit+1})",params).fetchone()[0]
            try:
                conn.execute(f"COPY ({sql} LIMIT {limit}) TO {quote(temporary)} (FORMAT PARQUET)",params)
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
            return {**reply,"artifact":str(target),"sha256":sha256(target),"returned":min(count,limit),"truncated":count>limit}
        cursor=conn.execute(f"{sql} LIMIT {limit+1}",params)
        columns=[col[0] for col in cursor.description]
        fetched=cursor.fetchall()
        rows=[]
        # Bound serialized rows even when a caller requests the full inline allowance.
        for row in fetched[:limit]:
            rows.append(dict(zip(columns,row)))
            if len(json.dumps(rows,default=serial).encode())>MAX_INLINE_BYTES-1024:
                rows.pop()
                break
    return {**reply,"rows":rows,"returned":len(rows),"truncated":len(fetched)>len(rows)}

def main(argv=None):
    parser=argparse.ArgumentParser(description="Query, inspect or audit a pinned weather snapshot.",
      epilog="Examples: catalog --json; profile --source dwd --variable ghi_wm2 --json; query --variables ghi_wm2,wind_speed_ms --intersection --json")
    parser.add_argument("--warehouse",type=Path,default=ROOT/"warehouse")
    parser.add_argument("--config",type=Path,default=CONFIG)
    sub=parser.add_subparsers(dest="command",required=True)
    commands={name:sub.add_parser(name) for name in ("catalog","profile","query","audit","rollback","ingest")}
    for name, command in commands.items():
        command.add_argument("--json",action="store_true")
        if name not in {"rollback","ingest"}:
            command.add_argument("--snapshot")
    commands["profile"].add_argument("--source",required=True)
    commands["profile"].add_argument("--variable",required=True)
    commands["query"].add_argument("--source",action="append",help="Repeat to select multiple sources")
    commands["query"].add_argument("--variables",required=True)
    commands["query"].add_argument("--intersection",action="store_true")
    commands["query"].add_argument("--limit",type=int,default=20)
    commands["query"].add_argument("--artifact",action="store_true")
    commands["rollback"].add_argument("--batch-id",required=True,help="Switch to the snapshot last published as this batch")
    commands["ingest"].add_argument("--kit",type=Path,default=ROOT.parent/"met10min_kit")
    commands["ingest"].add_argument("--snapshot",default="s0001")
    commands["ingest"].add_argument("--batch-id",default="global_v1")
    args=parser.parse_args(argv)
    lake=Lakehouse(args.warehouse,args.config)
    snapshot=None
    try:
        if args.command=="ingest":
            m=lake.publish(args.kit,args.snapshot,args.batch_id)
            output={k:m[k] for k in ("snapshot_id","batch_id","rows")}
            output["stations"]=len(m["partitions"])
        elif args.command=="rollback":
            snapshot=lake.snapshot_id()
            output=lake.rollback(args.batch_id)
        else:
            snapshot=lake.snapshot_id(args.snapshot)
            if args.command=="catalog":
                output=catalog(lake,snapshot)
            elif args.command=="profile":
                output=profile(lake,snapshot,args.source,args.variable)
            elif args.command=="query":
                output=query(lake,snapshot,args.variables.split(","),args.source,args.intersection,args.limit,args.artifact)
            else:
                output=run_audit(lake,snapshot)
    except (OSError,ValueError,KeyError,duckdb.Error) as error:
        diagnostic={"snapshot_id":snapshot,"error":str(error)}
        print(json.dumps(diagnostic) if args.json else f"met10min: {error}",file=sys.stderr)
        return 1
    print(json.dumps(output,default=serial,ensure_ascii=False,indent=None if args.json else 2))
    return 0

if __name__=="__main__":
    sys.exit(main())
