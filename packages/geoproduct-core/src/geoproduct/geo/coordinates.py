"""Validation at geographic input and operational boundaries, without repairing data."""

import math
from typing import Any

from shapely.geometry import mapping
from shapely.geometry.base import BaseGeometry


def validate_finite_number(value: Any) -> None:
    """Reject values that cannot safely be used as a coordinate or metric number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("geometry: numbers must be finite")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        raise ValueError("geometry: numbers must be finite")


def validate_position(value: Any, *, require_geographic_range: bool = True) -> None:
    """Validate a two- or three-ordinate position.

    The default is longitude/latitude (WGS84) validation.  Callers that explicitly work
    with a different coordinate system can retain the structural and finite-number checks
    by passing ``require_geographic_range=False``.
    """
    if not isinstance(value, (list, tuple)) or len(value) not in (2, 3):
        raise ValueError("geometry: positions require two or three finite numbers")
    for number in value:
        try:
            validate_finite_number(number)
        except ValueError:
            raise ValueError("geometry: positions require two or three finite numbers") from None
    if require_geographic_range and not (-180 <= value[0] <= 180 and -90 <= value[1] <= 90):
        raise ValueError("geometry: coordinates outside longitude/latitude range")


def validate_geometry(
    geometry: Any, nesting: int = 0, *, require_geographic_range: bool = True
) -> None:
    """Validate GeoJSON-like geometry recursively without mutating or repairing it."""
    if geometry is None:
        return
    if nesting > 64:
        raise ValueError("geometry: collection nesting exceeds 64")
    if hasattr(geometry, "model_dump"):
        geometry = geometry.model_dump()
    if not isinstance(geometry, dict):
        raise ValueError("geometry: expected an object")
    kind = geometry.get("type")
    if kind == "GeometryCollection":
        children = geometry.get("geometries")
        if not isinstance(children, (list, tuple)):
            raise ValueError("geometry: geometries must be an array")
        for child in children:
            if child is None:
                raise ValueError("geometry: collection member must be a geometry")
            validate_geometry(child, nesting + 1, require_geographic_range=require_geographic_range)
        return
    depths = {
        "Point": 0,
        "MultiPoint": 1,
        "LineString": 1,
        "MultiLineString": 2,
        "Polygon": 2,
        "MultiPolygon": 3,
    }
    if not isinstance(kind, str) or kind not in depths:
        raise ValueError("geometry: unknown geometry type")

    def check(value: Any, depth: int) -> None:
        if not isinstance(value, (list, tuple)) or not value:
            raise ValueError("geometry: coordinates must be non-empty arrays")
        if depth:
            for child in value:
                check(child, depth - 1)
        else:
            validate_position(value, require_geographic_range=require_geographic_range)

    check(geometry.get("coordinates"), depths[kind])


def validate_shapely_geometry(geometry: Any, *, require_geographic_range: bool = True) -> None:
    """Validate every ordinate of a non-empty Shapely geometry.

    Shapely has already coerced source values, so this cannot recover an original boolean
    or string.  It does retain all coordinates, allowing the shared recursive validator to
    check finite values and, by default, WGS84 longitude/latitude bounds.
    """
    if not isinstance(geometry, BaseGeometry):
        raise ValueError("geometry: expected a Shapely geometry")
    if geometry.is_empty:
        raise ValueError("geometry: empty geometries are not supported")
    validate_geometry(mapping(geometry), require_geographic_range=require_geographic_range)
