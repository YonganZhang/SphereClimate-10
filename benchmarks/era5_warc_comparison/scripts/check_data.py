"""Read-only integrity checks against the frozen ERA5 Track 1 benchmark and local cache."""
from pathlib import Path
import argparse, hashlib, json, sys, datetime as dt, subprocess
import numpy as np


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def digest(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for x in iter(lambda: f.read(8 * 1024**2), b""):
            h.update(x)
    return h.hexdigest()


def parse_args():
    ap = argparse.ArgumentParser(description="Verify frozen Track 1 ERA5 benchmark inputs and WAR-C repo revision.")
    ap.add_argument("--repo-root", type=Path, required=True, help="Directory containing the spheremet10 package.")
    ap.add_argument("--cache-dir", type=Path, required=True, help="Local ERA5 2020 cube cache directory.")
    ap.add_argument("--export-dir", type=Path, required=True, help="Directory with global_2020_9models_nmae_summary.json and fp32 npz.")
    ap.add_argument("--warc-dir", type=Path, required=True, help="Local clone of CHE-L-V/WeatherAttRes-ConvLSTM at commit 7a478923.")
    return ap.parse_args()


def main():
    args = parse_args()
    sys.path.insert(0, str(args.repo_root))
    from spheremet10.runs_era5_2020_standard.protocol import split, CENTERS, BOXES

    sm = args.repo_root / "spheremet10"
    cache = args.cache_dir
    std_dir = sm / "runs_era5_2020_standard"
    fair = sm / "runs_era5_2020_9models_fair"
    ref_file = args.export_dir / "global_2020_9models_nmae_summary.json"
    ref = json.loads(ref_file.read_text())

    lat, lon, regions, mask = split()
    train = np.flatnonzero(mask)
    test = np.flatnonzero(~mask)
    cube = np.load(cache / "cube.npy", mmap_mode="r")

    assert len(train) == 6480 and len(test) == 58320 and not np.intersect1d(train, test).size
    assert CENTERS == tuple(range(2, 71, 2)) and len(CENTERS) * 12 == ref["target_hours_per_cell"] == 420
    assert sha(mask.tobytes()) == ref["train_mask_sha256"]
    assert sha(test.astype("<i4").tobytes() + bytes(CENTERS) + bytes(range(12))) == ref["matched_support_sha256"]
    for name, h in ref["e2e_code_sha256"].items():
        assert digest(fair / name) == h

    npz = args.export_dir / "global_2020_9models_nmae_fp32.npz"
    assert digest(npz) == ref["npz_sha256"]
    with np.load(npz) as z:
        for k, v in [("lat", lat), ("lon", lon), ("train_mask", mask), ("train_std", ref["train_std"]), ("variables", ref["variables"])]:
            np.testing.assert_array_equal(z[k], v)
        assert np.isfinite(z["nmae_all"][:, ~mask]).all() and np.isnan(z["nmae_all"][:, mask]).all()
        assert z["model_names"][-1] == "SphereClimate-10"
        assert z["nmae_all"][-1, ~mask].mean().item() == ref["global_nmae"]["SphereClimate-10"]

    fit = json.loads((fair / "FIT_FROZEN.json").read_text())
    assert fit == ref["fit"] and fit["standard_fit"] == json.loads((std_dir / "FIT_FROZEN.json").read_text())
    assert digest(cache / "source.json") == fit["standard_fit"]["source_manifest_sha256"]
    assert cube.shape == (64800, 12, 72, 5) and cube.dtype == np.float32
    x = cube[train]
    for key, op in [("train_mean", np.mean), ("train_std", np.std)]:
        np.testing.assert_array_equal(op(x, (0, 1, 2), dtype="f8").astype("f"), ref[key])
    assert digest(cache / "cube.npy") == "ab67e0a0029777c6788c33f4a189319d88894c49c7d67ef70f8e139c8c0ace82"
    print("Reference hashes, support, and normalization OK", flush=True)

    src = json.loads((cache / "source.json").read_text())
    assert src["url"] == ref["standard_source_url"] and len(src["hour_chunks"]) == 864
    fields = (
        "2m_temperature",
        "2m_dewpoint_temperature",
        "surface_pressure",
        "10m_u_component_of_wind",
        "10m_v_component_of_wind",
        "surface_solar_radiation_downwards",
    )
    maxdiff = np.zeros(5)
    for i in range(864):
        ts = (dt.datetime(2020, i // 72 + 1, 14) + dt.timedelta(hours=i % 72)).isoformat() + "Z"
        values = []
        for f in fields:
            with np.load(cache / "chunks" / f"{i:03d}_{f}.npz", allow_pickle=False) as z:
                assert str(z["sha256"]) == src["hour_chunks"][ts][f]
                values.append(z["grid"])
        t, td, p, u, v, rad = values
        t -= np.float32(273.15)
        td -= np.float32(273.15)
        rh = 100 * np.exp(17.625 * (td / (243.04 + td) - t / (243.04 + t)))
        data = np.stack((t, np.clip(rh, 0, 100), p / 100, np.hypot(u, v), np.maximum(rad, 0) / 3600), axis=-1).reshape(64800, 5)
        diff = np.max(np.abs(cube[:, i // 72, i % 72] - data), axis=0)
        maxdiff = np.maximum(maxdiff, diff)
    assert (maxdiff < 2e-5).all(), maxdiff

    commit = subprocess.check_output(["git", "-C", str(args.warc_dir), "rev-parse", "HEAD"], text=True).strip()
    assert commit == "7a4789237af6610486b89bf0346562523fbac9c0"
    subprocess.run(["git", "-C", str(args.warc_dir), "diff", "--exit-code", "HEAD", "--", "models/convlstm.py", "config.py"], check=True)
    result = dict(
        source_manifest_sha256=digest(cache / "source.json"),
        cube_sha256=digest(cache / "cube.npy"),
        reference_sha256=digest(ref_file),
        reference_map_sha256=ref["npz_sha256"],
        benchmark_code_sha256=ref["e2e_code_sha256"],
        train_mask_sha256=ref["train_mask_sha256"],
        matched_support_sha256=ref["matched_support_sha256"],
        checked_hourly_fields=864 * 6,
        max_abs_diff_vs_reassembled_chunks=maxdiff.tolist(),
        git_revision=commit,
        model_file_sha256=digest(args.warc_dir / "models/convlstm.py"),
        regions_n={k: int((v & ~mask).sum()) for k, v in regions.items()},
    )
    print(json.dumps(result, indent=2), flush=True)


if __name__ == "__main__":
    main()
