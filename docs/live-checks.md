# Opt-in integration checks

Use a private scratch workspace with an approved operator configuration. Run
`uv run --locked --all-packages --all-extras pytest -m live -q -rs tests/live`.
Set only the switches below for the checks you intend to run. Unset them
afterwards. No CI job should enable these. Never commit provider credentials,
private endpoints, local reports or downloaded data. A passing request checks
one response and does not establish ongoing availability or rights.

The following are planning allowances per check, not throughput promises.
See [operator settings](configuration.md) for enforced limits. Public HTTP
requests require an identifying `GEOPRODUCT_USER_AGENT`. All switches use
`1` except the PDF directory. Read provider terms before opting in.

| Switch | Input, time and transfer allowance | Passing evidence |
|---|---|---|
| GEOPRODUCT_LIVE_TESTS | Nominatim and Overpass, small public queries, seconds to minutes, allow several MB | Named lookup and cache, reverse result, in-area features and valid footprints with references |
| GEOPRODUCT_LIVE_OVERTURE | Pinned divisions, allow 600 s and 512 MiB by default | Pipeline reopens valid features with GERS and credits |
| GEOPRODUCT_LIVE_OVERTURE_INDEX | Indexed places, buildings and transport, same allowance per theme | Indexed selection and reopened output |
| GEOPRODUCT_LIVE_OVERTURE_PROJECT | Three project themes, allow 60 s each and the configured scan budget | Capture, approval and validated artifact reopen |
| GEOPRODUCT_LIVE_DIVISIONS_PROJECT | Same project limits, divisions | Whole selected geometries and selection counts |
| GEOPRODUCT_LIVE_TIME_PROJECT | Same project limits, dated places | Explicit source-update window and exclusion counts |
| GEOPRODUCT_LIVE_EARTH_SEARCH | One STAC item and bounded Sentinel red-band window, allow minutes and several MB | One sample with UTM CRS and evidence |
| GEOPRODUCT_LIVE_OSRM | Public Berlin demo coordinates, one small response, allow 30 s | Response parser only, no graph approval |
| GEOPRODUCT_LIVE_GRAPH | Approved self-hosted engine covering Berlin, allow 30 s per attempt, 2 MB response cap | Graph configuration accepted, positive distance and duration, uncached |
| GEOPRODUCT_USGS_LIVE | One public feed up to 1 MB, allow a minute | Acquisition and validated reopen |
| GEOPRODUCT_LIVE_PDF_DIR | Absolute local directory containing reviewed report.pdf, 8 MiB maximum, 30 s extraction subprocess | Nonempty page text and matching digest. No OCR, upload or semantic grading |

Overture requires `GEOPRODUCT_OVERTURE_CATALOG` with release, network
permission, theme licences and attribution, plus spatial index for indexed
queries. For your own graph supply the `GEOPRODUCT_ROUTING_` settings
`URL`, `ENGINE`, `PROFILE`, `DATA_VERSION`, `LICENCE` and `ATTRIBUTION`.
The configured URL must be an approved endpoint. The operator must verify
graph identity separately. Use only a trusted test PDF, because the process
timeout is not a memory sandbox. Treat skipped tests as unverified.
