"""Run the published weights on one deterministic synthetic anchor window."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from spheremet10 import daily_forecast_10min as forecast

root = Path(__file__).resolve().parents[1]
assets = root / "data"
results = root / "results"
record = json.loads((assets / "ASSET_PROVENANCE.json").read_text())
args = SimpleNamespace(fixture=False, device="cpu")
for task, digest in record["published_global_product_checkpoint_sha256"].items():
    setattr(args, task + "_checkpoint", assets / f"{task}_Final.pt")
    setattr(args, task + "_sha256", digest)
center = pd.Timestamp("2020-06-15T12:00:00Z")
hours = pd.date_range(center-pd.Timedelta(hours=6), periods=14, freq="h")
centers = pd.DatetimeIndex([center])
lat, lon = np.array([32.5]), np.array([82.5])
fields, fixture_sha = forecast.fixture_inputs(hours, [(lat[0],lon[0])])
values, hashes = forecast.infer(args, fields, hours, lat, lon, centers, 42)
assert values.shape == (16,6,1,1,9) and values.dtype == np.float32
assert np.isfinite(values).all() and hashes == record["published_global_product_checkpoint_sha256"]
results.mkdir(exist_ok=True)
np.save(results/"fixture_trajectories.npy", values, allow_pickle=False)
receipt = dict(scope="Synthetic-input smoke test with the two frozen production checkpoints.",
               checkpoint_sha256=hashes, fixture_sha256=fixture_sha, shape=list(values.shape),
               output_sha256=hashlib.sha256((results/"fixture_trajectories.npy").read_bytes()).hexdigest())
(results/"fixture_receipt.json").write_text(json.dumps(receipt, indent=2)+"\n")
print(json.dumps(receipt))
