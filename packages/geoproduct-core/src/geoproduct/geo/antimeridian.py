"""Explicit, bounded shortest-path normalization of simple WGS84 geometries."""

import json
import math
from collections.abc import Callable
from typing import Any, cast

from shapely.affinity import translate
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon, mapping
from shapely.geometry.base import BaseGeometry
from shapely.ops import split, unary_union

from geoproduct.geo.coordinates import validate_geometry

TRANSFORMATION = "antimeridian-shortest-path-split/v1"
MAX_FEATURES = 10_000
MAX_POSITIONS = 100_000


def _unwrap(
    positions: Any, *, ring: bool, budget: list[int]
) -> tuple[list[tuple[float, float]], int]:
    result: list[tuple[float, float]] = []
    crossings = 0
    for position in positions:
        budget[0] += 1
        if budget[0] > MAX_POSITIONS or len(position) != 2:
            raise ValueError("normalization requires bounded two-dimensional positions")
        x, y = float(position[0]), float(position[1])
        if result:
            previous = result[-1][0]
            x += 360 * round((previous - x) / 360)
            distance = abs(x - previous)
            if distance == 180:
                raise ValueError("180-degree edge has ambiguous direction")
            if abs(float(position[0]) - float(positions[len(result) - 1][0])) > 180:
                crossings += 1
        result.append((x, y))
    if ring and (len(result) < 4 or result[0] != result[-1]):
        raise ValueError("ring is not closed without winding around the world")
    if result and max(x for x, _ in result) - min(x for x, _ in result) >= 180:
        raise ValueError("geometry spans an ambiguous longitude range")
    return result, crossings


def _normal_parts(geometry: BaseGeometry, *, polygon: bool) -> dict[str, Any]:
    minx, _, maxx, _ = geometry.bounds
    boundaries = [x for x in (-180, 180) if minx < x < maxx]
    if len(boundaries) != 1:
        raise ValueError("geometry must cross exactly one antimeridian")
    pieces = list(split(geometry, LineString([(boundaries[0], -91), (boundaries[0], 91)])).geoms)
    expected = "Polygon" if polygon else "LineString"
    if len(pieces) != 2 or any(piece.is_empty or piece.geom_type != expected for piece in pieces):
        raise ValueError("split did not produce exactly two supported components")
    expected_measure = geometry.area if polygon else geometry.length
    actual_measure = sum(piece.area if polygon else piece.length for piece in pieces)
    if not unary_union(pieces).equals(geometry) or not math.isclose(
        actual_measure, expected_measure, rel_tol=1e-12, abs_tol=1e-12
    ):
        raise ValueError("split did not preserve the interpreted geometry")
    normalized: list[Any] = []
    for piece in pieces:
        left, _, right, _ = piece.bounds
        offset = (
            -360 if left >= 180 and right > 180 else 360 if right <= -180 and left < -180 else 0
        )
        shifted = translate(piece, xoff=offset)
        if (
            not shifted.is_valid
            or shifted.is_empty
            or shifted.bounds[0] < -180
            or shifted.bounds[2] > 180
        ):
            raise ValueError("split component is invalid or outside WGS84")
        normalized.append(shifted)
    output = MultiPolygon(normalized) if polygon else MultiLineString(normalized)
    if not output.is_valid:
        raise ValueError("split result is invalid")
    return cast(dict[str, Any], json.loads(json.dumps(mapping(output))))


def normalize_feature_collection(
    data: dict[str, Any], check: Callable[[], None] = lambda: None
) -> tuple[dict[str, Any], dict[str, int | str]]:
    """Split simple 2D geometries only under an explicit shortest-path contract."""
    features = data.get("features")
    if data.get("type") != "FeatureCollection" or not isinstance(features, list):
        raise ValueError("expected FeatureCollection")
    if "bbox" in data:
        raise ValueError("source bounding boxes require explicit recomputation")
    if len(features) > MAX_FEATURES:
        raise ValueError("feature count exceeds normalization limit")
    budget = [0]
    changed = 0
    output: list[Any] = []
    for feature in features:
        check()
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise ValueError("expected Feature")
        if "bbox" in feature:
            raise ValueError("feature bounding boxes require explicit recomputation")
        geometry = feature.get("geometry")
        validate_geometry(geometry)
        if not isinstance(geometry, dict) or geometry.get("type") not in {
            "Point",
            "LineString",
            "Polygon",
        }:
            raise ValueError("normalization supports Point, LineString and Polygon only")
        if set(geometry) != {"type", "coordinates"}:
            raise ValueError("geometry members cannot be safely retained through normalization")
        kind = geometry["type"]
        normalized_geometry = geometry
        if kind == "Point":
            if len(geometry["coordinates"]) != 2:
                raise ValueError("normalization supports two-dimensional points only")
            budget[0] += 1
        elif kind == "LineString":
            coordinates, crossings = _unwrap(geometry["coordinates"], ring=False, budget=budget)
            if crossings:
                if crossings != 1 or any(abs(x) == 180 for x, _ in geometry["coordinates"]):
                    raise ValueError("line has ambiguous seam crossings")
                line = LineString(coordinates)
                if not line.is_valid or not line.is_simple:
                    raise ValueError("line is invalid or self-intersecting")
                normalized_geometry = _normal_parts(line, polygon=False)
                changed += 1
        else:
            rings = geometry["coordinates"]
            shell, crossings = _unwrap(rings[0], ring=True, budget=budget)
            if crossings:
                if crossings != 2 or any(abs(p[0]) == 180 for ring in rings for p in ring):
                    raise ValueError("polygon has ambiguous seam crossings")
                shell_polygon = Polygon(shell)
                if not shell_polygon.is_valid or shell_polygon.is_empty:
                    raise ValueError("polygon shell is invalid")
                holes: list[list[tuple[float, float]]] = []
                for ring in rings[1:]:
                    hole, hole_crossings = _unwrap(ring, ring=True, budget=budget)
                    if hole_crossings:
                        raise ValueError("seam-crossing polygon holes are unsupported")
                    candidates = [[(x + shift, y) for x, y in hole] for shift in (-360, 0, 360)]
                    matches = [
                        candidate
                        for candidate in candidates
                        if shell_polygon.contains(Polygon(candidate))
                    ]
                    if len(matches) != 1:
                        raise ValueError("polygon hole is ambiguous or outside its shell")
                    holes.append(matches[0])
                polygon = Polygon(shell, holes)
                if not polygon.is_valid or polygon.is_empty:
                    raise ValueError("polygon is invalid")
                normalized_geometry = _normal_parts(polygon, polygon=True)
                changed += 1
            else:
                for ring in rings[1:]:
                    _, hole_crossings = _unwrap(ring, ring=True, budget=budget)
                    if hole_crossings:
                        raise ValueError("seam-crossing polygon holes are unsupported")
        if budget[0] > MAX_POSITIONS:
            raise ValueError("position count exceeds normalization limit")
        output.append({**feature, "geometry": normalized_geometry})
    return {**data, "features": output}, {"version": TRANSFORMATION, "changed_features": changed}
