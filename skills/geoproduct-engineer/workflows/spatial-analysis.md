# Spatial analysis: proximity, containment and measurement

Questions like "which schools are within 500 m of a bus stop", "which district is each clinic in", "how much park area per neighbourhood". The tools answer these deterministically on datasets you have built. Your job is to frame the question so the answer means what the user thinks it means.

## What the tools compute

| Operation | Tool or stage | Adds to each record |
|---|---|---|
| Nearby | `enrich_records(operation="nearby", reference_dataset_id, field, radius_m, categories)` / `enrich.nearby` | Count of reference features within the radius, nearest distance in metres, and up to `max_ids` nearest ids |
| Within | `enrich_records(operation="within", reference_dataset_id, field)` / `enrich.within` | The reference polygons containing the record (names or ids) |
| Measure | `enrich_records(operation="measure")` / `enrich.measure` | `area_m2` for polygons, `length_m` for lines, `perimeter_m` for polygons |
| Rule checks | `validate_dataset(rules=[near / within / not_within])` | Findings for records that break a relationship |

Distances and areas are metric, computed in a local projection centred on each feature: accurate to well under 1% within a few kilometres. All inputs and outputs are WGS 84 longitude and latitude.

## Steps

1. **Turn the question into operations.** "Schools within 500 m of a bus stop" means schools `nearby` stops with `radius_m` 500, then filtering the schools with a count of 1 or more. Write the question in this form and show the user if the wording was loose.
2. **Build both datasets for an area with a margin.** A record near the edge of the area has neighbours outside it. Collect the reference features for the area plus the largest radius you use, or the counts near the edge will be too low.
3. **Check the inputs** before analysing them: validated, deduplicated, with known location kinds. Analysis on a centroid-located dataset inherits the centroids' error, often tens of metres.
4. **Run the operations,** chaining datasets: each enrichment returns a new `dataset_id`.
5. **Summarise.** The tools enrich records; totals and shares are for you to compute from the exported data or the previews, and to state with the counts behind them.
6. **State the method and its limits** in the answer: straight-line distance, the radius, the area and margin, and the as-of date of each dataset.

## Questions the toolkit does not answer

| Question | Why not | Say or do |
|---|---|---|
| Actual journey or guaranteed arrival | A graph only estimates travel | Confirm conditions separately |
| Population served | No population data built in | Needs a population source; register it like any other |
| Calibrated imagery and spectral indices | Raw single-band samples only | Confirm calibration and cloud masks separately |

## Pitfalls

- **Edge effects:** see step 2.
- **Categories in the reference.** `nearby` counts every reference feature unless `categories` filters them. Counting "stops" that include disused ones changes the answer.
- **Polygons versus points.** `within` works on the record's representative point. A large polygon straddling two districts gets the one containing its point; say so when it matters.
- **Implying causation.** "Clinics are far from stops" is a measurement, not an explanation.

## Without the server

Explain the method and what it would compute, and estimate where you can from sources that state the numbers. Don't produce computed distances or areas you did not compute.

## Derived shapes

Use `spatial.buffer` per feature or `spatial.coverage` for combined proximity.
Require explicit EPSG:4326 longitude/latitude, 2D shapes and a positive distance_m
up to 10,000. Keep the layer local. The projection centre must be within 80 degrees
of the equator and the result within 50 km per axis of that centre.
Use `spatial.intersect` or `spatial.difference` against the union of a polygon mask
stage with explicit mask_crs. Review empty results in rejects. Use `spatial.dissolve`
for one union of the layer. Require approval for shortest-path/v3 seam splitting.
Retain original stages and deliver derived geometry as estimates with provenance.

## Network travel

Check the routing provider, approved graph, version, permissions and profile.
Use 1-100 explicit EPSG:4326 points. For one destination use `enrich.route`
with OSRM or Valhalla. For one whole-minute threshold (1-60) use Valhalla
`spatial.isochrone`. Report estimates, graph coverage and snapping uncertainty.
Without an approved service, leave travel unknown. Never substitute a buffer.

## Raster inputs

Check the STAC provider and approved collection. Ask for area, UTC time range,
item, asset, band and budget. Confirm disclosure, rights and attribution.
Use `enrich.raster_sample` for points or `enrich.zonal_stats` for polygon
centres on the native grid. Require valid 2D WGS84 input. Inspect masks, raw
units and scale before interpretation. Never report missing data as zero.
