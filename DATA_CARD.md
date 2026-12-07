# Data Card: GlobalMet-10-Obs & GlobalMet-10-Rec (SphereClimate-10)

## Dataset Summary

- **Dataset Name**: GlobalMet-10-Obs (harmonized 10-minute global station benchmark) & GlobalMet-10-Rec (global 10-minute operational reconstruction)
- **Associated Paper**: *Global 10-minute meteorological benchmark and spherical generative downscaling for renewable energy* (Under Review at *Scientific Data*)
- **Repository**: https://github.com/YonganZhang/SphereClimate-10
- **Interactive Explorer**: https://yonganzhang.github.io/SphereClimate-10/
- **Archival DOI (Reserved)**: `10.6084/m9.figshare.35232337` (pending formal publication activation)

## Composition & Structure

1. **GlobalMet-10-Obs Open-Core (`GlobalMet-10-Obs_Open-Core.tar`)**:
   - **Coverage**: 477 global ground and marine stations across 7 international networks (441 directly redistributable stations in CF-1.8 NetCDF + 36 WRMC BSRN stations via compliant DOI fetch-only manifest).
   - **Cadence & Scale**: 93.24M valid native 1–10 minute observations harmonized into 20.86M standardized 10-minute station slots.
   - **Variables**: Global horizontal irradiance (GHI), 2 m air temperature, relative humidity, surface wind speed, and surface pressure, paired with 5-bit non-destructive quality control flags.
2. **GlobalMet-10-Rec (`GlobalMet-10-Rec_96h.nc`)**:
   - **Coverage**: Global 1° × 1° 10-minute operational reconstruction derived from public-domain NOAA GFS forecasts (96-hour benchmark snapshot).
3. **Evaluation Receipts (`SphereClimate-10-EvalReceipts.zip`)**:
   - Aggregated FP32 evaluation receipts across 9 models on 58,320 held-out global ERA5 grid cells, upstream SHA-256 manifests, and WRMC BSRN PANGAEA DOI retrieval scripts.

## Licensing & Upstream Compliance

- **Code & Model Weights**: MIT License.
- **Upstream Data Licenses**: Strictly respects CC0 (NOAA), CC-BY-4.0 (DWD, Copernicus/ERA5), PDL-1.0 (JMA), and WRMC BSRN Section 4 non-redistribution terms (fetch-only DOI scripts provided; no raw BSRN observations redistributed).
- **Privacy & Hygiene**: Zero personal data; zero local filesystem paths or credentials.
