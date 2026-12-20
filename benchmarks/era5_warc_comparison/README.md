# Controlled Single-Cell WAR-C Adaptation vs. SphereClimate-10 on Global ERA5

## Scope of Comparison

This diagnostic evaluates a controlled single-cell adaptation of **WAR-C** (Wang et al., *Scientific Data* 2026; DOI `10.1038/s41597-026-08745-4`; official repository commit `7a4789237af6610486b89bf0346562523fbac9c0`) under the frozen Track 1 global $1^\circ \times 1^\circ$ ERA5 benchmark split (`6,480` randomly sampled training cells and `58,320` held-out test cells across the 2020 global standard benchmark year).

- **Controlled scope**: The original WAR-C pipeline uses global $0.25^\circ$ spatial grids and 6-hour FuXi forecast anchors to interpolate five intermediate hours per channel. This controlled test isolates **single-location sparse-input reconstruction** when spatial neighbours, FuXi forecasts, and upstream pretrained weights are absent; it does not evaluate the original 6-hour gridded spatial WAR-C pipeline.
- **Architecture & inputs**: The adapted WAR-C preserves the three-layer ConvLSTM (`32/64/64` hidden channels), attention, residual path, and 3D convolutional readout on a single spatial cell (off-centre $3 \times 3$ kernel taps see zero padding, verified numerically in FP64 against the original ConvLSTM forward and backward passes). Inputs match the five neural baselines (14 odd-hour anchors $\times$ 5 meteorological channels + validity mask) with a simultaneous five-variable midpoint readout. Archived `SphereClimate-10` retains its coordinate, elevation, time, and solar-geometry encodings alongside the five meteorological anchors.
- **Training schedule**: Single-cell WAR-C follows the standard 8-epoch neural baseline schedule (seed `42`, `524,288` windows/epoch, batch size `1,024`, AdamW cosine schedule `1e-3 -> 1e-5`), compared with 3 epochs for archived `SphereClimate-10`.

## Headline Results (58,320 Held-Out $1^\circ$ ERA5 Cells, 420 Even-Hour Targets/Cell)

| Domain | WAR-C (Single-Cell Adaptation) Macro NMAE | SphereClimate-10 Macro NMAE | Relative Reduction |
| :--- | :---: | :---: | :---: |
| **Global (58,320 cells)** | `0.0422` | **`0.0205`** | **−51.38%** |
| Tibetan Plateau | `0.0674` | **`0.0343`** | **−49.13%** |
| Southeast Asia | `0.0418` | **`0.0207`** | **−50.45%** |
| Kalahari & Southern Africa | `0.0614` | **`0.0289`** | **−52.89%** |
| Andes | `0.0540` | **`0.0260`** | **−51.85%** |

All 12 calendar months show lower Macro NMAE for `SphereClimate-10` by `50.08%–53.16%`. Complete numerical receipts are archived in `summary.json` and `summary.csv`.

## Files & Verification

- `summary.json` & `summary.csv`: Complete global, per-variable, per-month, and regional FP64-verified metrics and protocol hashes.
- `scripts/check_data.py`: Read-only integrity verification utility (pass local paths via `--repo-root`, `--cache-dir`, `--export-dir`, and `--warc-dir` when reproducing against a local ERA5 cache).
