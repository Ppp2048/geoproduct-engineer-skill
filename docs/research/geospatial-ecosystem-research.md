# Geospatial ecosystem research — preliminary, 2026-12-02

**Status: incomplete research, not an integration approval.** The GeoLibre repository
tree has been inventoried, but its documentation, nested examples, notebooks and external
links have not been exhaustively reviewed. The [document inventory](geolibre-document-inventory.md)
records that gap. Candidate licences, compatibility, maintenance and service terms need
version-specific due diligence before implementation. No integration was executed.

## Baseline and method

The [existing capability audit](../existing-product-capability-audit.md) describes a
pre-release core pipeline/CLI, MCP server and agent methodology, with offline fixture and
file workflows; RR-03 and RR-04 remain open. Reviewed the public READMEs and project-level
licence files of the three requested starting points, selected official documentation and
the existing product architecture. Public GitHub metadata and a recursive GeoLibre tree
were retrieved on 2026-12-02. Source material may evolve; source claims below are not
independent proof of production suitability. No dependencies were installed for this research.

## Starting repositories

- [TerraLabAI/geoai-skills](https://github.com/TerraLabAI/geoai-skills/tree/fa3d4f7a7dfd02f7b0324ddd6098811ccafff408): a set of GIS-agent instructions for QGIS, GIS data, spatial analysis, remote sensing, cartography, object detection and spatial SQL. [MIT licence](https://raw.githubusercontent.com/TerraLabAI/geoai-skills/main/LICENSE). Its instructions can inform skill design and evaluations, but source discovery, validation and code execution need independent safeguards. All 67 pinned in-tree skill-file paths were subsequently read; execution and independent dependency verification remain incomplete.
- [opengeos/GeoLibre](https://github.com/opengeos/GeoLibre/tree/674e680a47664e08187f3bed8a7436c1134c1efc): a browser/desktop/mobile/Jupyter GIS; project describes MapLibre, DuckDB-WASM, multiple renderers, processing and Python integration. [MIT project licence](https://raw.githubusercontent.com/opengeos/GeoLibre/main/LICENSE); [third-party terms](https://geolibre.app/third-party-licenses/) separately identify LGPL gdal3.js and externally loaded Mapbox terms. Selected excerpts of its [architecture](https://geolibre.app/architecture/), [project format](https://geolibre.app/project-format/), [MCP](https://geolibre.app/mcp/) and [formats](https://geolibre.app/data-formats/) suggest a promising external map-authoring target, not a substitute for audited data engineering. The MCP page describes headless project authoring and a separate opt-in live desktop relay. Compatibility is untested.
- [sparkgeo/geo-mcp-servers](https://github.com/sparkgeo/geo-mcp-servers/tree/74694696d75fd66ceaed29f094413a56d1157bc5): a catalog and skill for discovering geospatial MCP servers, not a single uniform server. [MIT licence for the catalog](https://raw.githubusercontent.com/sparkgeo/geo-mcp-servers/main/LICENSE) does not license or certify listed servers or their underlying data. Each requires separate review.

GitHub metadata observed: GeoLibre tree SHA above, non-archived, 9 open issues/PRs;
TerraLab non-archived, 0; Sparkgeo non-archived, 1. GitHub's combined count is not a
quality metric. Releases, individual issues and supported runtime matrices have not been
fully audited. The tree's 170 documentation-extension files include 5 fully reviewed,
5 partially sampled and 160 unreviewed; 165 are not fully reviewed. Repository-wide documentation in other
formats and recursive links remain uncounted. [Inventory](geolibre-document-inventory.md).

Continuation 2026-12-03: `docs/third-party-licenses.md` was read from pinned blob
`84a6b8582d8cb7f11072878d14a915efde9d7bbd`, and its three explicit links were opened.
It describes a bundled gdal3.js loader with remote WASM/data retrieval for georeferencer
export, and separately loaded Mapbox GL JS. This is a deployment and licensing finding,
not verification that the exact dependencies or builds are compatible. The remaining five
previously partial files have not been read completely. `674e680…` is the requested commit;
GitHub's tree API also accepts it as a tree lookup. The raw-content web reader returned
errors, while the GitHub blob API succeeded; no blanket source-inaccessibility is inferred.

Subsequent continuation: the pinned `skills/README.md`, `skills/geolibre/SKILL.md`, and
`skills/geolibre/references/project-json.md` were read in full. The skill describes a
headless MCP/Python project authoring flow, a 50 MB inline GeoJSON limit, local-path
portability limits, and external viewer-origin data exposure. Its project reference says
layer capabilities are UI declarations, not access control; it also describes native offline
package references as device-local. These are documentation claims, not independently
executed or source-verified guarantees. The inventory traces literal links from this batch;
relative links and the remaining documents are not yet systematically extracted.

## Candidate direction

Prioritize optional, testable adapters rather than putting all libraries into core:

1. Source registry and reliable publishing/fetching foundation; preserve current WGS84,
   source, evidence and error contracts. Resolve or explicitly accept RR-03/RR-04 first.
2. Local Natural Earth fixture adapter and version-pinned Overture GeoParquet subset;
   separate dataset terms and record source release, feature lineage and attribution.
3. Optional GDAL/PROJ or GeoPandas/Pyogrio stack for formats and reprojection; explicitly
   transform to WGS84 at the existing record boundary and retain native CRS metadata.
4. Optional DuckDB spatial for bounded columnar queries, benchmarked against current
   Shapely workflows; avoid a mandatory second execution engine without measured benefit.
5. MapLibre/PMTiles rendering adapter with separate style and data manifests; investigate
   GeoLibre project authoring as an optional MCP integration, not a security boundary.
6. Raster/STAC discovery and processing, then artistic and thematic rendering; defer H3,
   S2, PostGIS and ML until a concrete scale or analytical need justifies them.

See [candidate catalog](integration-candidate-catalog.md) and [roadmap](implementation-roadmap.md).

## Proposed boundaries and test strategy

Intake produces a versioned requirements document: purpose/audience, AOI and scale, layers,
style, freshness, output, CRS, quality, licensing, privacy, offline and cost constraints.
An agent must surface unresolved choices before creating a plan. A registry resolves a
versioned source/terms descriptor; connectors return normalized data plus immutable source
IDs, checksums, extent, CRS, retrieval/release time and explicit partial/failure status.
QA gates processing; core persists checked dataset manifests; rendering consumes a versioned
dataset and style manifest rather than calling providers directly. MCP exposes bounded
operations and approvals; separate normal, artistic and thematic renderers share provenance.
These are design proposals, not currently implemented interfaces.

Build a permanent offline corpus spanning continents, dense/rural/coastal/border areas,
points, lines, polygons, multiparts, raster and CRS transformations; include invalid,
duplicate, missing and out-of-range inputs. Every adapter needs fixture contract tests for
schema evolution, attribution/terms, coordinates, deterministic output, provider errors,
timeouts and size limits; then one reproducible import→QA→persist→export test. Rendering
requires fixed data/fonts/styles, attribution checks and image-diff tolerances. Add load
tests and MCP schema/security tests; never make live services mandatory in CI.

## Decision gates and gaps

Document-to-document GeoLibre review, actual linked-project licensing, binary dependency
licences, maintenance histories, OS/Python matrices, API pricing/rate limits, visual testing
and legal interpretations are unfinished. National datasets have jurisdiction-specific
terms and were not audited. Determine deployment, offline requirements, legal review owner,
CRS policy, target performance and preferred renderer before implementation. This study is
not exhaustive; do not use it as a claim that any adapter is production-ready.

## TerraLab and SparkGeo continuation — 2026-12-03

Historical checkpoint: the review statuses and lexical counts in this section describe
that date. The 2026-12-04 TerraLab ledger and parsed SparkGeo validation below supersede
the earlier unreviewed and unvalidated statements.

This is a **partial review**, not completion of the requested research. TerraLab's
inspected tree is pinned to [`fa3d4f7a7dfd02f7b0324ddd6098811ccafff408`](https://github.com/TerraLabAI/geoai-skills/tree/fa3d4f7a7dfd02f7b0324ddd6098811ccafff408).
The complete `skills/gis-data/SKILL.md` and the `crs-and-measurements` pointer were
read, together with the GIS data references, scripts and evaluation cases listed in
the [candidate catalog](integration-candidate-catalog.md). The other six substantive
skills and seven pointer skills remain unreviewed. Inventorying their paths does not
constitute a review of their contents.

The acquisition guidance covers source selection, formats, CRS and attribution. Its
evaluation cases include Overture acquisition, shapefile field limits, swapped axes,
unlabelled CRS and OSM obligations. These are useful test ideas, not demonstrated
GeoProduct Engineer functionality. The guidance also suggests geometry repair and
discarding parts; adopting that silently would conflict with preserving user geometry.
The measurement helper's projected-CRS classification alone does not establish suitable
units, area of use, or acceptable distortion. Attribution lookups are static and must
not substitute for current source terms. These are observations from the reviewed files,
not assessments of the entire project.

SparkGeo's registry was inspected at [`5cdbd527fdfac1fc9636d16b3c4bd79d95d0cdb4`](https://github.com/sparkgeo/geo-mcp-servers/tree/5cdbd527fdfac1fc9636d16b3c4bd79d95d0cdb4).
A lexical scan of `servers.yaml` counted 125 entries: toolkit 8, desktop GIS 11,
mapping 19, geocoding 20, routing 2, remote sensing 17, weather 13, database 3,
other 4, tracking 6, property 6, data access 12, directory 3 and general tools 1.
Its access labels count open 50, commercial 58, paywalled 10 and free 7. Both totals
sum to 125, but these are registry labels, not independent licence or pricing findings;
the YAML has not yet been schema-validated or reconciled against generated artifacts.
Two candidate repository landing pages were inspected; neither is sufficiently verified
for adoption. See the catalog for the distinction between leads and assessments.

### Preliminary crosswalk and acceptance gates

| Area | Reviewed external evidence | Existing product and proposed boundary | Acceptance gate |
| --- | --- | --- | --- |
| Acquisition and licensing | TerraLab `gis-data`; OSM and Overture server leads | Existing local and OSM ingestion; optional source adapters returning data and source/terms manifests | Offline fixtures for provider errors, attribution, version, provenance and output through QA and persistence. |
| CRS and QA | TerraLab CRS references and measurement helper | Existing coordinate checks; extend a versioned QA policy only after CRS requirements are agreed | Axis order, unknown CRS, unit, area-of-use, polar and distortion cases; never silently repair geometry. |
| Format processing | GDAL MCP repository landing page is a lead | Existing GeoJSON/CSV; optional isolated converter, not a mandatory core dependency | Pinned offline input/output fixtures, CRS and lineage round trips; separately assess native dependencies. |
| Professional maps | No rendering workflow reviewed in this batch | Separate renderer consuming validated core datasets and provenance | Fixed-data visual and attribution tests; verify supported exports. |
| Artistic maps | No workflow reviewed in this batch | Separate style/rendering package consuming validated data | Reproducible styles, provenance and visual regression. |
| Data visualization maps | No workflow reviewed in this batch | Separate thematic renderer consuming validated data | Classification, legend, uncertainty and visual regression tests. |
| MCP and intake | SparkGeo registry is a discovery index, not proof of implementation | Existing MCP interfaces; future bounded optional integrations and question-driven setup | Contract, authorization, failure, provider-terms and offline end-to-end tests. |

At this checkpoint, remaining work included the other TerraLab skill files, SparkGeo
schema validation and candidate assessment. Later progress and remaining dependency,
licence, deployment and service-term questions are recorded below and in the catalog.
GeoLibre's separate document and link review remains incomplete.

## TerraLab spatial-SQL continuation

Historical checkpoint: subsequent in-tree review is recorded under the 2026-12-04
continuation; independent execution and dependency verification remain incomplete.

The pinned `spatial-sql` directory's instructions, three references and five evaluation
cases were read; they were not executed. Seven remaining legacy pointer instructions were
also read. Exact blob IDs and the files still unreviewed are in the candidate catalog.
At this checkpoint the tree contained 15 skill directories and most substantive supporting
materials had not yet been reviewed. The later continuation records their in-tree review.

| Capability | Documented approach and existing gap | Proposed boundary and acceptance tests |
| --- | --- | --- |
| Spatial SQL | PostGIS/DuckDB examples inspect SRIDs, use explicit spatial predicates, index checks and row-count reconciliation. GeoProduct's existing audited workflow does not establish a PostGIS or DuckDB ingestion-to-export path. | Optional adapter, with read-only permissions by default; offline tests for boundary points, zero matches, mixed SRIDs, axis order, query plans where stable, output validation and provenance. |
| Source query and privacy | Examples read GeoParquet and remote Overture, or load data with GDAL. Remote execution can disclose AOI and credentials. | Connector with explicit network and credential policy; test remote failure, bbox overlap including enclosing geometries, attribution, pinned schema and reproducible local fixtures. |
| Geometry integrity | Some SQL and loader examples repair geometry or discard nonpolygon parts. | Shared QA and explicit user-controlled transformation; test invalid and collection inputs, preserving originals and reporting every rejected or changed part. |

Professional cartography, artistic styling and thematic visualization remain separate
proposed renderers consuming checked core datasets. The spatial-SQL examples alone do not
verify any of those rendering workflows. Dependency claims and version limits are recorded
in the catalog; none of the candidate tools has been approved for integration.

## TerraLab continuation — 2026-12-04

All 67 files in the 15 pinned TerraLab skill directories have been read across batches;
the file-level matrix is in the candidate catalog. This supersedes earlier statements
that these in-tree files remain unread. External dependencies and runtime behavior remain
incompletely verified; examples and evaluation cases were not executed.

| Area | Documented approach and existing gap | Proposed boundary and acceptance tests |
| --- | --- | --- |
| Spatial analysis | Joins, suitability, terrain and hydrology; the existing audit does not establish those complete raster and network workflows. | Optional adapters and core QA: predicate boundaries, CRS units, counts, nodata, and explicit loss and repair reports. |
| QGIS | GUI and headless processing; no verified product integration. | Isolated optional worker: version, plugin isolation, permissions, cancellation, output reload and lineage. |
| Imagery | STAC, scale, masks, grid alignment and classification; no proven end-to-end imagery workflow in the baseline. | Optional connector and raster QA: offline fixtures for nodata, CRS mismatch, offsets, zero denominators and provenance. |
| Object detection | Resolution screening and held-out scoring; inference remains unverified in the product. | Separate opt-in adapter: labelled cases, boundary matching, model-weight terms, privacy and lossy-cleanup records. |
| Professional maps | Layout, labels, credits and export checking. | Separate renderer over validated data: output reload, CRS, labels, credits and visual regression. |
| Artistic maps | No standalone artistic workflow established by this skill. | Separate proposed renderer; provenance, rights and visual tests. |
| Thematic maps | Choropleth normalization and classification. | Separate thematic renderer: denominators, nulls, fixed breaks, legends and accessibility. |

Renderers must consume validated, provenance-bearing core datasets. Agent installation
instructions and automatic geometry modifications are not adopted as product policy.

## SparkGeo registry and decision checkpoint — 2026-12-04

At [SparkGeo revision `5cdbd527fdfac1fc9636d16b3c4bd79d95d0cdb4`](https://github.com/sparkgeo/geo-mcp-servers/tree/5cdbd527fdfac1fc9636d16b3c4bd79d95d0cdb4),
PyYAML parsed 125 entries in 14 categories. JSON Schema Draft 2020-12 validation with
format checks returned **0 errors**; category cross-check returned **0 unknowns** and
URL uniqueness returned **0 duplicates**. These are local checks, not a fresh CI run.
Access labels: open 50, commercial 58, paywalled 10, free 7. Category counts: toolkit 8,
desktop GIS 11, mapping 19, geocoding 20, routing 2, remote sensing 17, weather 13,
database 3, other 4, tracking 6, property 6, data access 12, directory 3 and general
tools 1. Deployment: local 55, hosted 37, self-hosted 5, add-in 1, unknown 8, and
local+hosted 19. Each breakdown sums to 125.

The pinned health snapshot is dated 2026-12-01 and has 124 records: active 64, stale 21,
hosted 34, pending 2, archived 2, unreachable 1. One registry URL, BuddyGeo MCP, has no
health record; there are no extra health URLs. The checker classifies GitHub entries using
last push within 12 months and hosted entries by basic HTTP response, with `watch` marked
pending. This does not test MCP functionality, safety or present-day availability.
Registry schema, selected validation workflow, health checker, generation script,
contribution guidance, skill and analysis were inspected. The handwritten analysis
explicitly describes the 2026-12-01 snapshot of 124 servers; its commercial count 57
and geocoding count 19 are each one below the pinned registry's 58 and 20. The generator
uses the committed health snapshot and displays a missing status as a dash. The complete
README, remaining CI workflow sections and freshness check remain outstanding.

### Decision-ready summary

The existing product has offline-demonstrated local GeoJSON/CSV and fixture pipelines,
quality checks, persistence, exports and MCP interfaces. Live providers and
cross-process publication remain unverified or open, as recorded in the product audit.
Prioritize reliable source and attribution contracts and QA first; then evaluate an
Overture connector and controlled format conversion, followed by independently justified
imagery, routing and rendering capabilities. The candidate catalog records pinned
evidence and distinguishes leads from approvals.

Professional cartographic maps, artistic maps and thematic visualization are separate
future outputs, not established product capabilities. Any renderer consumes validated,
provenance-bearing core data. Defer duplicative OSM MCP integration without a specific
need; do not adopt the PostGIS candidate until its missing licence file and database
permissions are clarified. Before implementation, verify source-specific licences,
operational costs and retention, credential isolation, SSRF controls, path permissions,
timeouts, provider failures and reproducible offline contracts. No market-ranking claim
or production-readiness conclusion follows from this screening.

## Executive decision closeout — 2026-12-05

This is a practical decision baseline, not exhaustive research or integration approval.
GeoLibre suggests a separate project-authoring/rendering interface, but portability,
viewer-origin disclosure and third-party assets need testing. TerraLab provides useful
workflow and evaluation ideas; its 67 in-tree files were read, not executed, and automatic
repair or filtering must not become implicit behavior. SparkGeo is a discovery catalog,
not an assurance service. The current product remains a Python dataset-engineering
foundation with fixture-verified CLI/MCP paths, not a finished mapping platform.

Reuse existing Python, Shapely, contracts, provenance and offline testing; adapt ideas
from source manifests, guided intake and cartographic QA. Independently implement
project specifications, permission and validation policies, and connector contracts.
Evaluate optional GDAL, Overture and GeoLibre/MapLibre boundaries using pinned fixtures;
do not embed whole projects by default. Defer external MCP adoption, imagery inference,
PostGIS and Rust implementation until their gates are met. Initial Rust feasibility
screening is complete, as recorded below. No server, renderer or hosted
service has been approved. Production use still requires RR-03/RR-04 resolution,
provider-term review, security testing, reproducibility and measured performance.

| Capability | Existing foundation | Decision and concern | Acceptance evidence |
| --- | --- | --- | --- |
| Acquisition | Local files, fixtures, Nominatim and Overpass | Build connector contracts; evaluate Natural Earth and Overture adapters; licences and live envelopes vary. | Offline pagination, failures, source terms and attribution through export. |
| Vector/raster | Existing vector stages; raster not proven end to end | Keep core vector path; evaluate isolated GDAL/raster adapter, no mandatory new engine. | Malformed inputs, grid/nodata, resource limits and round-trip. |
| CRS/geometry | WGS84 validation and Shapely operations | Reuse checked boundary; optional PROJ conversion with explicit source CRS; never silently repair. | Axis, polar, units, unknown CRS, invalid and nested geometry. |
| Validation/provenance | Quality stages and source/evidence manifests | Extend independently with versioned QA and source registry. | Incorrect coordinates, missing terms, lineage and rejected transformations. |
| Professional maps | No verified renderer | Evaluate separate MapLibre/GeoLibre adapter; offline assets and licence review required. | Fixed inputs/fonts, attribution, export and visual regression. |
| Artistic maps | Unsupported | Defer separate renderer; verify asset rights and prevent invented features. | Reproducibility, rights, attribution and data integrity. |
| Thematic maps | Unsupported | Separate thematic renderer after QA; methods and uncertainty must be visible. | Denominators, classification, nulls, legend and accessibility. |
| MCP | Existing local MCP interface | Extend bounded orchestration independently; third-party MCP optional and untrusted. | Schemas, permissions, SSRF, cancellation, hostile outputs and provenance. |
| Storage/offline | Dataset storage and exports; cross-process recovery open | Retain foundation after RR-04; explicit cache, asset and offline policies. | Crash recovery, concurrent writers, no-network and checksum tests. |
| Automated tests | Offline suite and fixture pipelines | Expand a cross-country/continent corpus with deterministic fixtures. | Geometry, CRS, provider failures, licences and end-to-end reload. |

Initial Rust feasibility screening is complete; Python remains the orchestration baseline.
Rust implementation is deferred pending representative profiling and benchmarking.

## Rust feasibility decision — 2026-12-05

This section supersedes the earlier statement that Rust feasibility had not yet been
studied. **Decision: keep Python orchestration and the existing Shapely/GEOS baseline;
do not add Rust yet.** Profile representative workloads first, then consider a small,
optional batched native kernel only if correctness parity and end-to-end gains justify
the build and maintenance cost. No benchmark or Rust code was run in this study.

Observed code paths, not measured bottlenecks: `stages/collect.py` loads JSON as a whole
and validates records individually; `stages/output.py` materializes feature collections;
`geo/buildings.py`, `stages/spatial.py`, `stages/quality.py` and `resolve/dedupe.py`
combine Python loops with Shapely STRtree. Shapely already executes geometry operations
through native GEOS, so compare Python batching/vectorization and algorithm changes first.
Candidate experiments are bulk candidate filtering/spatial joins, streaming GeoJSON and
columnar validation, and independent batch QA; preserve ordering, rejection details,
coordinate rules, provenance and cancellation. CRS transformations and topological
geometry behavior require dedicated equivalence testing rather than an engine swap.

| Boundary | Advantages | Costs and recommendation |
| --- | --- | --- |
| PyO3 in-process module | Low per-batch transfer overhead and direct Python integration. | Native crash affects host; GIL release, ownership, Windows wheels and ABI need tests. First choice for a **measured**, CPU-bound batch kernel. |
| Separate worker | Crash isolation and enforceable process lifetime; fits hostile inputs. | Startup, IPC, cancellation, supervision and cleanup overhead; use only where isolation or deadlines justify it, without assuming it solves RR-03. |
| Arrow/GeoArrow | Columnar batches and a standardized in-process exchange interface; potential fewer copies. | Existing Pydantic/Shapely conversion and ownership may dominate; GeoArrow/GeoParquet versions and CRS metadata require contract tests. Benchmark, do not assume zero-copy end to end. |

WebSockets are not needed for computational acceleration. Existing status/cancel
interfaces and polling can support local workflows; introduce a pushed event transport
only for a demonstrated interactive requirement, with authentication, bounded queues,
reconnection, cancellation and privacy tests. Network transport is independent of
engine selection.

Research disposition: retain source/licence evidence, provider restrictions, GeoLibre
privacy and export limitations, TerraLab test ideas, SparkGeo candidate reviews and
open security findings. Older dated lexical counts and partial-review notes are historical
and superseded by the later parsed registry and in-tree TerraLab ledger; do not treat them
as current decisions. Retire repetitive exploratory notes from future decision summaries,
but preserve the existing record and required attributions. Third-party copied or modified
code requires its own notices and must not be represented as original work.
