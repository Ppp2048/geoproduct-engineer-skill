# Changelog

Notable changes to `geoproduct-core`, `geoproduct-mcp` and the `geoproduct-engineer` Agent Skill, which are released together under one version. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow the policy in [docs/releasing.md](docs/releasing.md).

## [Unreleased]

- Route ordinary change, raster, buffer, PDF and preview requests consistently
  through CLI and MCP. Add offline tiled review, XYZ inspection, embedded
  source coordinates and one bounded Overture range retry.
- Document [opt-in live checks](docs/live-checks.md) and scoped skill trials.

- Add optional PMTiles vector previews, broader export planning, pinned STAC
  item lookup, explicit UTM point sampling and a terminal trial preflight.
- Add opt-in PMTiles height summaries and larger bounded previews, parallel
  verified Overture reads and blind CLI evaluation packets.
- Improve Overture timeout diagnostics and initialize test readers after Parquet loads.

- Add pinned offline Overture project mirrors and optional UTC source update
  windows. Preserve acquisition evidence when callers reuse request objects.

- Add policy-aware public Overture project acquisition with explicit network
  approval, replayable record capture and whole-feature AOI selection.

- Limit public Overture downloads and worker execution per scan. Re-sync the
  Overture extra for the metered fsspec reader. See [limits](docs/configuration.md#overture-maps).

- Add opt-in Overture STAC pruning, remote file and result limits, and live
  checks for buildings, places and transportation. Remote scans of more than
  32 partitions now require an index that narrows the selection or a local
  mirror. Preserve raw blank address fields without rejecting valid places.

- Bind public Overture scans to a single partition listing and reject missing,
  duplicate or ambiguous GeoParquet metadata. Add a live divisions pipeline check.

- Reject duplicate provenance IDs in travel, raster, binary export and change
  stages. Binary exports also reject duplicate record IDs. Change reports
  identify their inputs and map reviews distinguish input location evidence.

- Added paired skill trials and assertion-level results for synthetic reviews, including Overture, PDF evidence and spatial buffers.

- Added `report.diff` and `geoproduct diff` for stable-ID dataset comparisons.

- Added pipeline GeoPackage and optional GeoParquet exports with hashed provenance.

- Added the optional raster extra, STAC search, bounded GeoTIFF range reads,
  point samples and polygon statistics. MCP requires approval before STAC access.

- Added a standalone MapLibre HTML review export and an optional map in the
  checkout demo. External tiles require an approved template and viewer opt-in.

- Added lazy self-hosted OSRM and Valhalla travel estimates and Valhalla
  isochrones. Pipeline estimates account for requests before MCP execution.

- Added five retry-safe spatial stages for metric buffers, polygon overlays,
  whole-layer union and proximity coverage. Derived records identify estimates
  and carry calculation evidence. Location gains an optional basis field.

- Added optional PDF evidence via the core `pdf` extra. A positive match keeps
  `verified` and adds the first matching page. Image-only PDFs remain unchecked.
  Local PDFs now share the 20 MiB fetch cap. Existing PDFs need a fresh fetch.

- Added the projects MCP group, eight tools and a shared planning prompt.
  Drafts require confirmed answers before persistence. Network access requires explicit approval.

The first release, planned as `0.1.0`.

### Added

- [Host onboarding](docs/onboarding.md) with task routing, scoped configuration generation, offline demo and one-shot GeoJSON checks.
- Lazy Overture discovery and planner support. Use `tools/start.py check --provider overture` to check the current interpreter without loading native code.
- Optional Overture Maps provider for pinned GeoParquet releases, local mirrors and
  synthetic Sample Town. Both collection stages retain per-theme credits. Deduplication
  now recognizes GERS site identifiers by default. Set `site_keys: []` to disable them.

- **Data contracts.** `geoproduct/v1` covers records, sources, evidence, building matches, confidence, datasets, pipeline specs, runs and errors. They are published as JSON Schemas in `schemas/v1/`.
- **Pipeline engine.**
  - Declarative YAML or JSON specs built from 18 registered stages.
  - A one-pass spec check.
  - Content-addressed checkpoints, resume with changed parameters, retries, cancellation and timeouts.
  - Errors outside any stage are recorded.
- **Stages.**
  - Collecting from providers, files or researched records.
  - Normalising, deduplicating with conflicts kept, and geocoding.
  - Matching building footprints, with a reason recorded for every uncertain match.
  - Enrichment, confidence scoring, validation and quality gates.
  - GeoJSON and CSV export with manifests, and Markdown and JSON quality reports.
- **Providers.**
  - The offline `fixture` provider, over the synthetic Sample Town.
  - `nominatim` and `overpass`, with throttling, caching, retries, a separate connect limit and the public services' usage policies.
- **The `geoproduct` command line**: `stages`, `stage`, `plan`, `run`, `resume`, `status`, `cancel` and `runs`.
- **The MCP server** (`geoproduct-mcp`):
  - 21 tools, 2 prompts and read-only resources;
  - stdio, and Streamable HTTP on loopback;
  - background pipeline runs;
  - confirmation above 25 external requests;
  - source fetching limited to public addresses and checked against `robots.txt`.
- **The Agent Skill** (`skills/geoproduct-engineer`): the method, 11 workflows, 6 references, two standard-library scripts (`check_dataset.py`, `score_source.py`) and evaluation cases.
- **Tests.**
  - Unit, integration, skill-drift and end-to-end tests that need no network: a research-to-export workflow, failure and recovery.
  - Opt-in live tests for the public OpenStreetMap services.
- **Release files.** The Apache-2.0 licence, documentation, contribution and security guides, and CI that builds and checks the packages.

### Fixed

These were found by the November 2026 audit ([docs/audit-2026-11.md](docs/audit-2026-11.md)), before the first release.

- **Deduplication (GP-02, GP-16, GP-17).**
  - A similar name nearby no longer merges records on its own, and records are never chained together through a third. Every pair in a merged group must match.
  - Identifiers are site-level (`site_keys`, none by default; register codes are named per dataset) or organisation-level (`organisation_keys`: website, phone, email, brand:wikidata, operator:wikidata). A merge needs site-level evidence (a shared site identifier, or an agreeing street address with a house number), compatible names, nearby positions, and no differing site-level identifier or address.
  - A `wikidata` item is no longer a site identifier by default. It is site-level only when listed in the new `wikidata_sites`, organisation-level when listed in `wikidata_organisations` or given by a record as its brand or operator, and of unknown meaning otherwise: a shared unknown item links records and merges nothing, and the stage notes count such items. `wikidata` cannot be a site key. Three branches tagged with their chain's item merged before.
  - A shared website, phone or email no longer merges records, however close and alike: it links them by `organisation_id`. A differing one no longer keeps a confirmed site apart: both values are kept.
  - A site-level value, or a Wikidata item of unknown meaning, carried by records shown to be different sites (farther apart than `max_distance_m`, at different addresses, or with different site identifiers) is treated as organisation-level.
  - Phone numbers match only when every digit does, after dropping extensions. Numbers under 7 digits are ignored. An international against a national form is unclear, and neither confirms nor blocks a merge. Numbers were compared by their last 8 digits, which matched numbers in different countries.
  - A field with several values (`A; B`, or phone numbers separated by `,`, `/`, `or`, `and`) is compared value by value. Two numbers in one field were read as one long number.
  - Look-alikes that do not merge stay separate, each marked `Possible duplicate of <id>` in its `limitations` with the reason.
  - `id_keys` still works: website, phone and email in it count as organisation-level, `wikidata` is classified item by item, other keys count as site-level.
  - The hospitals example keeps Sample Town's two hospital records apart, since they share only a website and nothing shows they are one site: it delivers five records instead of four, with no bed-count conflict. The fixture no longer describes them as one hospital mapped twice.
- **Overpass partial answers (GP-01).**
  - An answer whose `remark` reports a timeout or error, or that has no `elements`, is refused before it is cached, so a retry asks the server again.
  - A partial answer cached by an earlier version is fetched again.
- **Reused pipeline stages (GP-03).**
  - MCP pipeline status and results count stages reused from a checkpoint as finished, and list their outputs.
  - The call estimate for a resume leaves them out.
  - Summaries read "N of M stage(s) done, K reused from a checkpoint".
- **Skill evaluations (GP-19).**
  - [docs/evaluations.md](docs/evaluations.md) sets how the skill's test cases are run by hand. Run agents return reports as text, and the orchestrator saves them and records who produced and saved each file. A refused action is reported, never retried another way.
  - The skill's ground rules say the same: a refusal is an answer.
- **HTTP transport (GP-05).** The server now protects every loopback address it serves against DNS rebinding: a request whose `Host` header names another address is refused (421), and so is one whose `Origin` does (403). The MCP SDK did this by itself only for `127.0.0.1`, `localhost` and `::1`, so `--host 127.0.0.2` answered any `Host`.
- **Fetching (GP-10).** An IPv6 address that carries an IPv4 one is checked as that IPv4 address: the NAT64 prefix `64:ff9b::/96` and IPv4-compatible `::/96`, as well as IPv4-mapped addresses as before. `64:ff9b::7f00:1` (127.0.0.1 through a NAT64 gateway) counted as public.
- **Pending runs (GP-06).** `run_geo_pipeline` with a spec checks its providers before it records a run. A call refused for want of `confirm`, repeated, reuses the run it recorded the first time, and so does checking the same spec again with `create_geo_pipeline`: only a pending run that never started, of exactly the same spec and parameters, is reused. Each such call used to leave another pending run behind.
- **Cancelled tool calls (GP-07).** A tool call cancelled while its work was finishing could still store a dataset, or a fetched page, from its abandoned worker thread. Tools now check for cancellation before storing anything, and keep nothing.
- **Provider error answers (GP-07).** Only the first 4,000 bytes of an error answer are read, for its excerpt. The whole body was read, with no size limit.
- **Run event log (GP-04).** A line torn when a process died mid-write (including a character cut in half) is skipped when the log is read, so the `geoproduct://runs/{run_id}` resource still shows the run's events. The next event starts on a new line, where it used to be appended to the torn one.
- **Result previews (GP-09).** `get_pipeline_results` reads only the first five records or buildings of each stage's output, where it loaded every output whole.
