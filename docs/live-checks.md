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
| GEOPRODUCT_LIVE_PDF_DIR | Absolute local directory containing reviewed report.pdf, 8 MiB maximum, 30 s extraction subprocess | Extraction and MCP fetch digest. The pinned case below also checks evidence reload. Optional OCR below, no upload or semantic grading |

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

## Reproduce the Valhalla comparison

Use the same Monaco extract, coordinates, attribution and version digest as
above. In a private directory with pyvalhalla 3.9.3 on Linux, build a local
graph using its default costing model and two workers.

```sh
mkdir tiles
valhalla_build_config --mjolnir-tile-dir "$PWD/tiles" --mjolnir-tile-extract "$PWD/tiles.tar" > config.json
sed -i 's|tcp://\*:8002|tcp://127.0.0.1:18472|' config.json
grep listen config.json
valhalla_build_tiles -c config.json -j 2 monaco.osm.pbf
valhalla_service --inproc-sockets config.json 2
```

Verify loopback binding before launch. Use the same graph test command with
URL `http://127.0.0.1:18472`, engine `valhalla`, profile `auto` and
`GEOPRODUCT_GRAPH_REFERENCE=monaco-valhalla-3.9.3`. Stop the server after
testing. The local WSL service returned 1.25 km and 107.254 s. The Windows
pipeline reopened 1250 m and 107.254 s. The reference checks agreement
within half a metre and one millisecond for this build. Leave the reference
unset for other graphs. A different engine's prediction cannot substitute
for an observed journey.

For an accuracy check, supply `GEOPRODUCT_OBSERVED_TRIPS` as a JSON array
of 1 to 10,000 positive elapsed times in seconds (at most one week each).
Set `GEOPRODUCT_MAX_MAE_S` to the acceptable mean absolute error in seconds
before testing. Use measured journeys matched to the endpoints, direction,
mode, route and traffic conditions. Retain the review and measurement dates
privately. The operator must check comparability. The test reports count,
estimate, signed mean bias (positive means too long), mean absolute error
and worst absolute error. No matched observations were available here.

## Local PDF review

Install only when needed. Run these commands from the repository root.

```sh
uv run --locked --all-packages --extra pdf-review python -m geoproduct.pdf_review report.pdf --page 1
uv run --locked --all-packages --extra pdf-review python -m geoproduct.pdf_review scan.pdf --page 1 --tessdata ./reviewed-models
```

The second form enables English OCR. Supply an operator-reviewed local
`eng.traineddata`. The [tessdata_fast revision used here](https://github.com/tesseract-ocr/tessdata_fast/tree/88169441a5a6de8aa40939d709b3db1ab4270774)
has English model SHA-256
`7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2`.
No model is downloaded by the command. Set `GEOPRODUCT_TESSDATA` to that
directory to exercise the image-only fixture and the optional USGS OCR
assertion with all extras. Tesseract 5.5.4 read "Since 1972" from the rendered
first page. Check all text visually before using it.

Inspect JSON on stdout privately. Confirm cells against the rendered page
using the top-left bounding box in points. The reader expects vector
lines with selectable text. Scanned tables, decorative boxes, merged cells
and borderless layouts require manual review. Empty output cannot establish
that a report contains no tables. Keep model files and reports out of Git.
Use trusted local files only. See [parser limits](architecture.md#local-page-review).

## Compare real elapsed times in Seattle

This historical benchmark compares a single recorded drive with an operator's
local Valhalla graph. Read the terms for the [Newson and Krumm test trip](https://www.microsoft.com/en-us/research/publication/hidden-markov-map-matching-noise-sparseness/)
and the [BBBike Seattle extract](https://download.bbbike.org/osm/bbbike/Seattle/).
Keep data outside the repository. Credit [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
via BBBike for the graph, ODbL 1.0. The trace is a separate Microsoft Research
input. No rights to redistribute it are assumed.

1. Save the page's GPS text file as `gps_data.txt` without converting line
   endings. Only SHA-256 `d68a05a15564d961c0a0a4f2e905362e9dd86772ece98cc0b6835cf41d705bf6`
   is accepted. No arbitrary tracks or new downloads are enabled.
2. Follow the Monaco Valhalla instructions above with a fresh directory,
   Seattle instead of Monaco, and a loopback listener. The run here used
   pyvalhalla 3.9.3 on WSL, port 18474, and the Seattle PBF served on
   26 December 2026, SHA-256
   `1a3ff5e57ed33febaec79dccf5b70c15c0d9ebedc21247fa8f424258947dbf84`.
   The public URL changes. Record your own digest, engine version and build
   settings. Set the operator URL, profile `auto`, engine `valhalla`,
   DATA_VERSION `osm-` plus your PBF digest, attribution, licence and user
   agent. No Monaco reference or duration array is needed.
3. Run `uv run --locked python -m geoproduct.providers.seattle_timing gps_data.txt`.
   The client requests routes only for continuous windows (22 in this run).
   Store JSON privately for comparison. Stop your instance after the test.

| Jan 17, 2009 drive versus December 2026 graph | Result |
|---|---:|
| Full windows of 300 sample intervals | 25 |
| Excluded due to timestamp gaps | 3 |
| Excluded due to path distance above 50 m | 10 |
| Matched five-minute windows | 12 |
| Mean absolute error | 121.671 s |
| Mean estimate minus elapsed time | -108.273 s |
| Largest absolute error | 228.112 s |

Thirty trailing intervals were outside the full windows. Results include
stops. Path filtering reduces coverage and may bias the sample. The drive
was recorded for map matching, with no matched historical traffic data.
A nearby parallel road can satisfy the path threshold. Do not infer current
traffic accuracy, independence of windows or a general correction factor.

## Select a complex PDF table

Use the reviewed USGS file and the pdf-review extra above. For the body of
Table 2 on page three run

```sh
uv run --locked --all-packages --extra pdf-review python -m geoproduct.pdf_review report.pdf --page 3 --table-box 48 115 564 309
```

The four numbers are left, top, right and bottom PDF points from the
top-left. The selection excludes the header, illustrations and caption.
The two outer columns otherwise lack closing borders. Compare the 12 rows
and seven columns with the rendered page. Six cells span two rows. Read
the text once at the anchor, with null continuation slots. The USGS
test with the English model checks these spans and selected values.

For borderless text, supply all interior boundaries on each unruled axis.
For example, the synthetic two-by-two fixture uses
`--table-box 30 50 270 170 --columns 150 --rows 110`. Guides replace line
detection on that axis. A misplaced guide in whitespace can still misgroup
cells. Review all results. Neither scanned-table reconstruction nor automatic
cross-page joins are supported.
