<div align="center">

# 🌍 SphereClimate-10 & GlobalMet-10

### *Global 10-minute meteorological datasets and spherical generative model for climate data imputation*

<p>
 <strong>Yongan Zhang</strong><sup>1,2,3</sup> &nbsp;·&nbsp;
 <strong>Zhiling Guo</strong><sup>1,2,*</sup> &nbsp;·&nbsp;
 <strong>Yuntian Chen</strong><sup>3,4,*</sup> &nbsp;·&nbsp;
 <strong>Zhenzhong Zeng</strong><sup>5</sup> &nbsp;·&nbsp;
 <strong>Yizheng Li</strong><sup>1,3</sup> &nbsp;·&nbsp;
 <strong>Jinyue Yan</strong><sup>1,2,*</sup>
</p>

<p>
 <sup>1</sup>The Hong Kong Polytechnic University &nbsp;·&nbsp;
 <sup>2</sup>International Centre of Urban Energy Nexus &nbsp;·&nbsp;
 <sup>3</sup>Eastern Institute of Technology, Ningbo &nbsp;·&nbsp;
 <sup>4</sup>Ningbo Institute of Digital Twin &nbsp;·&nbsp;
 <sup>5</sup>Southern University of Science and Technology
</p>

<p>
 <a href="https://www.nature.com/sdata/"><img src="https://img.shields.io/badge/Target%20Journal-Scientific%20Data-0F4C81?style=for-the-badge&logo=springer&logoColor=white" alt="Scientific Data"></a>
 <a href="https://yonganzhang.github.io/SphereClimate-10/"><img src="https://img.shields.io/badge/Interactive%20Website-Live%20Playground-2563EB?style=for-the-badge&logo=googlechrome&logoColor=white" alt="Live Website"></a>
 <a href="https://yonganzhang.github.io/"><img src="https://img.shields.io/badge/Author%20Homepage-yonganzhang.github.io-1D1D1F?style=for-the-badge&logo=homepage&logoColor=white" alt="Author Homepage"></a>
 <a href="https://doi.org/10.6084/m9.figshare.35441362"><img src="https://img.shields.io/badge/Figshare%20DOI-10.6084%2Fm9.figshare.35441362-0D9488?style=for-the-badge&logo=figshare&logoColor=white" alt="Figshare DOI"></a>
 <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-7C3AED?style=for-the-badge&logo=opensourceinitiative&logoColor=white" alt="MIT License"></a>
</p>

<p>
 <code>📡 477 Global Stations</code> &nbsp;·&nbsp;
 <code>⏱️ 93.24M Native 10-Min Obs</code> &nbsp;·&nbsp;
 <code>🌐 64,800 Global 1° Cells</code> &nbsp;·&nbsp;
 <code>🏆 #1 Across 9 Models (0.02050 NMAE)</code>
</p>

</div>

---

> [!IMPORTANT]
> **🚀 Try the Live Interactive 10-Minute Downscaling Playground:** [**https://yonganzhang.github.io/SphereClimate-10/**](https://yonganzhang.github.io/SphereClimate-10/) 
> Explore **real 58,320-cell global error maps** (`Spherical Global Generalization`, click any `1° × 1°` location for live 9-model rankings + 477 real stations), test the **10-minute clear-sky bridge sandbox**, and compare **historical extreme-weather cases** in real time.

---

## 🎬 Research Logic Explainer Video (English Voiceover · EN/ZH Bilingual Subtitles)

<p align="center">
 <a href="https://github.com/YonganZhang/SphereClimate-10/releases/download/v1.0.0/sphereclimate10-logic.mp4">
  <img src="docs/assets/video_poster.jpg" alt="Watch SphereClimate-10 Research Logic Video (1080p, English Voiceover, EN/ZH Subtitles)" width="88%">
 </a>
 <br>
 <em>▶️ Click to watch/download the 1080p research-logic walkthrough (English female voiceover · EN/ZH bilingual subtitles · 6:21) — or play inline on our <a href="https://yonganzhang.github.io/SphereClimate-10/#video">Live Project Website</a>.</em>
</p>

---

## ✨ Why SphereClimate-10?

Hourly global weather archives (ERA5, MERRA-2, NOAA GFS) erase **over 70%** of the rapid 10-minute cloud-edge solar plunges (`>300 W m⁻²`) and wind-gust ramps that destabilize modern renewable power grids. **SphereClimate-10** resolves this global sub-hourly chasm through three coupled breakthroughs:

| Pillar | Innovation | Verified Impact |
| :--- | :--- | :--- |
| 🌐 **Pole-Free Spherical Geometry** | Icosahedral multi-scale spherical GNN with latitudinal attention | Ranks **#1 globally** across 58,320 blind `1° × 1°` cells (`0.02050 ± 0.00756` macro-NMAE), all 12 months, and 4 extreme terrains |
| 🧭 **Geospatial-Climatic Conditioning** | Frozen multilingual semantic priors (`BAAI/bge-m3`) injected via zero-initialized `Bi-FiLM` gating | Enables robust cross-continental and land-to-ocean generalization without coordinate overfitting |
| ⚡ **Physics-Anchored Generative Flow** | Analytical clear-sky Brownian bridge + two-step Heun conditional flow + regime variance calibration | Guarantees **`0.00 W m⁻²` nocturnal leakage**, matches 10-min JMA wind `Q99` within **`0.13%`** and BSRN GHI within **`3.1%`**, and boosts daily `PICP90` up to **`77.7%`** |

---

## 🔬 Architecture Overview

<p align="center">
 <img src="docs/assets/overview.svg" alt="SphereClimate-10 closed-loop architecture" width="100%">
</p>

---

## 📊 Key Scientific Findings

### 1. Recovering Extreme 10-Minute Solar & Wind Ramps
<p align="center">
 <img src="docs/assets/discovery.svg" alt="10-minute solar and wind ramp tail recovery" width="100%">
</p>

> [!TIP]
> Conventional deterministic interpolators and sequence models collapse toward the conditional mean, erasing **>71% of extreme 10-minute solar ramps** and **>66% of wind ramps**. `SphereClimate-10` restores physically consistent 10-minute ramp tails (`357.40` vs observed `346.78 W m⁻²` on BSRN; `2.2029` vs `2.2000 m s⁻¹` on JMA) while strictly enforcing exact hourly endpoint conservation.

### 2. Global Spatial Generalization & Renewable Generation Calibration
<p align="center">
 <img src="docs/assets/results.svg" alt="ARCO-ERA5 9-model global leaderboard and 27,040 station-day PICP90" width="100%">
</p>

---

## 🗺️ Three-Track Open-Science Ecosystem (`GlobalMet-10`)

<p align="center">
 <img src="docs/assets/tasks.svg" alt="477-station 7-network 8-variable and 3-track open-science landscape" width="100%">
</p>

| Track | Release Asset | Coverage & Licence | Access |
| :--- | :--- | :--- | :--- |
| 📦 **Track 1 · Static Archival DOI** | `GlobalMet-10-Obs` Open-Core + `GlobalMet-10-Rec` 96h Reference + Evaluation Receipts | 441 redistributable CF-1.8 stations (`85.36M` obs) + 64,800-cell 96h global (`CC0-1.0`) + WRMC-compliant 36-station BSRN DOI retrieval | [**Figshare DOI**](https://doi.org/10.6084/m9.figshare.35441362) |
| 🔄 **Track 2 · Public Samples & Benchmarks** | 6-Hour Global 10-Minute Sample, Station Samples & Benchmark Splits | 64,800-cell NOAA GFS (`CC0-1.0`) 6h sample + JMA (`PDL-1.0`) station samples + complete Track 2 & WAR-C receipts | [**Hugging Face Datasets**](https://huggingface.co/datasets/ZhangYA9989/GlobalMet-10-Rec-Rolling) |
| 🧪 **Track 3 · Reproducible Capsule** | Source Code, Frozen Weights & Offline CPU Compute Capsule | Self-contained MIT codebase + frozen production checkpoints + deterministic offline CPU verification | [**GitHub**](https://github.com/YonganZhang/SphereClimate-10) & **Code Ocean** (upon acceptance) |

---

## ⚡ Quickstart (3-Step Verification)

```bash
# 1. Clone the repository
git clone https://github.com/YonganZhang/SphereClimate-10.git && cd SphereClimate-10

# 2. Install pinned dependencies
pip install -r environment/requirements.txt

# 3. Run the deterministic offline CPU verification workflow
bash code/run
```

<details>
<summary><b>📂 Repository Structure</b></summary>

```text
SphereClimate-10/
├── README.md          # Project overview & quickstart
├── LICENSE           # MIT License
├── docs/            # Interactive 5-layer GitHub Pages website & animated SVGs
├── code/            # Curation, spherical generative model, evaluation & GFS pipeline
├── data/            # Frozen production checkpoints, spherical mesh & climate priors
├── environment/         # Pinned Python dependency specification
└── results/           # Verified offline CPU trajectory outputs & receipts
```

</details>

<details>
<summary><b>📜 Upstream Data Licences & Attributions</b></summary>

- **NOAA** (USCRN, ASOS, NDBC, SURFRAD; 272 stations): Public Domain (`CC0-1.0`). *NOAA does not endorse this derived product.*
- **Deutscher Wetterdienst (DWD)** (147 stations): `CC-BY-4.0 / GeoNutzV` (adapted to UTC 10-min flux density with non-destructive QC masks).
- **Japan Meteorological Agency (JMA)** (22 stations): `PDL-1.0`. *This product is not compiled or endorsed by JMA.*
- **Baseline Surface Radiation Network (BSRN)** (36 stations, 387 PANGAEA DOIs): Retrieved directly from PANGAEA via the included WRMC-compliant script (`code/scripts/fetch_bsrn.py`) without raw redistribution.

</details>

<details>
<summary><b>📖 Citation (BibTeX)</b></summary>

```bibtex
@misc{zhang2026globalmet10,
 title   = {GlobalMet-10: global 10-minute meteorological observational and reconstructed datasets},
 author  = {Zhang, Yongan and Guo, Zhiling and Chen, Yuntian and Zeng, Zhenzhong and Li, Yizheng and Yan, Jinyue},
 publisher = {figshare},
 year   = {2026},
 doi    = {10.6084/m9.figshare.35441362},
 note   = {Data archive accompanying manuscript submitted to Scientific Data}
}
```

</details>

---

<div align="center">
 <sub>Corresponding authors: <b>Zhiling Guo</b> (zhiling.guo@polyu.edu.hk) · <b>Yuntian Chen</b> (ychen@eitech.edu.cn) · <b>Jinyue Yan</b> (j-jerry.yan@polyu.edu.hk)</sub>
</div>


---

## 🏆 GlobalMet-10-Bench Official Leaderboard (2020 Standard Year)

Because no continuous global 10-minute observational grid exists on Earth, **GlobalMet-10-Bench** provides the first open-source **three-track global benchmark** for high-resolution meteorological imputation:
1. **Track 1 — Global 1° × 1° Gridded Spatial Generalization (ERA5 2h→1h Companion Test)** (2020 standard benchmark year, 58,320 held-out cells covering Tibetan Plateau, Andes, SE Asia, and Kalahari/Southern Africa)
2. **Track 2 — All-Network Native 10-Minute Spatial Holdout** (142 blind test stations across 7 networks, ≥100.98 km isolation buffer, 12 models × 3 seeds)
3. **Track 3 — Extreme Sub-Hourly Ramp & Mechanistic Stress Tests** (Q95/Q99 cloud-passage and wind-gust ramps across BSRN, JMA, and NDBC cohorts)

### Track 2 Headline Leaderboard (All-Network Native 10-Minute Spatial Holdout)

| Rank | Model | Solar GHI MAE (W m⁻²) | Solar CRPS (W m⁻²) | Solar Q99 Ramp Rec. | Wind MAE (m s⁻¹) | Wind CRPS (m s⁻¹) | Wind 90% Cov. |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **1** | **SphereClimate-10 (Ours)** | **39.38** | **31.25** | **106.5%** | **0.442** | **0.336** | **84.7%** |
| 2 | Prob-B1 | 40.68 | 33.38 | 104.5% | 0.445 | 0.332 | 80.0% |
| 3 | B1 Clear-sky Linear | 40.69 | 40.69 | 26.4% | 0.445 | 0.445 | — |
| 4 | MLP | 40.83 | 40.83 | 26.6% | 0.445 | 0.445 | — |
| 5 | SAITS | 40.87 | 40.87 | 26.2% | 0.444 | 0.444 | — |
| 6 | TimesNet | 40.91 | 40.91 | 26.1% | 0.445 | 0.445 | — |
| 7 | DLinear | 41.09 | 41.09 | 26.7% | 0.445 | 0.445 | — |
| 8 | PatchTST | 41.21 | 41.21 | 26.9% | 0.449 | 0.449 | — |
| 9 | iTransformer | 41.26 | 41.26 | 27.1% | 0.447 | 0.447 | — |
| 10 | B0 Linear | 41.39 | 41.39 | 26.1% | 0.445 | 0.445 | — |
| 11 | B2 Cubic | 43.32 | 43.32 | 28.2% | 0.468 | 0.468 | — |
| 12 | CSDI | 43.70 | 34.64 | 77.5% | 0.456 | 0.341 | 69.7% |

> **Full Benchmark Data & Splits**: Download `metrics.csv`, `metrics_all8vars.csv`, `split.json`, and high-res benchmark figures directly from Hugging Face Datasets: [`ZhangYA9989/GlobalMet-10-Rec-Rolling/benchmark_native10_holdout`](https://huggingface.co/datasets/ZhangYA9989/GlobalMet-10-Rec-Rolling/tree/main/benchmark_native10_holdout).

- **Additional Grid-Architecture Diagnostic (`WAR-C`, Wang et al., *Sci. Data* 2026)**: Single-cell adaptation under the standard 8-epoch neural baseline schedule (compared with 3 epochs for archived `SphereClimate-10`) on the frozen 58,320 held-out ERA5 grid cells (no spatial neighbours, FuXi inputs, or upstream pretrained weights) achieves global Macro NMAE **0.0422** (Tibetan Plateau **0.0674**) vs. `SphereClimate-10` **0.0205**; full scripts and FP64-verified receipts are archived in [`benchmarks/era5_warc_comparison/`](benchmarks/era5_warc_comparison/).


## Regime Variance Calibration Receipts & Legacy Alias

- **BSRN RV-Cal Receipts (`benchmarks/rv_cal_receipts/`)**: Includes the validation-fitted 14-parameter empirical-Bayes GHI variance table (`compiled_tables.json`) and post-hoc BSRN replay receipt (`bsrn_overall_fp32.json`; Energy Score `89.84`, Ramp Q95 `194.18`, Ramp Q99 `357.40 W m^-2`, complementing the primary uncalibrated receipt Energy Score `98.43`).
- **Metadata Alias Note**: Frozen NetCDF global attributes and early evaluation receipt filenames retain the development project alias `SphereMet-10`, which maps 1:1 to `SphereClimate-10` in the *Scientific Data* manuscript.

## Scope of Public Reproducibility & Operational Notes

- **Verified public scope**: This repository provides the 14-hour spherical PyTorch inference codebase, frozen production solar and wind weights, offline RV-Cal replay utilities, CF-1.8 harmonization and WRMC BSRN PANGAEA retrieval scripts, archived `GlobalMet-10-Bench` evaluation records and aggregation tools, and the open 5-day NOAA GFS downscaling workflow (`code/spheremet10/global_5day.py`). Full end-to-end retraining of all multi-network baselines from raw private lakehouse snapshots lies outside this lightweight public inference package; `code/spheremet10/native70*.py` are preserved as archival reference scripts for the 142-station holdout protocol.
- **120-hour NOAA GFS operational horizon note**: Because the 14-hour spherical window requires symmetric hourly boundary context (`±7 h`), running a full 120-hour cycle via `global_5day.py` requires extending the GFS forecast-hour cache beyond `f120` (e.g., through `f134`–`f141`, with 3-hourly tail resampling enabled), whereas the 96-hour static reference cycle (`GlobalMet-10-Rec_96h.nc`, lead-12 support ending at `f115`) runs directly within the standard `f000`–`f120` hourly GFS cache.
