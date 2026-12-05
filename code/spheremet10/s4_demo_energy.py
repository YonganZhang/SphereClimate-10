"""Convert the six representative forecast cells into 16 PV and wind scenarios."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .daily_forecast_10min import digest
from .s4_validation import power

REGIONS = {
    "Africa": (-12, 28),
    "Tibetan Plateau (Xizang)": (32.20, 82.07),
    "East Asia": (36, 140),
    "North America": (40, -105),
    "North Atlantic": (43, -42),
    "Europe": (51, 9),
}


def run(forecast, output):
    receipt = json.loads((forecast / "receipt.json").read_text())
    path = forecast / "forecast.parquet"
    if receipt["provider"] != "NOAA GFS" or digest(path) != receipt["outputs"][path.name]["sha256"]:
        raise ValueError("Need a verified real GFS issue")
    frame = pd.read_parquet(path)
    pieces = []
    for region, (lat, lon) in REGIONS.items():
        panel = frame.loc[np.isclose(frame.lat, lat) & np.isclose(frame.lon, lon)].copy()
        if panel.empty or panel.realization.nunique() != 16:
            raise ValueError(f"Missing 16 realizations for {region}")
        values = np.zeros((len(panel), 9), dtype=np.float32)
        values[:, 0] = panel.ghi_wm2
        values[:, 3] = panel.wind_speed_ms
        values[:, 6] = panel.temp_c
        panel["pv_capacity_fraction"] = power("solar", values, np.nan)
        panel["wind_capacity_fraction"] = power("wind", values, 10.0)
        panel["region"] = region
        pieces.append(panel[["region", "lat", "lon", "time", "realization",
                             "pv_capacity_fraction", "wind_capacity_fraction"]])
    results = pd.concat(pieces)
    results.to_parquet(output, index=False)
    summary = results.groupby(["region", "realization"])[
        ["pv_capacity_fraction", "wind_capacity_fraction"]].sum().div(6)
    print(summary.groupby("region").quantile([.05, .5, .95]).to_string())


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("forecast", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    run(args.forecast, args.output)
