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
| GEOPRODUCT_LIVE_GRAPH | Approved self-hosted engine covering Berlin or Monaco, allow 30 s per attempt, 2 MB response cap | Graph configuration accepted, positive distance and duration, uncached |
| GEOPRODUCT_USGS_LIVE | One public feed up to 1 MB, allow a minute | Acquisition and validated reopen |
| GEOPRODUCT_LIVE_PDF_DIR | Absolute local directory containing reviewed report.pdf, 8 MiB maximum, 30 s extraction subprocess | Extraction and MCP fetch digest. The pinned case below also checks evidence reload. No OCR, upload or semantic grading |

## Reproduce the Monaco graph check

Build locally with [OSRM v26.11.0](https://github.com/Project-OSRM/osrm-backend/releases/tag/v26.11.0)
and its matching car profile. The Windows x64 run used the
[Monaco extract](https://download.geofabrik.de/europe/monaco/monaco-261231.osm.pbf)
saved as monaco.osm.pbf, SHA-256
`c2b6fde8432e6bfbee34e2012a47ef0f4bfd7ca2b239f5e17ed88ebb41dba9ce`.
Credit [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
via Geofabrik, ODbL 1.0.

```sh
osrm-extract --threads 2 -p profiles/car.lua monaco.osm.pbf
osrm-partition --threads 2 monaco.osrm
osrm-customize --threads 2 monaco.osrm
osrm-routed --ip 127.0.0.1 --port 5000 --threads 2 --algorithm mld monaco.osrm
```

Set the routing fields below to `http://127.0.0.1:5000`, `osrm`, `driving`,
`osm-` followed by the actual extract digest, `ODbL-1.0` and the credit above.
Set an identifying user agent, `GEOPRODUCT_LIVE_GRAPH=1` and
`GEOPRODUCT_GRAPH_CASE=monaco` (default Berlin). Run the live command above
with `-k self_hosted -s`, then stop the service. From OSM node 21912089 to
1918966551 the reopened estimate was 1247.3 m and 128.3 s. These values can
change with graph and profile. The test checks one uncached request, positive
estimates, endpoints, operator metadata and evidence links after reload.

## Provider configuration

Overture requires `GEOPRODUCT_OVERTURE_CATALOG` with release, network
permission, theme licences and attribution, plus spatial index for indexed
queries. For your own graph supply the `GEOPRODUCT_ROUTING_` settings
`URL`, `ENGINE`, `PROFILE`, `DATA_VERSION`, `LICENCE` and `ATTRIBUTION`.
The configured URL must be an approved endpoint. The operator must verify
graph identity separately. Use only a trusted test PDF, because the process
timeout is not a memory sandbox. Treat skipped tests as unverified.

## Verify a reviewed USGS report

Use the [USGS Landsat fact sheet](https://pubs.usgs.gov/fs/2015/3081/fs20153081.pdf)
(2015-3081, version 1.4, August 2022). Review it first and save as report.pdf in
a private scratch directory. Set `GEOPRODUCT_LIVE_PDF_DIR` to that directory
and `GEOPRODUCT_PDF_CASE=usgs-landsat`. Run the live command with
`-k local_report`. The reviewed file's SHA-256 is
`22773c1a6dac1b631778be1a0f863e22e6d3e8b597e15f24ac4e0101de5e10f3`.
A revision requires fresh review. No download happens in the test.

Page one of the four-page report visibly starts a passage with
"Since 1972, Landsat satellites have continuously". The test compares this
with an altered year, then reopens the dataset and checks page, source link,
verification and cached PDF digest. Leaving the case unset checks extraction
and MCP fetch only for other reviewed reports. Temporary workspaces can
retain copies. Use non-sensitive reports and remove test data after review.
