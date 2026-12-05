# Scientific Data S4 reproduction

Run from the directory containing `met10min_lakehouse` and `spheremet10`. Use the project Python environment and add `requirements-release.txt`. Live inference additionally needs the project Torch, NumPy, pandas, and PyArrow dependencies.

## Observation packages

```bash
python -m spheremet10.export_cf_netcdf --warehouse met10min_lakehouse/warehouse --out open_core
python -m spheremet10.export_cf_netcdf --warehouse met10min_lakehouse/warehouse --out cf_sample --sample
compliance-checker -t cf:1.8 -c strict open_core/*.nc
python scripts/fetch_bsrn.py --output local_bsrn --accept-bsrn-terms
```

The sample uses the first frozen station per network. The BSRN downloader checks each DOI response against the pinned byte count and SHA256. Use `--station GOB` for a smaller scan. The DOI citation list and the raw manifest define the BSRN dependency. See [provider notices](../DATA_LICENSES.md).

## Forecast

```bash
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m spheremet10.daily_forecast_10min \
  --dry-run --fixture --horizon 1 --out smoke
python -m spheremet10.daily_forecast_10min \
  --init "$GFS_CYCLE" --start "$FIRST_VALID_UTC" --horizon 24 \
  --lat "$LATITUDE_AXIS" --lon "$LONGITUDE_AXIS" \
  --solar-checkpoint "$SOLAR_WEIGHTS" --solar-sha256 "$SOLAR_SHA" \
  --wind-checkpoint "$WIND_WEIGHTS" --wind-sha256 "$WIND_SHA" --out issues
python -m spheremet10.s4_demo_energy "$ISSUE_DIRECTORY" energy_scenarios.parquet
python scripts/sanitize_check.py --receipts issues
```

Use ascending comma-separated latitude and longitude axes. A scheduled invocation supplies the desired cycle and valid start or uses the conservative built-in cycle choice. It needs forecasts through start + horizon + 7 hours from that same GFS run. Supply SHA256s out of band from the frozen checkpoint registry. Fixture weights are seeded and untrained. Forecast receipts use portable relative artifact handles. The example is a sparsely sampled grid. Its member index does not link stochastic innovations across cells and hours.

## Technical and energy checks

```bash
python -m spheremet10.s4_validation solar --device cuda
python -m spheremet10.s4_validation wind --device cuda
python -m pytest -q spheremet10/tests met10min_lakehouse/tests
```

The validation runner reads the frozen Numeric-Geo checkpoints from the previous protected-development experiment. It verifies the checkpoint and split identities, then evaluates full admitted development windows. Its independent QC sensitivity masks suspect interior labels after loading the source panel without changing anchors.
