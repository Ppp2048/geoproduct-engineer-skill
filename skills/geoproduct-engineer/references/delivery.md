# Fieldwork and delivery

## The loop

Work through these steps in order. Small requests pass through several of them quickly, but none is skipped silently.

### 1. Understand the request

Pin down five things, because each one changes the result:

- **The entity, with inclusion rules.** "Major hospitals" needs a definition: a bed count, emergency care, or a public register's category. Say which you use.
- **The area, exactly.** A named boundary needs a source. Write a bounding box as `[west, south, east, north]` in longitude and latitude (WGS 84).
- **The attributes,** and which of them must be verified rather than merely collected.
- **The output and its use:** format, audience, publication or internal, and the precision needed.
- **The as-of date:** how fresh the data must be.

Ask the user only about choices that materially change the result. Otherwise make a sensible assumption and state it. Estimate the scale (tens, hundreds, thousands of entities), because it decides the cost and the approach.

For a persistent project, confirm inferred answers before saving the draft.
Preserve the source digest, request ID, artifact checksum and attribution with delivery.

### 2. Plan

Choose between calling tools directly and building a pipeline:

| Call tools directly when | Build a pipeline when |
|---|---|
| Exploring: what does the map have, what do sources say | The work will be repeated, scheduled or handed over |
| You need to judge between steps, for example inspecting candidates | It has many stages, or must be resumable after a failure |
| It is a one-off of a few steps | The user wants a reproducible record of how the data was made |

A common pattern: explore with tools, then encode what worked as a pipeline. For anything long or costly, show the plan (sources, steps, expected requests, outputs) before running it. The workflow guides below give the detailed method for each kind of task.

### 3. Choose sources

The server does not search the web. Find sources with your own tools (web search, other MCP servers) or take the user's files. Prefer, in rough order: official registers and government data; the organisation's own site; OpenStreetMap; open-data portals; documents and reports; aggregators. Rate each source on authority, accuracy, freshness, coverage, licensing, geographic precision and verifiability (0–3 each, with a rationale), and register it. The server computes the score; a licensing rating of 0 makes a source unusable. If no lawful source covers what was asked, say so rather than stretching a weak one. See [references/source-evaluation.md](source-evaluation.md).

### 4. Collect with evidence

- **Fetch before you quote:** `fetch_source_data` keeps a hashed copy, so your excerpts can be verified. Copy excerpts verbatim and keep them short.
- **Researched records** go in through `create_dataset` with their evidence. An excerpt that is not in the fetched text comes back `not_found`: fix the record, don't argue with the check.
- **Map data:** `search_osm_features` takes structured tags and an area (one query per tag set covers the whole area), and `get_building_footprints` gets building outlines. OpenStreetMap shows that something is mapped and where; it is not an authority on what the place is officially.
- **User files** come in through `create_dataset(file=...)`, or, for a fetched CSV or GeoJSON, `create_dataset(source_id=...)`.

The record format, evidence and confidence rules are in [references/evidence-and-confidence.md](evidence-and-confidence.md).

### 5. Resolve

Run `normalize_records`, then `deduplicate_entities`. Records merge only when site-level evidence confirms they are one place: a shared site identifier (a register code, with its key in `site_keys`, or a Wikidata item you checked names the facility, listed in `wikidata_sites`) or a matching street address with a house number. A shared website, phone or email is organisation-level: it links records by `organisation_id` but never merges them, and a differing one does not keep a confirmed site apart. A shared Wikidata item merges nothing until you classify it; see [entity resolution](../workflows/entity-resolution.md). Look-alikes left apart are marked `Possible duplicate of <id>` in their `limitations`, with the reason, for you to research. When merged records disagree, every value is kept under `conflicts` and the record is marked `conflicting`. Investigate conflicts that matter to the user (opening hours, capacity, status) with targeted research; don't pick a winner silently. Several sites of one organisation stay separate records.

### 6. Locate and match buildings

- **Geocode only what lacks a trustworthy location;** a coordinate from an authoritative source beats a geocode. Several candidates without a clear winner stay unresolved, and you compare them with your evidence before choosing.
- **`match_building_footprints`** returns `exact` (inside the footprint and confirmed by a name, address or identifier), `probable` (one plausible footprint, not fully confirmed), `ambiguous` (several), `approximate_point` (nothing confirms a nearby footprint) or `none`, each with reasons and candidates. Report probable and ambiguous matches as such. Only promote one with new evidence, such as the building's name or address on the footprint.

The thresholds and how to read the reasons are in [references/matching-rules.md](matching-rules.md).

### 7. Validate

Run `score_confidence`, then `validate_dataset` with the area and any domain rules (stops near streets, facilities inside the boundary), then `generate_quality_report`. Read the findings: each error is either a data problem to fix or research, or a limitation to report. In a pipeline, a `quality.gate` stage stops the run when thresholds are missed; place `report.quality` before the gate so the report survives.

### 8. Deliver

Export with `export_geo_dataset` (GeoJSON carries sources, evidence and a manifest; CSV is flat). Then answer in this shape:

```markdown
## Result
What was built, for which area and as of when; the files and where they are.

## Coverage and confidence
Counts by status (resolved, unresolved, conflicting) and confidence level. The quality score, with what lowered it.

## Needs attention
Each unresolved, ambiguous or conflicting record: what is uncertain, why, and what would settle it.

## Sources and licences
Each source, its tier, its licence, and the attribution the user must display.

## Method and limits
Assumptions, inclusion rules, what was not checked, and what was not executed (in CLI or method-only mode).
```

### Overture handoff

For Overture results, preserve release, theme, GERS identifiers, attribution
and contributor notices. Keep source confidence distinct from calculated
scores. Full intersecting geometries can extend beyond the requested box.
Label Sample Town outputs synthetic. Never present them as real observations.

Preserve the source digest and matching page for PDF excerpts. Disclose missing text and uncertain table structure.

For derived geometry, retain the estimate label, source credits and calculation evidence. Report empty overlay results and projection limits. Proximity coverage cannot establish travel time.

For travel, include the profile, graph version, request evidence and graph
credits. Label network metres, seconds and time contours as estimates.
Review coordinate disclosure before sharing the dataset and evidence.

For raster estimates retain the item and asset href, observation time, ETag,
licence, attribution, band, CRS, window, resampling, nodata and cell counts.
Distinguish a raw value from a calibrated measurement.

For visual review, use `export.map_preview` on validated records. Keep the
evidence and source credits in the HTML. Explain missing locations, estimates
and conflicts. Review disclosure before sharing. Leave external tiles off
unless the operator and viewer approve. Retain GeoJSON for data exchange.

For GeoPackage or GeoParquet use the pipeline stages `export.geopackage`
or `export.geoparquet` (requires the parquet extra). Deliver the data,
provenance and manifest together. Verify both file hashes and preserve
attribution. Do not request these formats from `export_geo_dataset`.

Compare successful runs using `geoproduct diff OLD NEW --stage NAME`
or add `report.diff` in a pipeline. Report overlapping categories separately.
Retain both sources and credits. Review old values for privacy before sharing.
Absence may reflect filtering and displacement may reflect corrected geocoding.
