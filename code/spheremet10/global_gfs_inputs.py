"""Cache NOAA GFS source messages and coarsen the global fields to 1-degree cells."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re

import numpy as np
import pandas as pd

from .daily_forecast_10min import GFS, REQUESTED, payload

LAT = np.arange(-89.5, 90, 1)
LON = np.arange(-179.5, 180, 1)
FIELDS = tuple(REQUESTED.values())


def coarsen(raw):
    if raw.shape != (721, 1440) or not np.isfinite(raw).all():
        raise ValueError("Expected complete GFS quarter-degree grid")
    # Reorder 90N->90S and 0->359.75E. Composite trapezoid with spherical area weights.
    grid = np.roll(raw[::-1], 720, axis=1)
    grid = np.concatenate((grid, grid[:, :1]), axis=1)
    lat_weight = np.cos(np.deg2rad(np.linspace(-90, 90, 721)))
    edge = (.5, 1., 1., 1., .5)
    reduced = sum(w * grid[:, j:j+1440:4] for j, w in enumerate(edge)) / 4
    numerator = sum(w * lat_weight[i:i+720:4, None] * reduced[i:i+720:4] for i, w in enumerate(edge))
    denominator = sum(w * lat_weight[i:i+720:4] for i, w in enumerate(edge))
    return (numerator / denominator[:, None]).astype("float32")


def fetch_hour(init, lead, cache):
    from eccodes import codes_get, codes_get_values, codes_new_from_message, codes_release

    output = cache / f"f{lead:03d}.npz"
    if output.exists():
        return
    key = f"gfs.{init:%Y%m%d}/{init:%H}/atmos/gfs.t{init:%H}z.pgrb2.0p25.f{lead:03d}"
    url = f"{GFS}/{key}"
    index = payload(url+".idx").decode().strip().splitlines()
    fields, records = {}, []
    span = None
    for row, next_row in zip(index, index[1:]):
        bits = row.split(":")
        field = REQUESTED.get(tuple(bits[3:5]))
        if field is None:
            continue
        if field == "ghi_wm2":
            match = re.fullmatch(r"(\d+)-(\d+) hour ave fcst", bits[5])
            if match is None:
                continue
            span = tuple(map(int, match.groups()))
        start, end = int(bits[1]), int(next_row.split(":")[1])-1
        raw = payload(url+f"?record={start}", start, end)
        handle = codes_new_from_message(raw)
        try:
            shape = codes_get(handle,"Nj"), codes_get(handle,"Ni")
            orientation = tuple(codes_get(handle,k) for k in
                ("latitudeOfFirstGridPointInDegrees","longitudeOfFirstGridPointInDegrees","jScansPositively"))
            if orientation != (90, 0, 0):
                raise ValueError(f"Unexpected source grid orientation {orientation}")
            fields[field] = coarsen(codes_get_values(handle).reshape(shape))
        finally:
            codes_release(handle)
        records.append(dict(field=field, range=[start,end],sha256=hashlib.sha256(raw).hexdigest()))
    if fields.keys() != set(FIELDS) or span is None or span[1] != lead:
        raise ValueError(f"Incomplete source fields at f{lead:03d}")
    temp = output.with_suffix(".tmp")
    with temp.open("wb") as stream:
        np.savez(stream, **fields, span=np.asarray(span), provenance=json.dumps(dict(
            url=url, records=records, available_at=pd.Timestamp.now(tz="UTC").isoformat())))
    temp.replace(output)
    print(f"cached {lead}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--init", required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--last", type=int, default=120)
    parser.add_argument("--jobs", type=int, default=20)
    args = parser.parse_args()
    init = pd.Timestamp(args.init).tz_convert("UTC")
    cache = args.cache / init.strftime("%Y%m%d%H")
    cache.mkdir(parents=True, exist_ok=True)
    leads = [lead for lead in range(args.first,args.last+1) if lead <= 120 or lead % 3 == 0]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        list(pool.map(lambda lead: fetch_hour(init,lead,cache), leads))


if __name__ == "__main__":
    main()
