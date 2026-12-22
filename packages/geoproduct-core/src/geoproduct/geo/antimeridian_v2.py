"""Bounded seam splitting with explicit 2D/3D shortest-path interpretation."""

import math
from collections.abc import Callable
from itertools import pairwise
from typing import Any

from shapely.affinity import translate
from shapely.geometry import LineString, Polygon, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import split, unary_union

from geoproduct.geo.coordinates import validate_geometry

TRANSFORMATION = "antimeridian-shortest-path-split/v2"
MAX_FEATURES = 10_000
MAX_POSITIONS = 100_000
MAX_FEATURE_POSITIONS = 2_048
MAX_CROSSINGS = 32
MAX_PARTS = 64
MAX_Z_COMPARISONS = 2_000_000


def _unwrap(
    positions: Any, *, ring: bool, budget: list[int], dimension: int, feature_start: int
) -> tuple[list[tuple[float, ...]], int]:
    result: list[tuple[float, ...]] = []
    crossings = 0
    for position in positions:
        budget[0] += 1
        if (
            budget[0] > MAX_POSITIONS
            or budget[0] - feature_start > MAX_FEATURE_POSITIONS
            or len(position) != dimension
        ):
            raise ValueError("position limit exceeded or coordinate dimensions differ")
        x = float(position[0])
        if result:
            previous = result[-1][0]
            x += 360 * round((previous - x) / 360)
            if abs(x - previous) == 180:
                raise ValueError("180-degree edge has ambiguous direction")
            if abs(float(position[0]) - float(positions[len(result) - 1][0])) > 180:
                crossings += 1
        result.append((x, *(float(value) for value in position[1:])))
    if ring and (len(result) < 4 or result[0] != result[-1]):
        raise ValueError("ring is not closed without winding around the world")
    if result and max(p[0] for p in result) - min(p[0] for p in result) >= 180:
        raise ValueError("geometry spans an ambiguous longitude range")
    return result, crossings


def _plane(rings: list[list[tuple[float, ...]]]) -> tuple[float, float, float]:
    """Require a unique, nonvertical plane for the entire 3D polygon."""
    points = [point for ring in rings for point in ring]
    x0, y0, z0 = points[0]
    coefficients: tuple[float, float, float] | None = None
    for p1 in points[1:]:
        dx1, dy1 = p1[0] - x0, p1[1] - y0
        if dx1 == 0 and dy1 == 0:
            continue
        for p2 in points[1:]:
            dx2, dy2 = p2[0] - x0, p2[1] - y0
            det = dx1 * dy2 - dx2 * dy1
            if abs(det) > 1e-12:
                a = ((p1[2] - z0) * dy2 - (p2[2] - z0) * dy1) / det
                b = (dx1 * (p2[2] - z0) - dx2 * (p1[2] - z0)) / det
                coefficients = a, b, z0 - a * x0 - b * y0
                break
        if coefficients is not None:
            break
        raise ValueError("3D polygon has no unambiguous nonvertical plane")
    if coefficients is None:
        raise ValueError("3D polygon has no unambiguous nonvertical plane")
    a, b, c = coefficients
    if any(
        not math.isclose(p[2], a * p[0] + b * p[1] + c, rel_tol=1e-9, abs_tol=1e-8) for p in points
    ):
        raise ValueError("3D polygon vertices are not coplanar")
    return coefficients


def _z_at(
    x: float,
    y: float,
    segments: list[tuple[tuple[float, ...], tuple[float, ...]]],
    comparisons: list[int],
) -> float:
    candidates: list[float] = []
    exact: list[float] = []
    for start, end in segments:
        comparisons[0] += 1
        if comparisons[0] > MAX_Z_COMPARISONS:
            raise ValueError("3D interpolation work exceeds limit")
        if start[:2] == (x, y):
            exact.append(start[2])
        if end[:2] == (x, y):
            exact.append(end[2])
        dx, dy = end[0] - start[0], end[1] - start[1]
        denominator = dx * dx + dy * dy
        if denominator == 0:
            if start[:2] == (x, y):
                candidates.extend([start[2], end[2]])
            continue
        t = ((x - start[0]) * dx + (y - start[1]) * dy) / denominator
        if (
            -1e-10 <= t <= 1 + 1e-10
            and math.isclose(x, start[0] + t * dx, rel_tol=0, abs_tol=1e-9)
            and math.isclose(y, start[1] + t * dy, rel_tol=0, abs_tol=1e-9)
        ):
            candidates.append(start[2] + t * (end[2] - start[2]))
    candidates = exact + candidates
    if not candidates or any(
        not math.isclose(z, candidates[0], rel_tol=1e-9, abs_tol=1e-8) for z in candidates
    ):
        raise ValueError("3D cut vertex has ambiguous elevation")
    return candidates[0]


def _normal_parts(
    geometry: BaseGeometry,
    *,
    polygon: bool,
    rings: list[list[tuple[float, ...]]],
    dimension: int,
    comparisons: list[int],
) -> dict[str, Any]:
    minx, _, maxx, _ = geometry.bounds
    boundaries = [x for x in (-180, 180) if minx < x < maxx]
    if len(boundaries) != 1:
        raise ValueError("geometry must cross exactly one antimeridian")
    pieces = list(split(geometry, LineString([(boundaries[0], -91), (boundaries[0], 91)])).geoms)
    expected = "Polygon" if polygon else "LineString"
    if not 2 <= len(pieces) <= MAX_PARTS or any(
        piece.is_empty or piece.geom_type != expected for piece in pieces
    ):
        raise ValueError("split produced unsupported components")
    expected_measure = geometry.area if polygon else geometry.length
    actual_measure = sum(piece.area if polygon else piece.length for piece in pieces)
    if not unary_union(pieces).equals(geometry) or not math.isclose(
        actual_measure, expected_measure, rel_tol=1e-12, abs_tol=1e-12
    ):
        raise ValueError("split did not preserve the interpreted geometry")
    segments = [(a, b) for ring in rings for a, b in pairwise(ring)]
    coordinates: list[Any] = []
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
        raw = mapping(piece)["coordinates"]

        def position(value: Any, shift: int = offset) -> list[float]:
            x, y = float(value[0]), float(value[1])
            output = [x + shift, y]
            if dimension == 3:
                output.append(_z_at(x, y, segments, comparisons))
            return output

        if polygon:
            coordinates.append([[position(value) for value in ring] for ring in raw])
        else:
            coordinates.append([position(value) for value in raw])
    output_geometry: dict[str, Any] = {
        "type": "MultiPolygon" if polygon else "MultiLineString",
        "coordinates": coordinates,
    }
    validate_geometry(output_geometry)
    if not shape(output_geometry).is_valid:
        raise ValueError("split result is invalid")
    return output_geometry


def normalize_feature_collection(
    data: dict[str, Any],
    check: Callable[[], None] = lambda: None,
    *,
    _position_budget: list[int] | None = None,
    _comparison_budget: list[int] | None = None,
) -> tuple[dict[str, Any], dict[str, int | str]]:
    """Split supported simple features; leave ambiguity and unsupported forms rejected."""
    features = data.get("features")
    if data.get("type") != "FeatureCollection" or not isinstance(features, list):
        raise ValueError("expected FeatureCollection")
    if "bbox" in data or len(features) > MAX_FEATURES:
        raise ValueError("source bounding box or feature count is unsupported")
    budget = _position_budget if _position_budget is not None else [0]
    comparisons = _comparison_budget if _comparison_budget is not None else [0]
    changed = 0
    output: list[Any] = []
    for feature in features:
        check()
        if not isinstance(feature, dict) or feature.get("type") != "Feature" or "bbox" in feature:
            raise ValueError("expected Feature without bounding box")
        geometry = feature.get("geometry")
        validate_geometry(geometry)
        if not isinstance(geometry, dict) or geometry.get("type") not in {
            "Point",
            "LineString",
            "Polygon",
        }:
            raise ValueError("normalization supports Point, LineString and Polygon only")
        if set(geometry) != {"type", "coordinates"}:
            raise ValueError("geometry members cannot be safely retained")
        kind = geometry["type"]
        coords = geometry["coordinates"]
        dimension = len(
            coords if kind == "Point" else coords[0] if kind == "LineString" else coords[0][0]
        )
        if dimension not in {2, 3}:
            raise ValueError("unsupported coordinate dimensions")
        normalized = geometry
        start_count = budget[0]
        if kind == "Point":
            budget[0] += 1
        else:
            raw_rings = [coords] if kind == "LineString" else coords
            shell, crossings = _unwrap(
                raw_rings[0],
                ring=kind == "Polygon",
                budget=budget,
                dimension=dimension,
                feature_start=start_count,
            )
            rings = [shell]
            shell_shape = (
                Polygon([p[:2] for p in shell]) if kind == "Polygon" and crossings else None
            )
            if shell_shape is not None and (not shell_shape.is_valid or shell_shape.is_empty):
                raise ValueError("polygon shell is invalid")
            for raw_hole in raw_rings[1:]:
                hole, hole_crossings = _unwrap(
                    raw_hole,
                    ring=True,
                    budget=budget,
                    dimension=dimension,
                    feature_start=start_count,
                )
                crossings += hole_crossings
                if shell_shape is not None:
                    candidates = [
                        [(p[0] + shift, *p[1:]) for p in hole] for shift in (-360, 0, 360)
                    ]
                    matches = [
                        candidate
                        for candidate in candidates
                        if shell_shape.contains(Polygon([p[:2] for p in candidate]))
                    ]
                    if len(matches) != 1:
                        raise ValueError("polygon hole is ambiguous or outside its shell")
                    hole = matches[0]
                elif hole_crossings:
                    raise ValueError("hole crosses seam without a crossing shell")
                rings.append(hole)
            if budget[0] - start_count > MAX_FEATURE_POSITIONS or crossings > MAX_CROSSINGS:
                raise ValueError("feature complexity exceeds normalization limit")
            if kind == "Polygon" and dimension == 3:
                _plane(rings)
            if crossings:
                if any(abs(p[0]) == 180 for ring in raw_rings for p in ring):
                    raise ValueError("input seam vertices in a crossing geometry are unsupported")
                if kind == "Polygon":
                    geom: BaseGeometry = Polygon(
                        [p[:2] for p in rings[0]], [[p[:2] for p in ring] for ring in rings[1:]]
                    )
                else:
                    geom = LineString([p[:2] for p in rings[0]])
                if (
                    not geom.is_valid
                    or geom.is_empty
                    or (kind == "LineString" and not geom.is_simple)
                ):
                    raise ValueError("unwrapped geometry is invalid or ambiguous")
                normalized = _normal_parts(
                    geom,
                    polygon=kind == "Polygon",
                    rings=rings,
                    dimension=dimension,
                    comparisons=comparisons,
                )
                changed += 1
        if budget[0] > MAX_POSITIONS:
            raise ValueError("position count exceeds normalization limit")
        output.append({**feature, "geometry": normalized})
    return {**data, "features": output}, {"version": TRANSFORMATION, "changed_features": changed}
