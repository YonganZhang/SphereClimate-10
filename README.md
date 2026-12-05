# SphereClimate-10 & GlobalMet-10

[![Target Journal](https://img.shields.io/badge/Journal-Scientific%20Data-005A9C.svg)](https://www.nature.com/sdata/)
[![Figshare DOI](https://img.shields.io/badge/Figshare%20DOI-10.6084%2Fm9.figshare.35232337-E63946.svg)](https://doi.org/10.6084/m9.figshare.35232337)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](environment/requirements.txt)

Official code repository and reproducible compute capsule for the *Scientific Data* Data Descriptor:

> **Global 10-minute meteorological benchmark and spherical generative downscaling for renewable energy**  
> Yongan Zhang, Zhiling Guo\*, Yuntian Chen\*, Zhenzhong Zeng, Yizheng Li, Ruizhe Deng, Jinyue Yan\*

![SphereClimate-10 Framework](docs_fig1_framework.png)

---

## Three-Track Open-Science Architecture

| Track | Asset | Host | Access |
| :--- | :--- | :--- | :--- |
| **Track 1 — Static Archival Deposit** | `GlobalMet-10-Obs` (441-station CF-1.8 Open-Core NetCDF-4), `GlobalMet-10-Rec` (96-h global $1^\circ \times 1^\circ$ 10-min reconstruction, CC0-1.0), and `SphereClimate-10-EvalReceipts` (aggregate FP32 receipts + WRMC-compliant 36-station BSRN PANGAEA DOI retrieval scripts) | **Figshare** | Reserved Permanent DOI: [`10.6084/m9.figshare.35232337`](https://doi.org/10.6084/m9.figshare.35232337) |
| **Track 2 — Living Daily Operational Feed** | Planned 365-day (four-season) rolling daily global 10-minute operational forecast stream generated from public-domain NOAA GFS cycles | **Hugging Face Datasets** | Planned operational feed (driven by open-source workflow in `code/spheremet10/`) |
| **Track 3 — Reproducible Code & Capsule** | Full source code, pinned environment, frozen production checkpoints (`data/solar_Final.pt`, `data/wind_Final.pt`), spherical icosahedral mesh, 14-parameter empirical-Bayes calibration table, and offline CPU verification workflow | **GitHub & Code Ocean** | [`github.com/YonganZhang/SphereClimate-10`](https://github.com/YonganZhang/SphereClimate-10) (MIT License) |

---

## Quickstart Verification (Offline CPU)

```bash
git clone https://github.com/YonganZhang/SphereClimate-10.git
cd SphereClimate-10
pip install -r environment/requirements.txt
bash code/run
```

This runs the deterministic offline CPU verification workflow (`code/capsule_smoke.py`) using both frozen production checkpoints and writes the verified $16 \times 6 \times 1 \times 1 \times 9$ FP32 trajectory tensor and receipt to `results/`.

---

## Repository Layout

- `code/met10min_lakehouse/` — Multi-source 10-minute curation, deduplication, CF-1.8 NetCDF export, and 5-bit non-destructive QC masking.
- `code/spheremet10/` — `SphereClimate-10` spherical physics-informed generative downscaling model, 10-model benchmark evaluator, 14-parameter empirical-Bayes variance calibration, and NOAA GFS operational forecast pipeline.
- `code/scripts/fetch_bsrn.py` — WRMC-compliant automated PANGAEA DOI retrieval for the 36 BSRN radiation stations (387 station-month archives).
- `data/` — Frozen production checkpoints, Köppen–Geiger climate raster, spherical mesh, and calibration tables (`ASSET_PROVENANCE.json`).
- `environment/requirements.txt` — Pinned Python dependencies for reproducible execution.
- `SHA256SUMS.txt` — Cryptographic checksums for all tracked capsule assets.

---

## Citation

If you use `GlobalMet-10-Obs`, `GlobalMet-10-Rec`, or `SphereClimate-10`, please cite:

```bibtex
@article{zhang2026globalmet10,
  title   = {Global 10-minute meteorological benchmark and spherical generative downscaling for renewable energy},
  author  = {Zhang, Yongan and Guo, Zhiling and Chen, Yuntian and Zeng, Zhenzhong and Li, Yizheng and Deng, Ruizhe and Yan, Jinyue},
  journal = {Scientific Data},
  year    = {2026},
  doi     = {10.6084/m9.figshare.35232337}
}
```

## Licences & Upstream Attributions

Code is released under the **MIT License** (`LICENSE`). Upstream meteorological observations follow their respective institutional licences (NOAA CC0-1.0, DWD CC-BY-4.0 / GeoNutzV, JMA PDL-1.0, and WRMC BSRN PANGAEA DOIs); see `code/DATA_LICENSES.md` for full attributions and non-endorsement disclaimers.
