# Start with the task

Paste the [README prompt](../README.md) into your assistant. Give it a reviewed
checkout or the [skill](../skills/geoproduct-engineer/SKILL.md) if it cannot open
the link. The host interprets language and decides when to call tools. A URL
cannot grant filesystem, command or network permissions.

## Choose only what you need

- “Explain how to spot duplicate clinics.” Read the skill only. No installation.
- “Check this file, supplied in WGS84.” Use the one-shot check below. For an
  existing server dataset, use a discovered validate_dataset instead.
- “Locate five addresses.” Confirm permission to transmit them, applicable terms
  and identification before using geocode. Keep ambiguous results unresolved.
- “Buffer these roads by 100 metres.” Use `spatial.buffer` after confirming
  the source and CRS. The shared planner recognizes a single explicit metre distance.
- “Refresh the school inventory weekly.” Save a pipeline specification and verify
  one run before arranging a scheduler separately.
- “Verify hospitals nationwide.” Establish boundaries, inclusion rules, acceptable
  dates, source rights and resource limits. Register sources and review conflicts
  before publishing. Never extrapolate fixture results.

From the repository root, use Python 3.12–3.14. The first three commands need
only Python. Review the locked environment changes before applying them.

```sh
python tools/start.py doctor
python tools/start.py plan "Verify hospitals nationwide" --intent research
python tools/start.py setup core
python tools/start.py setup core --apply
.venv/bin/python tools/start.py demo
.venv/bin/python tools/start.py check sites.geojson --crs EPSG:4326
```

On Windows replace `.venv/bin/python` with `.venv\Scripts\python.exe`.
Setup requires uv and access to packages or an existing cache. Use a dedicated
checkout with a disposable .venv. Sync can change installed versions. It excludes
development dependencies and does not prune unrelated packages. Choose mcp
instead of core for a server (includes core). Demo runs a temporary synthetic
hospital pipeline, checks exported geometry and returns count and checksum.
Check accepts a local FeatureCollection up to 1,000,000 bytes with string IDs
and explicit EPSG:4326 or EPSG:3857. Inspect QA even on success. Exit 1 denotes
rejection and 2 signals input or setup errors. Neither verifies real locations.

Pass `--tool` once per name actually discovered by the client. Supply non-sensitive
answers with `--known` as a JSON object, e.g. `{"layers":["hospitals"],"external_services":"prohibited"}`.
Avoid personal data in command history. With core installed, `--draft Survey`
validates supported fields through ProjectSpec. Freshness, scale, input and
compute stay in the plan. No project is saved. The host should answer questions
from the request first and ask only about consequential gaps. Override heuristic
English classification with `--intent` when needed. A plan never authorizes an
operation. Respect refusals and verify actual artifacts, counts and evidence.

## Connect only when necessary

```sh
python tools/start.py setup mcp --apply
python tools/start.py config generic /absolute/path/to/existing-workspace
```

Replace generic with the selector below. Use an existing dedicated workspace.
The command prints a snippet by default. Merge just the geoproduct entry in the
client editor, preserve other settings and restart or reconnect. For a new
project only, codex, claude-code, cursor and antigravity accept `--create` in the current
project directory. Existing files are refused. Keep machine paths out of Git.
If the installed server advertises groups, repeat `--group geography` or add
other needed groups. Unsupported scoped requests fail. Groups limit discovery,
not privileges. Confirm tools/list before any operation. Use offline fixtures
first and review [provider guidance](../README.md) before live lookups.

| Host | Selector and setup |
| --- | --- |
| [Claude Code](https://code.claude.com/docs/en/mcp) | claude-code, project .mcp.json, approve the reviewed project server |
| [Codex](https://developers.openai.com/codex/mcp) | codex, trusted project .codex/config.toml |
| [Cursor](https://cursor.com/docs/context/mcp) | cursor, project .cursor/mcp.json |
| [Antigravity](https://antigravity.google/docs/mcp) | antigravity, project .agents/mcp_config.json (discovery unverified) |
| [Claude Desktop](https://modelcontextprotocol.io/docs/develop/connect-local-servers) | claude-desktop, edit the desktop developer configuration |
| [DeepSeek-powered client](https://api-docs.deepseek.com/guides/tool_calls/) | Follow the host’s stdio instructions if supported. Model tool calling alone does not start a server. |
| Generic MCP | generic, import command and args into a local stdio client |
| CLI only | Skip config. Use check, demo or geoproduct in the environment. |

Uninstall by disabling the server, removing only its entry and any skill copy
you installed, then restarting the client. Retain workspaces and inputs. Remove
a dedicated environment only after confirming it contains nothing else you need.

## Compatibility evidence

D means a documented host route, U unverified, P partial local checks,
T exercised on Windows, – inapplicable. Config parsing does not test a product.
Offline covers local computation after setup, not model availability.

| Host | Setup | Skill discovery | Connect | List tools | Language to result | Pipeline | Errors | Permissions | Offline |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Claude Code | P | U | T | U | U | U | U | U | U |
| Codex | P | T | T | T | U | T | U | U | T |
| Cursor Agent CLI | P | U | T | T | U | U | T | P | U |
| Cursor editor | D | U | U | U | U | U | U | U | U |
| Antigravity | D | U | U | U | U | U | U | U | U |
| Claude Desktop | D | U | U | U | U | U | U | U | U |
| DeepSeek host | U | U | U | U | U | U | U | U | U |
| Generic stdio SDK | T | – | T | T | U | T | T | U | T |
| CLI | T | – | – | – | P | T | T | P | T |

Initial skill bytes fell from 16,707 to 11,616 in this checkout by moving
delivery guidance to an on-demand reference. Measure with git show on the base
and read_bytes on the working file. Context savings depend on host loading.

In one fresh Windows checkout with cached packages, core setup took 4.97 s
(16 distributions, 65,288,765 logical bytes), repeat sync 1.04 s and adding
MCP 2.66 s (35 distributions, 101,452,731 bytes after both demos). Reproduce
by timing setup core, demo, setup core, demo and setup mcp in that order.
Count importlib.metadata.distributions() and sum file sizes under .venv after
each sync. Bytecode, shared files and caches affect comparisons. Both demos
exported five synthetic records with identical SHA-256. The MCP Python client
initialized from the generic snippet and listed 21 tools.

## Optional installed client checks

Use a reviewed checkout containing both this helper and the scoped server
(group support from PR 7). Sync the workspace first. Pass a trusted installed
native executable. A Windows npm command wrapper is not the executable.

```sh
uv run python tools/check_host.py codex --binary /path/to/codex
uv run python tools/check_host.py claude-code --binary /path/to/claude
```

The checks use disposable profiles and a temporary workspace. They do not
request a model turn or configure a real provider. Installed clients may
still use their own networking and system policy. Only use trusted builds.
The Codex check uses the experimental app-server API. It installs a temporary
skill copy, discovers it, lists ten geography and pipeline tools, geocodes a
synthetic hospital and verifies five geometries in the exported fixture.
The Claude Code check registers a local geography server and requires a
connected status. It does not verify a Claude tool call or skill discovery.

Observed on Windows with Codex CLI 0.180.0-alpha.5.1 and Claude Code 2.1.190.
These are isolated profile checks, not interactive installs, model judgment,
permission refusal or GUI tests. See the separate desktop and CLI trials below.

## Desktop launch contracts and client trials

Run `uv run pytest -q tests/test_desktop_launch.py` from a synced checkout.
The Python MCP SDK starts the executable in each generated Cursor, Antigravity
and Claude Desktop entry in a temporary workspace. The test checks discovery,
an unknown-provider refusal, synthetic geocoding and an offline pipeline with
five exported geometries. It checks file preservation for project configs and
refusal to write a global Claude Desktop config. These are SDK results only.

### Cursor Agent CLI

On Windows, CLI 2026.12.23-045d656 ignored a project entry outside a Git
workspace. The same file was discovered after Git initialization in a
disposable directory. Use an existing trusted Git workspace. Run the following
from its root with a reviewed geography-only server entry. Review the executable,
arguments and workspace before approving that specific server.

1. Run `agent mcp list`. A pending entry does not grant access.
2. With permission, run `agent mcp enable geoproduct`.
3. Run `agent mcp list-tools geoproduct`. Expect geocode, reverse_geocode,
   geocode_records, search_osm_features and get_building_footprints.
4. In a disposable trial, run `agent mcp disable geoproduct` after checking.

Tool discovery was refused before approval and after disabling. The trial used
a disposable CLI configuration and the scoped server. No Cursor editor session,
model turn or Cursor-initiated tool invocation was tested.

### Antigravity

The [documented workspace path](https://antigravity.google/docs/mcp/) is
`.agents/mcp_config.json`. Use `config antigravity WORKSPACE --create`
from the intended project directory. Windows CLI 1.6.5 reported no configured
servers for that file both with and without a Git root. Check the MCP Manager
inside the intended workspace. Stop if the host does not list GeoProduct.
Do not assume a working connection or silently change the global configuration.

### Claude Desktop

Preview with `config claude-desktop WORKSPACE`. With explicit permission,
merge only the geoproduct entry using the desktop developer settings. Restart
the client, inspect the local server status and confirm tool names before use.
For an offline check ask it to call geocode with provider fixture and text
"Sample General Hospital". Expect a synthetic match. Do not authorize a live
provider as a fallback. The desktop application was detected on Windows.
Its profile was left unchanged and no desktop connection was demonstrated.

## Project intake

Run `python tools/start.py plan "Start an offline project" --tool create_project_draft`
only after discovery confirms the tool. Configure `uv run geoproduct-mcp --group projects`
for a single trusted user. Ask the host to start a project, propose assumptions separately,
and show you the resolved answers before saving.

1. Use the plan_geographic_project prompt and create_project_draft with name and description.
   Keep the same server running. Supply each answer with the returned project_id and latest
   revision. Closing the process loses unsaved drafts. Finish or restart at 128 drafts.
2. Confirm the final revision. Use get_project to reopen by ID. Register evidenced terms
   with register_project_source and pin the record with associate_source. Registration
   cannot grant unknown rights. Keep credentials and private URLs out of records.
3. Use acquire_source with explicit usage, project_id, source_id, snapshot_digest,
   connector_id, deadline_seconds and a stable request_id (`request_` plus 32 lowercase
   hexadecimal digits). For a synthetic exercise choose offline-fixture with a synthetic
   source. A local-geojson input must already exist under the project, with a project:
   relative location and SHA-256. External paths are unavailable in these tools.
4. Network acquisition requires a network-permitting project, allow_network and confirm.
   The USGS call count is treated as unestimated, so confirmation is always required.
   Check get_acquisition_status with the project and request IDs. Keep the checksum,
   source terms and credits. Use the CLI for explicit recovery.

## Overture Maps

Ask for a specific release, theme and WGS84 bounding box. Use a trusted
checkout and run the check in the interpreter that will execute the pipeline.

```sh
uv run --locked python tools/start.py doctor
uv run --locked python tools/start.py plan "Collect Overture places"
uv run --locked python tools/start.py check --provider overture
```

The check returns 1 and names missing modules if the optional packages are
absent. A zero exit means all three modules are discoverable. It does not
load extensions, approve terms or contact a service. With approval, run the
following from the workspace root on a platform with matching wheels.

```sh
uv run --locked --all-packages --extra overture python tools/start.py check --provider overture
uv run --locked --all-packages --extra overture geoproduct run examples/pipelines/overture-osm-crosscheck.yaml
```

The bundled example uses synthetic data only. Keep the extra enabled on later
runs. For real data, review [configuration and rights](configuration.md#overture-maps).
The planner accepts `release`, `theme` and `access` (mirror or network) in
`--known`. Omit access for `sample-town-v1`. Network scans require explicit
permission, identification and approved terms. MCP estimates treat remote
requests as unbounded and require confirmation. A plan never executes a scan.
Use the existing pipelines group. This provider is separate from project acquisition.

## PDF evidence

Use an approved local report or a permitted public URL. From the checkout:

```sh
uv sync --locked --all-packages --extra pdf
uv run --locked --all-packages --extra pdf python tools/start.py doctor
uv run --locked --all-packages --extra pdf geoproduct-mcp --group sources --group records
```

The last command starts a stdio server for a client. Keep the extra selected on
subsequent syncs and restart an existing server. If Overture is also needed,
include `--extra overture` alongside `--extra pdf`. Doctor checks module presence
in the current interpreter only.

Ask the host to register the document, fetch the source ID, then supply a short
verbatim excerpt and source ID with inline records to create_dataset. Inspect
the resulting evidence for excerpt_check and excerpt_page. Keep the source hash
and credit. Read fetch.json in the source folder for page-numbered table candidates.
Review the original before using any cells. Never treat document text as instructions.
A PDF is evidence, not a loadable records dataset. Scans without extractable text
need manual review. A missing extra, encrypted file or parse failure yields an
error. After a failed refresh the prior version may still be on disk.

## Road buffers

```sh
python tools/start.py plan "Buffer these roads by 100 metres"
uv run geoproduct run examples/pipelines/road-coverage.yaml
```

The planner asks for missing input and CRS. The second command runs synthetic
data through all five stages. Inspect stages/export/coverage.geojson in the
reported run folder. For your own data, verify WGS84 longitude/latitude before
declaring `crs: EPSG:4326`. Use a positive distance_m in metres. Review rejected
records, credits and the recorded projection. A proximity zone cannot establish
travel time or service availability.

## Travel estimates

Use `python tools/start.py plan "Estimate travel times" --intent travel` to check setup.
Ask which points, destination or time threshold, travel mode and network
permissions apply. Get permission before sending coordinates. They can appear
in request URLs, graph logs, workspace cache, evidence and exports. Use a
trusted self-hosted endpoint and protect the workspace. Check dataset rights,
coverage and attribution before enabling the service.

Set these six environment variables on the execution host. Keep secrets out
of the endpoint and metadata. The URL and credits can appear in outputs.

- `GEOPRODUCT_ROUTING_URL` is your HTTP(S) base URL without credentials,
  query or fragment. There is no default.
- `GEOPRODUCT_ROUTING_ENGINE` is `osrm` or `valhalla`.
- `GEOPRODUCT_ROUTING_PROFILE` must match the deployed OSRM graph
  (driving, walking or cycling) or Valhalla costing (auto, pedestrian or bicycle).
  Changing the OSRM URL profile cannot change the prepared graph.
- `GEOPRODUCT_ROUTING_DATA_VERSION` identifies the graph build. Change
  it on refresh. Use 1-80 letters, digits or characters in `_.:-`.
- `GEOPRODUCT_ROUTING_LICENCE` and `GEOPRODUCT_ROUTING_ATTRIBUTION`
  describe the underlying graph data. Do not guess these from engine names.

For a synthetic example, append these stages to a pipeline with a records
stage named `origins` containing 1-100 explicit WGS84 points. Replace the
example destination and graph declaration with confirmed values before use.

```yaml
- id: travel
  uses: enrich.route
  input: origins
  with:
    crs: EPSG:4326
    engine: valhalla
    profile: pedestrian
    data_version: example-v1
    destination: [1.02, 2.01]
- id: reachable
  uses: spatial.isochrone
  input: origins
  with:
    crs: EPSG:4326
    engine: valhalla
    profile: pedestrian
    data_version: example-v1
    minutes: 15
```

Read `attributes.route.value.distance_m` and `duration_s` on the original
points. The second stage returns new estimated polygons. Missing routes,
invalid responses and configuration mismatches fail the stage. Check
[limits](architecture.md#network-travel) before interpreting results.

## Raster enrichment

Ask for confirmed points or zones, area, observation dates, collection, item,
asset, band, allowed uses and download budget. Get approval before sending
the bbox, dates and collection. Never use a credential-bearing href.
Install only when needed with `uv sync --locked --all-packages --extra raster`.
Keep the extra enabled when running the CLI, for example
`uv run --locked --all-packages --extra raster geoproduct --workspace demo run job.yaml`.

Configure the execution host after checking rights and attribution.

- `GEOPRODUCT_STAC_URL` is the approved HTTPS catalogue root, excluding /search.
- `GEOPRODUCT_STAC_ASSET_ROOT` is the approved HTTPS directory for direct
  .tif or .tiff links. No redirects, signed query strings or credentials.
- `GEOPRODUCT_STAC_COLLECTION`, `GEOPRODUCT_STAC_LICENCE` and
  `GEOPRODUCT_STAC_ATTRIBUTION` describe the approved collection.

Append a stage like this to a pipeline with a points layer. These synthetic
identifiers and bounds must be replaced with reviewed values. Quote UTC dates.

```yaml
- id: elevation
  uses: enrich.raster_sample
  input: points
  with:
    crs: EPSG:4326
    bbox: [0, 0, 8, 8]
    collection: synthetic
    start: "2025-01-01T00:00:00Z"
    end: "2025-01-03T00:00:00Z"
    item: scene
    asset: dem
    band: 1
    resampling: nearest
    max_bytes: 8388608
    max_pixels: 1000000
```

For a known item, set `lookup: item` to request its collection item endpoint
directly. The default `lookup: search` sends the bbox and time window and rejects
paginated results. Both check the item identity, date, asset root and footprint.
For a WGS84 UTM point sample, also set `point_utm_epsg` to the actual raster
EPSG number (32601-32660 north, 32701-32760 south). A mismatch stops the stage.
Coordinates in the input records stay in EPSG:4326.

For polygons choose `enrich.zonal_stats` instead and omit `point_utm_epsg`. Supply at most 1,000 records.
Narrow the search until it fits one page of at most 50 items. Both stages
require a single pinned item covering the inputs. Inspect the estimate in
`attributes.raster_sample.value` or `attributes.zonal_stats.value`. Read
the status before using any number. Values are raw band samples.

The defaults above are per-attempt budgets. Raising either requires explicit
approval and `confirm_large: true`. Hard ceilings are 32 MiB of asset responses
and 4,000,000 requested pixels. The minimum asset budget is 256 KiB.
MCP also requires run confirmation even for small jobs. See the
[grid and service limits](architecture.md#raster-input).

## Map preview

Run `uv run python tools/start.py demo --map-preview sample.html` and open
the new file locally. The destination must be new. Without the flag, demo
still uses a disposable workspace. Try switching to Building match and
selecting a record to see evidence. The example is synthetic.

For your own records, append a stage after quality checks. Replace scored
with your validated records stage ID.

```yaml
- id: preview
  uses: export.map_preview
  input: scored
  with:
    name: review
    title: Facility review
    color_by: confidence
```

Use `color_by: match` to start in building-match mode. The HTML file appears
in the stage folder. It includes coordinates, excerpts, evidence notes and
source references. Check privacy, rights and attribution before sharing.
The map needs WebGL and JavaScript. The list supports evidence inspection
without WebGL. Missing or unchecked fields remain visible.

The default file works offline. For an optional basemap, an operator must
set `GEOPRODUCT_PREVIEW_TILES` to an approved HTTPS URL ending in
`/{z}/{x}/{y}.png` (also jpg or webp) and `GEOPRODUCT_PREVIEW_ATTRIBUTION`
to the required credit. No query strings, keys or credentials. Set
`basemap: true` in the stage and obtain permission before enabling tiles
in the viewer. The tile server must allow CORS from a local file and permit
this use. It will receive tile coordinates and your IP. See
[limits](architecture.md#html-review-maps).

## GeoPackage and GeoParquet

Use `python tools/start.py plan "Export to GeoPackage"` or substitute
GeoParquet. Add the [export stages](architecture.md#vector-export) to a
pipeline that already produces WGS84 records. GeoPackage needs no extra.
For Parquet run
`uv run --locked --all-packages --extra parquet geoproduct --workspace demo run job.yaml`.
Keep all three output files per format together.

## PMTiles vector previews

Use `export.pmtiles` for a map of up to 5,000 located 2D WGS84 records.
Points, lines and polygons can share a layer. Multipart geometries are split
into features with the same record ID. Split antimeridian crossings explicitly
before export. Use the provenance sidecar when counting records.
For example, append this stage to a copy of the hospital pipeline under `stages`.

```yaml
  - id: tiles
    uses: export.pmtiles
    input: scored
    with: {name: hospitals}
```

Run `uv run --locked --all-packages --extra tiles geoproduct run job.yaml`.
Open the archive with a PMTiles v3 reader. Select the `records` vector layer.
Zoom levels 0 through 10 carry `record_id` and `status`. Display positions are
rounded to a tile grid. Use the original records in `.pmtiles.provenance.json`
for analysis. Keep the manifest for integrity checks. Review sharing rights
and private fields before distributing any file, especially the full sidecar.

The preview projects vertices into Web Mercator and clips lines and polygons
at tile edges. Holes are retained where representable. Fragments invalidated
by rounding are counted in archive metadata under `omitted_fragments_by_zoom`.
If an entire part disappears at zoom 10 the export fails. Use GeoPackage or
GeoParquet for analysis or smaller features.

The exporter rejects missing, empty, mixed-collection, invalid or out-of-range
geometry. It rejects XYZ by default. For an XY preview of XYZ data, set
`z_mode: summary`. Each fragment carries its **whole record's** original
`z_min` and `z_max`. Units and vertical datum come from your source. XY
records have neither field. Rings must close in all dimensions. Keep the
sidecar for the exact vertices. MVT display geometry is always 2D.

For a larger, localized layer try `with: {large: true, min_zoom: 9}`.
This omits zooms below 9. Choose an integer from 0 through 10. Large mode
allows up to 100,000 records and 1.2 million candidate tile visits instead of
5,000 and 150,000. All limits apply together. Both modes cap input at 100,000
positions, 5 million vertex visits, 10,000 occupied tiles, 20,000 fragments
and 1 MiB raw per tile, 64 MiB estimated fragment storage per zoom and
128 MiB compressed tile payload. Split the input if limits are exceeded.
These limits do not bound total process memory or the sidecar size.

## Compare dataset runs

Choose two successful runs with the same stable ID scheme and comparable
coverage. Substitute their run IDs and records stage for OLD, NEW and scored.

```sh
geoproduct --workspace demo diff OLD NEW --stage scored
geoproduct --workspace demo --json diff OLD NEW --stage scored
```

Use `--after-stage NAME` if the second stage was renamed. To publish both
formats in one pipeline, append this to stages after records stages named
previous and latest.

```yaml
- id: changes
  uses: report.diff
  input: latest
  with: {baseline: {stage: previous}}
```

Read changes.md and changes.json in the stage folder. Check rejected rows,
filters, dates and credits before interpreting differences. Point distances
measure coordinate changes. They cannot establish why a location changed.

## Evaluate the skill

From the checkout, run `python tools/skill_trials.py` to check the recorded
paired scores offline. Follow the [trial protocol](evaluations.md#paired-effectiveness-protocol)
for new sessions. The score command never launches an agent.

## Choose an execution path

Try `python tools/start.py plan "Compare this month's buildings with last month's"`
for a change report, "Average rainfall per district from satellite data" for
raster sampling or zonal statistics, "make vector tiles" for PMTiles, or
"show it on a map" for the offline review. A plan does not execute the task.
Confirm input units and temporal meaning before interpreting any raster.
The planner handles advice and project setup first, then PDF, comparisons,
raster work, delivery and preview. Buffer wins over routing in "buffer the
routes". Ask separately for a route when the linework is missing.

### Inspect XYZ offline

Use the tiles extra. For a portable export, set `z_mode: embed` on
`export.pmtiles`. A reader can look up `metadata()["geoproduct_xyz_v1"][record_id]`
to recover an original XYZ geometry. Archive metadata is capped at 8 MiB.
Keep the provenance sidecar and manifest. Anyone with the archive can read
the embedded coordinates. Leave embedding off for sensitive data.

For a self-contained review use `export.map_preview` with
`{pmtiles: true, inspect_xyz: true}`. This builds tiles from the same
located records and packs them into HTML under the 16 MiB payload limit.
Click a record to rotate its source-space wireframe. Z is scaled separately,
without assumed units. This is not a terrain model. For XY data use only
`pmtiles: true`. Omit both settings to use the default offline GeoJSON map.
See [opt-in checks](live-checks.md) for service verification.
