<div align="center">

<img src="docs/assets/banner.svg" width="100%" alt="GeoProduct Engineer: an open-source toolkit for AI agents to research, build, check and deliver geographic datasets in which every location and value carries its evidence.">

**Build geographic datasets you can explain.**
<br>
Trace a location to its source, see why a building matched and review uncertain records before export.

[![Licence: Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-2f81f7)](LICENSE)
![Python 3.12 to 3.14](https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-3776AB?logo=python&logoColor=white)
![Status: pre-release](https://img.shields.io/badge/status-pre--release-d29922)

[**Quick start**](#quick-start) · [**Capabilities**](#what-it-can-do) · [**Agent setup**](#installation) · [**Examples**](#example-workflows) · [**Data rights**](#providers-and-data-licences) · [**Docs**](#documentation)

</div>

## Quick start

**[Build a project from one request](docs/project-builder.md)** with supplied
GeoJSON. Preview the terms, approve the plan and replay the result offline.

### Ask your AI assistant

Paste this into a coding assistant that can read GitHub and run local commands. Replace the example request with your own.

```text
Use https://github.com/Ppp2048/geoproduct-engineer-skill
to check my clinic GeoJSON for invalid coordinates and possible duplicates.
Keep the original file intact. Give me a list of records to review and explain why.

Read the Agent Skill and use only the tools this task needs. Ask before installing
packages, changing settings or sending data externally. Verify the result and
tell me what you could not confirm.
```

[Choose a client and check compatibility](docs/onboarding.md#compatibility-evidence) · [Check a local file](docs/onboarding.md#choose-only-what-you-need) · [Read the skill](skills/geoproduct-engineer/SKILL.md)

### Run the offline example

With Git and [uv](https://docs.astral.sh/uv/), run the following in a new directory.
The first setup can download Python and packages. The hospital example uses synthetic
data and needs no API key, AI model or live geographic service.

```sh
git clone https://github.com/Ppp2048/geoproduct-engineer-skill.git
cd geoproduct-engineer-skill
uv run --locked geoproduct run examples/pipelines/hospitals.yaml
```

<p align="center">
  <img src="docs/assets/quickstart.svg" width="100%" alt="Terminal: uv run geoproduct run examples/pipelines/hospitals.yaml. The run succeeds through ten stages: facilities, tidy, merged, buildings, matched, scored, validation, report, gate and geojson. The quality report's first line reads: Score 0.95.">
  <br>
  <sub>A replay of a real run of this example. Run IDs differ each time.</sub>
</p>

**Check the result.** Open the run folder printed in the terminal. Under
`stages/`, look in `geojson/` for five features and `report/` for the quality
report. The two entries for Sample General Hospital share a website. That
alone cannot establish that they occupy the same site, so both remain for review.

**Prefer a map?** Run the standalone demo from the same checkout and open
`sample.html` in a browser. It builds its own sample dataset.

```sh
uv run --locked python tools/start.py demo --map-preview sample.html
```

## Reading the evidence

A clinic can have a verified address and an uncertain building match. Inspect the
candidate footprints, supporting evidence and match reasons before publishing.
In Sample Town, two matches are exact, one is probable, one is ambiguous and
one has no candidate.

<p align="center">
  <img src="docs/assets/match-statuses.svg" width="100%" alt="The five building match statuses. exact: a footprint contains the point and a name, address or identifier agrees. probable: likely, but not confirmed. ambiguous: several footprints score alike, so none is chosen. approximate_point: a single footprint nearby, without supporting evidence. none: no candidate within reach.">
</p>

<details>
<summary><b>The exact rule behind each match status</b></summary>
<br>

| Status | When | Building named? |
|---|---|---|
| `exact` | A footprint contains the point, and a name, address or identifier agrees, or the point came from the footprint itself | Yes |
| `probable` | A footprint contains the point but nothing else confirms the link, or a single nearby footprint has supporting evidence | Yes, flagged as unconfirmed |
| `ambiguous` | The point is inside overlapping footprints, or two or more nearby candidates score within a margin of each other | No; every candidate is listed |
| `approximate_point` | A single footprint nearby, without supporting evidence | No; the point is kept as it is |
| `none` | No footprint within a distance that scales with the location's precision | No |

A record is never attached to the nearest building without evidence. [docs/architecture.md](docs/architecture.md#5-matching-and-resolution-rules) has the full rules.

</details>

<details>
<summary><b>See one record from the export</b> (abridged)</summary>
<br>

One of the two hospital records. It shares only a website with the other record, and every site of an organisation can share a website, so the two are not merged: they are linked by `organisation_id`, and each says why in `limitations`. Evidence IDs are shortened here.

```jsonc
{
  "name": "Sample General Hospital",
  "organisation_id": "org_f35d…",
  "attributes": {
    "beds":    { "value": 110, "basis": "fact", "evidence_ids": ["ev_7600…"] },
    "phone":   { "value": "+00 100 0001", "basis": "fact", "evidence_ids": ["ev_7600…"] },
    "website": { "value": "https://general-hospital.example.org", "basis": "fact", "evidence_ids": ["ev_7600…"] }
  },
  "location": { "kind": "centroid", "precision_m": 15.0, "evidence_ids": ["ev_7600…"] },
  "building_match": {
    "status": "exact",
    "building_ref": { "provider": "fixture", "id": "b-110" },
    "reasons": ["the position is inside the footprint",
                "name agrees with footprint 'Sample General Hospital' (1.00)"]
  },
  "confidence": {
    "level": "high", "score": 0.75,
    "reasons": ["one source describes it", "sources not evaluated", "exact building match",
                "location: centroid"]
  },
  "status": "resolved",
  "limitations": ["Possible duplicate of fixture:poi-02 (same website; name similarity 1.00; 11 m apart; not merged because they share only organisation-level details (website), which do not identify a site)."]
}
```

</details>

<details>
<summary><b>See the quality report</b> (excerpt)</summary>
<br>

**Score: 0.95** (clean records count 1, records with only warnings count 0.75, records with errors count 0).

| Metric | Value |
|---|---|
| Records | 5 |
| Evidence coverage of facts | 100% |
| Conflicting | 0% |
| Location kinds | approximate 2, centroid 2, entrance 1 |
| Building matches | ambiguous 1, exact 2, none 1, probable 1 |

| Severity | Check | Record | Message |
|---|---|---|---|
| warning | duplicates | `fixture:poi-02` | same name as fixture:poi-01 within 25 m |

The full report also gives the result of every check, and the licences and attribution of the sources.

</details>

The other examples are in [examples/](examples/README.md).

## How it fits together

```mermaid
flowchart LR
  U["You"] --> A["AI agent<br>(any LLM)"]
  S["Agent Skill<br>skills/geoproduct-engineer"] -.->|method| A
  A -->|MCP tool calls| M["MCP server<br>geoproduct-mcp"]
  A -.->|"web research with its own tools"| W["Websites, documents"]
  M --> C["Core library<br>geoproduct-core"]
  CLI["geoproduct CLI / Python"] --> C
  C --> E["Pipeline engine"]
  C --> P["Providers<br>Files · fixtures · OSM · Overture"]
  C --> J["Project acquisition<br>Policy · source snapshots · QA"]
  J --> D[("Validated project artifacts")]
  E --> R[("Workspace<br>sources · datasets · runs · cache")]
```

**Who does what.**
- The agent does the research: finding sources, reading them, rating their reliability.
- The server records what the agent supplies and checks it. For example, an evidence excerpt is checked against the fetched page text.
- The server never runs code the agent wrote. Pipelines are built only from registered stages.

<details>
<summary><b>Why the skill and the server are separate</b></summary>
<br>

- The skill is knowledge: how to plan the research, judge sources, match buildings, express uncertainty and report. It works with any agent that reads Agent Skills, and it stays useful as a method even with no server attached.
- The server is capability: tools that collect, compute, validate and export, usable by any MCP client, with or without the skill.
- The core library has no MCP or LLM dependency at all.

Keeping them apart means each can be installed, versioned and replaced on its own.

</details>

## What it can do

**11 workflows** in the Agent Skill · **29 tools** in the MCP server · **32 stages** in the pipeline engine

| Task | How it works |
|---|---|
| **Sources** | Register the sources the agent found, with ratings and a computed reliability score. Fetch them within limits: public addresses only, `robots.txt`, size and time caps. Keep their text so evidence excerpts can be checked. |
| **Collection** | Geocode and reverse geocode. Query OpenStreetMap features with structured tag filters (no raw Overpass QL) and building footprints. Import CSV, GeoJSON or JSON files. |
| **Overture Maps** | Read places, buildings, road and other transportation segments and division areas by bbox from a pinned GeoParquet release. Retain GERS IDs, reported confidence and theme credits. |
| **Preparation** | Normalise records. Merge records confirmed as one site (a shared site identifier or street address), keeping disagreeing values as conflicts; link sites of one organisation; mark look-alikes for review. Geocode records that have no location; public Nominatim is capped at 100 lookups per run. |
| **Building matching** | By containment and proximity, with name and address agreement. Every match states its status, method, score, reasons and candidates. |
| **Enrichment** | Count nearby features, find the polygons a record falls in, measure area, length and perimeter. |
| **Quality** | Per-record confidence with reasons. Dataset validation: coordinates, CRS, geometry, duplicates, area, outliers, evidence, conflicts and spatial rules. Quality gates. A Markdown and JSON quality report. |
| [**Project intake**](docs/onboarding.md#project-intake) | Describe the project, answer focused questions and save a versioned specification. Associate a source snapshot before acquisition. |
| [**Project acquisition**](docs/configuration.md#project-acquisition-with-overture) | Validate permitted sources and retain QA and provenance. Use a pinned Overture release or verified local mirror. Optional UTC filters select contributor updates. |
| [**PDF evidence**](docs/onboarding.md#pdf-evidence) | Check quotes against text on individual pages and flag candidate tables. [Join tables](docs/live-checks.md#reconstruct-table-pages), [restore faded grids](docs/live-checks.md#restore-a-scanned-grid) and [check WARN totals](docs/live-checks.md#check-the-california-warn-discrepancy). |
| **Review tools** | [Compare printed totals](docs/live-checks.md#compare-extracted-totals), [read a handwritten line](docs/live-checks.md#review-a-handwritten-line) or [inspect recent Austin traffic incidents](docs/live-checks.md#inspect-austin-incidents). [Check detours](docs/live-checks.md#review-a-candidate-detour), [compare OCR](docs/live-checks.md#compare-handwriting-readings) and [interpret unfamiliar grids](docs/live-checks.md#interpret-unfamiliar-grids). |
| **Spatial analysis** | Build [road buffers](docs/onboarding.md#road-buffers), estimate [travel times](docs/onboarding.md#travel-estimates) or sample a [raster band](docs/onboarding.md#raster-enrichment). |
| [**Change tracking**](docs/onboarding.md#compare-dataset-runs) | Compare stable IDs, point displacement, field edits and building matches. Missing records may reflect changes in coverage. |
| **Delivery** | Export GeoJSON or CSV, package [PMTiles vector previews](docs/onboarding.md#pmtiles-vector-previews) with optional [XYZ inspection](docs/onboarding.md#pmtiles-vector-previews), create an [offline review map](docs/onboarding.md#map-preview), or deliver [GeoPackage and GeoParquet](docs/onboarding.md#geopackage-and-geoparquet) with their provenance and manifests. |
| **Pipelines** | Declarative YAML or JSON specs, checked in one pass. Runs in the background, with progress and cancellation. Checkpoints per stage: a failed or cancelled run resumes where it stopped, even with corrected parameters. |

<details>
<summary><b>The MCP server: 29 tools, 3 prompts and read-only resources</b></summary>
<br>

| Area | Tools |
|---|---|
| Projects | `create_project_draft`, `answer_project_question`, `create_project`, `get_project`, `register_project_source`, `associate_source`, `acquire_source`, `get_acquisition_status` |
| Sources | `register_source`, `fetch_source_data` (optional PDF text, page matches and table candidates) |
| Geography | `geocode`, `reverse_geocode`, `geocode_records`, `search_osm_features`, `get_building_footprints` |
| Records | `create_dataset`, `normalize_records`, `deduplicate_entities`, `match_building_footprints`, `enrich_records`, `score_confidence` |
| Quality and export | `validate_dataset`, `generate_quality_report`, `export_geo_dataset` |
| Pipelines | `create_geo_pipeline`, `run_geo_pipeline`, `get_pipeline_status`, `get_pipeline_results`, `cancel_geo_pipeline` |

**Prompts:** `plan_geographic_project`, `plan_geographic_dataset` and `audit_dataset_quality`.<br>
**Resources:** a methodology guide, the stage registry, provider status, JSON Schemas, runs and datasets.

</details>

For guided intake and a pinned source, run `uv run geoproduct-mcp --group projects`.
[Project onboarding](docs/onboarding.md#project-intake) covers the single-user workspace,
draft lifetime, explicit approvals and status lookup. Acquisition produces a project
artifact. Import into the dataset pipeline remains separate.

Try [road coverage](examples/pipelines/road-coverage.yaml) offline with
`uv run geoproduct run examples/pipelines/road-coverage.yaml`. It builds a
100-metre corridor and tests a synthetic boundary. Derived shapes are estimates.
[Limits and evidence](docs/architecture.md#derived-geometry) explain the local
projection, required CRS and seam policy.

## Installation

### MCP server

The CLI runs independently. For direct tool access from an assistant, point your MCP client at the server in your clone.

<details open>
<summary><b>Claude Desktop, Cursor and other clients with an <code>mcpServers</code> block</b></summary>
<br>

```json
{
  "mcpServers": {
    "geoproduct": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/geoproduct-engineer-skill", "geoproduct-mcp"],
      "env": {
        "GEOPRODUCT_WORKSPACE": "/path/to/my-research/.geoproduct",
        "GEOPRODUCT_USER_AGENT": "my-research/0.1 (you@example.org)"
      }
    }
  }
}
```

</details>

<details>
<summary><b>Claude Code</b></summary>
<br>

```bash
claude mcp add geoproduct -e GEOPRODUCT_USER_AGENT="my-research/0.1 (you@example.org)" -e GEOPRODUCT_WORKSPACE=/path/to/my-research/.geoproduct -- uv run --directory /path/to/geoproduct-engineer-skill geoproduct-mcp
```

</details>

### Agent Skill

Copy the skill's folder, keeping its name, to where your agent looks for skills. For Claude Code, that is `~/.claude/skills/` for every project, or `.claude/skills/` inside one project:

```bash
cp -r skills/geoproduct-engineer ~/.claude/skills/
```

The skill is self-contained, and its two helper scripts need only the Python standard library. Without the server it still guides the method, and it says which steps it could not carry out.

### Configuration

Common workspace and provider settings are listed below. Keep personal contact details out of shared configuration.

| Variable | Purpose |
|---|---|
| `GEOPRODUCT_WORKSPACE` | Where sources, datasets, runs and the cache are kept. Use an absolute path for MCP clients. |
| `GEOPRODUCT_ALLOWED_DIRS` | Other folders the tools may read from and export to. Every other path is refused. |
| `GEOPRODUCT_USER_AGENT` | Identifies you to the public OpenStreetMap services. It is required for them; include a way to reach you. |
| `GEOPRODUCT_NOMINATIM_URL`, `GEOPRODUCT_OVERPASS_URL` | Use a self-hosted or other instance |

[docs/configuration.md](docs/configuration.md) lists every variable and option, the HTTP transport, what the server can reach and the workspace layout.

## Example workflows

### With an agent

Install the skill and the server, then ask in plain language:

> *Build a dataset of the libraries in this town, with opening hours where a source states them, matched to their buildings.*

The skill leads the agent through these steps:

```mermaid
flowchart LR
  P["Plan the dataset<br>and the area"] --> S["Find, rate and<br>register sources"]
  S --> C["Collect records<br>with evidence"]
  C --> R["Geocode, deduplicate,<br>match buildings"]
  R --> V["Validate<br>and report"]
  V --> E["Export"]
```

The agent asks for your confirmation before more than 25 requests to an external service.

<details>
<summary><b>The skill's 11 workflows</b></summary>
<br>

| Workflow | For |
|---|---|
| [Geographic research](skills/geoproduct-engineer/workflows/geographic-research.md) | Finding and locating every X in an area, end to end |
| [Source discovery](skills/geoproduct-engineer/workflows/source-discovery.md) | Which sources to use, and how far to trust them |
| [Dataset creation](skills/geoproduct-engineer/workflows/dataset-creation.md) | From research, files or map data to a clean dataset |
| [Entity resolution](skills/geoproduct-engineer/workflows/entity-resolution.md) | Duplicates, aliases and conflicting values |
| [Building matching](skills/geoproduct-engineer/workflows/building-matching.md) | Linking records to building footprints, saying how sure each link is |
| [Spatial analysis](skills/geoproduct-engineer/workflows/spatial-analysis.md) | Proximity, containment and measurement |
| [Infrastructure research](skills/geoproduct-engineer/workflows/infrastructure-research.md) | Networks and assets: transport, power, water, telecom and roads |
| [Map accuracy audit](skills/geoproduct-engineer/workflows/map-accuracy-audit.md) | Checking an existing map or dataset before it is published or relied on |
| [Quality assurance](skills/geoproduct-engineer/workflows/quality-assurance.md) | Deciding whether a dataset is good enough to deliver |
| [Pipeline construction](skills/geoproduct-engineer/workflows/pipeline-construction.md) | Writing and running a pipeline for work that is repeated, long or must be reproducible |
| [Map integration](skills/geoproduct-engineer/workflows/map-integration.md) | Adding new data to a map the user already has, without breaking it |

</details>

### With the CLI

The example pipelines run offline by default. The Overture example requires the optional extra.

| Pipeline | Shows |
|---|---|
| [`overture-osm-crosscheck.yaml`](examples/pipelines/overture-osm-crosscheck.yaml) | Compare synthetic Overture places with OSM-style fixture records, match buildings and export with evidence |
| [`hospitals.yaml`](examples/pipelines/hospitals.yaml) | A possible duplicate kept apart for review, building matches of every status, a quality gate |
| [`commercial-buildings.yaml`](examples/pipelines/commercial-buildings.yaml) | Several queries combined, footprints in place of points, floor area, district lookup, CSV and GeoJSON |
| [`transport.yaml`](examples/pipelines/transport.yaml) | Spatial rules: a stop far from any street is caught; a failing gate fixed by resuming with a new parameter |
| [`csv-enrich.yaml`](examples/pipelines/csv-enrich.yaml) | A user CSV geocoded, with a bad row rejected and an unknown address left unresolved, with the reason |

```bash
uv run geoproduct plan examples/pipelines/transport.yaml
uv run geoproduct run examples/pipelines/transport.yaml --param max_stop_distance_m=5   # fails at the gate
uv run geoproduct resume RUN_ID --param max_stop_distance_m=30                          # reruns only what changed
```

To use real data, override the `provider` and `area` parameters (for example `--param provider=overpass`) and set `GEOPRODUCT_USER_AGENT`.

## How the pipeline engine works

A pipeline is a YAML or JSON spec: a list of stages, each naming a registered stage type, its input and its options. Parameters let one spec serve many areas.

```yaml
apiVersion: geoproduct/v1
kind: Pipeline
name: clinics
params:
  area: {bbox: [0.0015, 0.0015, 0.0097, 0.0097]}
stages:
  - id: clinics
    uses: collect.features
    with: {provider: fixture, area: {param: area}, tags: {amenity: clinic}}
  - id: buildings
    uses: collect.buildings
    with: {provider: fixture, area: {param: area}}
  - id: matched
    uses: match.buildings
    input: clinics
    with: {buildings: {stage: buildings}}
  - id: export
    uses: export.geojson
    input: matched
    with: {name: clinics}
```

Stages are linked by `input` and `{stage: …}` references, which point only to earlier stages. They run one at a time, in the order written:

```mermaid
flowchart LR
  clinics["clinics<br>collect.features"] --> matched["matched<br>match.buildings"]
  buildings["buildings<br>collect.buildings"] -. footprints .-> matched
  matched --> export["export<br>export.geojson"]
```

- **Checking.** The whole spec is checked before anything runs: unknown stages (with suggestions), inputs, option types, and the kinds of data passed between stages. Every problem is listed at once.
- **Checkpoints.** Each stage's output is saved with a fingerprint of its type, version, options and inputs. Resuming skips every stage whose fingerprint still matches, so changing one option reruns only that stage and what follows it.
- **Failures.** Retry-safe stages retry rate limits, outages and timeouts with backoff, honouring `Retry-After`. Invalid records are set aside with reasons rather than failing the run, up to a limit. Ctrl+C, cancellation and crashes leave a resumable run.
- **Provenance.** A run records the spec, library versions, provider endpoints and data timestamps, and each stage's request count and cache hits. With the same provider data, a run gives the same output.

<details>
<summary><b>The 32 stages a pipeline can use</b></summary>
<br>

| Step | Stages |
|---|---|
| Collect | `collect.features`, `collect.buildings`, `collect.file`, `collect.records` |
| Prepare | `normalize.records`, `combine.records`, `resolve.deduplicate`, `geocode.records` |
| Match and enrich | `match.buildings`, `enrich.nearby`, `enrich.within`, `enrich.measure` |
| Raster enrichment | `enrich.raster_sample`, `enrich.zonal_stats` |
| Travel estimates | `enrich.route`, `spatial.isochrone` |
| Derived geometry | `spatial.buffer`, `spatial.intersect`, `spatial.difference`, `spatial.dissolve`, `spatial.coverage` |
| Check | `quality.confidence`, `validate.dataset`, `quality.gate`, `report.quality`, `report.diff` |
| Export | `export.geojson`, `export.csv`, `export.geopackage`, `export.geoparquet`, `export.pmtiles`, `export.map_preview` |

`uv run geoproduct stages` lists them, and `uv run geoproduct stage <name>` describes one with its options.

</details>

[docs/architecture.md](docs/architecture.md) covers the data contracts, matching rules, engine and server in detail.

## Providers and data licences

| Provider | Gives | Needs | Data licence |
|---|---|---|---|
| `fixture` | Geocoding, features and buildings over synthetic Sample Town | Nothing | CC0 (synthetic) |
| `nominatim` | Geocoding and reverse geocoding | `GEOPRODUCT_USER_AGENT` for the public instance | ODbL 1.0 |
| `overpass` | OpenStreetMap features and building footprints | `GEOPRODUCT_USER_AGENT` for the public instance | ODbL 1.0 |
| `overture` | Features and building footprints | [Optional extra and reviewed catalogue](docs/configuration.md#overture-maps) | Per theme |
| `stac` | Native cell samples and polygon statistics | [Raster extra and approved STAC service](docs/onboarding.md#raster-enrichment) | Operator-declared collection terms |
| `routing` | Network distance, travel time and Valhalla contours | [Approved self-hosted graph](docs/onboarding.md#travel-estimates) | Operator-declared |
| Files | Your own CSV, GeoJSON or JSON | An allowed folder | Whatever you state |
| Web sources | Evidence the agent finds and fetches | Public addresses only | Each source's own terms |

**The public OpenStreetMap services are shared and free.** The providers respect their policies:
- one request per second to Nominatim, and at most 100 geocodes per run;
- one Overpass query at a time;
- an identifying User-Agent, and caching.

For volume, point the providers at your own instance.

For network distance and travel time, [configure a self-hosted graph](docs/onboarding.md#travel-estimates).
OSRM and Valhalla support point-to-destination estimates. Travel-time polygons
require Valhalla. No public endpoint, live traffic guarantee or routing graph ships here.

> [!IMPORTANT]
> **Your datasets carry their sources' licences, not this project's.** Data from OpenStreetMap is under the ODbL, and publishing a dataset derived from it brings attribution and share-alike duties. Every export lists the licences and attribution of the sources it uses, so you can meet them. See [OpenStreetMap's copyright page](https://www.openstreetmap.org/copyright).

## Limitations

- **Pre-release.** Not on PyPI yet, and interfaces may change before 1.0.
- **Live services.**
  - Live Nominatim has been tested against the public service.
  - Live Overpass has been tested only against service-shaped mock responses; the opt-in live tests have not yet reached the public service.
  - Public instances are rate-limited and can be slow or unavailable.
- **Overture.** [Check the optional extra](docs/onboarding.md#overture-maps) before use. Sample Town is synthetic. Try the [offline demo](docs/configuration.md#overture-maps) or follow the [project guide](docs/configuration.md#project-acquisition-with-overture) for public scans, pinned local files and UTC update filters. Check rights for each release. Live requests may time out.
- **Raster.** One pinned COG band per stage. A live Sentinel-2 Collection 1 point sample and synthetic tests cover a limited set of grids. No mosaics, signed URLs or automatic scale conversion.
- **Providers.** Commercial providers and third-party provider plug-in loading remain open.
- **Exports.** GeoJSON and CSV, plus pipeline GeoPackage and GeoParquet (optional `uv sync --locked --all-packages --extra parquet`). Keep these bundles and PMTiles previews with their provenance and manifest files. See [vector export](docs/architecture.md#vector-export). The standalone HTML review map needs JavaScript and WebGL for full interaction.
- **Research.** [Optional PDF extraction](docs/onboarding.md#pdf-evidence) checks quotes on individual pages and flags simple table candidates. [Local review](docs/live-checks.md#local-pdf-review) offers English OCR and ruled tables. Scans without embedded text stay `not_checked`. The server does not search the web: the agent researches with its own tools, and the server records and checks what it supplies.
- **Single user.** The HTTP transport has no authentication, so it serves only loopback addresses. One workspace belongs to one user. The guard against running a run twice works within one process only.
- **Scale.** Datasets are held in memory, and a stage may output at most 100,000 records by default. That suits datasets of thousands to tens of thousands of records.
- **Testing.** Five [paired text trials](docs/evaluations.md#paired-effectiveness-protocol) scored 24/31 assertions without guidance and 31/31 with it. A [separate CLI trial](docs/evaluations.md#sample-town-terminal-comparison) scored 6/7 and 7/7. A blind repeat scored 6/7 in both arms. General effectiveness remains unproven.

## Documentation

| Document | Contents |
|---|---|
| [Onboarding](docs/onboarding.md) | Client setup, optional packages and hands-on examples |
| [Roadmap](docs/PROJECT_ROADMAP.md) · [Implementation status](docs/implementation/implementation-status.md) | Planned work, verified capabilities and remaining gaps |
| [docs/architecture.md](docs/architecture.md) | Components, data contracts, engine, matching rules, providers, MCP server, security, testing |
| [docs/configuration.md](docs/configuration.md) | Running the server, environment variables, client setup, skill installation |
| [docs/decisions.md](docs/decisions.md) | Build stages and the decisions taken, with reasons |
| [docs/research.md](docs/research.md) | The research behind the design: related projects, libraries, providers and licensing |
| [docs/releasing.md](docs/releasing.md) | Versioning and the release checklist |
| [docs/evaluations.md](docs/evaluations.md) | Six paired cases, reporting and grading rules, observed results and limits |
| [examples/](examples/README.md) | The example pipelines |
| [skills/geoproduct-engineer/](skills/geoproduct-engineer/SKILL.md) | The Agent Skill |
| [CHANGELOG.md](CHANGELOG.md) | Changes by version |

## Contributing

Contributions are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) explains the development setup, the checks a change must pass and the project's ground rules, such as never inventing data and tests that need no network. To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Licence

The code is licensed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE). Data you collect or produce with it is covered by its sources' licences, as described above.


