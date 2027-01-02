# Implementation roadmap — preliminary decision gates

## Five product priorities after PR 42 (2027-01-02)

This is a product assessment against [main at 11dddcb](https://github.com/Ppp2048/geoproduct-engineer-skill/tree/11dddcb7d5a3783947c76cb94d7f2187923194e2).
The older phase numbers and reliability notes below are historical. Use
[implementation status](https://github.com/Ppp2048/geoproduct-engineer-skill/blob/11dddcb7d5a3783947c76cb94d7f2187923194e2/docs/implementation/implementation-status.md)
and the [current roadmap](https://github.com/Ppp2048/geoproduct-engineer-skill/blob/11dddcb7d5a3783947c76cb94d7f2187923194e2/docs/PROJECT_ROADMAP.md)
for delivery. The original registry, intake, Overture, STAC and MCP proposals
now have working slices. Preserve the documented deadline and publication
contracts. Do not plan another rewrite around those earlier open items.

**Selection rule.** Prioritize a result a non-specialist can verify, a reusable
contract for maintainers and a bounded integration. These are proposals,
not a market survey, integrations verified in this review or approvals to
send user data. See [candidate evidence](integration-candidate-catalog.md)
and [inventory limitations](geolibre-document-inventory.md).

### 1. One request, one reproducible project (phases 2, 5, 12)

Today intake, host setup, MCP and pipeline runs exist separately. Let a user
ask for nearby clinics and get a preview of questions, proposed sources,
network destinations and cost, then approve and receive a portable package.
Use one typed plan across CLI and MCP. Include input hashes, versions,
attribution, exclusions, QA, an offline replay command and a redacted run log.
Package references instead of restricted bytes. Check on a second machine
with networking disabled. Require the same feature identities and checksums
or a precise explanation of missing assets. Measure steps to first result.

### 2. Plug-in sources with a permission preview (phases 3, 4, 12, 13)

Build on the registry and pinned snapshots. Give maintainers one adapter
contract for coverage, version, attribution, byte and time budgets, preview,
capture and failure codes. Pilot an official national boundary source and
an OGC API Features service alongside Overture. Keep optional packages lazy.
Reuse the TerraLab checklist as test ideas and the SparkGeo inventory for
candidate discovery. Never grant an external MCP unrestricted filesystem
or network access. Require recorded pagination, schema drift, blocked licence,
quota and offline replay tests before listing an adapter as usable.

### 3. Evidence review from page to map (phases 4, 5, 8)

Connect the existing PDF comparison, structured QA and map preview. Selecting
a disputed value should show the source crop, page and cell, alternative
readings, matching geographic records and downstream effects. Keep crop
hashes and explicit reviewer decisions separate from extracted records.
First test a conflicting printed total and a misread facility identifier.
Require reversible corrections, no silent digit substitutions, no sensitive
crops in shared exports and measured false acceptance on unseen writers.

### 4. Explain how access changes (phases 4, 6, 7)

Join incident review, route geometry, raster samples and run differences.
Show which facilities lose access after a closure or flood scenario.
Start with two pinned graphs and time-stamped incident feeds. Isolate graph
engines behind the routing contract. Distinguish observed closures, assumed
buffers, modeled travel time and stale or missing coverage. Test parallel
roads, bridges, unreachable sites, expired events, nodata and replay.
A faster recommendation needs observed journeys and held-out error measures.

### 5. Publish an offline atlas from the same validated data (phases 9-11, 13)

The review map and tile exports provide a starting point. Offer professional,
artistic and analytical styles as distinct renderers over a common read-only
manifest. Pilot a local MapLibre viewer with PMTiles and an optional desktop
handoff. Verify source rights for fonts, styles, tiles and datasets separately.
Require no hidden requests, visible attribution, accessible legends, uncertainty
overlays and visual regressions across zooms. Benchmark dense polygons before
moving any rendering or processing kernel to Rust.

Start with the portable manifest in item 1. Items 2 and 3 can then evolve
independently. Items 4 and 5 consume their evidence. Keep external service
clients optional, pin recorded fixtures and assign one owner per contract.

No implementation is authorized by this research. Estimates and dates are intentionally
omitted until licensing, platform compatibility and product requirements are reviewed.

| Phase | Depends on / deliverable | Acceptance and minimum automated tests | Decision or risk |
|---|---|---|---|
| 0. Reliability | Existing audited core; address or explicitly accept RR-03/RR-04 | Offline suite, multi-process recovery and malicious-journal tests; deadline/cancellation tests on supported OSes | Unresolved publishing and fetch behavior gate later work. |
| 1. Intake and contracts | Phase 0; versioned requirements and project spec | Question flow covers AOI, purpose, style, data, CRS, quality, costs, licensing and offline/privacy; unresolved answers block scaffold | User decides defaults and approval boundaries. |
| 2. Source registry | Phase 1; source/coverage/licence/attribution/cost/freshness records | Fixtures for unknown or conflicting terms, attribution propagation, policy gating and immutable snapshots | Legal review and per-source terms required. |
| 3. Connectors | Phase 2; optional Natural Earth and pinned Overture adapters, then national sources | Offline contract and E2E import→normalize→QA→export, pagination/failure and mixed-licence cases | Native dependencies, versions and resource budgets. |
| 4. QA | Phase 3; expanded CRS, geometry, duplicate, coverage and provenance gates | Multi-region corpus, geographic/projected, invalid/missing data and measured large-data limits | QA reports uncertainty, not proof of accuracy. |
| 5. Normal map | Phase 4; separate MapLibre/GeoLibre evaluation and versioned style spec | Fixed fixtures/fonts, visual regressions, attribution, export and offline tests | Renderer, print output and licensing decision. |
| 6. Artistic + thematic | Phase 5; separate style packages, thematic/heatmap/terrain/3D candidates | Accessibility, visual regression, uncertainty and attribution; no hallucinated data | Resource/GPU cost and reproducibility. |
| 7. MCP orchestration | Phases 1–6; reviewed bounded client contracts and project setup | Schema compatibility, permissions, deterministic end-to-end tests, local and remote threat review | No arbitrary code/network access by default. |

The [candidate catalog](integration-candidate-catalog.md) and
[GeoLibre inventory](geolibre-document-inventory.md) are preliminary. Review the
relevant source terms and unresolved evidence for each integration decision; the
GeoLibre inventory is not an exhaustive review.

Research continuation gate: the pinned GeoLibre third-party licence document was reviewed
on 2026-12-03. Its gdal3.js CDN dependency and optional Mapbox terms require a concrete
offline/deployment and licensing decision; 165 indexed documents not fully
reviewed and the repository-wide link inventory remain prerequisites for exhaustive claims.
The pinned skill's project-export privacy and offline portability caveats should become
explicit renderer acceptance tests; its claims remain documentation-only until verified.

Research continuation gate (2026-12-03): TerraLab's pinned GIS-data and CRS slice suggests
source/attribution contracts, CRS suitability tests and explicit confirmation of unknown
CRS before conversion. Avoid automatic geometry repair or treating projected status as
proof of accurate measurement. SparkGeo's registry supplies leads, not vetted integrations;
independently pin each candidate and assess permissions, maintenance, dependency and data
licences before an optional adapter decision. Preserve separate professional, artistic and
thematic rendering workstreams, all consuming validated core data. Detailed crosswalk,
test gates and unfinished review scope are in the companion research documents.

Spatial-SQL research gate: consider a separately permissioned database or local analytical
adapter only after offline tests demonstrate axis order, CRS units, predicate boundaries,
zero-match rows, bbox overlap and preservation of invalid geometry. Record credentials,
remote AOI disclosure, provenance and separate database/extension/data licences. The
reviewed snippets include destructive repair examples and do not constitute production
validation. The later in-tree TerraLab reading review is complete; execution and
independent dependency verification remain open, as recorded in the catalog's ledger.

The 2026-12-04 continuation completes reading the 67 pinned in-tree skill files, not
independent dependency or runtime verification. Gate optional adapters on explicit CRS,
nodata, transformation, attribution, network permission and model-weight policies. Keep
professional, artistic and thematic rendering separate and downstream of validated,
provenance-bearing core data.

SparkGeo checkpoint (2026-12-04): prioritize robust source/attribution contracts and QA;
investigate Overture and controlled conversion as optional adapters. Defer duplicative
OSM MCP use and PostGIS adoption pending a licence clarification and permission review.
See the candidate catalog for pinned source evidence, bounded execution requirements and
remaining research. Registry health labels are not acceptance tests.

## Prioritized implementation sequence — 2026-12-05

1. **Reliability gate:** resolve RR-03 whole-lifecycle fetch deadline and cancellation
   without weakening SSRF controls; resolve RR-04 cross-process publishing, recovery and
   untrusted journal handling. Verify Windows/POSIX subprocess and crash scenarios.
2. **Intake and specification:** after the reliability gate, design versioned AOI,
   purpose, layers, CRS, quality, licence, cost, privacy and offline requirements.
3. **Registry and contracts:** define source/licence snapshots, attribution and connector
   interfaces; unknown rights or incompatible requirements remain explicit blockers.
4. **Validated data foundation:** build a multi-country and cross-continent offline corpus;
   extend coordinate/geometry QA, provenance and persistence before adding connectors.
5. **Connectors:** independently implement small local and optional Overture adapters,
   gated by per-source rights and offline contract tests; evaluate isolated conversion.
6. **Mapping:** only after validated datasets and provenance are available, develop
   professional maps; separately design artistic and thematic/data-visualization outputs,
   with reproducible styles and source credits.
7. **MCP orchestration:** expose bounded intake, data and map operations as their contracts
   mature; test permissions, failure recovery and untrusted responses.
8. **Rust implementation gate:** initial feasibility screening is complete. Python remains
   the implementation baseline; defer Rust implementation until representative workloads
   have been profiled and benchmarked. Compare optimized Python with an optional in-process
   kernel and a separate worker only where justified.

Each phase requires the preceding foundation where stated; QA and offline tests accompany
each phase rather than waiting for a final integration phase.

## Performance experiment and security gates — 2026-12-05

Phase 8 records the completed initial screening; implementation remains deferred until
profiles and benchmarks establish a bottleneck. Keep Python for CLI, MCP, policy, orchestration,
provenance and persistence. Compare existing Shapely/GEOS, improved Python batching, an
optional PyO3 batch kernel, and an isolated worker only for a measured hot path.

Benchmark plan: pin hardware, Windows/Linux, Python, compiler, dependency and dataset
versions; use reproducible local fixtures at small, medium and large sizes across countries,
geometry types, sparse/dense matches and invalid/CRS cases. Measure cold startup, warm
median and tail runtime, records/s, peak RSS, transfer/serialization time, thread scaling
and package/build size. Include end-to-end import → validation → spatial work → export,
not just the inner kernel. Use repeated runs, report distributions and resource settings.
Gate on exact record IDs, ordering and rejection/provenance parity, tolerance-defined
geometry and geodesic values, and correctness before speed. Set a workload-specific gain
and memory budget before experimenting; publish regressions and crossover sizes.

Unit, property and differential tests cover CRS axes, polar/antimeridian and boundary
cases, invalid geometries and finite coordinates. Contract/integration tests cover Arrow
schema/CRS metadata, streaming, Windows/Linux packaging and fallback. Inject worker crash,
timeouts, malformed buffers and cancellation; run security and performance regressions
with pinned offline fixtures. Do not equate a kernel win with an end-to-end win.

RR-03 remains a prerequisite: enforce a whole-operation deadline and cancellation,
including DNS, redirects and cleanup, preserving address/SSRF, Host and Origin checks.
RR-04 remains open: validate journal identities and path scopes before filesystem writes;
coordinate overlapping writers across processes and journal roots; prove idempotent crash
recovery and existing-data preservation. An experimental destination-lock prototype is not
integrated, and its existing tests do not establish safe journal recovery. Detailed
security material requires separate review before publication.
