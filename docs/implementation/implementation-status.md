# Project platform implementation status

The canonical product phase sequence is [PROJECT_ROADMAP.md](../PROJECT_ROADMAP.md). This
document records implementation evidence and limitations; the research roadmap cited below uses
historical phase numbering and is not the current canonical sequence.

## Preview follow-up

Verification on the vector-delivery worktree (base `1ac915f`, Python 3.12.16)
used fresh shared registries. Linux under WSL had 1,267 passed and 85 skipped
on the default install and 1,337 passed and 15 skipped with all extras and
the Rust release build. The Parquet-only format command passed 11 tests.
Windows with extras and Rust had 1,331 passed and 21 skipped. Offline runs
skip opt-in checks. Windows also lacked six symlink permissions. These
are local results, not hosted CI.

Separate Windows live checks passed for pipeline divisions and places,
project divisions and dated places (Overture 2026-12-16.0), one Earth Search
window and USGS capture/reopen. The graph and local PDF wrappers ran against
synthetic inputs only in that run. See Tasks 2 and 4 below for subsequent
verification. No new trial of the revised skill has established comparative lift.

- Shared CLI/MCP routing tests cover 41 phrasings, including destination
  and task precedence. The planner selects an intent, not execution consent.
- PMTiles has explicit XYZ metadata, record confidence, match, attribution
  and a display description. Offline Chromium checks selected evidence
  from a vector tile and rotated a source wireframe without network
  requests. MVT remains XY. The wireframe has no inferred physical scale.
- Range reads retry transient failures once under the same download and
  worker limits. Test coverage includes exhaustion, changed objects,
  transient failures and refusing Retry-After. [Live checks](../live-checks.md)
  include separate opt-ins for operator graphs and a local PDF.
- Skill guidance now calls for checking divergent attributes across possible
  duplicates before delivery. The optional local checker flagged the two
  different bed counts in the saved synthetic export. Its scope is scalar
  differences across a shared organisation and exact building reference.
  It never merges rows. Historical comparisons cannot measure this revision.

- The Windows release build passed native tests, Clippy and Python integration
  tests. In one structural benchmark, Python/Rust took 3/78 ms for 100 points
  and 221/36 ms for 10,000 points. The first Rust call includes import costs.
  The Linux release build also passed its native tests and benchmark parity.
  Its Python/Rust timings were 1.82/1.37 ms for 100 points and 125/22 ms for
  10,000 points. These results do not measure full pipeline performance.
- Overture refills four metadata slots independently, retries selected transient
  lookups once and reuses verified small ranges only during the same scan.
  Test coverage includes budget exhaustion, deadline, ordering and cache scope.

- Planner tests cover natural export requests, destination selection and advisory intent.
- The DuckDB 2.0 Linux baseline passed 11 format tests with autoload enabled.
  Disabling autoload reproduced both failures. The same two cases passed after the fix. Test readers now
  explicitly load Parquet before disabling automatic geometry conversion.
- With four concurrent verified range reads on Windows, release `2026-12-16.0`,
  the project tests reopened five divisions (32.31 s) and ten date-filtered
  places (9.36 s). Pipeline tests reopened four divisions (36.66 s) and
  eleven places (16.33 s). These are individual observations.
- Before parallel reads, Windows reopened eleven places in 146 seconds.
  The pipeline division scan reached its 600-second deadline and both project
  calls reached 60 seconds. A separate read took 15.55 seconds for 1 MiB,
  despite selecting three candidate files in 1.55 seconds. No live speedup
  is established. Use a verified mirror where deadlines are tight.
- Earlier Windows live checks reopened four divisions and eleven places via the pipeline.
  Two project trials timed out. A subsequent trial reopened five whole divisions
  and ten date-filtered places. Remote latency can exceed the 60-second deadline.
- The public OSRM demo returned a route accepted by the response parser.
  Production deployment remains separate from the local OSRM check in Task 4.
- [Terminal preflight](../evaluations.md#terminal-preflight-and-paired-inputs)
  verified the hospital CLI export. A [paired CLI run](../evaluations.md#sample-town-terminal-comparison)
  scored 6/7 without the skill and 7/7 with it. An independently graded
  blind repeat scored 6/7 in both arms. No consistent lift demonstrated.

## Phase 4 — Overture pipeline collection

The optional [Overture provider](../configuration.md#overture-maps) implements the
existing `collect.features` and `collect.buildings` stages. Its pinned GeoParquet
queries cover places, buildings, transportation segments and division areas.
The [offline cross-check](../../examples/pipelines/overture-osm-crosscheck.yaml)
combines Sample Town sources, deduplicates, matches footprints and exports GeoJSON.
GERS IDs are site keys subject to existing contradiction and distance checks.
Run manifests carry provider release and theme notices. Supplied confidence and source
attributes remain distinct from calculated confidence.

### Policy-aware Overture projects

The [project connector](../configuration.md#project-acquisition-with-overture)
now accepts pinned public releases through Python, CLI and the MCP projects
group. It requires explicit network approval, matching credits and authorized
derivatives. It records normalized input, SHA-256, GERS IDs, retrieval details
and inclusion counts. Replay rechecks the original snapshot and reproduces the
selected GeoJSON without network access. Offline tests cover four themes, policy
refusals, truncation, retry, cancellation, CLI consent and capture tampering.

On Windows, the separate live Monaco project test for release `2026-12-16.0`
reopened 11/11 places, 1/7 buildings and 8/22 transportation segments under
whole-feature selection. A separate live run reopened
5/10 division areas around Monaco-Ville and 10/11 places with a contributor
update on 2026-12-07 UTC. A previous probe timed out at 60 seconds. Results
depend on the release and connection. Offline fixture tests exercise pinned
project mirrors, tampering and replay. Mirrors require operator-supplied files.
Clipping and real-world feature validity queries remain unsupported.
No claim of legal clearance, completeness or a hard deadline for filesystem
publication is made.

Offline checks cover WGS84 geometry intersection, holes, seam queries, provider
resolution, theme terms, failure paths, cache reuse and MCP approval. The operator
declares permission per release and theme. Remote scans resolve one list of
approved partition names for metadata and data. Regressions cover unexpected keys,
duplicate files, same-count substitution and ambiguous metadata.

On Windows with Python 3.12, the [opt-in live test](../../tests/live/test_overture.py)
collected and reopened four Monaco division areas from public release
`2026-12-16.0`. It checked the release, declared licence and attribution, unique
GERS IDs, geometry intersections and source evidence. A separate provider probe
confirmed a cache hit. Follow-up live collection on the same release and area
selected 1/512 building files, 1/16 places files and 4/128 segment files by
STAC bounds. Reopened 7 footprints, 11 places and 22 segments on Windows.
Blank optional address text blocked places initially. The normalized view now
omits blank fields and keeps the source array. Offline tests cover exact asset
matching, boundary contacts, wrapping queries, refusals and result limits.
See [configuration](../configuration.md#overture-maps) for opt-in and limits.

These counts measure candidate file reduction. No equivalent full-release
baseline, byte-transfer savings, legal sufficiency, upstream bounds accuracy,
live platform parity or complete regional coverage has been established.
Remote scans now share a payload budget across listing, STAC and conditional
range reads. A parent deadline covers queueing and stops the isolated worker.
Offline checks exercise concurrent charges, malformed responses, real DuckDB
reads, and forced termination with a partial result. Windows live probes returned
non-retryable `timeout` at a one-second limit and `too_large` at one byte.
Wire overhead, OS cleanup delays and aggregate multi-stage costs remain outside
these per-scan limits.

Preview integration uses lazy metadata for fixture, Nominatim, Overpass and
Overture. Discovery and estimates avoid runtime imports. The planner and doctor
report missing optional modules. See [onboarding](../onboarding.md#overture-maps).

Historical provider-branch results before preview integration follow.
On Windows with Python 3.14.10 and the Overture extra, `uv run pytest` passed
1,039 tests in 367.19 seconds, including 29 provider tests. The 13 skips cover
opt-in live services, the optional Rust engine and unavailable symlinks. Ruff
format and lint passed. Strict MyPy passed across 86 source files. Without the
extra, the focused offline checks passed 20 tests and skipped 11 native cases.
On Windows Python 3.12.16, the focused suite passed 110 tests. The full suite
had an intermittent failure in the existing local GeoJSON deadline test. It
passed unchanged on 3.14.10.

## Project acquisition background

The architecture reference is the research branch at commit
`fef9d8bf77d5ffce7cacd2b7c89f068ace896c33`. Its
[`implementation-roadmap.md`](https://github.com/Ppp2048/geoproduct-engineer-skill/blob/fef9d8bf77d5ffce7cacd2b7c89f068ace896c33/docs/research/implementation-roadmap.md)
and
[`geospatial-ecosystem-research.md`](https://github.com/Ppp2048/geoproduct-engineer-skill/blob/fef9d8bf77d5ffce7cacd2b7c89f068ace896c33/docs/research/geospatial-ecosystem-research.md)
recommend versioned intake, explicit constraints and provenance, followed by sources,
connectors, QA and separate renderers. The research threat model describes fetch boundaries;
this milestone does not change fetch or publication.

| Decision | Milestone | Status and acceptance |
| --- | --- | --- |
| Python orchestration and typed project requirements | Project intake | Implemented: v1 model, stable UUID, validation and deterministic serialization. |
| Ask unresolved questions and separate assumptions | Project intake | Implemented: deterministic questions and validated answers; no LLM dependency. |
| Isolate metadata, data and outputs | Project creation | Implemented: exclusive ID-named folder, validated reopening and no overwrite. |
| Source/licence registry and connectors | Source foundation | Partial: immutable source snapshots, conservative usage checks, CLI, local GeoJSON and byte-limited USGS feed acquisition; coverage and permissions remain declared rather than independently verified. |
| Provenance-bearing validated data and renderers | Data foundation and later | Validated local acquisition artifacts with provenance exist; professional, artistic and thematic renderers remain planned. |
| MCP project orchestration | Phase 12 | Eight projects tools and a planning prompt. Offline SDK tests cover intake, approval, registration, immutable association, acquisition, retries and status. Live MCP acquisition and renderer orchestration remain unverified. |
| Rust | Experimental | Acquisition optionally uses Rust structural inspection, compares counts and bounds with Python, and records the path in artifact evidence. Python/GEOS remains authoritative; no end-to-end acceleration is established. |

The local GeoJSON acquisition test exercises the installed Windows debug extension through
policy, snapshot verification, QA, publication and reopening; a simulated engine disagreement
blocks publication. A single run of the existing point-only microbenchmark on Windows with a
debug build (Python 3.14.10, rustc 1.100.0) measured Python/Rust at 0.00315/0.00360 seconds for 100 points and 0.16775/0.10933
seconds for 10,000 points. This is not an integrated benchmark, has no repeated-run statistics,
and `tracemalloc` excludes native allocations; no speedup or memory conclusion follows. At that checkpoint Linux,
production packaging, richer geometries, process peak memory and native-call cancellation remain
unverified. Live Natural Earth, Overture and STAC acquisition
are not implemented by this slice.

Windows verification with the debug extension: focused acquisition and engine tests 76 passed,
2 skipped (symlink permissions); full offline suite 905 passed, 7 skipped (one live-provider opt-in
and six symlink permission restrictions). The full suite was collected before the additional
Python-fallback test was added; that test passed in the final focused run. Strict mypy, Ruff lint
and format checks, Rust tests, Clippy, Rust formatting and `git diff --check` passed.

Intake currently requires explicit answers to the listed project questions before creation;
it does not infer requirements from natural language, validate provider availability or
licence terms, transform CRS, or render maps. Only version 1 is supported; unknown versions
are rejected and there is no historical version to migrate. Creation reserves a new
directory; failures can leave the newly reserved directory for manual inspection.

Registry records describe supplied metadata and are not legal advice. Unknown permissions
never authorize the corresponding use; restrictions and geographic or product limits require
review. Source temporal-coverage prose and structured coverage start/end dates also require
review: acquisition and reopening reject them until their semantics can be enforced. This may
make artifacts produced under the earlier date-ignoring behavior unavailable for validated reads;
their files are preserved, and no temporal evidence is invented. `geoproduct source register RECORD.json`, `source list`, `source show ID`, and
`source validate ID --usage JSON` operate on workspace metadata. `source associate PROJECT_ID ID`
copies a validated immutable source snapshot into project metadata. Project specifications may
also list `source_ids`; these references do not automatically create or verify snapshots.

Windows verification of the temporal boundary: four focused acquisition/reopening tests and
three focused USGS tests passed. The full offline suite passed 1,008 tests with 13 skips; a
separate Rust-enabled focused run passed 80 with one symlink-permission skip. Strict mypy,
Ruff, Rust unit tests, Clippy, Rust formatting and `git diff --check` passed. The earlier
interrupted run's failures remain unexplained because its tracebacks were not captured.
Atomic exclusive installation uses hard links and requires filesystem support; this is not a
power-loss durability guarantee. A network-capable USGS connector is described below; one
opt-in live smoke test has been run, with no claim of ongoing provider availability.

### USGS earthquake summary feed connector

`usgs-earthquake-feed/1` accepts only documented HTTPS USGS summary-feed URLs, GeoJSON,
declared EPSG:4326, earthquake category, source coverage and explicit licence/usage terms.
In the registered source metadata, supply either `sha256` for pinned mode or
`snapshot_mode: "capture"` without `sha256` for a changing feed. `acquire_source` / `execute_source` or
`geoproduct acquire ... --allow-network` opt in to network access; the existing offline APIs
continue to refuse it. The guarded fetcher applies public-address/redirect checks, robots rules,
a byte limit, cancellation and the remaining acquisition deadline. Redirect targets are checked
against the feed allowlist after retrieval; public redirect destinations may be contacted before
that check. No retry, credential handling, pagination or temporal query is supported.

The feed changes frequently. Capture mode records each exact response as base64 and SHA-256 inside
the same journal-published artifact, together with retrieval and policy evidence. Reopening checks
the captured bytes against the recorded hash and parsed data. A new request ID captures a fresh
response; retrying an already successful request ID returns its original artifact. Pinned mode
still rejects a changed response. The source metadata snapshot identifies the feed and terms, not
the feed contents; the artifact's input checksum identifies the captured content. These unkeyed
hashes detect inconsistencies but cannot prove provider authenticity against deliberate edits.
Captured bytes increase artifact size and count against the request's input byte limit before
base64 encoding. The acquisition deadline starts after request locking and operation setup;
lock waits, local parsing and publication are not hard-bounded by that deadline.
By default, every returned feature must pass the project AOI and QA checks. To opt in to a
derived point subset, set `metadata.aoi_selection` to `"within"` alongside capture mode and
declare `derivatives: true` in the usage request; the source's declared derivatives permission
must be unrestricted. The complete feed is validated before selection, so invalid or non-point
features outside the AOI are rejected rather than hidden. Points on the bounding-box boundary
are included; positions are not clipped or changed. The derived FeatureCollection omits the
original top-level metadata and bbox, retained in the captured input instead. Selection records
its version, AOI and input, selected and excluded counts. An empty selection is rejected by QA.
Reopening replays selection from the captured input and checks those fields, the transformation,
policy, source snapshot and output checksum. Project and coverage bounds may cross the antimeridian
by setting west greater than east. Both representations of the ±180° seam are accepted for points.
Explicitly split MultiPoint, MultiLineString, MultiPolygon and GeometryCollection components are
checked individually against the AOI and preserved unchanged. By default an individual line or
polygon whose planar bounds span the seam is rejected rather than silently reinterpreted or split;
the explicit local-source option below is separate. Offline projects and projects prohibiting external services reject
the network connector; approval-required projects also require the explicit network API or CLI flag.
The retrieved URL, retrieval time and input hash are recorded and checked on reopening.

Multipart antimeridian Windows verification: 959 offline tests passed with 11 skips (two live
opt-ins, three optional-Rust tests and six symlink restrictions); 34 targeted tests passed with
the Rust extension enabled. Rust unit tests (2), Clippy, Rust formatting, strict mypy, Ruff and
`git diff --check` passed. A separate live USGS capture/reopen passed with 115 features. At that
checkpoint, uncut seam-spanning geometries and cross-seam topology were unsupported; the later
opt-in below covers a limited subset. Phase 5 and Linux verification remain open.

An explicit local-source `antimeridian_mode: "shortest-path/v1"` supports a narrower uncut 2D
LineString/Polygon path: it interprets short longitude edges in an unwrapped plane, verifies and
splits a simple geometry into two valid parts, and records the original bytes and versioned
transformation for replay. The usage request must declare derivatives and the source must permit
them. This interpretation is opt-in and is not geodesic. Ambiguous 180-degree edges, 3D,
seam-crossing holes, multipart inputs, multiple/complex cuts, input seam vertices in a crossing
geometry and input bounding-box members are rejected. It does not establish spherical topology or
the validity of arbitrary polygons; GEOS changes may affect replay. Input byte, feature and position
limits apply. Broader uncut geometry support and Phase 5 remain open.

The separately opted-in `shortest-path/v2` mode supports multiple cuts, seam-crossing polygon
holes, 3D lines and coplanar 3D polygons. It checks planar split coverage and validity, and
interpolates seam elevations only where original edges give consistent values. V1 artifacts keep
their existing replay implementation. Ambiguous elevation, non-coplanar 3D polygons, 180-degree
edges, input seam vertices in crossing geometry, multipart inputs and bounding-box members fail
closed. Per-feature positions, crossings, components and total interpolation work are bounded.
The operation is not geodesic and does not prove spherical topology or general 3D surface validity.

The separate `shortest-path/v3` opt-in extends this processing to MultiPoint, MultiLineString,
MultiPolygon and nested GeometryCollection inputs. V2 handles each component using shared input
and 3D work budgets; v3 bounds total components and output parts, validates the assembled output,
and records changed feature and component counts for replay. V1/v2 replay stays separate.
This does not resolve ambiguous 180-degree edges, crossing geometries with input seam vertices,
bounding-box members, non-coplanar 3D polygons or spherical-topology validation.

V3 Windows verification: the full offline suite passed 1,002 tests with 13 skips (two live
opt-ins, five optional-Rust tests and six symlink restrictions); 57 focused tests passed with
the Rust extension enabled. Rust unit tests (2), Clippy, Rust formatting, strict mypy, Ruff and
`git diff --check` passed. No live-provider or Linux run was made for this milestone. Phases
1–6 remain incomplete under their broader roadmap acceptance criteria.

V2 Windows verification: 990 offline tests passed with 12 skips (two live opt-ins, four
optional-Rust tests and six symlink restrictions); 66 focused tests passed with the Rust
extension enabled. Rust unit tests (2), Clippy, Rust formatting, strict mypy, Ruff and
`git diff --check` passed. No live provider or Linux run was made for this milestone. Phases
1–6 remain incomplete under their broader roadmap acceptance criteria.

Shortest-path normalization Windows verification: 972 offline tests passed with 11 skips (two
live opt-ins, three optional-Rust tests and six symlink restrictions); 47 targeted tests passed
with the Rust extension enabled. Rust unit tests (2), Clippy, Rust formatting, strict mypy, Ruff
and `git diff --check` passed. A separate live USGS capture/reopen passed with 114 features.
Linux, arbitrary uncut geometries and spherical topology remain unverified.

Antimeridian and live-smoke Windows verification: 949 offline tests passed with 11 skips (two live
opt-ins, three optional-Rust tests and six symlink restrictions); 33 targeted tests passed with
the Rust extension enabled. Rust unit tests (2), Clippy, Rust formatting, strict mypy, Ruff and
`git diff --check` passed. The separate USGS live capture/reopen test passed with 115 features.
Linux, sustained provider reliability, additional provider-specific terms and seam-spanning
non-point geometry remain unverified. Phases 1, 3, 4 and 5 remain partial.

AOI-selection Windows verification: the full offline suite passed 939 with 10 skips (one live
opt-in, three optional-Rust tests and six symlink restrictions); 15 AOI/native-engine tests passed
with the Rust extension enabled. Rust unit tests (2), Clippy, Rust formatting, strict mypy, Ruff
and `git diff --check` passed. An independent rerun of the guarded-fetch tests passed 85 tests;
the earlier interrupted full run's uncaptured failures remain unexplained rather than resolved.
Filesystem publication and processing remain subject to the existing cooperative-deadline and
filesystem limitations. Offline tests use fixtures. One live test on 2026-12-20 captured and
reopened the USGS 4.5+ weekly feed with 115 features; it does not establish continuing availability,
scientific accuracy or rights for all contributing sources. USGS describes its [GeoJSON summary feed](https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php)
and [copyright and credit policy](https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits);
the connector does not infer permission from either page or from service availability.

Capture-mode Windows verification: focused USGS/local tests passed 46 with two skips; all 23 USGS
tests also passed with the optional Rust extension enabled. A full stop-on-first-failure rerun
passed 927 with 9 skips (one live opt-in, two optional Rust tests and six symlink restrictions).
An earlier full run displayed failures but was interrupted before their tracebacks were captured;
their cause is unverified. No live USGS request or Linux run was made.

Windows offline verification after this connector: its focused tests passed 11; the complete
suite passed 915 with 9 skips (one live-provider opt-in, two optional Rust-extension tests and
six symlink permission restrictions). Strict mypy, Ruff lint and formatting, and `git diff --check`
passed. The USGS response was simulated; this does not verify a live service or Linux.

Publication tests that intentionally leave corrupt records use test-scoped registries. Ordinary
publication and independent-process tests continue to share the configured registry. Baseline
Windows verification: 824 passed, 5 skipped (one live test and four symlink restrictions);
focused publication/project/recovery tests: 61 passed, 3 skipped. Strict mypy checked 70
source files, Ruff lint and formatting, and `git diff --check` passed.
After the registry changes, the shared-registry full suite passed 830 tests with the same five
skips; focused registry/project/publication/recovery checks passed 67 with three symlink skips.
Strict mypy checked 72 source files; Ruff lint and formatting passed.

## Offline acquisition prototype (partially verified)

### Project-local GeoJSON connector

The built-in `local-geojson/1` connector ingests a UTF-8 GeoJSON FeatureCollection already
inside the project. Register a source with `connector: "local-geojson"`, `formats: ["geojson"]`,
`crs: "EPSG:4326"`, a WGS84 `coverage_bbox`, `location: "project:inputs/data.geojson"`,
`metadata: {"sha256": "<64 lowercase hex digits>"}`, and explicit licence and usage terms.
Associate the registered source to create its immutable project snapshot. The connector checks
policy and coverage before opening the source; it rejects missing, linked, non-regular, oversized,
changed or malformed input. It reads at most the requested byte limit and checks cancellation
and elapsed time between reads. Blocking filesystem calls and JSON/GEOS processing do not have
a hard deadline. Project paths are not a sandbox against a hostile process replacing path
components concurrently. No network provider is invoked.

`geoproduct connectors` lists built-in connector declarations. `geoproduct acquire PROJECT_ID
REQUEST.json --usage '{"attribution_provided":true}'` executes a request containing the project
and source IDs, snapshot digest, `connector_id: "local-geojson"`, deadline and byte limits.
The result includes a status, artifact ID or structured error code. The resulting v3 artifact
contains the input SHA-256, source snapshot, declared licence decision, WGS84 output, per-check
QA and output checksum. Point, line and polygon inputs must be contained by the project AOI;
the connector does not clip, repair, reproject or infer CRS. Existing snapshot, operation,
publication and recovery facilities are reused. Source availability is checked when the
connector runs; no live service availability or real-world data accuracy has been verified.

The Python APIs `snapshot_source` and `read_snapshot` resolve a source against
the registry and preserve content-addressed snapshot versions. `acquire_offline` evaluates
declared licence policy before invoking the synthetic or project-local connector; it writes a single
artifact bundle containing GeoJSON, QA and provenance. `read_artifact` verifies
the checksum, source snapshot and key provenance fields, and repeats QA before returning a
validated artifact. Hashes detect accidental modification, not authenticity. The fixture is
synthetic, not an authoritative dataset. No live provider, renderer or legal interpretation
is included.

This is not the complete acquisition milestone: CLI association now creates a verified
digest-addressed snapshot, while retaining the legacy copy for compatibility. `source snapshots`,
`source snapshot` and `source refresh` list, inspect and refresh versioned snapshots. The legacy
copy is never accepted as a verified snapshot. The source must declare a WGS84 bounding box
containing the project AOI; unknown or incompatible coverage is rejected. Temporal queries are
unsupported and temporal prose requires review. `execute_offline` returns structured error codes.
Cancellation and deadlines are cooperative checks around a bounded in-memory fixture, not
hard limits on blocking filesystem calls. Temporal restrictions, richer coverage and CRS checks,
structured failure persistence, and complete
provenance and lifecycle coverage remain open. Output is limited to WGS84 GeoJSON; the fixture
produces points and the local connector also accepts validated lines and polygons. Artifacts use the existing journaled publication mechanism on a local
filesystem; multi-file atomicity and power-loss durability are not claimed.
Project paths reject traversal and existing symlinks but do not defend against a hostile process
changing directories between checks and use.
Acquisition records persist lifecycle transitions, with recovery described below. Provenance binds
the artifact to a digest of the project specification
and is checked on read. Existing prototype bundles lacking these required fields cannot be
read by this version. QA supports coordinate validation for
EPSG:4326 and EPSG:3857 and exposes a point transformation from 3857 to WGS84. Acquisition
was initially limited to the WGS84 synthetic fixture. `geoproduct artifact PROJECT_ID ARTIFACT_ID`
inspects a bundle and its QA/provenance. QA coverage, projected acquisition, crash recovery,
temporal query support, and complete lifecycle diagnostics remain incomplete.
The connector requires an explicitly registered `offline-fixture` synthetic source and refuses
temporal conditions rather than guessing their meaning. Offline QA tests use synthetic points
near Delhi, London and Sydney (EPSG:4326); they are not real observations.

Artifact compatibility supports complete v1 and v2 contracts and the current v3 contract. A v1 bundle lacking
the lifecycle state or project specification digest is explicitly rejected with
`insufficient_legacy_evidence`; an unknown artifact version reports
`unsupported_artifact_version`. Inspection does not rewrite the original bundle. A verified
v1 or v2 artifact can be reassessed with `artifact-migrate PROJECT_ID ARTIFACT_ID` into a
separate content-addressed representation, preserving the original bytes. Its QA timestamp is
the reassessment time, not the historical acquisition time. `artifact-migration PROJECT_ID DIGEST`
inspects this representation; repeated migration recovers pending publication and reuses it.
Artifacts missing required historical evidence are rejected instead of having evidence invented. Other
corruption and unsupported nested contracts remain errors.
Artifact reopening also rechecks the recorded area, temporal query, output limit, connector,
source format, CRS and declared coverage against the current project and source snapshot. This
detects inconsistencies; the unkeyed hashes do not authenticate a bundle against deliberate edits.

## Acquisition lifecycle (partial)

Each new v3 artifact references a versioned operation record under
`metadata/acquisition-operations`. Transitions are `requested`, `acquiring`, `prepared`,
`published`, and `validated` or `rejected`. An interrupted operation can move through
`recovery_required` to a verified terminal state or `abandoned`. Each record contains the
project, request and artifact identifiers, transition history and the complete bundle digest.
Operations use the existing destination lock and journaled publication coordinator. A v2
artifact is returned by the public reader only when its record and bundle agree. Legacy v1
artifacts have no operation record and remain subject to the earlier validation rules. Reads
of v2/v3 artifacts take the operation lock and fail closed while acquisition journal receipts are
present; explicit recovery resolves the publication before the record is trusted.

`geoproduct acquisition-operations PROJECT_ID` lists records;
`acquisition-operation PROJECT_ID OPERATION_ID` inspects one without recovery; and
`acquisition-recover PROJECT_ID OPERATION_ID` explicitly runs publication recovery then
checks the operation and artifact. If a pending receipt prevents inspection,
`acquisition-recover-publication PROJECT_ID` explicitly recovers journals and lists records.
An absent published artifact is abandoned; a present one
must match the recorded digest and pass the current artifact and provenance checks. Ambiguous
evidence is retained. Recovery is serialized per operation and repeated calls on a terminal
record are supported. The shared publication registry and local filesystem assumptions still
apply. This is not a power-loss durability guarantee or protection against a hostile process
modifying the same project. A request lock serializes matching request IDs; completed requests
with identical request and usage digests return the existing verified artifact, while conflicting
requests fail even if the earlier attempt was abandoned. Identical abandoned requests may be retried. Discovery of an initial record
interrupted before its publication requires the shared publication registry to be recovered.
Operation records do not authenticate their contents.
Malformed operation records now produce the `invalid_operation_record` CLI error code.
Independent-process tests cover matching and conflicting requests, including interruption of
the first process while a second attempts acquisition, recovery and retry.

Current v3 artifacts contain `geoproduct-acquisition-qa/v2` checks and
`geoproduct-acquisition-provenance/v2` evidence. QA records stable check IDs, categories,
outcomes, severity, timestamp, affected IDs and applicable measurements. The current checks
cover structure, WGS84 geometry, identifiers, duplicate geometry, AOI bounds, declared source
coverage, unsupported temporal conditions and source/policy consistency. They do not establish
real-world accuracy, complete geographic coverage or licensing interpretation. The provenance
records request, project, snapshot, source metadata, policy, connector, output digest, CRS,
processing parameters and a digest of QA. The offline synthetic fixture has no input file, so
its input checksum is null; source CRS may be undeclared. Reads recompute the checks and compare
the evidence. Unkeyed hashes detect inconsistencies but do not authenticate data.

CLI example: `geoproduct project draft --name "Facilities" --description "Map clinics"`
prints a JSON draft. Save it to a UTF-8 file, run `geoproduct project questions draft.json`,
then use `geoproduct project answer draft.json FIELD JSON_VALUE` to print each updated draft.
Save the resulting JSON after each answer. Once no questions remain, run
`geoproduct --workspace WORKSPACE project create draft.json` and reopen with
`geoproduct --workspace WORKSPACE project show PROJECT_ID`.

## Phase 12 · host onboarding (partial)

[Local routing and setup](../onboarding.md) exercised on Windows with core-only
fixtures, repeat sync and generic stdio discovery. Offline tests cover task
selection, unavailable modes, permission conflicts, configuration preservation
and one-shot QA. The [client trials](../onboarding.md#desktop-launch-contracts-and-client-trials)
verified a Codex app-server fixture pipeline, Claude Code connection and Cursor
Agent CLI approval, discovery and disable behavior. These trials used scoped
discovery. SDK tests exercised three desktop launch configurations through
export. Antigravity CLI did not list the workspace entry. Desktop applications
and natural-language model turns remain unverified. No universal autodetection
or additional model dependency.

## Phase 12 - provider loading

[Registry discovery and preflight](../provider-loading.md) now validate settings
without activating built-in provider runtimes. Windows tests exercise imports
in fresh processes, concurrent lookup, initialization failure and the MCP plan
estimate. This also covers Overture discovery and preflight. Live service
availability and latency improvements are outside these tests.

## Task 1 - Project MCP tools (Phases 2, 3, 4 and 12)

The projects group includes eight tools and a planning prompt. The client
test covers draft confirmation, source registration, snapshot pinning,
offline acquisition, retry and status, including refusal of unidentified
licences even with confirmation. Registration alone grants no access.
This does not integrate arbitrary pipeline providers into project acquisition.

## Field verification follow-up

Phase 1 adds an unprivileged Windows junction recovery case alongside real
symlink tests. CI requires the latter on Windows. Local symlink restrictions
remain. Two concurrent runs of 12 fetch contract cases passed with explicit
cold-start allowances. Production deadlines and latency tests are unchanged.
This sample does not exclude timing failures under other workloads.

## Task 2 - PDF evidence (Phases 4, 5 and 12)

Implemented for source fetching and inline MCP evidence checks. Offline fixtures
cover text, first matching page, no cross-page matches, table candidates, scans,
tampered copies, malformed and encrypted inputs, missing dependencies, cancellation,
limits and a rejected refresh. The CLI planner and project prompt share the PDF route.
The optional dependency is separate from the base installation.
A [reviewed USGS fact sheet](../live-checks.md#verify-a-reviewed-usgs-report)
exercises a page-one match, altered year rejection and MCP dataset reload.
A valid replacement invalidates a stale quote on recheck in offline tests.
[Selected PDF grids](../live-checks.md#select-a-complex-pdf-table) recover the
USGS Table 2 body with six two-row spans. Offline tests exercise merged
headers and guided borderless layouts. [Page joins and scan review](../live-checks.md#reconstruct-table-pages)
are implemented for aligned digital tables and upright ruled scans. The
16-page [WARN check](../live-checks.md#check-the-california-warn-discrepancy)
reconciles all monthly counts and totals when the marked cancellation is
counted separately. A rasterized crop exposed an OCR digit error. With
opt-in [restoration](../live-checks.md#restore-a-scanned-grid), a deliberately
faded, blurred and rotated variant matched 72 digital cells. General accuracy
is unverified.
[Column checks](../live-checks.md#compare-extracted-totals) detected the raw
WARN mismatch. Grouped decimal sums and missing labels have fixture coverage.
[English line recognition](../live-checks.md#review-a-handwritten-line) matched
one published example and its synthetically damaged copy. Field accuracy and
automatic segmentation remain unverified.
[Comparison](../live-checks.md#compare-handwriting-readings) withheld all
44 damaged digit strings in a multi-writer stress test. Individual
readings remain visible. [Automatic table roles](../live-checks.md#infer-table-roles)
reproduced the WARN grand discrepancy for two aligned English tables.
[Structural selection](../live-checks.md#interpret-unfamiliar-grids) worked on
two generated layouts. [Digit recovery](../live-checks.md#review-badly-degraded-numeric-fields)
suggested 17 of 44 damaged strings, two incorrectly. Manual review is required.
[Local page review](../live-checks.md#local-pdf-review) adds opt-in English OCR
and ruled table candidates. A rendered USGS passage, an image-only fixture,
a complete synthetic grid and an incomplete grid were checked. Automatic
row ingestion and CLI-only quote verification remain out of scope.

## Task 3 - Geometry-producing stages (Phase 6, partial)

Five registered pipeline stages implement local buffers and proximity coverage,
intersection and difference against polygon masks, and whole-layer dissolve.
Offline tests cover distances, topology, seam consent, credits, rejected inputs,
cancellation and the [CLI export](../../examples/pipelines/road-coverage.yaml).
See [scope and limits](../architecture.md#derived-geometry). No travel time,
population estimates, grouped aggregation, 3D construction, general projection
conversion or continental-scale guarantees. Phase 6 remains open.

## India field checks (phases 4, 5 and 6)

[India workflows](../india-workflows.md) cover local PIN directory review,
time-stamped incident snapshots and regional single-page OCR. A Mumbai
loopback graph, a public address candidate and a controlled Devanagari
scan were exercised. Government metadata matched the fixture columns.
Direct CSV access was blocked. Live incident coverage, journey accuracy
and real-world OCR accuracy remain unverified.

## Task 4 - Network travel (Phase 6, partial)

Self-hosted OSRM and Valhalla route summaries and Valhalla time contours
have offline HTTP contract tests. MCP tests cover confirmation and persisted
estimate evidence. See [setup](../onboarding.md#travel-estimates).
[Self-hosted OSRM on Monaco](../live-checks.md#reproduce-the-monaco-graph-check)
passed pipeline reload with credited estimates. A failed route followed by a
successful retry and cache reuse is tested offline. The self-hosted
[Valhalla comparison](../live-checks.md#reproduce-the-valhalla-comparison)
matched the Monaco engine response after reload. The [historical drive](../live-checks.md#compare-real-elapsed-times-in-seattle)
yielded 12 matched windows out of 25, with 121.671 s mean absolute error
per 300 s. [NYC link calibration](../live-checks.md#evaluate-nyc-traffic-calibration)
reduced held-out mean absolute error from 129.42 s to 47.72 s on one
December 2026 link under explicit unit assumptions. Two archived
[Chicago segments](../live-checks.md#compare-chicago-and-nyc) showed smaller
improvements against speed-derived durations. Generalized prediction,
rerouting around an active Austin report and live contours remain unverified.
The [Austin run](../live-checks.md#austin-graph-and-live-reports) joined a live
feed to a local graph with no active reports. A separate archived-location
simulation returned a checked detour. Offline tests cover a second exclusion.
[Detour review](../live-checks.md#review-a-candidate-detour) verified an
alternative on a real Monaco graph with a simulated incident.
[Recent Austin incidents](../live-checks.md#inspect-austin-incidents) are
available as separate observations. One live sample passed.
Other graphs, snapping quality, traffic and graph rights remain
operator checks. No graph hosting, matrix solver, itinerary or OSRM contours.

## Task 5 - Raster and STAC (Phase 7, partial)

Implemented lazy discovery, bounded STAC GET search and point or polygon
enrichment from one approved GeoTIFF band. Offline tests use synthetic COGs
and simulated HTTPS for sparse reads, budgets, cancellation, changed assets,
rights, footprint, grid, nodata, persistence and MCP confirmation.
See [setup](../onboarding.md#raster-enrichment) and [limits](../architecture.md#raster-input).

The opt-in Earth Search test read one Sentinel-2 Collection 1 red-band sample
through a direct item lookup, WGS84 UTM zone 32N and bounded TIFF ranges.
Search pagination and missing GDAL layout markers still fail closed.
Wider catalogue support, resource use and real-world accuracy remain unverified. No cloud masking, calibration,
mosaics, multi-date analysis, spectral indices or raster export. Phase 7 remains open.

## Task 6 - Map review (Phase 9 precursor)

`export.map_preview` produces a standalone HTML review map. The checkout demo
can retain it. Confidence and building-match views, source and evidence
inspection and optional raster tiles have been exercised in headless Chrome
with a synthetic dataset and intercepted tile requests. Tests cover publication,
untrusted text, missing coordinates, refused geometry, credits and script hashes.
See [setup](../onboarding.md#map-preview). Live tile availability, other browsers,
print layout and professional cartography remain unverified.

## Task 7 - Vector delivery and scale (Phase 5, partial)

Pipeline export supports GeoPackage and optional GeoParquet. See
[vector export](../architecture.md#vector-export) and `test_formats.py` for
native reload, evidence, checksums, invalid geometry and overwrite checks.
The optional `tiles` extra adds [PMTiles vector previews](../onboarding.md#pmtiles-vector-previews).
Offline tests decode the archive and verify the original records, hashes and
non-overwrite behavior. Tests cover clipped lines, holes, multipart geometry, seam checks and quantization loss. The road-coverage CLI example with two appended tile stages produced
valid decoded road lines and buffered polygons at zoom 10. The tile stage also supports explicit XYZ summaries
and larger inputs. Tests recover original coordinates, check heights,
reject unclosed rings and decode 5,001 distinct points at zoom 10.
A separate Windows run exported 100,000 synthetic points at zoom 10 in
44.34 seconds (stage only). All IDs decoded once and both file hashes
matched the manifest. This does not measure dense lines or polygons.
No general binary reader or raised pipeline-wide stage limit.

Run `uv run --all-packages --extra parquet python tools/benchmark_formats.py`.
Windows Python 3.12, median of three runs per size, synthetic string IDs
with 10% repeats, including database setup, transfer and result collection.
Python Counter versus single-thread DuckDB 2.0.0 took 0.0286 vs 0.2065 s
at 100k and 0.5182 vs 1.6819 s at 1M. Counts matched. This measures
duplicate ID grouping only. Full record throughput, spatial deduplication
and out-of-core execution remain unverified.

## Task 8 - Dataset change tracking (Phase 5)

`report.diff` compares two records stages and publishes Markdown and JSON.
`geoproduct diff` reads records from two successful runs and prints either
format. See [comparison semantics](../architecture.md#record-snapshot-comparison)
and `test_changes.py` for saved runs, checkpoint corruption, stable IDs,
building decisions, typed attributes, invalid coordinates and seam cases.
Requires comparable ID namespaces and coverage. No fuzzy resolution,
source-table diff, trend scheduling or independent raw artifact reader.

## Task 9 - Skill effectiveness (Phase 12, partial)

Six cases have a [paired protocol](../evaluations.md#paired-effectiveness-protocol).
Five advisory pairs were graded (24/31 without guidance, 31/31 with it).
The original CLI pilot was blocked. The follow-up pair ran both arms successfully.
No general improvement, automatic invocation or cross-model result is established.

## Consolidated preview review after PR #21

Review base `f2881f3` includes Tasks 1-9 through PRs #13-21. The fixes
below are local review changes. Use the preview for supervised, single-user
offline evaluation. Keep live use and unattended deployment gated.

| Task | Evidence and scope | Remaining decision or check |
|---|---|---|
| 1 Project MCP | `test_projects.py` exercises all eight tools via an MCP client and the permission boundary. | Test the intended desktop host and a permitted live source before remote use. |
| 2 PDF | `test_pdf_evidence.py` uses synthetic documents and page-specific excerpts. | Check representative reports manually. Local OCR and grid output require human review. |
| 3 Geometry | `test_geoprocess.py` and the refresh workflow check operations, seam policy, metre buffers and calculation evidence. | Respect the local 2D limits. No general reprojection or global accuracy claim. |
| 4 Travel | `test_travel.py` checks mock engine contracts, cancellation and malformed responses. | Verify the actual graph version, permissions and snapping before relying on results. |
| 5 Raster | `test_stac.py` checks window reads, costs, missing cells and changed assets. | Test approved live storage and representative grids. No automatic scaling or mosaics. |
| 6 Preview | A synthetic buffer was selected in headless Chrome. The input evidence was visible and no external requests were observed. | Check other browsers and optional tiles separately. Share only authorized evidence. |
| 7 Formats | `test_formats.py` checks native reload, credits, hashes and overwrite refusal. | No general binary importer or million-record pipeline claim. |
| 8 Changes | `test_changes.py` checks identity, displacement, checkpoint integrity and saved comparisons. | Confirm comparable coverage and ID stability before interpreting changes. |
| 9 Skill | [Five text pairs](../evaluations.md#paired-effectiveness-protocol) have recorded rubric evidence. | Repeat the Sample Town pair with blind graders. An ordinary fixture test cannot measure agent lift. |

The offline refresh test compares two snapshots, buffers the newer point,
checks evidence in the review page and verifies the GeoPackage and provenance
hashes. The project acquisition lifecycle remains separate. The new
`test_review_boundaries.py` guards against ambiguous IDs across seven stages.
Affected stage versions advance to invalidate prior reuse on resume. Existing
completed runs remain historical and must be regenerated for updated reports.

### Verification on the local review changes

- Windows Python 3.12.16 with Overture, PDF, raster and Parquet extras,
  one fresh shared publication registry, 1,186 passed and 13 skipped
  (live services, optional Rust and unavailable symlink permissions).
- Ubuntu under WSL, Python 3.12.16, locked default install and one fresh
  shared registry, 1,153 passed and 46 skipped (live and optional components).
- The focused Windows run passed 170 tests. Both platforms passed strict
  mypy, Ruff lint and formatting. These results cover local fixes after
  the merge, not a new remote CI run.
