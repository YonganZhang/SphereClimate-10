# SphereClimate-10 compute capsule staging

The default entry point is `code/run`. It runs on CPU without network access after the environment is installed. It verifies the two checkpoint SHA-256 hashes, runs the frozen production weights on one deterministic synthetic hourly anchor window, and writes `results/fixture_receipt.json` and `results/fixture_trajectories.npy`. This checks checkpoint loading and the inference path. It does not re-run the historical global issuance, refit any model, or re-evaluate the station benchmark.

Import `code/`, `data/`, and the pinned dependency manifest at `environment/requirements.txt`. Set the Compute Capsule entry point to `code/run`, using a Python 3.10 environment with a compatible PyTorch wheel. Verify `sha256sum -c SHA256SUMS.txt` before import. Local smoke output is retained here for comparison. Run a fresh Reproducible Run on Code Ocean before submitting the capsule.

For full experiments, see `code/spheremet10/S4_REPRODUCE.md`. The full 96-hour NetCDF and frozen score outputs are in the static deposit. The live GFS commands require same-cycle GRIB2 inputs, issue timing, and a Git checkout for commit provenance. Historical global regeneration needs a separate replay entry point and the hash-matched hourly GFS inputs. Re-scoring the station benchmarks additionally requires the corresponding warehouse snapshots, splits and experiment-specific checkpoints. These resources and the container image are outside this capsule.

The source commit, checkpoint digests and raster attribution are in `data/ASSET_PROVENANCE.json`. The included Beck et al. (2018) raster is CC BY 4.0 and unmodified. Preserve the archive's provider notices. Attach the project-approved source license when preparing the public GitHub/Code Ocean releases.
