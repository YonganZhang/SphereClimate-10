import json

import numpy as np
import pandas as pd

from scripts.sanitize_check import check
from spheremet10.daily_forecast_10min import append
from spheremet10.export_cf_netcdf import ocean_audit_flags
from spheremet10.s4_validation import power


def test_audit_retains_observation_values_and_masks_reasons():
    timestamps = pd.date_range("2020-01-01", periods=4, freq="10min", tz="UTC")
    frame = pd.DataFrame({"timestamp_utc": timestamps, "ghi_wm2": [2, np.nan, 5, 8]})
    records = pd.DataFrame([
        ("ghi_wm2", timestamps[0], timestamps[2], 1),
        ("ghi_wm2", timestamps[2], timestamps[3], 3),
    ], columns=["variable", "start_utc", "end_utc", "layer"])
    values, bits = ocean_audit_flags(frame, "ghi_wm2", records, True, [True] * 4)
    np.testing.assert_array_equal(values, frame.ghi_wm2)
    np.testing.assert_array_equal(bits, [4, 2, 20, 16])


def test_append_log_is_valid_json_and_keeps_prior_record(tmp_path):
    log = tmp_path / "log.jsonl"
    append(log, {"id": 1})
    before = log.read_bytes()
    append(log, {"id": 2})
    assert log.read_bytes().startswith(before)
    assert [json.loads(row)["id"] for row in log.read_text().splitlines()] == [1, 2]


def test_public_sanitizer_rejects_paths_and_raw_weights(tmp_path):
    metadata = tmp_path / "receipt.json"
    metadata.write_text('{"file":"/home/worker/weights"}')
    assert len(check([metadata, tmp_path / "weights.pt"])) == 2


def test_energy_curve_has_cut_in_rated_and_shutdown():
    values = np.zeros((3, 9))
    values[:, 3] = [2, 12, 26]
    np.testing.assert_array_equal(power("wind", values, 100), [0, 1, 0])
