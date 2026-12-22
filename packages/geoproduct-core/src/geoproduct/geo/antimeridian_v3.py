"""Explicit bounded normalization for multipart and nested WGS84 geometries."""

from collections.abc import Callable
from typing import Any

from shapely.geometry import shape

from geoproduct.geo.antimeridian_v2 import MAX_FEATURES
from geoproduct.geo.antimeridian_v2 import normalize_feature_collection as normalize_v2
from geoproduct.geo.coordinates import validate_geometry

TRANSFORMATION = "antimeridian-shortest-path-split/v3"
MAX_COMPONENTS = 2_048
MAX_OUTPUT_PARTS = 8_192


def normalize_feature_collection(
    data: dict[str, Any], check: Callable[[], None] = lambda: None
) -> tuple[dict[str, Any], dict[str, int | str]]:
    """Normalize every explicit component with shared input and 3D work budgets."""
    features = data.get("features")
    if data.get("type") != "FeatureCollection" or not isinstance(features, list):
        raise ValueError("expected FeatureCollection")
    if "bbox" in data or len(features) > MAX_FEATURES:
        raise ValueError("source bounding box or feature count is unsupported")
    positions, comparisons, components, output_parts = [0], [0], [0], [0]

    def visit(geometry: Any, nesting: int = 0) -> tuple[dict[str, Any], int]:
        check()
        if nesting > 64 or not isinstance(geometry, dict):
            raise ValueError("invalid geometry or excessive nesting")
        kind = geometry.get("type")
        if kind in {"Point", "LineString", "Polygon"}:
            components[0] += 1
            if components[0] > MAX_COMPONENTS:
                raise ValueError("component count exceeds normalization limit")
            single = {
                "type": "FeatureCollection",
                "features": [{"type": "Feature", "geometry": geometry}],
            }
            result, evidence = normalize_v2(
                single, check, _position_budget=positions, _comparison_budget=comparisons
            )
            normalized = result["features"][0]["geometry"]
            output_parts[0] += (
                len(normalized["coordinates"])
                if normalized["type"] in {"MultiLineString", "MultiPolygon"}
                else 1
            )
            if output_parts[0] > MAX_OUTPUT_PARTS:
                raise ValueError("output part count exceeds normalization limit")
            return normalized, int(evidence["changed_features"])
        if kind == "GeometryCollection":
            if set(geometry) != {"type", "geometries"} or not isinstance(
                geometry["geometries"], list
            ):
                raise ValueError("invalid geometry collection")
            children = [visit(child, nesting + 1) for child in geometry["geometries"]]
            return {"type": kind, "geometries": [child for child, _ in children]}, sum(
                changed for _, changed in children
            )
        atomic = {"MultiPoint": "Point", "MultiLineString": "LineString", "MultiPolygon": "Polygon"}
        if kind not in atomic or set(geometry) != {"type", "coordinates"}:
            raise ValueError("unsupported multipart geometry")
        flattened: list[Any] = []
        changed_count = 0
        for component in geometry["coordinates"]:
            result, changed = visit({"type": atomic[kind], "coordinates": component}, nesting + 1)
            changed_count += changed
            if result["type"] == kind:
                flattened.extend(result["coordinates"])
            elif result["type"] == atomic[kind]:
                flattened.append(result["coordinates"])
            else:
                raise ValueError("normalization changed component type unexpectedly")
        return {"type": kind, "coordinates": flattened}, changed_count

    output: list[Any] = []
    changed_features = 0
    changed_components = 0
    for feature in features:
        check()
        if not isinstance(feature, dict) or feature.get("type") != "Feature" or "bbox" in feature:
            raise ValueError("expected Feature without bounding box")
        geometry = feature.get("geometry")
        validate_geometry(geometry)
        result, changed = visit(geometry)
        validate_geometry(result)
        actual = shape(result)
        if actual.is_empty or not actual.is_valid:
            raise ValueError("normalized multipart geometry is empty or invalid")
        output.append({**feature, "geometry": result})
        changed_features += int(changed > 0)
        changed_components += changed
    return {**data, "features": output}, {
        "version": TRANSFORMATION,
        "changed_features": changed_features,
        "changed_components": changed_components,
    }
