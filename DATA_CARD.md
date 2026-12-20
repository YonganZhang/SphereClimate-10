# Data Card: GlobalMet-10-Obs & GlobalMet-10-Rec (SphereClimate-10)

## Dataset Summary

- **Dataset Name**: GlobalMet-10-Obs (harmonized 10-minute global station benchmark) & GlobalMet-10-Rec (global 10-minute operational reconstruction)
- **Associated Paper**: *Global 10-minute meteorological datasets and spherical generative model for climate data imputation* (Under Review at *Scientific Data*)
- **Repository**: https://github.com/YonganZhang/SphereClimate-10
- **Interactive Explorer**: https://yonganzhang.github.io/SphereClimate-10/
- **Archival DOI (Reserved)**: `10.6084/m9.figshare.35441362` (pending formal publication activation)

## Composition & Structure

1. **GlobalMet-10-Obs (`GlobalMet-10-Obs_Open-Core.tar` + WRMC BSRN Fetch-Only Tier)**:
   - **Coverage**: 477 global ground and marine stations across 7 international networks over the global standard benchmark year (2020), partitioned by upstream licence into 441 directly redistributable Open-Core stations in CF-1.8 NetCDF-4 (`85,360,532` valid observations across `19,161,058` station-time rows) and 36 WRMC BSRN stations (`7,879,780` valid observations across `1,699,200` station-time slots) via a compliant 387-DOI PANGAEA retrieval workflow.
   - **Cadence & Scale**: `93,240,312` total valid native 1–10 minute observations harmonized into `20,860,258` standardized 10-minute UTC station slots.
   - **Variables (8 physical channels)**: Global horizontal irradiance (GHI), direct normal irradiance (DNI), diffuse horizontal irradiance (DHI), horizontal wind speed, wind direction, 2 m air temperature, relative humidity, and barometric surface pressure, paired with 5-bit non-destructive additive quality-control bitmasks (Bits 1, 2, 4, 8, 16; WRMC BSRN contributes 6 channels: GHI, DNI, DHI, temperature, relative humidity, and pressure).
2. **GlobalMet-10-Rec (`GlobalMet-10-Rec_96h.nc`)**:
   - **Coverage**: Global 1° × 1° 10-minute operational reconstruction derived from public-domain NOAA GFS forecasts (96-hour benchmark snapshot).
3. **Evaluation Receipts (`SphereClimate-10-EvalReceipts.zip`)**:
   - Aggregated FP32 evaluation receipts across 9 models on 58,320 held-out global ERA5 grid cells, upstream SHA-256 manifests, and WRMC BSRN PANGAEA DOI retrieval scripts.

## Licensing & Upstream Compliance

- **Code & Model Weights**: MIT License.
- **Upstream Data Licenses**: Strictly respects CC0 (NOAA), CC-BY-4.0 (DWD, Copernicus/ERA5), PDL-1.0 (JMA), and WRMC BSRN Section 4 non-redistribution terms (fetch-only DOI scripts provided; no raw BSRN observations redistributed).
- **Privacy & Hygiene**: Zero personal data; zero local filesystem paths or credentials.
