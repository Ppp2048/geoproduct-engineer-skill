"""Checked geographic distances, areas, lengths and buffers in metres.

Measurements use a local equirectangular projection centred on the feature being measured.
Centring keeps the error second-order in the feature's size: well under 1% for anything up
to tens of kilometres across, which covers the street- and city-scale work this toolkit is
for. It is not meant for continental-scale geometry.  Unless a function is explicitly named
``*_unchecked``, coordinates are WGS84 longitude/latitude in ``(lon, lat)`` order and are
validated before calculation.  The unchecked helpers retain range-agnostic calculations only
for controlled data-quality diagnostics; they still refuse malformed or non-finite inputs.
"""

import math
from typing import Any

import numpy as np
import shapely
from numpy.typing import NDArray
from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry

from geoproduct.geo.coordinates import (
    validate_finite_number,
    validate_position,
    validate_shapely_geometry,
)

EARTH_RADIUS_M = 6_371_008.8
"""Mean Earth radius (IUGG)."""


def haversine_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Return the WGS84 great-circle distance between two ``(lon, lat)`` positions.

    The public API rejects boolean, malformed, non-finite and out-of-range ordinates.
    """
    _validate_position(lon1, lat1, api="haversine_m", label="first position")
    _validate_position(lon2, lat2, api="haversine_m", label="second position")
    return _haversine_m(lon1, lat1, lon2, lat2)


def haversine_m_unchecked(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Return a range-agnostic distance for controlled geographic-data auditing only.

    This preserves finite, numeric ``(lon, lat)`` requirements but deliberately does not
    enforce WGS84 bounds.  Operational pipeline paths must use :func:`haversine_m`.
    """
    _validate_position(
        lon1, lat1, api="haversine_m_unchecked", label="first position", geographic=False
    )
    _validate_position(
        lon2, lat2, api="haversine_m_unchecked", label="second position", geographic=False
    )
    return _haversine_m(lon1, lat1, lon2, lat2)


def _haversine_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlmb = math.radians(_wrap(lon2 - lon1))
    h = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def metres_to_degrees(metres: float, lat: float) -> float:
    """Return WGS84 degrees covering ``metres`` in every direction at ``lat``.

    ``lat`` is checked as a latitude and ``metres`` must be finite.  It is a geographic
    prefilter helper, not a projected-coordinate conversion.
    """
    _validate_number(metres, api="metres_to_degrees", label="metres")
    _validate_position(0.0, lat, api="metres_to_degrees", label="latitude")
    return _metres_to_degrees(metres, lat)


def metres_to_degrees_unchecked(metres: float, lat: float) -> float:
    """Range-agnostic geographic prefilter for controlled audit calculations only."""
    _validate_number(metres, api="metres_to_degrees_unchecked", label="metres")
    _validate_position(
        0.0, lat, api="metres_to_degrees_unchecked", label="latitude", geographic=False
    )
    return _metres_to_degrees(metres, lat)


def _metres_to_degrees(metres: float, lat: float) -> float:
    cos_lat = max(math.cos(math.radians(lat)), 0.01)
    return math.degrees(metres / EARTH_RADIUS_M) / cos_lat


class LocalProjection:
    """Equirectangular WGS84 projection centred on ``(lon0, lat0)``, in metres.

    :meth:`forward` accepts checked geographic geometries. :meth:`inverse` accepts local
    planar-metre coordinates, then checks that its returned geometry is valid WGS84.
    """

    def __init__(self, lon0: float, lat0: float) -> None:
        _validate_position(lon0, lat0, api="LocalProjection", label="centre")
        self.lon0 = lon0
        self.lat0 = lat0
        self._kx = math.radians(1) * EARTH_RADIUS_M * math.cos(math.radians(lat0))
        self._ky = math.radians(1) * EARTH_RADIUS_M

    @classmethod
    def around(cls, geom: BaseGeometry) -> "LocalProjection":
        _validate_geometry(geom, api="LocalProjection.around", label="geometry")
        return cls._around_validated(geom)

    @classmethod
    def _around_validated(cls, geom: BaseGeometry) -> "LocalProjection":
        centre = geom.centroid if not geom.is_empty else Point(0, 0)
        return cls(float(centre.x), float(centre.y))

    def forward(self, geom: BaseGeometry) -> BaseGeometry:
        _validate_geometry(geom, api="LocalProjection.forward", label="geometry")
        return self._forward_unchecked(geom)

    def inverse(self, geom: BaseGeometry) -> BaseGeometry:
        _validate_geometry(
            geom, api="LocalProjection.inverse", label="planar geometry", geographic=False
        )
        result = self._inverse_unchecked(geom)
        _validate_geometry(result, api="LocalProjection.inverse", label="result")
        return result

    def _forward_unchecked(self, geom: BaseGeometry) -> BaseGeometry:
        return shapely.transform(geom, self._forward)

    def _inverse_unchecked(self, geom: BaseGeometry) -> BaseGeometry:
        return shapely.transform(geom, self._inverse)

    def _forward(self, coords: NDArray[np.float64]) -> NDArray[np.float64]:
        x = (np.mod(coords[:, 0] - self.lon0 + 180.0, 360.0) - 180.0) * self._kx
        y = (coords[:, 1] - self.lat0) * self._ky
        return np.column_stack([x, y])

    def _inverse(self, coords: NDArray[np.float64]) -> NDArray[np.float64]:
        lon = coords[:, 0] / self._kx + self.lon0
        lat = coords[:, 1] / self._ky + self.lat0
        return np.column_stack([np.mod(lon + 180.0, 360.0) - 180.0, lat])


def distance_m(a: BaseGeometry, b: BaseGeometry) -> float:
    """Return the checked WGS84 shortest distance between two geometries, in metres."""
    _validate_geometry(a, api="distance_m", label="first geometry")
    _validate_geometry(b, api="distance_m", label="second geometry")
    return _distance_m(a, b)


def distance_m_unchecked(a: BaseGeometry, b: BaseGeometry) -> float:
    """Return a range-agnostic geometry distance for controlled audit calculations only."""
    _validate_geometry(a, api="distance_m_unchecked", label="first geometry", geographic=False)
    _validate_geometry(b, api="distance_m_unchecked", label="second geometry", geographic=False)
    return _distance_m(a, b)


def _distance_m(a: BaseGeometry, b: BaseGeometry) -> float:
    projection = LocalProjection._around_validated(shapely.union(a.centroid, b.centroid))
    return float(projection._forward_unchecked(a).distance(projection._forward_unchecked(b)))


def area_m2(geom: BaseGeometry) -> float:
    """Return a checked WGS84 geometry area in square metres."""
    _validate_geometry(geom, api="area_m2", label="geometry")
    projection = LocalProjection._around_validated(geom)
    return float(projection._forward_unchecked(geom).area)


def length_m(geom: BaseGeometry) -> float:
    """Return the checked WGS84 length or polygon perimeter in metres."""
    _validate_geometry(geom, api="length_m", label="geometry")
    projection = LocalProjection._around_validated(geom)
    return float(projection._forward_unchecked(geom).length)


def buffer(geom: BaseGeometry, metres: float) -> BaseGeometry:
    """Return a checked WGS84 buffer; never wraps or repairs invalid output."""
    _validate_geometry(geom, api="buffer", label="geometry")
    _validate_number(metres, api="buffer", label="metres")
    projection = LocalProjection._around_validated(geom)
    result = projection._inverse_unchecked(projection._forward_unchecked(geom).buffer(metres))
    _validate_geometry(result, api="buffer", label="result")
    return result


def circle(lon: float, lat: float, radius_m: float) -> BaseGeometry:
    """Return a checked WGS84 circle around ``(lon, lat)`` with a finite metre radius."""
    _validate_position(lon, lat, api="circle", label="centre")
    _validate_number(radius_m, api="circle", label="radius_m")
    projection = LocalProjection(lon, lat)
    result = projection._inverse_unchecked(Point(0, 0).buffer(radius_m))
    _validate_geometry(result, api="circle", label="result")
    return result


def _wrap(degrees: float) -> float:
    return (degrees + 180.0) % 360.0 - 180.0


def _validate_position(
    lon: Any, lat: Any, *, api: str, label: str, geographic: bool = True
) -> None:
    try:
        validate_position((lon, lat), require_geographic_range=geographic)
    except ValueError as exc:
        raise ValueError(f"{api}: {label}: {exc}") from None


def _validate_number(value: Any, *, api: str, label: str) -> None:
    try:
        validate_finite_number(value)
    except ValueError as exc:
        raise ValueError(f"{api}: {label}: {exc}") from None


def _validate_geometry(geom: Any, *, api: str, label: str, geographic: bool = True) -> None:
    try:
        validate_shapely_geometry(geom, require_geographic_range=geographic)
    except ValueError as exc:
        raise ValueError(f"{api}: {label}: {exc}") from None
