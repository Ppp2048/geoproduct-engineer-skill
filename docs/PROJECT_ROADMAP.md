# GeoProduct Engineer project roadmap

This is the canonical product and engineering roadmap. It describes intended outcomes, not
authorization to execute work or a guarantee that features exist. For implementation details,
current limitations and evidence, read [implementation status](implementation/implementation-status.md)
and [architecture](architecture.md). [Decisions](decisions.md) record architecture choices.
The [preliminary research roadmap](https://github.com/Ppp2048/geoproduct-engineer-skill/blob/fef9d8bf77d5ffce7cacd2b7c89f068ace896c33/docs/research/implementation-roadmap.md)
uses earlier phase numbers and remains background evidence, not a competing schedule.

## Status and continuity

Statuses mean **Not started**, **In progress**, **Partially implemented**, **Implemented but not
fully verified**, **Verified complete**, or **Blocked/deferred**. A phase is complete only when
its scoped acceptance criteria and verification evidence are recorded. Statuses are based on
the inspected working tree, including uncommitted work; verify Git state and rerun applicable
checks before relying on them. Past test counts in the status document are historical.

**Active work:** Phases 1–5 remain partial, especially policy-aware acquisition and QA (4–5),
with an experimental Rust inspection slice under Phase 13. The deterministic intake and local
source foundation exist; they do not yet constitute the intended end-to-end platform. The existing
MCP server and skill expose earlier dataset workflows, not the complete project platform.

**Next priorities:** (1) review and verify the current uncommitted lifecycle, QA, migration and
local connector work on supported platforms; (2) close identified reliability and path-handling
limitations without weakening controls; (3) complete source policy and connector contracts with
offline failure and provenance tests; (4) measure workloads and establish broader Rust/Python parity
before delegating authoritative processing. Do not assume optional integrations are approved or licensed.

## Phase 1 — Reliability and security

**Partially implemented.** Existing guarded fetch, journaled publication, cross-process locks and
recovery have tests; local acquisition deadlines are cooperative and filesystem race, platform and
power-loss limits remain. Depends on existing core and threat-model review. Completion requires
tested crash and interrupted-publication recovery, locking, cancellation, deadlines and resource
limits; hostile input, path, symlink, SSRF and partial-download defenses; deterministic failure
injection and explicit guarantees on each supported OS. Never weaken protections to meet a deadline.

## Phase 2 — Project intake and specification

**Partially implemented.** Typed versioned specifications, deterministic questions, assumptions,
creation and reopening exist; natural-language extraction is not implemented. Depends on Phase 1
where persistence and execution require it. Completion requires reproducible project identity and
specification, purpose, AOI, layers, CRS, quality, outputs, cartography, performance, licence,
privacy and budget constraints; focused clarification without an LLM requirement; and offline
creation, reopening, migration and non-overwrite tests.

## Phase 3 — Source registry and licensing

**Partially implemented.** Source records, conservative usage decisions and immutable project
snapshots exist; provider availability, freshness and broader policy semantics remain incomplete.
Depends on Phases 1–2. Completion requires provider and dataset identity, spatial/temporal coverage,
formats, CRS, licence, attribution, restrictions, commercial permissions, cost, freshness, hashes,
change detection and provenance; explicit fail-closed decisions and offline enforcement tests.
Recorded terms are declarations, not legal advice.

## Phase 4 — Connectors and data acquisition

**In progress.** Synthetic, project-local GeoJSON and USGS summary-feed connectors exist, including
an opt-in live USGS smoke test. The optional Overture pipeline provider supports pinned
GeoParquet with per-theme operator approval. Project acquisition also supports
snapshot-pinned public Overture and local mirrors with whole-feature selection
and optional contributor update windows. OSM remains a
separate pipeline provider. Depends on Phases 1–3 and Phase 5
validation boundaries.
Completion requires capability discovery, policy and coverage checks, versioned source identity,
bounded acquisition, authentication where needed, retries, pagination, cancellation, partial-failure
handling and provenance. Evaluate Natural Earth, OSM, Overture, national/regional data, STAC,
satellite and elevation sources individually; require source-specific terms, offline contract
tests and separate live evidence. Preserve deterministic offline fixtures.

## Phase 5 — Data processing, QA and provenance

**Partially implemented.** The current project acquisition path supports WGS84 GeoJSON, structured
QA and provenance, lifecycle records and limited legacy reassessment; existing pipeline stages
also provide preparation, validation and GeoPackage and GeoParquet output. Depends on Phases 1–4. Completion requires explicit
format support including GeoJSON, GeoPackage and GeoParquet where justified; coordinate and CRS
validation/transformation, geometry and attribute checks, normalization, deduplication, AOI and
coverage assessment, structured quality reports and reproducible lineage. Tests must cover invalid,
mixed-CRS and failure cases. Never silently repair, discard, clip or reproject.

## Phase 6 — Spatial analysis and geoprocessing

**Partially implemented.** Existing stages include spatial enrichment, building matching and
measurements, plus 2D buffers, mask overlays, dissolve and proximity coverage.
Self-hosted routing and Valhalla contours have offline contract tests.
The complete analysis suite remains unverified. Depends on validated Phase 5 data.
Completion requires tested spatial joins, buffers, overlays, distance/area, routing, suitability,
indexing, terrain/hydrology, spatial SQL and scalable geometry operations with CRS and units explicit.

## Phase 7 — Raster and remote sensing

**Partial.** STAC item selection, windowed point samples and zonal statistics have offline tests.
Depends on Phases 3–5 and appropriate source
rights. Completion requires bounded raster/STAC ingestion, Sentinel-2/Landsat and elevation
workflows, reprojection/resampling, spectral indices, change detection, nodata handling, QA and
provenance, demonstrated with reproducible offline fixtures.

## Phase 8 — AI and object detection

**Not started** as an integrated project capability. Depends on Phases 5 and 7. Completion requires
object detection, image classification and feature extraction with pinned model/data terms,
evaluation, confidence and uncertainty, human review and conversion to geospatial features.
AI output is evidence requiring verification, not ground truth.

## Phase 9 — Professional cartography

The offline MapLibre dataset preview supports record review. Professional
layout, labeling and print evaluation remain separate milestones.

**Not started** as the intended rendering product. Depends on validated, provenance-bearing data
from Phases 3–5. Completion requires interactive maps, styles, labels, legends, layouts, print
exports and a separately evaluated MapLibre integration, with deterministic visual and attribution
tests. Renderers consume validated data and do not independently fetch arbitrary sources.

## Phase 10 — Artistic map generation

**Not started.** Depends on Phase 5 data and Phase 9 rendering contracts. Completion requires
reproducible artistic themes, terrain aesthetics, creative representations and reusable styles,
with tests for geographic fidelity, attribution and output reproducibility.

## Phase 11 — Thematic and data visualization

**Not started** as the intended rendering product. Depends on Phases 5 and 9. Completion requires
choropleths, heatmaps, statistical classification, legends, demographic and comparative multilayer
visualizations, tested for correct units, classification, uncertainty and accessible encoding.

## Phase 12 — MCP, skill and intelligent orchestration

**Partially implemented.** A reusable skill and MCP server support earlier source, dataset and
pipeline workflows. Project intake and pinned acquisition now have a scoped MCP interface.
Live connector verification and renderer orchestration remain open.
Depends on stable contracts from Phases 1–11 as each capability is exposed. Completion requires
small composable tools and end-to-end workflows, bounded permissions, progress/cancellation,
checkpoint/recovery, project-scoped memory, compact retrieval and independent review. Sub-agents
should have focused contexts where useful and authorized; independent evidence reduces correlated
assumptions but cannot eliminate bias.

## Phase 13 — Performance and deployment

**In progress.** Python remains the production orchestration and processing baseline. An optional
PyO3 Rust GeoJSON structural inspector and narrow point benchmark exist; acquisition optionally
uses the inspector with Python parity checks, while wheel packaging and Linux verification remain open. Depends on trustworthy
contracts and measured workloads across preceding phases. Completion requires profiling, repeatable
large-data correctness/parity and performance tests, CPU and native-memory measurement, controlled
parallelism, caching, incremental computation, Python/Rust packaging and platform support. Evaluate
Arrow/GeoArrow only where measured benefits justify complexity. No speedup is assumed.

## Cross-phase principles

- **Language boundaries:** Rust is the intended direction for measured computational hot paths;
  Python remains appropriate for orchestration, public APIs, integrations, MCP and AI. Preserve
  existing implementations until an alternative proves parity and meaningful benefit.
- **Context and memory:** use modular capabilities, progressive disclosure, structured project
  specifications, compact summaries, relevance-based retrieval, persisted decisions, checkpoints
  and reusable results. Store confirmed facts, assumptions and proposals distinctly. Project memory
  and session recovery are targets, not claims that a complete system already exists.
- **Filesystem and resources:** use bounded, safe paths; machine-readable manifests; change
  detection, caching and incremental processing; recoverable publication; and provenance. Document
  where filesystem races or blocking operations remain. Avoid unnecessary full-data parsing.
- **Independent verification:** use reproducible functional, security, performance, data and
  architecture reviews; use independent agents only when useful and authorized.
- **Efficiency:** prefer deterministic code for deterministic tasks, focused retrieval and
  appropriate models; apply observable token, tool, time and compute budgets and fail safely on
  exhaustion. Never trade away correctness, integrity or security silently.

## Evidence and updates

After meaningful work update [implementation status](implementation/implementation-status.md)
with changed behavior, actual test results, limitations and remaining work. Update this roadmap
when phase scope, dependencies or status changes, and record consequential decisions in
[decisions.md](decisions.md). Do not infer production readiness from file existence or passing
unit tests alone; distinguish offline tests, live tests and unverified platforms.
