<div align="center">

# SphereClimate-10 & GlobalMet-10

**Global 10-minute meteorological benchmark and spherical physics-informed generative downscaling for renewable energy**

Yongan Zhang<sup>1,2,3</sup> · Zhiling Guo<sup>1,2,*</sup> · Yuntian Chen<sup>3,4,*</sup> · Zhenzhong Zeng<sup>5</sup> · Yizheng Li<sup>1,3</sup> · Ruizhe Deng<sup>1,3</sup> · Jinyue Yan<sup>1,2,*</sup>

<sup>1</sup>The Hong Kong Polytechnic University · <sup>2</sup>International Centre of Urban Energy Nexus · <sup>3</sup>Eastern Institute of Technology, Ningbo · <sup>4</sup>Ningbo Institute of Digital Twin · <sup>5</sup>Southern University of Science and Technology

<sup>*</sup>Corresponding authors: `zhiling.guo@polyu.edu.hk` · `ychen@eitech.edu.cn` · `j-jerry.yan@polyu.edu.hk`

[![Scientific Data](https://img.shields.io/badge/Journal-Scientific%20Data-0f172a?style=for-the-badge)](https://www.nature.com/sdata/)
[![Live Interactive Website](https://img.shields.io/badge/Live%20Website-SphereClimate--10-1d4ed8?style=for-the-badge)](https://yonganzhang.github.io/SphereClimate-10/)
[![Figshare DOI](https://img.shields.io/badge/Figshare%20DOI-10.6084%2Fm9.figshare.35232337-0f766e?style=for-the-badge)](https://doi.org/10.6084/m9.figshare.35232337)
[![MIT License](https://img.shields.io/badge/License-MIT-dc2626?style=for-the-badge)](LICENSE)

**477 stations · 93.24M native 10-min observations · 64,800 global 1° cells · 0.02050 macro-NMAE #1 across 9 models**

</div>

---

## Architecture Overview

<p align="center">
  <img src="docs/assets/overview.svg" alt="SphereClimate-10 closed-loop architecture" width="100%">
</p>

`SphereClimate-10` couples an icosahedral spherical message-passing GNN and frozen `BAAI/bge-m3` geospatial-climatic `Bi-FiLM` conditioning with an analytical clear-sky Brownian bridge, a two-step Heun conditional flow generator, and a 14-parameter offline empirical-Bayes regime variance calibration table. Every prediction enforces exact hourly anchor matching, strict nocturnal solar zeroing (`0.00 W m^-2`), and top-of-atmosphere radiative ceilings (`<= 1361 W m^-2`).

---

## Key Scientific Findings

<p align="center">
  <img src="docs/assets/discovery.svg" alt="10-minute solar and wind ramp tail recovery" width="100%">
</p>

- **10-minute ramp tail recovery (`0.13%` JMA wind, `3.1%` BSRN GHI):** Deterministic baselines (`B0`, `B1`, `B2`, `DLinear`, `PatchTST`) erase `>71.9%` of extreme 10-minute solar ramps (`Q99 = 90.37–97.46` vs observed `346.78 W m^-2`) and `>66.1%` of land wind ramps (`0.6667–0.7452` vs `2.2000 m s^-1`). `SphereClimate-10` restores `Q99 = 357.40 W m^-2` on 36 BSRN stations and `2.2029 m s^-1` on 22 JMA stations with `0.00 W m^-2` nocturnal leakage.

<p align="center">
  <img src="docs/assets/results.svg" alt="ARCO-ERA5 9-model global leaderboard and 27,040 station-day PICP90" width="100%">
</p>

- **Global #1 across 58,320 blind cells & 12 months:** Evaluated in strict FP32 on the 2020 ARCO-ERA5 global companion benchmark (`6,480` train / `58,320` blind `1° × 1°` cells), `SphereClimate-10` achieves `0.02050 ± 0.00756` macro-NMAE, ranking #1 across every calendar month (`0.01942–0.02133`) and all four extreme domains (Tibetan Plateau `0.03430` vs Linear `0.05229`, Andes `0.03061`, Kalahari `0.03379`, Southeast Asia `0.02505`).
- **Downstream renewable generation calibration (`27,040` station-days):** Daily `90%` prediction interval coverage (`PICP_90`) increases from `0.0%–3.4%` (`B0`) to `68.3%–77.7%` across `15,954` solar PV station-days and from `7.9%–15.6%` to `45.0%–63.9%` across `11,086` wind power station-days.

---

## Global Benchmark Landscape (`GlobalMet-10`)

<p align="center">
  <img src="docs/assets/tasks.svg" alt="477-station 7-network 8-variable and 3-track open-science landscape" width="100%">
</p>

| Track | Artifact | Scope & Licence | Access |
|---|---|---|---|
| **Track 1** | `GlobalMet-10-Obs` Open-Core + `GlobalMet-10-Rec` 96h + Receipts | 441 stations (`CF-1.8`, `85.36M` valid obs) + 64,800-cell 96h global (`CC0-1.0`) + 36-station BSRN DOI retrieval | [Figshare DOI `10.6084/m9.figshare.35232337`](https://doi.org/10.6084/m9.figshare.35232337) |
| **Track 2** | Daily Rolling NOAA GFS 10-Min Archive | Automated `CC0-1.0` NOAA GFS `0.25°` pipeline (`f001–f115`) with hash-chained provenance ledger | Operational Pipeline / HF Feed |
| **Track 3** | Code Ocean Capsule & GitHub Source | Offline CPU-verified compute capsule + source code + 6-station CF-1.8 sample & 6-region trajectories | [GitHub `YonganZhang/SphereClimate-10`](https://github.com/YonganZhang/SphereClimate-10) |

---

<details>
<summary><b>Quickstart: Observation Packaging, CPU Inference & Validation</b></summary>

```bash
# 1. Export CF-1.8 Open-Core NetCDF-4 or 6-station lightweight sample & verify compliance
python -m spheremet10.export_cf_netcdf --warehouse met10min_lakehouse/warehouse --out open_core
python -m spheremet10.export_cf_netcdf --warehouse met10min_lakehouse/warehouse --out cf_sample --sample
compliance-checker -t cf:1.8 -c strict open_core/*.nc

# 2. Retrieve & verify the 36-station BSRN cohort directly from PANGAEA DOIs (WRMC-compliant)
python scripts/fetch_bsrn.py --output local_bsrn --accept-bsrn-terms

# 3. Run deterministic CPU fixture smoke or operational NOAA GFS 10-min forecast
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m spheremet10.daily_forecast_10min \
  --dry-run --fixture --horizon 1 --out smoke

python -m spheremet10.daily_forecast_10min \
  --init "$GFS_CYCLE" --start "$FIRST_VALID_UTC" --horizon 24 \
  --lat "$LATITUDE_AXIS" --lon "$LONGITUDE_AXIS" \
  --solar-checkpoint "$SOLAR_WEIGHTS" --solar-sha256 "$SOLAR_SHA" \
  --wind-checkpoint "$WIND_WEIGHTS" --wind-sha256 "$WIND_SHA" --out issues

# 4. Run validation & test suite
python -m spheremet10.s4_validation solar --device cuda
python -m spheremet10.s4_validation wind --device cuda
python -m pytest -q spheremet10/tests met10min_lakehouse/tests
```

</details>

<details>
<summary><b>Repository Layout</b></summary>

```text
SphereClimate-10/
├── README.md
├── LICENSE                          # MIT License
├── make_figures.py                  # Pure-CSS @keyframes SVG generator (zero SMIL/JS)
├── docs/                            # GitHub Pages interactive project website
│   ├── index.html
│   ├── style.css
│   ├── app.js
│   └── assets/
│       ├── overview.svg             # Animated architecture flow
│       ├── discovery.svg            # Animated solar/wind ramp tail recovery
│       ├── results.svg              # Animated 9-model leaderboard & PICP90
│       ├── tasks.svg                # 477-station 3-track landscape
│       └── figs/                    # High-resolution main paper figures (Fig 1–5)
├── met10min_lakehouse/              # Multi-source curation, 5-bit QC, Gold splits
├── spheremet10/                     # SphereClimate-10 model, adapters, GFS pipeline, eval
└── scripts/                         # BSRN DOI retrieval & provenance sanity checks
```

</details>

<details>
<summary><b>Upstream Data Licences & Attribution</b></summary>

- **NOAA (`USCRN`, `ASOS`, `NDBC`, `SURFRAD`, `NOAA GFS`; 272 stations):** Public domain (`CC0-1.0`). NOAA does not endorse this derived product.
- **DWD (147 stations):** `CC-BY-4.0 / GeoNutzV` with 10-minute radiant exposure (`J cm^-2`) converted to mean irradiance flux (`W m^-2`), UTC right-interval alignment, and 5-bit QC flags.
- **JMA (22 stations):** `PDL-1.0` Japan with JST-to-UTC conversion, wind vector decomposition, and 5-bit QC flags. Not compiled or endorsed by JMA.
- **WRMC BSRN (36 stations, 387 PANGAEA DOIs):** Accessed directly from `doi.pangaea.de` via the included fetch-and-verify workflow; zero raw BSRN records are redistributed.
- **ARCO-ERA5:** Contains modified Copernicus Climate Change Service information (2020), retrieved via Google ARCO-ERA5.

</details>

<details>
<summary><b>BibTeX Citation</b></summary>

```bibtex
@article{zhang2026globalmet10,
  title   = {Global 10-minute meteorological benchmark and spherical generative downscaling for renewable energy},
  author  = {Zhang, Yongan and Guo, Zhiling and Chen, Yuntian and Zeng, Zhenzhong and Li, Yizheng and Deng, Ruizhe and Yan, Jinyue},
  journal = {Scientific Data},
  year    = {2026},
  note    = {Figshare Data DOI: 10.6084/m9.figshare.35232337}
}
```

</details>
