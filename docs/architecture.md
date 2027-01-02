# Architecture

## Optional Rust inspection slice

The optional `rust/geoproduct-engine` crate provides a PyO3 extension and an independent
Rust function for GeoJSON feature and position counts and WGS84 coordinate bounds. Python's
`geoproduct.geo.engine.inspect_geojson_rust` accepts a size-limited JSON string and returns a
typed summary, propagating invalid input as `ValueError`. Rust owns its parsed JSON and returns
small scalar results; this interface copies and parses text and is not an Arrow streaming path.
It checks coordinate structure and ranges, not polygon topology, source policy or provenance.
Existing Python/GEOS validation remains authoritative. After QA succeeds, acquisition uses
the Rust inspector when installed and compares its counts and bounds with a Python summary;
disagreement prevents publication. Without the extension the Python summary is used. New v3
artifact evidence records the selected path and summary, which reopening verifies without the
extension. Earlier v3 artifacts without this evidence remain supported. The recorded engine is
an operational declaration, not cryptographic proof that native code ran. Both paths traverse
the data, and no performance benefit is claimed. This synchronous inspection cannot interrupt
a native call; acquisition checks cancellation and deadlines before and after it.

Build with `cargo build --manifest-path rust/geoproduct-engine/Cargo.toml --offline` if
dependencies are cached; install the resulting library under Python's extension module name
`geoproduct_engine` using a suitable packaging workflow. On Windows for local development the
DLL may be copied as `geoproduct_engine.pyd` into a directory on `PYTHONPATH`. Run `cargo test`,
`cargo clippy` and `cargo fmt --check` with that manifest. The offline point benchmark in
`rust/geoproduct-engine/benchmark.py` requires the extension and compares summaries; its
Python allocation metric excludes native Rust allocations. Packaging wheels, Linux verification,
topological parity, streaming and end-to-end acceleration remain unverified.

## Offline project builder

The [builder](project-builder.md) composes intake, source registration, policy,
snapshot acquisition and validated reopening. A canonical plan digest binds
the exact supplied brief to user approval. Only the project coordinator writes
the output pair. Replay validates its external digest and compares regenerated
evidence while allocating fresh identities. Keep the full-input package private.
The builder MCP group is opt-in so existing tools retain their default surface.

## Project acquisition addition

The [Overture project connector](configuration.md#project-acquisition-with-overture)
shares the metered public scan worker, operator catalogue and provider throttle.
The project layer checks its own network policy, source snapshot, coverage and
usage first. It stores the normalized provider response with the v3 artifact,
selects whole features by the project's AOI rules, and uses the same evidence,
QA, operation locks and journaled publication as existing connectors. Replay
requires neither current operator settings nor an available public release.
The offline variant verifies a private copy against a project snapshot digest
inside the scan worker. Both variants can replay an explicit contributor update
window from captured metadata. This is independent of source coverage dates.

The project acquisition APIs include a built-in `local-geojson/1` connector for user-provided,
snapshot-pinned project files. The source registry supplies declared terms, coverage, CRS,
project-relative location and input digest. Policy checks precede file reading; validated WGS84
GeoJSON and its source, input digest and QA evidence use the existing acquisition operation and
journaled publication path. The synthetic connector remains available for deterministic tests.
This adapter makes no network calls and has cooperative cancellation; blocking filesystem and
geometry operations do not have hard deadlines. See
[`implementation-status.md`](implementation/implementation-status.md) for usage and limits.

Source records with temporal-coverage prose or structured coverage start/end dates require
review before acquisition. The current connectors do not establish a feature-level temporal
contract, so they do not interpret those dates as authorization or as a supported query. Artifact
reopening and migration recheck the same boundary. Existing artifacts tied to such dated source
snapshots may therefore require review rather than reopening under the current contract.

The opt-in `usgs-earthquake-feed/1` adapter uses the guarded fetcher for a registered USGS
summary feed. Policy and coverage checks run before network access; existing QA and journaled
publication remain authoritative. Pinned mode requires a pre-registered digest; explicit capture
mode records the exact response bytes and their hash in the single published artifact. Reopening
rechecks the bytes, decoded data, policy and QA. This does not make the feed itself immutable or
ensure the project AOI covers its contents. Unkeyed hashes do not authenticate provider data.

Captured USGS point feeds may opt into `aoi_selection: "within"` in source metadata. After
validating the complete input, the acquisition path retains unmodified points inside or on the
project bounding box, then validates the derived collection. The original feed remains in the
artifact. The derived collection intentionally omits source-level `bbox` and metadata, which
still describe the original feed; they remain available in the captured input. The transformation,
AOI and feature counts are recorded and replayed on reopening. An explicit derivatives request
and an unrestricted declared derivatives permission are required before network access.
WGS84 project and coverage boxes may cross the antimeridian by setting west greater than east.
Point selection and source-coverage checks handle both sides and the ±180° seam. QA checks each
component of explicitly split multipart geometries independently, without changing their coordinates.
By default an individual line or polygon whose planar bounds span the seam is rejected rather
than being implicitly reinterpreted or split; the explicit local-source option below is separate.
An offline project or one that prohibits external
services cannot use the network connector; `approval_required` still needs explicit network opt-in.
The project schema remains v1, but older releases reject wrapped v1 boxes; exchange such projects
only with consumers that support the expanded bounding-box semantics.

For project-local GeoJSON, source metadata may explicitly set
`antimeridian_mode: "shortest-path/v1"`. With an allowed derivatives declaration, simple 2D
LineString and Polygon features can be split at the seam after interpreting each edge as the
shorter longitude path in an unwrapped plane. This is not a geodesic interpretation. The exact
original bytes, input hash, transformation version and changed-feature count are stored and the
transformation is replayed on artifact reopening. Unsupported or ambiguous cases fail closed.
The mode rejects 180-degree edges, input seam vertices in a crossing geometry, multi-crossing
lines, complex splits, seam-crossing holes, 3D data, multipart inputs and bounding-box members.
It checks the unwrapped geometry and split using GEOS; it does not establish global spherical
topology. GEOS-version differences may prevent later replay. Input and output byte limits and
position/feature limits apply; local processing remains cooperatively cancellable.

`antimeridian_mode: "shortest-path/v2"` is a separate opt-in and retains v1 replay behavior.
It permits bounded multiple cuts, seam-crossing holes, 3D lines and coplanar 3D polygons. New
seam elevations are interpolated along original edges; ambiguous elevations and non-coplanar
3D polygons are rejected. GEOS checks planar split coverage and validity, not spherical topology.
The mode limits crossings, parts, per-feature positions and 3D interpolation work, and still
rejects 180-degree edges, input seam vertices in crossing geometries, multipart inputs and
bounding-box members. Exact source bytes, mode, transformation and policy remain replayable.

`antimeridian_mode: "shortest-path/v3"` adds MultiPoint, MultiLineString, MultiPolygon and
nested GeometryCollection inputs. Each atomic component follows v2's interpretation and is
validated; resulting multipart components are checked as a whole without merging or silently
dropping them. Position and 3D interpolation budgets are shared across components, with explicit
component and output-part limits. Provenance records changed feature and component counts, and
reopening replays the same version. V1 and v2 retain their separate behavior. This remains planar,
does not establish global spherical topology, and retains v2's ambiguity and bbox restrictions.

Status: approved in Stage A (2026-11-21). Updated as built through Stage G (2026-11-22): sections 2 and 4 to 8 describe what exists now. Parts marked *planned* arrive in later stages. The reasoning behind each choice is in [research.md](research.md); decisions are logged in [decisions.md](decisions.md).

## 1. Components and responsibilities

```mermaid
flowchart LR
  U["Developer or user"] --> A["AI agent<br>(any LLM)"]
  S["Agent Skill<br>skills/geoproduct-engineer"] -.->|methodology| A
  A -->|MCP tool calls| M["MCP server<br>geoproduct-mcp"]
  A -.->|"web research with the agent's own tools"| W["Websites, documents,<br>other MCP servers"]
  M --> C["Core library<br>geoproduct-core"]
  CLI["CLI / Python API"] --> C
  C --> E["Pipeline engine"]
  C --> P["Providers<br>Nominatim · Overpass · files · fixtures · Overture"]
  E --> R[("Workspace<br>sources · datasets · runs · cache")]
```

| Part | Does | Does not |
|---|---|---|
| **Agent** (LLM) | Understands the request, plans, finds sources, judges reliability, decides the next step, explains confidence | Run code of its own invention through the server |
| **Agent Skill** | Teaches the method: plan, evidence, tool choice, validation, reporting. Detects the server and falls back to methodology if it is missing. | Depend on one LLM vendor, or on the server being present |
| **MCP server** | Exposes structured tools, resources and prompts over the core. Validates input. Runs pipelines as background jobs. | Research on its own, or rate sources by itself; it records and computes what the agent supplies |
| **Core library** | Schemas, providers, geometry and matching logic, the pipeline engine, exports, reports | Import MCP, or call any LLM |

The core runs without MCP: you can use it from Python or the `geoproduct` CLI. The MCP server runs without the skill. The skill runs without the MCP server.

## 2. Repository layout

```
geoproduct-engineer-skill/
├── packages/
│   ├── geoproduct-core/            # distribution "geoproduct-core", import "geoproduct"
│   │   ├── src/geoproduct/
│   │   │   ├── schemas/            # pydantic v1 contracts and JSON Schema export
│   │   │   ├── engine/             # stage decorator and registry, spec checking, runner, run store, fingerprints
│   │   │   ├── stages/             # registered stages: collect, prepare, spatial, quality, output
│   │   │   ├── providers/          # protocol, registry, HTTP plumbing, fixture, OSM conversion, nominatim, overpass
│   │   │   ├── geo/                # shapes, metric measures (local projection), building matching
│   │   │   ├── resolve/            # name and address keys, similarity, deduplication
│   │   │   ├── fetch.py            # source fetching: public addresses only, robots.txt, limits, page text
│   │   │   └── cli.py              # the `geoproduct` command
│   │   └── tests/
│   └── geoproduct-mcp/             # distribution "geoproduct-mcp", console script "geoproduct-mcp"
│       ├── src/geoproduct_mcp/     # server.py (tools, resources, prompts), tools/, calls.py, store.py, jobs.py, guide.md
│       └── tests/
├── skills/
│   └── geoproduct-engineer/        # folder name must equal the skill name
│       ├── SKILL.md
│       ├── workflows/              # 11 workflow guides
│       ├── references/             # evidence, sources, matching, providers, pipeline spec, tool map
│       ├── scripts/                # standard-library helpers for use without the server
│       └── evals/                  # test cases for the skill (prompt, expected outcome, graders)
├── schemas/v1/                     # generated JSON Schemas (published contracts)
├── examples/                       # pipeline specs + fictional sample data
├── tests/
│   ├── skill/                      # the skill against the code: format, links, names, scripts
│   ├── e2e/                        # research to export, failure and recovery; offline
│   ├── live/                       # opt-in checks against the public OpenStreetMap services
│   └── release/                    # versions, licence copies, changelog and CI pins agree
├── docs/                           # research, architecture, decisions, configuration, releasing
├── pyproject.toml                  # uv workspace root (dev tools only)
├── uv.lock
├── .github/                        # CI (lint, test matrix, package build and check), Dependabot, issue forms
└── README.md, LICENSE, NOTICE, CHANGELOG.md, CONTRIBUTING.md, SECURITY.md, .env.example
```

The PRD suggested three separate packages (`core`, `schemas`, `providers`). They are merged into one installable core with subpackages, because none of them is useful without the others. Providers stay **pluggable**: the registry takes any `Provider`, and the `geoproduct.providers` entry-point group is reserved so a third-party package can add one later without touching the core (*planned*; nothing loads plug-ins yet).

**Dependencies.**

| Distribution | Dependencies |
|---|---|
| Core | `pydantic`, `shapely`, `rapidfuzz`, `pyyaml`, `numpy`, `httpx2` and `httpcore2` (decision 33). `pyproj` only when a stage needs a projected CRS (decision 20). |
| Core extras | `[gpkg]` adds `pyogrio`; `[overture]` adds DuckDB with packaged spatial and httpfs extensions and fsspec for metered reads |
| MCP server | `geoproduct-core` (same version) and `mcp>=2.3,<3` |

Python ≥ 3.12. CI runs on 3.12, 3.13 and 3.14, on Linux, Windows and macOS.

## 3. Data contracts (`geoproduct/v1`)

Every contract is a pydantic model with `schema_version: "geoproduct/v1"`, and is exported to `schemas/v1/*.schema.json` (JSON Schema 2020-12, which MCP output schemas also use). A breaking change gets a new version folder; old readers keep working.

| Contract | Key fields |
|---|---|
| **Source** | `id`, `type` (one of `official_government`, `official_organisation`, `osm`, `open_data_portal`, `public_api`, `commercial_api`, `document`, `user_file`, `other`), `url_or_ref`, `licence`, `retrieved_at`, `content_sha256`, `evaluation` (authority, accuracy, freshness, coverage, licensing, geographic precision, verifiability: each 0–3 with a rationale), `evaluation_score` (weighted, computed) |
| **Evidence** | `id`, `source_id`, `supports` (field names), `excerpt`, `excerpt_check` (`verified` / `not_found` / `not_checked`), `retrieved_at`, `last_verified` |
| **Record** | `id`, `name`, `aliases`, `category`, `attributes` (value plus `basis` (`fact` / `estimate` / `inference`) and `evidence_ids`), `geometry` (GeoJSON, WGS 84), `location` (`kind`: `building_footprint` / `address_point` / `entrance` / `centroid` / `approximate` / `unknown`; `precision_m`), `building_match`, `confidence`, `status` (`resolved` / `unresolved` / `conflicting` / `rejected`), `limitations` |
| **BuildingMatch** | `status` (`exact` / `probable` / `ambiguous` / `approximate_point` / `none`), `building_ref` (provider, id), `method`, `score`, `reasons[]`, `candidates[]` (ref, distance, contains, name similarity, score) |
| **Confidence** | `level` (`high` / `medium` / `low` / `unresolved`), `score` 0–1, `reasons[]`. Derived from independent sources, source scores, agreement, location precision and match status. |
| **Dataset** | `id`, `records` or a stored file, `crs` (always EPSG:4326 on export), `provenance` (sources, stages, run id), `licences[]`, `attribution` |
| **PipelineSpec / RunRecord / StageManifest** | See section 4 |
| **GeoError** | `code`, `message`, `stage`, `retryable`, `details`, `hint`. Used for every tool and stage error. |

Facts, estimates, inferences and unresolved records are separated at field level (`basis`) and at record level (`status`). The model has no way to state a coordinate or building link without a source or method.

## 4. Pipeline engine

**Spec.** YAML or JSON, validated before anything runs. There is no templating and no code; references are explicit objects.

```yaml
apiVersion: geoproduct/v1
kind: Pipeline
name: hospitals-to-buildings
params:
  provider: fixture
  area: {bbox: [0.0015, 0.0015, 0.0097, 0.0097]}
stages:
  - id: collect
    uses: collect.features            # a registered stage name
    with: {provider: {param: provider}, area: {param: area}, tags: {amenity: hospital}}
  - id: normalize
    uses: normalize.records
    input: collect
  - id: dedupe
    uses: resolve.deduplicate
    input: normalize
    with: {name_threshold: 0.88, max_distance_m: 150}
  - id: footprints
    uses: collect.buildings
    with: {provider: {param: provider}, area: {param: area}}
  - id: match
    uses: match.buildings
    input: dedupe
    with: {buildings: {stage: footprints}, max_distance_m: 30}
  - id: scored
    uses: quality.confidence
    input: match
  - id: check
    uses: validate.dataset
    input: scored
    with: {checks: [coordinates, geometry, duplicates, within_area], area: {param: area}}
  - id: gate
    uses: quality.gate
    input: check
    with: {min_score: 0.7, max_unresolved_share: 0.2}
  - id: export
    uses: export.geojson
    input: scored
```

The runnable examples are in `examples/pipelines/`.

**Registry.** Each stage is a plain function registered with the `@stage` decorator, which declares:
- a name and a version;
- a typed parameter model, an input kind and an output kind (`records`, `buildings`, `report` or `files`);
- the kinds it accepts through `{stage: ...}` references;
- whether it is `retry_safe`.

The function receives `(ctx, input, params)` and returns a `StageResult` with the output, rejects and notes. Specs can only name registered stages. When a pipeline is checked, every problem is reported in one pass: unknown stages (with suggestions), wrong input counts or kinds, invalid parameters and wrong reference kinds. References can only point to earlier stages, so cycles cannot occur. The MCP server adds an estimate of external requests per stage, used for confirmation (section 7).

**Stages.**

| Group | Built | Planned |
|---|---|---|
| Collect | `collect.records` (agent-supplied), `collect.file` (CSV, GeoJSON, JSON), `collect.features`, `collect.buildings` (any provider with that capability) | GeoPackage in `collect.file` (extra) |
| Prepare | `combine.records`, `normalize.records`, `resolve.deduplicate`, `geocode.records` | |
| Match and enrich | `match.buildings`, `enrich.nearby`, `enrich.within`, `enrich.measure` (area, length, perimeter) | Network distance |
| Derived geometry | `spatial.buffer`, `spatial.intersect`, `spatial.difference`, `spatial.dissolve`, `spatial.coverage` | Grouped dissolve |
| Raster enrichment | `enrich.raster_sample`, `enrich.zonal_stats` | One selected COG, offline verification |
| Network travel | `enrich.route`, `spatial.isochrone` | Live engine validation |
| Quality | `quality.confidence` (per record), `validate.dataset` (dataset score and findings), `quality.gate` | |
| Output | `export.geojson` (with a dataset manifest), `export.csv`, `export.geopackage`, `export.geoparquet`, `export.pmtiles`, `export.map_preview`, `report.quality`, `report.diff` (Markdown and JSON) | `export.json` |

Source evaluation needs no stage: the agent's ratings travel on each `Source`, and the score is derived from them (decision 15). The `register_source` tool records them.

**Discovery and parsing.** The PRD's "discovery" stage is the agent's work; the engine records its results as Sources. Parsing covers structured formats only. The agent turns web pages into records, and their evidence can be checked.

**Run store** (workspace, default `./.geoproduct`, set with `GEOPRODUCT_WORKSPACE`):

```
runs/<run_id>/run.json       # status, per-stage state and counts, errors, library versions
runs/<run_id>/spec.json      # the spec as run (parameters changed on resume are saved here)
runs/<run_id>/events.jsonl   # append-only execution log; a torn line is skipped (decision 78)
runs/<run_id>/cancel         # present while a cancellation is pending
runs/<run_id>/stages/<stage_id>/
    manifest.json            # fingerprint, parameters, output hashes, counts, providers used
    rejects.jsonl            # items the stage could not use, with reasons
    records.geojson + provenance.json    # records: open in any GIS tool
    buildings.geojson + provenance.json  # building footprints
    report.json                          # quality report
    files.json + the exported files      # exports
sources/<source_id>/         # registered sources; fetched content, its text and fetch.json
datasets/<dataset_id>/       # datasets made by MCP tools outside a pipeline
cache/http/<provider>/       # cached provider responses
```

**Behaviour.**

| Concern | How it works |
|---|---|
| Ordering | Stages form a DAG through `input` and `{stage: ...}` references. Because references only point backwards, the order of the spec is already a valid topological order. Stages run one at a time in that order, which keeps public APIs polite. |
| Checkpoints and resume | Each stage manifest stores a fingerprint: the hash of the stage name and version, its parameters and its inputs' fingerprints. A resumed run skips a stage whose fingerprint and output hash still match. Changing a parameter re-runs only that stage and what follows it. |
| Retries | Only for `retry_safe` stages and requests. Exponential backoff with jitter, honouring `Retry-After`, with a maximum number of attempts. |
| Partial failure | A bad record goes to `rejects.jsonl` with a reason. The stage fails only above `max_reject_share`, and earlier outputs are kept. |
| Cancellation | A cancel flag (in-process event, or a marker file written by another process) that stages check between items with `ctx.check()`. Ctrl+C is recorded the same way. Status becomes `cancelled`, and the run can be resumed later. |
| Quality gates | `quality.gate` fails the run with `quality_gate_failed`, listing the violated thresholds. Nothing after the gate runs, so place `report.quality` before the gate to keep a readable report. |
| Limits | Per-stage `timeout_s`, checked cooperatively; maximum records a stage may output (`Limits.max_records`); file size and row limits in `collect.file`; provider batch limits (`policy_refused`); a 30-second timeout (longer for Overpass queries), a 10-second limit on connecting, and a 50 MB cap on every provider response. |
| Unexpected errors | An error outside any stage, such as a disk error while saving the run record, marks the run failed with a structured error instead of leaving it `running`; it can be resumed (decision 60). |
| Observability | `run.json` status (`pending` / `running` / `succeeded` / `failed` / `cancelled`), current stage, progress counts, an event log and a run report. |
| Reproducibility | A run records the spec, library versions, and each stage's provider endpoints and data timestamps. Source and evidence ids are derived from their content. With the same provider data, a run gives identical outputs. Stage manifests also record each provider's request count and cache hits. |

## 5. Matching and resolution rules

**Entity resolution** (`resolve.deduplicate`):
1. **Normalise names and addresses:** case, accents, punctuation, legal suffixes, common abbreviations, plus configurable alias lists.
2. **Block** candidate pairs by spatial grid cell and name token, to avoid comparing every pair.
3. **Score each pair** with RapidFuzz token similarity, distance and shared identifiers. Each identifier value is **site-level** (it names one physical establishment: the keys in `site_keys`, GERS by default, register codes added per dataset), **organisation-level** (shared by an organisation's sites: `organisation_keys`, default website, phone, email, brand:wikidata, operator:wikidata) or of **unknown meaning**. A `wikidata` item is classified item by item: site-level if listed in `wikidata_sites`, organisation-level if listed in `wikidata_organisations` or given by any record as its brand or operator, unknown otherwise. A site-level or unknown value found on records shown to be distinct sites (farther apart than the distance threshold, at different addresses, or with different site identifiers) is treated as organisation-level. Fields with several values are split and compared value by value. Phone numbers match only when every digit does, after dropping extensions; an international against a national form is unclear and neither confirms nor contradicts.
4. **Decide each pair:** a duplicate only when site-level evidence (a shared site identifier, or a similar name at an agreeing street address with a house number) confirms it, the names fit, the two are within the distance threshold, and no site-level identifier, Wikidata item of unknown meaning or address differs. Organisation-level evidence never merges on its own, and a differing organisation-level value never blocks a merge: it is kept as a second value or a conflict. A shared Wikidata item of unknown meaning links records like organisation-level evidence. A look-alike that does not merge is a possible duplicate: both records stay, each marked in its `limitations` with the reason.
5. **Group** so that every pair in a group is a duplicate, strongest link first; records are never chained together through a third.

The output is merged groups with reasons. Conflicting attributes are kept side by side and the record is marked `conflicting`, never silently overwritten. Records with similar names that share an organisation-level identifier stay as several records linked by `organisation_id`, near or far.

**Building matching** (`match.buildings`), in this order:
1. **Containment:** a footprint contains the point. This alone is `probable`. It becomes `exact` only when a name, address or identifier agrees, or when the point comes from the footprint itself.
2. **Proximity:** only within a distance that scales with the location's precision. A single candidate with supporting evidence is `probable`; without evidence it is `approximate_point`.
3. **Ambiguity:** when two or more candidates fall within a score margin, the result is `ambiguous`, with all candidates listed.
4. **Never** attach a record to the nearest building without evidence. With no candidate, the result is `none`.

Every decision returns `reasons` and `candidates`, so the agent and the user can audit it.

**Confidence** (`quality.confidence`, decision 22). Each record gets a score from 0 to 1, the sum of four parts, each with a reason:

| Part | Weight | Full marks when |
|---|---|---|
| Evidence | 0.35 | Two or more independent sources describe the record. One gives 0.2. A geocoder or footprint that only placed the record counts under location, not here. |
| Source quality | 0.2 | The best cited source has a high evaluation score. Unevaluated sources give 0.1. |
| Location | 0.3 | The location is a footprint or an entrance. Other kinds count for less: address point 0.85, centroid 0.6, approximate 0.35, unknown 0.25. An exact building match raises the location to 1, a probable one to 0.85. A footprint assigned from a probable match also counts 0.85 (decision 54). A precision worse than 100 m halves it. |
| Consistency | 0.15 | No conflicts, and every fact has evidence. With conflicts this part is 0; with unsupported facts it is 0.05. |

The levels are: high ≥ 0.75, medium ≥ 0.5, low ≥ 0.25. A record without geometry is `unresolved` whatever its score.

## 6. Providers

- **Protocol.** A `Provider` declares:
  - its capabilities: `geocode`, `reverse_geocode`, `features`, `buildings` (points of interest such as Overture places come through `features`);
  - attribution and licence;
  - a usage policy: rate, concurrency, whether bulk use is allowed, largest batch, whether a User-Agent is required, terms URL;
  - whether it uses the network, the environment variables it reads (`settings` for ordinary ones, `credentials` for secrets, names only), and whether it is `configured`, with a note saying what is missing.

  Errors are typed: `rate_limited`, `provider_unavailable`, `provider_error`, `timeout`, `too_large`, `auth_missing`, `policy_refused`, `capability_unsupported`. Providers are synchronous; the engine calls them from worker threads. A provider that is not configured fails with `auth_missing` before any request.
- **Shared plumbing** (`providers/http.py`). Each live provider gets an `httpx2` client with:
  - a throttle that spaces requests 5% wider than the policy's rate and limits concurrency, across all threads of the process (decision 41);
  - an on-disk cache in `cache/http/<provider>/`, keyed by a SHA-256 of the request, kept for `GEOPRODUCT_CACHE_TTL_HOURS` (default 7 days);
  - a 30-second timeout (longer for Overpass queries), a 10-second limit on connecting (decision 61), and a 50 MB cap per response;
  - at most two short retries on 429, 5xx and timeouts, waiting no more than 10 seconds. A longer `Retry-After` is passed to the engine as `retry_after_s`, so the engine backs off instead of a thread sleeping;
  - the User-Agent from `GEOPRODUCT_USER_AGENT`, followed by `geoproduct-core/<version>`.
- **Built in.**
  - `fixture`: offline and deterministic, over the fictional Sample Town.
  - `nominatim`: forward and reverse geocoding. On the public instance: 1 request per second, one at a time, at most 100 geocodes per run (decision 35), and a User-Agent required. A self-hosted instance (`GEOPRODUCT_NOMINATIM_URL`) can go faster (`GEOPRODUCT_NOMINATIM_RATE`) and has no batch cap. Candidates carry no score, because Nominatim's `importance` is not a match score, so two or more candidates leave a record unresolved (decision 34). The location kind follows the result: `address_point` with a house number, `centroid` for a precise place, otherwise `approximate`; the precision is half the result's bounding-box diagonal.
  - `overpass`: features and building footprints. Structured tag filters are compiled to Overpass QL; raw QL is never accepted. Areas are a bbox (split at the antimeridian), a radius or a polygon; a polygon with more than 1,000 points is queried by its bbox and filtered locally. One query at a time. A response that reports a server-side error or timeout in its `remark` is refused rather than used as a partial answer (decision 36). One result more than the limit is requested, to detect truncation.
  - OpenStreetMap conversion (`providers/osm.py`): elements become records (`osm:node/…`, `osm:way/…`, `osm:relation/…`) or footprints (provider `osm`, decision 37). Ways and multipolygon relations become polygons; tags are kept as facts; licence ODbL-1.0, attribution "© OpenStreetMap contributors".
  - Local files are not a provider: `collect.file` and `create_dataset` read them.
  - `overture` uses a pinned release and WGS84 bbox. See [configuration](configuration.md#overture-maps).
- **Configuration.** Environment variables only; see [configuration.md](configuration.md). Endpoint URLs may not carry credentials, queries or fragments, and the public instances are recognised by host (decision 40). No built-in provider needs a secret.

## 7. MCP server

**Transports.** stdio by default (`geoproduct-mcp`), or Streamable HTTP with `--http` on a loopback address only, `127.0.0.1` by default, because the server has no authentication (decision 42). Whatever loopback address it serves, a request whose `Host` or `Origin` header names another address is refused, which blocks DNS rebinding (decision 75). The SDK negotiates protocol versions from 2024-11-05 to 2026-07-28. All state lives in the workspace behind server-issued ids (`source_id`, `dataset_id`, `run_id`), so no MCP session state is needed. Large data never travels through the model's context: tools take and return handles plus small previews.

**Tools.** The PRD proposed 25; overlapping ones are merged into 20 (decision 38). Stage F added `geocode_records` (decision 55), bringing the original groups to 21. The projects group adds eight for 29 total.

| Group | Tool | Notes |
|---|---|---|
| Projects | `create_project_draft`, `answer_project_question`, `create_project`, `get_project` | Resolve assumptions and confirm the draft revision before creation. |
| | `register_project_source`, `associate_source`, `acquire_source`, `get_acquisition_status` | Pin a source snapshot. Acquisition requires policy checks and explicit confirmation for network use. |
| Sources | `register_source` | Records a source the agent found, with the agent's ratings, and computes its score. Registering the same URL again updates it in place. Replaces `research_sources`, because the server does not research. |
| | `fetch_source_data` | Fetches a registered URL or file within limits (public addresses only, `robots.txt`, content types, size and time). Stores the content, its SHA-256 and its text, so evidence excerpts can be checked. |
| Geography | `geocode` | Forward geocoding: candidates with location kind and precision, plus attribution. Also covers `search_places`. |
| | `reverse_geocode` | |
| | `geocode_records` | Runs `geocode.records` on a dataset: only records without a location, one request each, each location citing the geocoder. More than 25 requests to an online provider need `confirm: true` (decision 55). |
| | `search_osm_features` | Structured tags and an area; no raw Overpass QL. Returns a dataset. |
| | `get_building_footprints` | Returns a dataset of footprints. |
| Records | `create_dataset` | Exactly one of: inline records (with sources and evidence; excerpts are checked against fetched text), a file, a fetched source in CSV, JSON or GeoJSON, or two or more records datasets to combine (`dataset_ids`, decision 49). Invalid rows are rejected with reasons. |
| | `normalize_records` | |
| | `deduplicate_entities` | |
| | `match_building_footprints` | |
| | `enrich_records` | `nearby`, `within` or `measure` (area of polygons; length of lines, or perimeter of polygons) |
| | `score_confidence` | Per-record confidence with reasons (`quality.confidence`) |
| Quality | `validate_dataset` | Built-in checks, plus spatial rules against a reference dataset. Merges three proposed validation tools. |
| | `generate_quality_report` | Markdown and JSON, with the quality score |
| | `export_geo_dataset` | GeoJSON or CSV, with a manifest. Optionally copied to an allowed folder; never replaces a different file without `overwrite: true`. |
| Pipelines | `create_geo_pipeline` | Checks a spec and records a pending run, with its plan, an estimate of external requests and warnings (for example, a provider that is not configured). The same spec checked again returns the same pending run (decision 74). |
| | `run_geo_pipeline` | Starts a pending run, resumes a failed or cancelled one (with changed parameters if given), or creates and starts a new one. Runs in the background and returns `run_id`. Replaces `resume_geo_pipeline` (decision 39). Given a spec, it checks the providers before recording a run, and reuses a pending run of the same spec that never started (decision 74). |
| | `get_pipeline_status` | |
| | `get_pipeline_results` | Each finished stage's output as a dataset handle, with a preview read from the start of the output only (decision 79) |
| | `cancel_geo_pipeline` | |

- **Datasets.** Each tool that produces data returns a `dataset_id` (`ds_…`), item and reject counts, a preview of up to five items and the attribution. A pipeline stage's output is addressed as `<run_id>/<stage_id>` and read in place. Tools check the kind (`records`, `buildings`, `report`, `files`) and explain mismatches. A tool that fails leaves no dataset behind.
- **Outputs.** Every tool has an output schema; the result is a typed model as structured content, plus a one-line text summary.
- **Errors.** An error result (`isError`) carries `structuredContent.error` in the `GeoError` shape and the text `code: message`. Validation problems are listed without echoing the input values.
- **Annotations.** Every tool sets the read-only and open-world hints; tools that write are marked not destructive, and `cancel_geo_pipeline` idempotent.
- **Progress and cancellation.** Blocking work runs in a worker thread. Progress is forwarded to the client at most twice a second. A cancelled request sets the work's cancel flag, which stages check between items; a provider request already in flight finishes or times out first. The worker thread is abandoned, not stopped, so tools check the flag again just before storing anything: a cancelled call keeps nothing (decision 77).
- **Confirmation.** `run_geo_pipeline` estimates external requests: one per `collect.features` or `collect.buildings` stage, and the provider's largest batch for `geocode.records` (100 on public Nominatim) and each routing stage (100 origins). A stage whose provider sets no limit is counted as unbounded. For any STAC stage, above 25 requests, or with anything unbounded, the call needs `confirm: true`; otherwise it fails with `confirmation_required`, and the run stays pending with its id and the estimate in the error (decision 43). `geocode_records` applies the same threshold to the records it would look up (decision 55).
- **Background runs.** Pipelines run on daemon threads in the server process. If the server stops, the run still says `running` but `get_pipeline_status` reports `active: false`; resume it with `run_geo_pipeline`.

**Resources.**

| URI | Contents |
|---|---|
| `geoproduct://guide` | A short methodology for clients without the skill |
| `geoproduct://stages` | The registry, with parameter schemas |
| `geoproduct://providers` | Provider status, usage policies and attribution |
| `geoproduct://schemas/v1/{name}` | The published JSON Schemas |
| `geoproduct://runs/{run_id}` | A run record and its event log |
| `geoproduct://datasets/{dataset_id}` | A dataset's description and files |

**Prompts.** The default server includes `plan_geographic_dataset`, `audit_dataset_quality` and `plan_geographic_project`. A scoped server omits the first two and offers project planning only when projects are enabled.

## 8. Agent Skill

The skill teaches an agent to research, build and check geographic datasets: how to reason about a request and when to call which tool, not a list of tools. It follows the Agent Skills specification and uses progressive disclosure: only the name and description are always loaded, `SKILL.md` when the skill activates, and workflows and references when a step needs them.

- **`SKILL.md`** (about 170 lines; about 3,900 tokens at four characters a token, under the 5,000 the specification recommends):
  - ground rules: never invent coordinates, URLs, building links or attributes; keep facts, estimates and inferences apart; report what is uncertain;
  - step 0, the execution mode: **MCP** (the `geoproduct-mcp` tools are present), **CLI** (the `geoproduct` command is installed), or **method only**. Without tools the skill still gives the method, and says which steps it could not run and what the user would need;
  - an eight-step loop: understand, plan (direct tool calls or a pipeline), choose sources, collect with evidence, resolve, locate and match buildings, validate, deliver;
  - tool use: reading structured results, an error-code table with the right response to each, avoiding needless calls, and asking before large or unbounded jobs;
  - an answer template, and index tables pointing at the workflows and references.
- **`workflows/`**: the 11 PRD workflows. Each is a numbered procedure with tool calls, pitfalls, and what to do without the server:
  - geographic research and source discovery;
  - dataset creation and entity resolution;
  - building matching and map accuracy audits;
  - infrastructure research and spatial analysis;
  - existing-map integration;
  - quality assurance and pipeline construction.
- **`references/`**:
  - `mcp-tools.md`: every tool, resource, prompt and CLI equivalent, with their parameters;
  - `pipeline-spec.md`: the spec format, the stage catalogue and patterns;
  - `evidence-and-confidence.md`: records, evidence, location kinds and the confidence score;
  - `source-evaluation.md`: the seven ratings, weights and tiers;
  - `matching-rules.md`: deduplication, geocoding and building-matching decisions;
  - `providers-and-licensing.md`: providers, usage policies and licence duties.
- **`scripts/`**, standard library only, JSON on stdout, exit codes 0, 1 and 2:
  - `check_dataset.py` checks a GeoJSON or CSV file. It looks for out-of-range or projected coordinates, points at 0, 0, swapped coordinates, points outside the area, duplicate ids and positions, open or short rings, low precision, facts without evidence, and a `crs` member;
  - `score_source.py` computes a source's score and tier with the server's weights.
- **`evals/`**: six paired cases in the plugin evaluation layout, each with a prompt, an expected outcome and graders. They cover:
  - an offline CLI run on Sample Town;
  - a plan made without tools;
  - an audit of a CSV with known errors;
  - synthetic Overture release, PDF evidence and buffer reviews.

  [evaluations.md](evaluations.md) says how to run them by hand: run agents return reports as text, the orchestrator saves them and records who produced and saved each file, and a refused action is reported, never worked around.
- **Checked by tests** (`tests/skill/`):
  - the frontmatter rules of the specification, the size of `SKILL.md`, links, and no place- or project-specific names;
  - every tool, prompt, parameter, stage, check and error code the skill names exists in the code;
  - the YAML examples compile into plans;
  - the scripts agree with the server and find the errors they claim to.

## 9. Security

- **No code execution.** The server never runs code the model writes. Only registered stages run, and specs have no field that can carry code.
- **Validated input.** Pipeline specs and tool inputs are validated against their schemas before use. Contracts reject unknown fields.
- **File access.** Restricted to the workspace and the configured allowed folders. Path traversal and links pointing outside are rejected. Writes are atomic. On Windows, a read or replacement that meets a file another thread has open retries for up to 2 seconds (decision 59).
- **Network.** Only the configured provider endpoints and `fetch_source_data`. Fetching accepts `http` and `https` only, connects only to public addresses (checked after DNS resolution, on every redirect; an IPv6 address that carries an IPv4 one, such as a NAT64 address, is checked as that IPv4 address, decision 76), honours `robots.txt`, and has an allowlist of content types, a size cap and timeouts. Provider error answers are read only as far as their excerpt needs.
- **Transport.** HTTP is served on the loopback interface only, with DNS-rebinding protection for the address served (decision 75); remote serving needs authentication first.
- **Confirmation.** Pipelines with many or unbounded external requests need `confirm: true`. No tool deletes data; exports never replace a different file without `overwrite: true`.
- **Secrets.** Read only from the environment and never written to results, logs or disk. Endpoint URLs that could carry credentials are refused, and configuration errors never repeat the value.

## 10. Testing

| Layer | What it covers |
|---|---|
| Unit | Coordinates, CRS, geometry, normalisation, similarity, clustering, matching, confidence, stage contracts, errors, HTTP throttle, cache and retries, Overpass query building, OSM conversion, address checks for fetching |
| Integration | Providers against service-shaped responses from a mock transport (no network); the run store and resume; exports; every MCP tool called directly; the server through the SDK's in-process client (schemas, errors, resources, prompts, cancellation) |
| Skill | `tests/skill/`: the specification's frontmatter rules, links, banned names; tools, prompts, parameters, stages, checks and error codes named in the skill exist; its YAML examples compile; its scripts agree with the server. Behaviour is evaluated with the cases in `evals/`. |
| End-to-end | Example pipelines on the fictional sample town, through the CLI (`packages/geoproduct-core/tests/test_examples.py`) and through the MCP pipeline tools. `tests/e2e/` runs a whole research workflow through the MCP client, from registering sources to a reloaded export, against mock services, and checks the export against ground truth, the published schemas and the skill's `check_dataset.py`. |
| Reliability | Missing coordinates, invalid geometries, duplicates, conflicting sources, provider failures and 429 responses, partial Overpass answers, an interrupted run then resumed, a process killed mid-stage and resumed by another, a provider outage then resumed, cancellation, missing User-Agent, invalid specs, private addresses and redirects |
| Live | `tests/live/`: geocoding, reverse geocoding, features and buildings against the public Nominatim and Overpass (four requests). Marked `live`; they run only with `GEOPRODUCT_LIVE_TESTS=1` and `GEOPRODUCT_USER_AGENT`, never in default CI. |

## 11. Open items (decided during the build, without your input)

- **HTTP client.** Decided in Stage B: `httpx2`, so the server has one HTTP stack (decision 11). Stage D also uses `httpcore2` directly, for the address check on fetching (decision 33).
- **SDK details.** Checked in Stage D against `mcp` 2.3.0: tool annotations, output schemas (`Annotated[CallToolResult, Model]`), progress, and the in-process `Client` used by the tests all work as documented.
- **Sample data.** Decided in Stage C: "Sample Town" is generated in code around 0.002°, 0.002° (open sea off the coast of Africa). It has 60 buildings, 15 points of interest, streets, a park and two districts. It is licensed CC0 and every result says "Not a real place".

## Host boundary

[Onboarding](onboarding.md) separates host interpretation from a deterministic
planner. Diagnostics observe executable presence. The host supplies discovered
tools and confirmed constraints. Only explicit subcommands sync a local environment,
create a new project configuration, run a fixture or inspect a local file. The
planner has no shell execution path for task text. Existing QA and project
validation retain authority.

## Project operations over MCP

The checkout planner loads the standard-library-only core routing module before installation.
The project prompt calls the same function with tools from selected groups. Plans carry no
permissions. Each single-user server holds up to 128 open drafts under a lock. Answering
increments the revision. Creation consumes a completed draft after explicit confirmation.
Persisted projects live under workspace/projects and immutable registrations under
workspace/project-sources. IDs replace client filesystem paths, even when additional
allowed directories are configured. Project-relative local files use the core path guard.
The workspace must be private to its operator. This does not isolate hostile local writers.

Acquisition runs in the existing cancellable tool worker and delegates policy, locks, QA,
publication and replay to core. Query by request ID after completion or interruption.
Status reads may wait for an operation lock. They inspect lifecycle records without
performing recovery or independently validating artifact bytes. There is no background
scheduler, remote tenant isolation or automatic dataset conversion.

## PDF evidence boundary

The optional pypdf import occurs inside PDF extraction. Production HTTP responses
and workspace-authorized local PDF files use the supervised fetch worker. Admission,
reading, parsing and result receipt share the default 30-second fetch budget.
The 20 MiB input cap is enforced before parsing. Further limits are 500 pages,
2 million extracted characters and 5,000 candidate rows. These are output limits,
not hard limits on parser memory. Workspace path authorization and journaled disk
publication sit outside the worker deadline. The trusted offline mock stays in-process.

One publication includes content.pdf, text.txt, fetch.json and source.json.
Form feeds separate pages, including empty pages. Image-only documents replace
prior text with an empty file. The metadata stores source and text digests, parser
name and version, page count and candidate tables. A table requires consecutive
lines with the same 2 to 32 columns separated by tabs, repeated spaces or pipes.
Positioned cells, complex layouts and reading order can be missed or misread.

Excerpt checks verify stored PDF and text digests, then search each page using
the HTML normalization. The first matching page is one-based. This verifies
text presence only. The single-user workspace remains trusted. Hashes do not
authenticate coordinated changes to records and files. Readers lack snapshot
isolation during a refresh. Re-fetch legacy PDFs to generate this evidence.

## Derived geometry

All five stages require a records layer and an explicit `crs: EPSG:4326` declaration
(longitude, latitude). This is the caller's assertion. Check source metadata before
declaring it. Coordinates alone cannot prove the CRS. Invalid topology, missing
locations, unclosed rings, duplicate IDs within a layer, 3D inputs and empty layers
fail the stage. No new dependency or remote call is involved.

- Buffer produces one shape per input. Coverage unions the projected inputs and
  applies the same radius to the combined shape. These are straight-line proximity
  estimates. The local equirectangular projection uses the first vertex of the
  feature (first layer vertex for coverage), the recorded mean Earth radius and
  16 segments per quadrant. Require a centre within 80 degrees of the equator,
  a positive distance of at most 10,000 metres and at most 50 km on either axis
  from the centre including the buffer. Accuracy varies with latitude and extent.
- Intersection and difference use the union of a polygonal records mask with
  its own required `mask_crs: EPSG:4326`. Boundary contacts may yield points or
  lines. Empty results are recorded in rejects.jsonl with the input ID.
  Dissolve unions the entire layer without grouping. These operations use GEOS
  planar topology in the WGS84 coordinate plane.
- Use already split antimeridian inputs or explicitly choose
  `antimeridian_mode: shortest-path/v3` for uncut crossings. The existing bounded
  normalizer rejects ambiguous edges and unsupported topology. Overlays use split
  parts in the coordinate plane. Opposite seam edges are distinct planar boundaries.
  For a local buffer, reunite projected parts before buffering and split generated
  polygons in metres before wrapping. Verify area and footprint preservation.
  Normalization limits apply, including 2,048 components per input layer,
  2,048 positions per atomic input and 100,000 input positions. Intermediate GEOS
  operations are in memory and cancellation is cooperative between calls.
- Outputs are new unresolved records. Keep the original stages for descriptive
  attributes, discrepancies and quality judgements. Derived shapes inherit source
  and evidence lists, never the subject's building match or confidence. The
  location and geometry_derivation attribute carry estimate labels. Calculation
  evidence records the method, parameters, layer hashes, GEOS version and metric
  projection where used. Use GeoJSON with provenance for delivery.

## Network travel

The routing descriptor has no default endpoint. Only operator configuration
selects the graph. Query parameters pin engine, profile and operator data
version. Use a new run for a changed graph. HTTP cache namespaces include the
configuration hash. The shared client disables environment proxies for routing,
does not follow redirects, limits responses to 2,000,000 bytes and uses one
concurrent slot at two requests per second per registry. Existing HTTP retry
and timeout policy applies. Cancellation is checked between calls. The stage
limit of 100 origins and MCP estimates count queries before retries.

Validate all point origins before sending any. OSRM returns metres and seconds.
Valhalla must identify kilometres before conversion to metres. Only a matching
time contour in valid 2D polygonal GeoJSON is accepted. Disconnected polygons
become one MultiPolygon. Reject crossings requiring cuts, invalid topology
and over-budget geometry under the existing v3 limits. No snapping correction,
interpolation or geometric fallback is performed by the client.

Retain the operator's attribution and licence and attach the request, input
and result digests and any OSRM data_version to estimate evidence. Operator
declarations cannot prove rights, graph content or freshness. See the
[OSRM API](https://project-osrm.org/docs/v5.24.0/api/),
[Valhalla API](https://github.com/valhalla/valhalla/tree/master/docs/docs/api)
and [contour serializer](https://github.com/valhalla/valhalla/blob/master/src/tyr/isochrone_serializer.cc).

## Raster input

The operator approves one HTTPS STAC root, asset path prefix, collection,
licence and attribution. The pipeline selects an item and asset by ID.
By default a GET to /search requests bbox, UTC interval and collection.
A pinned `lookup: item` instead GETs /collections/{collection}/items/{item}
under the approved catalogue. Validate the returned identity, time, terms and
asset against the same selection rules. There is no fallback after a failed search. Refuse pagination,
ambiguous matches, conflicting licence declarations, missing instant or geometry,
incomplete footprint coverage and unsafe hrefs. The operator must independently
verify rights and restrict endpoint access. The application does not authenticate
metadata, enforce DNS pinning for these trusted roots or infer redistribution rights.

The shared client disables redirects and environment proxies for STAC and uses
one slot at five requests per second per registry. Search has a separate
1,000,000-byte response cap. Raw catalogues may contain unrelated signed URLs
and are never cached to disk. Each stage caches 256 KiB asset pages in memory.
Require 206, exact Content-Range and identity encoding. Check a strong ETag and
total size on each page and send If-Match after the first. Never follow asset
links outside the configured prefix. Only plain TIFF paths are accepted.

Rasterio opens a synthetic filename with a seekable Python callback restricted
to that asset and the GTiff driver. A failed read latches the error across
native callbacks and invalidates the entire stage. Disable auxiliary metadata
and directory listings. Require GDAL-recognized COG layout, north-up affine
grid, blocks up to 1024 per axis and 1-16 bands. Use EPSG:4326 or EPSG:3857
by default. An explicit WGS84 UTM code enables point-only grid lookup with
Rasterio and offline PROJ. Require a matching raster CRS and hemisphere.
The original point remains unchanged. The request and sampled grid are recorded.
Use native windows. For Web Mercator map the input bounds to metres and
transform cell centres back to longitude and latitude for polygon tests.
Use already split geometry and one non-wrapping bbox. No clipping.

Sample the containing pixel. A point on the east or south grid edge is outside.
For polygons use centres inside or on the boundary, excluding holes' interiors.
Report unweighted raw min, max, mean, valid and missing counts. Respect the
band mask and nodata value. Exclude no-data cells and distinguish no centres
from all missing. Scale, offset and unit are metadata only. Keep the selected
href, item hash, observation time, ETag, read window, transform, request and
estimate evidence. ETags are version validators, not content hashes.

[Budget settings](onboarding.md#raster-enrichment) apply per stage attempt.
Count requested window pixels including repeated or masked cells and asset
response bytes including metadata. This cannot bound native decoder memory,
internal block expansion, network framing or elapsed time. Cancellation is
cooperative between reads. Use trusted imagery sources. No native sandbox.
Start a fresh run to refresh a completed stage.

## HTML review maps

A retry-unsafe output stage validates two-dimensional WGS84 records with the
existing v3 checks and publishes through the ordinary file coordinator. The
map rejects uncut crossings, invalid topology and latitudes outside Web Mercator.
Records without positions stay in the list. V3 geometry budgets apply alongside
limits of 10,000 records and 16 MiB of encoded review data. The stage keeps
only reviewed fields, referenced evidence and source metadata. Derived
geometry previews distinguish the calculation citation from its immediate
input location citations. Review both for sensitive information before sharing. Source references,
coordinates, notes and excerpts can still be sensitive.

Data is inert JSON with escaped markup. Render user text through DOM text nodes.
Script hashes restrict execution. By default the page disallows external
connections. The optional raster source accepts only an operator-declared
HTTPS XYZ template with credits. A reader must approve sending the viewed
area. Tile fetches omit credentials and referrers and reject redirects.
Turning tiles off removes that layer. It cannot retract earlier requests.

The core wheel ships gzip copies of the dist JS and CSS from
[maplibre-gl 5.24.2](https://www.npmjs.com/package/maplibre-gl/v/5.24.2).
The npm tarball SHA-256 is
`9acd4870b0f816917054f45f2a8bf9525712a04bd3c1f75ed1c48a8ec0d1c00b`.
For updates verify the tarball, compress both dist files with gzip mtime zero,
retain dist/LICENSE.txt, update NOTICE and rerun browser and wheel checks.
The exported script omits the external source map directive. No Node runtime
or remote script is required. Client-side hashes do not authenticate a
tampered HTML file. Only open trusted files.

## Snapshot identity at delivery

Routing, raster enrichment, binary vector exports and change reports reject
duplicate source or evidence IDs within one snapshot before provider lookup
or publication. Resolve duplicates upstream. Separate snapshots may reuse
IDs. Binary exports also reject duplicate record IDs. These checks do not
verify that an assertion is true or all referenced evidence exists.

## PMTiles delivery

`export.pmtiles` uses the existing vector validation and publication coordinator.
The optional tiles extra encodes points, lines and polygons into gzip MVT tiles in a v3
archive. Batch input by the seam validator's component budget. Group compact
WKB fragments by tile within each zoom and materialize features one tile at
a time. XYZ summary mode validates closure before XY conversion and retains
the entire source geometry in the sidecar. Order by tile ID and keep IDs as
strings. Keep the complete record, source and evidence arrays in the hashed
sidecar because display coordinates are quantized. See [limits](onboarding.md#pmtiles-vector-previews).
No automatic reprojection of general vector exports or tile server is involved.

## Vector export

Append one or both stages to a pipeline with a records stage named `checked`.

```yaml
- id: gis
  uses: export.geopackage
  input: checked
  with: {name: sites}
- id: analytics
  uses: export.geoparquet
  input: checked
  with: {name: sites}
```

GeoPackage uses SQLite (layer `records`, EPSG:4326). GeoParquet 1.1 uses
DuckDB with its built-in Parquet writer (`uv sync --locked --all-packages --extra parquet`).
No spatial extension download. Both carry longitude/latitude WKB, optional Z,
nullable geometry, record_id, name, status and record_json. Geometry must
round-trip without repair. Missing locations remain null.

Keep `sites.gpkg` or `sites.parquet` with the matching
`.provenance.json` and `.manifest.json` appended to the full filename.
Check both SHA-256 hashes against a trusted manifest before use. Decode
record_json, restore geometry from WKB and join evidence by ID to the
sidecar, then sources by source_id. The existing pipeline publication and
copy_to rules apply. The direct MCP dataset export tool is unchanged.

Native writers use private scratch space. GeoParquet inserts batches of
1,024 rows with one DuckDB thread and a 512 MB buffer setting. Neither
bounds process memory. The input and finished file still fit in memory.
Cancellation is cooperative between records and before publication.

## Record snapshot comparison

`report.diff` takes the new records as input and a typed baseline stage
reference. Both dependencies participate in checkpoint reuse. The existing
output publisher delivers Markdown and JSON together. The read-only CLI
uses the same comparison over saved successful runs. It checks run and stage
identity, checkpoint fingerprint, output filenames, hashes and record count.
Pipeline reports name both stage IDs, the report stage and the run. The CLI
also checks that the saved stage operation and counts agree with the manifest.
Use a trusted, quiescent workspace. Checksums do not authenticate a replaced
manifest or freeze concurrent filesystem edits.

The version 1 report indexes exact, unique record IDs in memory. Added and
removed lists are sorted. Changed records count once overall and once per
applicable category. Compare nested attributes including evidence IDs and
basis, and other record fields including the full building match. Missing
matches differ from explicit no-match decisions. Source credits travel with
the report. Changes to source or evidence tables alone are outside the
record comparison. Retain both originals for verification.

Movement is horizontal point-to-point haversine distance in metres with
longitude wrapping. Missing geometry, altitude-only differences and non-point
edits are geometry changes without invented displacement. No matching by
proximity, coordinate tolerance, relocation inference or closure inference.
Reports may contain sensitive old values. Apply both datasets' restrictions.

### Offline vector review and height fidelity

A tiled review derives its own archive from the records it displays. The
writer places the review row index, record ID, match and confidence labels on
each fragment. The offline reader passes uncompressed tiles to MapLibre via
an in-memory protocol. Popup evidence comes from original rows. The optional
rotating wireframe uses the original XYZ paths, including distinct rings.
Its independently scaled vertical axis is useful for inspection only. The
ordinary HTML path still uses GeoJSON and needs no tiles extra.

## Local page review

The optional pdf-review extra serves a separate operator CLI. It takes one
local PDF up to 8 MiB, reads the bytes once and starts a disposable parser
with a 45-second subprocess timeout. File access, process launch and native
memory allocation have no hard bound. This is not a security sandbox.
Use trusted files and a trusted English Tesseract model only.

The pdf-review/v1 result records the source digest, one-based page (1-500),
pdfplumber version, vector grid bounds and candidate rows. Review stops on
incomplete detected cells, more than 20 tables, 500 rows per table, 32 columns,
2,000 edges or 100,000 text characters. Optional PDFium rendering at 216 dpi
is limited to 12 million pixels. Tesseract reports text, model digest, engine
and mean confidence. Confidence is not a calibrated correctness probability.
JSON output is capped at one million characters. Only needs_review output
is accepted. The CLI does not update MCP sources or promote OCR to verified
evidence. Existing fetch and page matching retain their original semantics.

## Historical route timing

The Seattle benchmark uses the same bounded routing client and validation
as ordinary estimates. Only the path-aware call requests a single Valhalla
polyline6 leg with a maximum of 5,000 positions. Path and time must come from
one response. Malformed routes stop evaluation. Only the benchmark CLI
requires a pinned trace and loopback endpoint. Existing routing outputs
are unchanged.

Non-overlapping blocks share a boundary point. Every timestamp step must
be one second. The comparison uses a local equirectangular approximation
at each origin, densification to at most 20 m spacing and discrete Frechet
distance to account for point order. A 50 m threshold screens different
paths before timing aggregation. This heuristic cannot identify a road
uniquely. See [observations and exclusions](live-checks.md#compare-real-elapsed-times-in-seattle).

## Selected PDF grids

Explicit table selection adds grid coordinates, user guides and zero-based
span anchors to candidate tables. Cell boxes must tile the detected axes
without overlap or gaps. Only a span can account for a null slot. Empty
anchor cells, broken text decoding with replacement characters and guides
cutting visible glyph boxes cause rejection. Check clipped text and headers
visually. The default strict mode still rejects merged cells. Results remain
subject to human review and never promote extracted values to evidence.

## Traffic evaluation boundary

The NYC calibration CLI accepts one reviewed local snapshot up to 8 MB
and 10,000 records. A mixed link, duplicate timestamp, unknown status or
malformed path fails before routing. The operator's loopback Valhalla
provider must return an uncached route within 50 m discrete Frechet distance.
Only status zero enters this evaluation. Nonpositive measurements and
inconsistent inferred lengths are counted separately. Status is an artifact
in the DOT metadata. Filtering it is a conservative selection policy.

Training precedes the explicit date split. Each hour needs six readings
per day and two eligible days per weekday or weekend group. Unrepresented
holdout hours use the original baseline and count as fallbacks. Output
records the source digest, graph declaration, factors and held-out errors.
No calibrated values enter normal pipeline outputs.
See [the field run](live-checks.md#evaluate-nyc-traffic-calibration).

## Multi-page table boundary

The existing 45-second parser worker handles up to 20 consecutive pages
within one 8 MiB file. The new pdf-tables/v1 review format stores all source
blocks and indexes joined rows. Original single-page output remains unchanged
unless a new mode is selected. Digital tables can stack vertically. A new
table on the same page starts a separate group. Column edges must align
within two points across pages. Headerless continuation also requires a
table reaching the last and first 12% of adjacent pages and matching
digit/text patterns. These checks cannot establish semantic identity.

Scans use one upright closed grid per page at 216 dpi, up to 12 million
pixels and 256 cells per page. Rules need long continuous dark runs and
at least 98% coverage between adjoining intersections. Each cell receives
independent English OCR with its confidence and source edges. Empty cells
and ambiguous grids fail. Partial or missed grids, skew, merged cells and
split rows require manual inspection. A missed boundary may join cells.
Output stays under the existing JSON budget and requires human review.
See [examples and discrepancies](live-checks.md#reconstruct-table-pages).

## City-specific calibration and document checks

NYC and Chicago have separate input validation and a shared chronological
scorer. Chicago requires one straight directed segment. It uses the source
clock and requires three readings per eligible day-hour for a ten-minute
feed. The source code -1 denotes missing speed. A zero speed has no finite
derived duration. Both are counted separately. The 50 m route check uses
the line between reported endpoints. This conservative restriction can
reject curved streets. Ordinary routing never uses fitted factors.

The optional scan restoration pass uses histogram separation, contrast
normalization and a coarse then fine search for aligned horizontal and
vertical rules. It rejects estimates above five degrees, expands around
the image centre and checks the pixel budget before rotation. Output is
still a review candidate. The optional digital WARN check validates the
expected columns and dates, groups by received month and compares raw
counts, cancellation-adjusted counts and monthly summary sums. It does
not modify the source or change the default handling of duplicate rows.
See [field checks](live-checks.md#compare-chicago-and-nyc).

## Review commands and evidence boundaries

[Incident review](live-checks.md#inspect-austin-incidents) queries one fixed
endpoint through Fetcher. The spatial filter runs locally and the report
never adjusts route weights. [Line OCR](live-checks.md#review-a-handwritten-line)
uses isolated optional dependencies, verified model bytes and a separate
worker. Only the crop digest binds the result to its input. [Table checks](live-checks.md#compare-extracted-totals)
reuse PDF reconstruction and preserve references to each contributing row.
Operators choose comparable columns and units. These commands produce
review evidence and cannot promote facts or modify published datasets.

### Optional interpretation and route review

The [detour command](live-checks.md#review-a-candidate-detour) passes
explicit exclusions to loopback Valhalla and checks the decoded alternative
against the complete sampled set. Only the local route request changes.
The incident feed and ordinary route queries retain their contracts.
Handwriting comparison is an opt-in v2 result with no automatic promotion.
Header-based role inference supplies selectors to the same decimal
reconciler as manual review. It never fits columns to make totals agree.

The [Austin adapter](live-checks.md#austin-graph-and-live-reports) can
retry once when the first alternative meets new incident boxes. It reuses
the same snapshot and checks all boxes again. Fixed-width digit recovery
is a separate review contract. Structural table inference uses key overlap
and cardinality before comparing totals. Neither mechanism adjusts input
values to match an expected result.
