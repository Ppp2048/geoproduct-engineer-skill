"""The built-in pipeline stages.

Pipelines can only use stages registered here (or in a registry a caller builds itself), so
a pipeline spec is configuration for reviewed code, never code.
"""

from geoproduct.engine.stage import StageRegistry
from geoproduct.stages.changes import report_diff
from geoproduct.stages.collect import (
    collect_buildings,
    collect_features,
    collect_file,
    collect_records,
)
from geoproduct.stages.formats import export_geopackage, export_geoparquet, export_pmtiles
from geoproduct.stages.geoprocess import (
    spatial_buffer,
    spatial_coverage,
    spatial_difference,
    spatial_dissolve,
    spatial_intersect,
)
from geoproduct.stages.output import export_csv, export_geojson, report_quality
from geoproduct.stages.prepare import (
    combine_records,
    deduplicate,
    geocode_records,
    normalize_records,
)
from geoproduct.stages.preview import export_map_preview
from geoproduct.stages.quality import quality_confidence, quality_gate, validate_dataset
from geoproduct.stages.raster import raster_sample, zonal_stats
from geoproduct.stages.spatial import enrich_measure, enrich_nearby, enrich_within, match_buildings
from geoproduct.stages.travel import enrich_route, spatial_isochrone

BUILTIN_STAGES = (
    collect_records,
    collect_file,
    collect_features,
    collect_buildings,
    combine_records,
    normalize_records,
    deduplicate,
    geocode_records,
    match_buildings,
    enrich_nearby,
    enrich_within,
    enrich_measure,
    raster_sample,
    zonal_stats,
    enrich_route,
    spatial_isochrone,
    spatial_buffer,
    spatial_intersect,
    spatial_difference,
    spatial_dissolve,
    spatial_coverage,
    quality_confidence,
    validate_dataset,
    quality_gate,
    export_map_preview,
    export_geojson,
    export_geopackage,
    export_geoparquet,
    export_pmtiles,
    export_csv,
    report_quality,
    report_diff,
)


def builtin_registry() -> StageRegistry:
    """A new registry holding every built-in stage."""
    registry = StageRegistry()
    for definition in BUILTIN_STAGES:
        registry.add(definition)
    return registry


__all__ = ["BUILTIN_STAGES", "builtin_registry"]
