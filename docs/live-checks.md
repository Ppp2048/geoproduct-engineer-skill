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
cells. Review all results. For scanned grids and page joins see the separate
[table reconstruction workflow](#reconstruct-table-pages).

## Evaluate NYC traffic calibration

This optional evaluation compares a single directed link with a self-hosted
Valhalla auto graph. It never changes routing defaults. Download a reviewed
[City of New York Department of Transportation traffic speeds](https://data.cityofnewyork.us/d/i4gi-tjb9)
JSON snapshot separately. Check the agency metadata and terms. The example
uses the following query at `https://data.cityofnewyork.us/resource/i4gi-tjb9.json`
with URL-encoded parameters.

```text
$select=link_id,link_name,data_as_of,status,travel_time,speed,link_points
$where=link_id='4616364' AND data_as_of >= '2026-12-01T00:00:00' AND data_as_of < '2026-12-18T00:00:00'
$limit=6000
$order=data_as_of
```

Save the response as `link.json` outside Git. Use text fields as returned.
The run used SHA-256 `4e5caa61f12b3ff982b0c4661f4a17092969254bcbe3b499849b0dc87b490855`.
Follow the Valhalla setup above using the
[BBBike New York extract](https://download.bbbike.org/osm/bbbike/NewYork/),
credit [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
via BBBike, ODbL 1.0. The December 2026 graph used pyvalhalla 3.9.3 on
WSL and PBF SHA-256 `b127711d1c16caea1e21a6ac49c5a5ec6d2e96cab2ca401db3f1806282c89faa`.
Set the approved loopback URL, user agent, auto profile, Valhalla engine,
licence, attribution and `osm-` plus the actual digest for DATA_VERSION.

The field dictionary describes interval averages without explicit units.
Only run after reviewing the assumption of mph and seconds. Times use
the source clock as recorded. A speed-times-duration distance within 15%
of routed length is a consistency check, not independent unit verification.

```sh
uv run --locked python -m geoproduct.providers.nyc_calibration link.json --split 2026-12-11 --assume-mph-seconds
```

| Westbound Long Island Expressway, 108th to 84th Street | Result |
|---|---:|
| Routed length and discrete Frechet distance | 2,363 m and 10.05 m |
| Downloaded readings, December 1 through 17 | 4,887 |
| Excluded nonzero status / distance mismatch | 80 / 1 |
| December 1–10 training / December 11–17 holdout | 2,864 / 1,942 |
| Weekday and weekend hour buckets / fallback readings | 48 / 0 |
| Unadjusted / calibrated mean absolute error | 129.42 s / 47.72 s |
| Unadjusted / calibrated mean signed error | -129.41 s / -15.49 s |

The baseline was 106.396 seconds. Two runs agreed. The adjusted prediction
is the bucket median of daily medians expressed as a factor of this fixed
baseline. It is a seasonal baseline for this link. It does not predict
incidents or measure individual journeys. Interval observations are correlated.
The graph postdates the sample and the units remain an assumption. Holdout
performance must be rechecked for any new site, graph or time period.

## Reconstruct table pages

Use the same private scratch area and reviewed files as for local PDF review.
For a document with one table and repeated headers, choose the first and
last pages. For scans, add the model directory and scan option.

```sh
uv run --locked --all-packages --extra pdf-review python -m geoproduct.pdf_review report.pdf --page 1 --through 4
uv run --locked --all-packages --extra pdf-review python -m geoproduct.pdf_review scan.pdf --page 1 --through 2 --scan-grid --tessdata ./reviewed-models
```

Inspect `tables[].row_sources` in order. Look up each cell in
`blocks[block].rows[row]`. Block and row start at zero, page at one.
Single-block tables include every row. Joined groups assume a header on
their first block. Exact repeated headers remain in the original blocks.
Potential repeat rows are marked by zero-based index in the joined list.
Check page edges, cross-page titles and headers before using any numbers.

An optional real document check used the California Employment Development
Department [WARN report mirrored in pdfplumber fixtures](https://github.com/jsvine/pdfplumber/blob/af4c1b149d736e876197c345a6b0378d17b3d189/tests/pdfs/WARN-Report-for-7-1-2015-to-03-25-2016.pdf)
(SHA-256 `f52f80bd057313c8abec2e854c65c4d96658e72744c836e81d3048d8a5861046`).
Use `--page 1 --through 16 --allow-headerless` only after verifying that
the report continues without column headings. The 17 blocks formed two
groups. The detail list contained 633 rows with seven repeat candidates,
while the summary showed 632 notices. The [cancellation check](#check-the-california-warn-discrepancy) reconciles the counts.
No records were removed. Page 15 also starts a separate nine-column summary
with ten data rows including its total. A rasterized crop of the final
eight rows preserved the grid but misread a 7 as v. The numeric-column
heuristic flagged this and also flagged a legitimate Total label.
Review the original whenever a value matters.

## Compare Chicago and NYC

Use the same local calibration command separately for each city. NYC remains
the default. Chicago uses [Traffic Tracker segment estimates](https://data.cityofchicago.org/d/4g9f-3jbs),
an archived City of Chicago product based on CTA bus GPS observations.
Durations here are derived from reported miles and estimated mph. Do not
pool these with DOT interval averages or interpret them as measured car trips.

Obtain a reviewed JSON export for **one** directed segment. Example query
parameters for `https://data.cityofchicago.org/resource/4g9f-3jbs.json` follow.
Use URL encoding and substitute 137 for 127 for the second segment.

```text
$select=time,segment_id,speed,street,direction,from_street,to_street,length,start_latitude,start_longitude,end_latitude,end_longitude
$where=time >= '2026-04-01T00:00:00' AND time < '2026-04-29T00:00:00' AND segment_id=127
$order=time
$limit=5000
```

Follow the Valhalla setup with the [Chicago PBF](https://download.bbbike.org/osm/bbbike/Chicago/)
and a separate tile directory. Use the actual PBF digest in DATA_VERSION,
credit [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
via BBBike under ODbL 1.0, and configure the loopback auto graph. The test
used Valhalla 3.9.3 on WSL. Run the following for each file.

```sh
uv run --locked python -m geoproduct.providers.nyc_calibration chi127.json --city chicago --split 2026-04-22
```

| Ashland segment | Training | Holdout | Fallback | Baseline MAE | Adjusted MAE |
|---|---:|---:|---:|---:|---:|
| 127 NB, Addison to Irving Park | 2,175 | 706 | 9 | 13.08 s | 12.11 s |
| 137 SB, 71st to 79th | 2,672 | 892 | 0 | 19.71 s | 17.28 s |

Of 3,828 readings per segment, the two runs excluded 942 and 264 unavailable
speeds respectively. Five more northbound readings were zero. Path distances
from the straight reference were 13.33 m and 15.23 m. Only April 22–28
readings that passed validation contributed to the holdout metrics. The
December 2026 graph postdates this sample. The NYC rerun separately
reproduced 129.42 s and 47.72 s. No factors transfer across cities.

| Input | SHA-256 |
|---|---|
| Chicago PBF | `921db98be4783ac122cd6eee9406c15d1e645eedc89981b38cec197e88eaf33a` |
| 127 JSON | `30d0267eb6cb131eeff232fa123c6c09b941db5995d006c313df21095d258add` |
| 137 JSON | `7ade1636f4e02a46b46c42380edea0d5d7cff38c987750ff2c102854dd743bcd` |

## Check the California WARN discrepancy

Use the pinned WARN report above. Preserve the raw rows and review the
company marker and page 16 footnote before interpreting the adjustment.

```sh
uv run --locked --all-packages --extra pdf-review python -m geoproduct.pdf_review warn.pdf --page 1 --through 16 --allow-headerless --verify-warn
```

The `warn_check` object reports notices and employees in that order.
Page 2, zero-based block 1 row 31, has a 30 July 2015 received date,
61 employees and the exact suffix `(CANCELLED)**`. Page 16 explicitly
identifies the double asterisk as a cancellation. July changes from
72 / 8,635 to 71 / 8,574 under this rule. The full report changes from
633 / 53,515 to 632 / 53,454. All nine adjusted months and both totals
agree with the printed summary. None of the seven repeat candidates were
removed. Inspect `summary_adds_up` and `remaining_differences` independently.
The check covers count arithmetic only, with no inference of legal status.

## Restore a scanned grid

```sh
uv run --locked --all-packages --extra pdf-review python -m geoproduct.pdf_review faded.pdf --page 1 --scan-grid --restore-scan --tessdata ./reviewed-models
```

The worker operates on a copy. Grid coordinates refer to the expanded,
corrected page. Check each block's transform and compare cells with the
original image. A controlled test used the final eight summary rows on page
16 of the WARN report, rendered at 4x and cropped to pixels (100, 65, 3060,
512). The 216 dpi raster PDF was rendered again at 3x, rotated 2.4 degrees,
blurred with a 0.7 pixel Gaussian radius and faded to gray levels 145–237.
The correction was -2.4 degrees. All 72 strings agreed with the digital
table on this example. The original unprocessed OCR error above is still
relevant. Reject unsuitable scans and review outputs manually. Page warping,
handwritten grids, missing rulings and large rotations remain out of scope.

## Inspect Austin incidents

```sh
uv run --locked python -m geoproduct.providers.incidents --live --bbox -98 30 -97 31
```

This contacts [City of Austin Real-Time Traffic Incident Reports](https://datahub.austintexas.gov/d/dx9v-zd7x)
through the guarded fetcher (25 seconds, 1 MiB). Only the latest 500 reports
are sampled. The WGS84 west/south/east/north box stays local. Results include
source, body digest, retrieval time and active reports published within the
last hour. Publication time cannot establish that a road is still affected.
On 2027-01-02 at 07:13 UTC the sample returned one such point from 500 reports.
No inference about clear roads, traffic speed or route delay is justified.

## Review a handwritten line

Select a tightly cropped, upright English line from a trusted scan as a JPEG
or PNG. Preserve the original page and record the crop separately. Review
[Intel's model card and sample](https://github.com/openvinotoolkit/open_model_zoo/tree/master/models/intel/handwritten-english-recognition-0001)
and applicable rights before obtaining the Open Model Zoo 2023.0 FP16
[XML](https://storage.openvinotoolkit.org/repositories/open_model_zoo/2023.0/models_bin/1/handwritten-english-recognition-0001/FP16/handwritten-english-recognition-0001.xml)
and [weights](https://storage.openvinotoolkit.org/repositories/open_model_zoo/2023.0/models_bin/1/handwritten-english-recognition-0001/FP16/handwritten-english-recognition-0001.bin).
Keep their filenames in a local directory. No model ships with this repo.
From the repo root in PowerShell, isolate the optional runtime from the
project NumPy version. The first uv run downloads packages.

```powershell
$env:PYTHONPATH = (Resolve-Path packages/geoproduct-core/src).Path
uv run --no-project --python 3.12 --with openvino==2025.4.0 --with pillow --with numpy==2.2.6 python -m geoproduct.handwriting line.jpg --model-dir models --restore
```

Compare with a run omitting `--restore`. This option applies median filtering
and local background subtraction, which can also erase faint marks. Limits
are 8 MiB, 12 MP and 2000 pixels wide after scaling to 96 pixels high.
A CPU subprocess checks both model digests and has a 40 second timeout.
The published example and a synthetic variant (45% intensity, horizontal
brightness offset 25 to 125 and 2% black noise with NumPy seed 7) both
read "Picture ID. and Passport photo" on Windows, the latter with restoration.
One example cannot establish accuracy on other writers or actual paper damage.
Compare every candidate to the original. No full-page segmentation or verification.

## Compare extracted totals

Inspect the [table report](#reconstruct-table-pages) first. For the same
California WARN file, compare all detail rows to the printed grand total.

```sh
uv run --locked --all-packages --extra pdf-review python -m geoproduct.table_check warn.pdf --page 1 --through 16 --allow-headerless --detail 0 --value 5 --summary 1 --label 0 --count 1 --total 2 --grand Total
```

Table and column indices start at zero. Single-block grids must have one
header row. Multi-page grids use the reconstructed row references. With
`--grand` alone only that exact summary label is checked. Add `--key N`
to group by detail column N and compare every group with its summary label.
For group checks alone omit `--grand`. Labels are case sensitive after trimming.
Counts are optional. Use plain signed decimals with optional comma thousands
separators. Duplicate summary labels or ambiguous numeric formats halt review.
Review missing groups and differences using the returned row references.
Exact arithmetic cannot resolve units, cancellations, OCR errors or copied
rows. Here 633 vs 632 notices and 53,515 vs 53,454 employees flag the
[cancelled notice](#check-the-california-warn-discrepancy). No automatic exclusions.

## Review a candidate detour

With the approved loopback Valhalla auto settings above and a graph covering
Austin, run the following from the repository root.

```sh
uv run --locked python -m geoproduct.providers.detour --live --start -97.75 30.26 --end -97.73 30.29
```

This sends the same fixed public Austin feed query as incident review. Trip
points and exclusion polygons go to the local graph. The default square
extends 0.0005 degrees on each side of a reported point. Set
`--half-degrees` between 0.0001 and 0.002. These angular buffers cannot
identify the affected carriageway. A baseline intersection triggers at
most two alternative requests with at most eight exclusions each. A second
attempt is allowed only for newly intersected reports within that budget. Endpoint conflicts
or too many intersections return unsupported_exclusions. An alternative
crossing any sampled box returns unresolved. A detour_candidate still
requires review. The application does not estimate incident delays.

In a separate local Monaco test, the graph above returned 1,250 m and
107.254 s. A simulated incident at (7.421810, 43.737009) with half-width
0.0002 produced a checked 1,535 m alternative in 107.453 estimated seconds.
The live Austin feed and the Monaco graph were exercised separately.

## Compare handwriting readings

Replace `--restore` with `--compare` in the line command above. The v2
report gives grayscale, median-local and gap-closure readings. The last
closes small stroke breaks using a 3 by 3 minimum then maximum filter.
Disagreement or a blank reading withholds the combined candidate. All
readings use one model, so even unanimous readings can be wrong.

A Windows stress check used [UCI Pen-Based Recognition of Handwritten
Digits](https://archive.ics.uci.edu/dataset/81/pen+based+recognition+of+handwritten+digits)
by E. Alpaydin and F. Alimoglu. For each of 30 training and 14 test writers,
the first five original digit traces were drawn together on a 360 by 96
white image with five-pixel black strokes. No training was performed.
Synthetic damage used Gaussian blur of radius 1.2, intensity scaled by 0.32,
a horizontal brightness offset of 50 to 160, 4% black noise (seed 7) and
a two-row light stripe. Exact five-digit matches out of 44 were as follows.

| Input | Grayscale | Median-local | Gap closure | Unanimous correct | Unanimous incorrect | Withheld |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Clean | 19 | 19 | 18 | 18 | 14 | 12 |
| Damaged | 0 | 20 | 23 | 0 | 0 | 44 |

These are rendered pen traces. They cannot establish performance on real
damaged pages or free-form prose. Preserve the source and inspect every digit.

## Infer table roles

```sh
uv run --locked --all-packages --extra pdf-review python -m geoproduct.table_check warn.pdf --page 1 --through 16 --allow-headerless --auto
```

Use two reconstructed grids with English headers. The command identifies
one amount column and one summary total, optional counts, a shared group
header and/or an explicit Total or Grand Total row. A unique Summary by
header can distinguish a label from extra measures. Inspect the returned
zero-based selection before relying on differences. With no matching
group key only the grand row is checked. Ambiguous roles require the
manual selectors above. The WARN check reproduced the raw +1 and +61
differences without selecting columns. It did not infer cancellation rules.

## Austin graph and live reports

Use the [local Valhalla build](#reproduce-the-valhalla-comparison) with
[BBBike Austin](https://download.bbbike.org/osm/bbbike/Austin/Austin.osm.pbf)
instead of Monaco. Credit [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
via BBBike, ODbL 1.0. The 26 December 2026 extract had SHA-256
`3472f9b69cc657fa094608020abbaa99c1769a430dd582768b1884cbe590bb67`.
Use your own digest in the graph version. The URL changes over time.

The example above ran on 2 January 2027 at 08:28 UTC with a local Austin
graph and a live snapshot of 500 reports. The route was 5,972 m with zero
active reports in scope. This exercised the no-intersection path. Separately,
a simulation around an archived location (-97.739242, 30.269106) changed
781 m to 1,224 m between longitudes -97.742242 and -97.736242 at the same
latitude, with a 0.001 degree half-width. Archived records remain excluded
from live use. Neither test measures travel time accuracy.

## Review badly degraded numeric fields

When the source schema independently establishes a fixed digit count,
use `--damaged-digits 5` instead of `--compare` in the line command.
Six readings combine local thresholds of 8, 16 and 24 with optional gap
closure. The JSON preserves all readings. A suggestion requires at least
three readings with the requested number of ASCII digits and no conflict
among readings of that format. Leading zeros are significant. Nothing
replaces letters with digits or promotes a suggestion to verified evidence.

On the same 44-writer experiment above, 15 damaged strings were correct,
two were wrong and 27 withheld. On clean input the counts were 19, six
and 19 respectively. The field width is extra information and the trials
share a model. Always inspect the source. This test does not measure
recovery of lost paper, arbitrary text or unseen real scans.

## Interpret unfamiliar grids

Use `--structure` instead of `--auto` for unfamiliar column names.
The first row must be a header. Only tables with one decimal measure
qualify. One text field must repeat in detail rows and be unique in the
summary. At least two labels and half the larger set must overlap.
Only one candidate pair is allowed. English Total or Grand Total rows
are optional. The check does not infer currencies, units or legal meaning.

Stacked grids can recur across consecutive pages with reordered blocks
if each page has the same distinct header rows and matching column geometry
per grid. In a two-page generated PDF with reversed summary columns, the
checker traced detail values of 39 against a printed 72 and retained both
page references. Check all selected columns before interpreting the result.
