"""Build and query versioned, deterministic meteorological feature tables."""
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .audit import solar_cosine
from .lake import Lakehouse, quote, read_json, sha256, sync_directory, sync_tree, write_json

FEATURE_VIEW_VERSION = "gold-core-v1"
AUX = ("temp_c", "rh_pct", "wind_speed_ms", "pressure_hpa")
CORE = {"solar": "ghi_wm2", "wind": "wind_speed_ms"}
INPUTS = {"solar": ("ghi_wm2", *AUX),
          "wind": ("wind_speed_ms", "wind_u_ms", "wind_v_ms", "temp_c", "rh_pct", "pressure_hpa")}
PRIORS = ("cos_zenith", "ghi_clear_wm2")
SPHERE = ("sphere_x", "sphere_y", "sphere_z")
BATCH_ROWS = 16_384

def gold_root(lake, snapshot):
    return lake.root/"gold"/lake.snapshot_id(snapshot)

def gold_manifest(lake, snapshot):
    root = gold_root(lake,snapshot)
    manifest = read_json(root/"feature_manifest.json")
    if manifest["snapshot_id"] != snapshot or manifest["feature_view_version"] != FEATURE_VIEW_VERSION:
        raise ValueError("Incompatible Gold feature manifest")
    if manifest["silver_manifest_sha256"] != sha256(lake.path(snapshot)/"snapshot_manifest.json"):
        raise ValueError("Gold manifest references a different Silver snapshot")
    return manifest

def enrich(frame, station):
    lat,lon = station["lat"],station["lon"]
    elevation = station["elevation_m"]
    if pd.isna(elevation):
        elevation = 0
    midpoint = pd.DatetimeIndex(frame.timestamp_utc)-pd.Timedelta(minutes=5)
    cos_zenith = solar_cosine(midpoint,lat,lon).clip(-1,1)
    # Analytical Haurwitz-style attenuation with a standard-atmosphere altitude factor.
    clear = np.zeros(len(frame))
    day = cos_zenith > 0
    optical_depth = 0.059*np.exp(-elevation/8434.5)
    clear[day] = 1098*cos_zenith[day]*np.exp(-optical_depth/cos_zenith[day])
    frame = frame.assign(cos_zenith=cos_zenith,ghi_clear_wm2=clear)
    radians = np.deg2rad(frame.wind_dir_deg)
    frame["wind_u_ms"] = -frame.wind_speed_ms*np.sin(radians)
    frame["wind_v_ms"] = -frame.wind_speed_ms*np.cos(radians)
    sin_lat,cos_lat = np.sin(np.deg2rad(lat)),np.cos(np.deg2rad(lat))
    sin_lon,cos_lon = np.sin(np.deg2rad(lon)),np.cos(np.deg2rad(lon))
    frame = frame.assign(sin_lat=sin_lat,cos_lat=cos_lat,sin_lon=sin_lon,cos_lon=cos_lon,
                         sphere_x=cos_lat*cos_lon,sphere_y=cos_lat*sin_lon,sphere_z=sin_lat)
    for col in dict.fromkeys(name for columns in INPUTS.values() for name in columns):
        frame[f"{col}_available"] = np.isfinite(frame[col])
    return frame

def build_gold(lake, snapshot="s0001"):
    snapshot = lake.snapshot_id(snapshot)
    root = gold_root(lake,snapshot)
    manifest = lake.manifest(snapshot)
    with lake.writer():
        if root.exists():
            return gold_manifest(lake,snapshot)
        root.parent.mkdir(parents=True,exist_ok=True)
        with lake.connection(snapshot) as conn:
            metadata = conn.execute("""SELECT source,station_id,lat,lon,elevation_m FROM station_metadata""").df()
        stations = {(row["source"],row["station_id"]):row for row in metadata.to_dict("records")}
        parts = []
        with TemporaryDirectory(dir=root.parent,prefix=".gold-") as tmp:
            stage = Path(tmp)
            for part in manifest["partitions"]:
                counts = {task:part["valid"].get(col,0) for task,col in CORE.items()}
                if not any(counts.values()):
                    continue
                source,station_id = part["source"],part["station_id"]
                station = stations[source,station_id]
                relative = Path("features")/f"source={source}"/f"station={station_id}.parquet"
                dest = stage/relative
                dest.parent.mkdir(parents=True,exist_ok=True)
                fields = list(dict.fromkeys(("timestamp_utc","source","station_id","ghi_wm2","wind_dir_deg",*AUX)))
                parquet = pq.ParquetFile(lake.path(snapshot)/part["path"])
                writer = None
                try:
                    for batch in parquet.iter_batches(batch_size=BATCH_ROWS,columns=fields):
                        frame = batch.to_pandas()
                        for field in fields:
                            if field not in frame:
                                frame[field] = np.nan
                        table = pa.Table.from_pandas(enrich(frame,station),preserve_index=False)
                        if writer is None:
                            writer = pq.ParquetWriter(dest,table.schema,compression="zstd")
                        writer.write_table(table)
                finally:
                    if writer is not None:
                        writer.close()
                parts.append(dict(source=source,station_id=station_id,path=str(relative),rows=part["rows"],
                                  targets=counts,lat=station["lat"],lon=station["lon"],sha256=sha256(dest)))
            result = dict(snapshot_id=snapshot,feature_view_version=FEATURE_VIEW_VERSION,
                          silver_manifest_sha256=sha256(lake.path(snapshot)/"snapshot_manifest.json"),
                          inputs=INPUTS,targets=CORE,physics_priors=PRIORS,sphere=SPHERE,partitions=parts)
            write_json(stage/"feature_manifest.json",result)
            sync_tree(stage)
            stage.rename(root)
            sync_directory(root.parent)
        return result

def iter_arrow_batches(root, parts, columns, batch_rows):
    for part in parts:
        parquet = pq.ParquetFile(root/part["path"])
        for batch in parquet.iter_batches(batch_size=batch_rows,columns=columns,use_threads=False):
            yield part,batch

def register_gold_views(conn, lake, snapshot):
    root = gold_root(lake,snapshot)
    if not (root/"feature_manifest.json").is_file():
        return
    manifest = gold_manifest(lake,snapshot)
    files = ", ".join(quote(root/part["path"]) for part in manifest["partitions"])
    conn.execute(f"CREATE TEMP VIEW gold_feature_rows AS SELECT * FROM read_parquet([{files}], hive_partitioning=false)")
    for task, variable in CORE.items():
        conn.execute(f'CREATE TEMP VIEW gold_{task}_core AS SELECT * FROM gold_feature_rows WHERE "{variable}_available"')

if __name__=="__main__":
    data=build_gold(Lakehouse())
    print(f'{data["snapshot_id"]}/{data["feature_view_version"]}: {len(data["partitions"])} station partitions')
