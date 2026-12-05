"""Local, versioned snapshot storage and DuckDB query views."""
from contextlib import contextmanager
import csv
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile, TemporaryDirectory

import duckdb
import yaml

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT/"canonical_config.yaml"
KEY = ("timestamp_utc","source","station_id")

def identifier(value):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}",value):
        raise ValueError(f"Invalid identifier: {value!r}")
    return value

def quote(value):
    return "'" + str(value).replace("'", "''") + "'"

def sha256(path):
    digest=hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1<<20),b""):
            digest.update(block)
    return digest.hexdigest()

def read_json(path):
    return json.loads(Path(path).read_text())

def write_json(path, value):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as stream:
        json.dump(value,stream,indent=2,ensure_ascii=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name,path)
    sync_directory(path.parent)

def sync_directory(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def sync_tree(path):
    for directory, _, files in os.walk(path,topdown=False):
        for file in files:
            with open(Path(directory)/file,"rb") as stream:
                os.fsync(stream.fileno())
        sync_directory(directory)

def config(path=CONFIG):
    document=yaml.safe_load(Path(path).read_text())
    fields=document["fields"]
    ids=set()
    for name, spec in fields.items():
        if not re.fullmatch(r"[a-z][a-z0-9_]*",name) or name in KEY:
            raise ValueError(f"Invalid feature name: {name}")
        if spec["type"] not in {"DOUBLE","FLOAT","INTEGER","BIGINT"} or spec["id"] in ids:
            raise ValueError(f"Invalid or repeated field definition: {name}")
        ids.add(spec["id"])
    return document

def admit_native(minutes, contract):
    target=contract["target_minutes"]
    return (isinstance(minutes,int) and not isinstance(minutes,bool) and minutes>0
            and target%minutes==0 and minutes in contract["accepted_native_minutes"])

def projection_names(available, fields):
    columns=[]
    for name,spec in fields.items():
        expr=f'"{name}"' if name in available else "NULL"
        columns.append(f'CAST({expr} AS {spec["type"]}) AS "{name}"')
    return ", ".join(columns)

def connect_data(path=None):
    conn=duckdb.connect(str(path) if path else ":memory:", read_only=path is not None,
                        config={"threads":4,"memory_limit":"1GB","allow_unsigned_extensions":False})
    conn.execute("SET TimeZone='UTC'")
    return conn

class Lakehouse:
    def __init__(self, root=ROOT/"warehouse", config_path=CONFIG):
        self.root=Path(root).resolve()
        self.config_path=Path(config_path)
        self.pointer=self.root/"current.json"

    def snapshot_id(self, requested=None):
        return identifier(requested if requested else read_json(self.pointer)["snapshot_id"])

    def path(self, snapshot):
        return self.root/"snapshots"/identifier(snapshot)

    def manifest(self, snapshot):
        return read_json(self.path(snapshot)/"snapshot_manifest.json")

    @contextmanager
    def writer(self):
        self.root.mkdir(parents=True,exist_ok=True)
        with (self.root/".publish.lock").open("a") as stream:
            fcntl.flock(stream,fcntl.LOCK_EX)
            yield

    def _switch(self, target, action):
        state=read_json(self.pointer) if self.pointer.exists() else {"history":[],"snapshot_id":None}
        previous=state["snapshot_id"]
        state["history"].append({"action":action,"from":previous,"to":target})
        state["snapshot_id"]=target
        write_json(self.pointer,state)
        return previous

    def rollback(self, batch_id):
        with self.writer():
            current=self.snapshot_id()
            history=read_json(self.pointer)["history"]
            published={event["to"] for event in history if event["action"]=="publish"}
            matches=[snapshot for snapshot in published if self.manifest(snapshot)["batch_id"]==batch_id]
            if len(matches)!=1:
                raise ValueError(f"Unknown or ambiguous published batch: {batch_id}")
            target=matches[0]
            if target!=current:
                self._switch(target,"rollback")
            return {"snapshot_id":target,"previous":current,"batch_id":batch_id}

    def publish(self, kit, snapshot="s0001", batch_id="global_v1"):
        kit=Path(kit)
        dataset=kit/"global_v1"
        raw=kit/"raw_global_v1"
        source_manifest=read_json(dataset/"dataset_manifest.json")
        catalog=read_json(raw/"dataset_catalog.json")
        rules=config(self.config_path)
        identifier(snapshot)
        identifier(batch_id)
        target=self.path(snapshot)
        with self.writer():
            if target.exists():
                raise FileExistsError(target)
            history=read_json(self.pointer)["history"] if self.pointer.exists() else []
            if any(self.manifest(event["to"])["batch_id"]==batch_id for event in history if event["action"]=="publish"):
                raise ValueError(f"Batch already published: {batch_id}")
            target.parent.mkdir(parents=True,exist_ok=True)
            with TemporaryDirectory(dir=self.root,prefix=".stage-") as temporary:
                stage=Path(temporary)
                bronze=[]
                stations=[]
                with (dataset/"stations_metadata.csv").open() as stream:
                    for row in csv.DictReader(stream):
                        source,station=row["source"],row["station_id"]
                        spec=catalog[source][station]
                        row.update(surface=spec["surface"],region=spec["region"],spatial_kind="point",crs="EPSG:4326")
                        stations.append(row)
                        for item in spec["files"]:
                            path=raw/identifier(source)/item["file"]
                            if path.resolve().parent!=(raw/source).resolve():
                                raise ValueError("Raw manifest path escapes source directory")
                            bronze.append(dict(source=source,station_id=station,file=item["file"],url=item["url"],
                                               sha256=sha256(path),bytes=path.stat().st_size))
                write_json(stage/"bronze"/"manifest.json",{"snapshot_id":snapshot,"files":bronze})
                entries, rejected=[],[]
                station_map={(row["source"],row["station_id"]):row for row in stations}
                for item in source_manifest["partitions"]:
                    source,station=map(identifier,(item["source"],item["station_id"]))
                    row=station_map[(source,station)]
                    if not admit_native(int(row["native_freq_min"]),rules["temporal"]):
                        rejected.append(dict(source=source,station_id=station,reason="TEMPORAL_NON_DIVISOR",
                                             rule_version=rules["audit"]["version"]))
                        continue
                    if not -90<=float(row["lat"])<=90 or not -180<=float(row["lon"])<=180:
                        raise ValueError(f"Invalid spatial metadata for {source}/{station}")
                    relative=Path("observations")/f"source={source}"/f"station={station}.parquet"
                    destination=stage/"silver"/relative
                    destination.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(dataset/relative,destination)
                    checksum=sha256(destination)
                    if checksum!=sha256(dataset/relative):
                        raise ValueError(f"Partition changed during copy: {relative}")
                    entries.append(dict(item,path=str(destination.relative_to(stage)),sha256=checksum))
                if not entries:
                    raise ValueError("No eligible Silver partitions")
                accepted={(row["source"],row["station_id"]) for row in entries}
                stations=[row for row in stations if (row["source"],row["station_id"]) in accepted]
                with (stage/"stations.csv").open("w",newline="") as stream:
                    writer=csv.DictWriter(stream,fieldnames=list(stations[0]))
                    writer.writeheader()
                    writer.writerows(stations)
                shutil.copyfile(self.config_path,stage/"canonical_config.yaml")
                manifest=dict(snapshot_id=snapshot,batch_id=batch_id,parent=history[-1]["to"] if history else None,
                              rows=sum(row["rows"] for row in entries),partitions=entries,
                              bronze_sha256=sha256(stage/"bronze"/"manifest.json"),
                              schema_sha256=sha256(stage/"canonical_config.yaml"),rejected=rejected)
                write_json(stage/"snapshot_manifest.json",manifest)
                db=duckdb.connect(str(stage/"lakehouse.duckdb"))
                try:
                    db.execute("CREATE TABLE station_metadata AS SELECT * FROM read_csv_auto("+quote(stage/"stations.csv")+
                               ",types={'station_id':'VARCHAR', 'source':'VARCHAR'})")
                    db.execute("CREATE TABLE snapshot_info AS SELECT ? AS snapshot_id, ? AS batch_id",[snapshot,batch_id])
                    paths=[str(stage/row["path"]) for row in entries]
                    count,distinct,offgrid=db.execute("""SELECT count(*),count(DISTINCT (source,station_id,timestamp_utc)),
                        count(*) FILTER (WHERE epoch_us(timestamp_utc) % 600000000 != 0 OR timestamp_utc IS NULL)
                        FROM read_parquet(?,hive_partitioning=false,union_by_name=true)""",[paths]).fetchone()
                    if count!=manifest["rows"] or count!=distinct or offgrid:
                        raise ValueError("Silver validation failed")
                finally:
                    db.close()
                sync_tree(stage)
                stage.rename(target)
                sync_directory(target.parent)
                self._switch(snapshot,"publish")
        return manifest

    def rules(self, snapshot):
        old=config(self.path(snapshot)/"canonical_config.yaml")
        current=config(self.config_path)
        by_id={row["id"]:(name,row) for name,row in current["fields"].items()}
        for name,row in old["fields"].items():
            if row["id"] not in by_id or by_id[row["id"]][0]!=name:
                raise ValueError("Renaming or removing a published field requires a migration")
            candidate=by_id[row["id"]][1]
            if (candidate["type"],candidate["unit"])!=(row["type"],row["unit"]):
                raise ValueError("Changing a published field type or unit requires a migration")
        return {**old,"schema_version":current["schema_version"],"fields":current["fields"]}

    @contextmanager
    def connection(self, snapshot):
        path=self.path(snapshot)
        manifest=self.manifest(snapshot)
        fields=self.rules(snapshot)["fields"]
        conn=connect_data(path/"lakehouse.duckdb")
        try:
            files=", ".join(quote(path/row["path"]) for row in manifest["partitions"])
            scan=f"read_parquet([{files}],hive_partitioning=false,union_by_name=true)"
            available={row[0] for row in conn.execute(f"DESCRIBE SELECT * FROM {scan}").fetchall()}
            columns=projection_names(available,fields)
            conn.execute(f"CREATE TEMP VIEW observations AS SELECT timestamp_utc,source,station_id,{columns} FROM {scan}")
            self.intersection(conn,["ghi_wm2","wind_speed_ms"])
            quarantine=self.root/"audit"/snapshot/"quarantine.parquet"
            if quarantine.is_file():
                conn.execute(f"CREATE TEMP VIEW quarantine AS SELECT * FROM read_parquet({quote(quarantine)})")
            from .gold import register_gold_views
            register_gold_views(conn,self,snapshot)
            yield conn
        finally:
            conn.close()

    @staticmethod
    def intersection(conn, fields):
        if not fields or any(not re.fullmatch(r"[a-z][a-z0-9_]*",name) for name in fields):
            raise ValueError("Invalid intersection fields")
        names=", ".join(f'"{name}"' for name in fields)
        guards=" AND ".join(f'"{name}" IS NOT NULL' for name in fields)
        conn.execute(f"CREATE OR REPLACE TEMP VIEW gold_intersection AS SELECT timestamp_utc,source,station_id,{names} "
                     f"FROM observations WHERE {guards}")
