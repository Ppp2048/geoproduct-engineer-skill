"""Checked WGS84 metric APIs and their explicit audit-only escape hatches."""

import math

import pytest
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    Point,
    Polygon,
    mapping,
)

from geoproduct.geo.metric import (
    LocalProjection,
    area_m2,
    buffer,
    circle,
    distance_m,
    distance_m_unchecked,
    haversine_m,
    haversine_m_unchecked,
    length_m,
    metres_to_degrees,
)


@pytest.mark.parametrize(
    ("args", "position"),
    [
        ((181, 0, 0, 0), "first position"),
        ((-181, 0, 0, 0), "first position"),
        ((0, 91, 0, 0), "first position"),
        ((0, -91, 0, 0), "first position"),
        ((0, 0, 181, 0), "second position"),
        ((0, 0, -181, 0), "second position"),
        ((0, 0, 0, 91), "second position"),
        ((0, 0, 0, -91), "second position"),
        ((math.nan, 0, 0, 0), "first position"),
        ((0, 0, 0, math.inf), "second position"),
        ((True, 0, 0, 0), "first position"),
        ((0, 0, False, 0), "second position"),
        (([0, 0], 0, 0, 0), "first position"),
        ((0, 0, (0, 0), 0), "second position"),
    ],
)
def test_haversine_rejects_invalid_raw_ordinates(
    args: tuple[object, object, object, object], position: str
) -> None:
    with pytest.raises(ValueError, match=rf"haversine_m: {position}: geometry"):
        haversine_m(*args)  # type: ignore[arg-type]


def test_haversine_accepts_normal_and_boundary_wgs84_positions() -> None:
    assert haversine_m(0, 0, 0.01, 0) == pytest.approx(1112, rel=0.01)
    assert haversine_m(-180, -90, 180, 90) == pytest.approx(math.pi * 6_371_008.8)


@pytest.mark.parametrize(
    ("geometry", "label"),
    [
        (LineString([(0, 0), (181, 0)]), "first geometry"),
        (LineString([(0, 0), (0, -91)]), "first geometry"),
        (
            MultiLineString([[(0, 0), (1, 0)], [(0, 0), (math.inf, 0)]]),
            "first geometry",
        ),
        (
            GeometryCollection([Point(0, 0), LineString([(0, 0), (0, 91)])]),
            "first geometry",
        ),
    ],
)
def test_distance_rejects_invalid_coordinates_anywhere_in_geometry(
    geometry: object, label: str
) -> None:
    with pytest.raises(ValueError, match=rf"distance_m: {label}: geometry"):
        distance_m(geometry, Point(0, 0))  # type: ignore[arg-type]


def test_distance_rejects_invalid_second_geometry_and_empty_or_unsupported_inputs() -> None:
    with pytest.raises(ValueError, match=r"distance_m: second geometry: geometry"):
        distance_m(Point(0, 0), Point(math.nan, 0))
    with pytest.raises(ValueError, match=r"distance_m: first geometry: geometry: empty"):
        distance_m(Point(), Point(0, 0))
    with pytest.raises(ValueError, match=r"distance_m: first geometry: geometry: expected"):
        distance_m(object(), Point(0, 0))  # type: ignore[arg-type]


def test_distance_accepts_points_lines_and_polygons_without_mutation() -> None:
    point = Point(0, 0)
    line = LineString([(0.01, 0), (0.01, 0.01)])
    polygon = Polygon([(0.02, 0), (0.03, 0), (0.03, 0.01), (0.02, 0.01), (0.02, 0)])
    point_before, line_before, polygon_before = mapping(point), mapping(line), mapping(polygon)

    assert distance_m(point, line) == pytest.approx(1112, rel=0.01)
    assert distance_m(line, polygon) > 0
    assert mapping(point) == point_before
    assert mapping(line) == line_before
    assert mapping(polygon) == polygon_before


def test_unchecked_metric_helpers_are_range_agnostic_but_still_safe() -> None:
    assert haversine_m_unchecked(181, 0, 0, 0) > 0
    assert distance_m_unchecked(Point(181, 0), Point(0, 0)) > 0
    with pytest.raises(ValueError, match=r"haversine_m_unchecked: first position: geometry"):
        haversine_m_unchecked(math.nan, 0, 0, 0)
    with pytest.raises(ValueError, match=r"distance_m_unchecked: first geometry: geometry"):
        distance_m_unchecked(Point(math.inf, 0), Point(0, 0))


def test_other_public_wgs84_metrics_validate_their_geographic_input() -> None:
    invalid = LineString([(0, 0), (181, 0)])
    for metric in (area_m2, length_m):
        with pytest.raises(ValueError, match=r"geometry: coordinates outside"):
            metric(invalid)
    with pytest.raises(ValueError, match=r"buffer: geometry: geometry: coordinates outside"):
        buffer(invalid, 10)
    with pytest.raises(ValueError, match=r"circle: centre: geometry: coordinates outside"):
        circle(181, 0, 10)
    with pytest.raises(
        ValueError, match=r"metres_to_degrees: latitude: geometry: coordinates outside"
    ):
        metres_to_degrees(10, 91)


def test_local_projection_distinguishes_planar_inverse_input_from_geographic_geometry() -> None:
    projection = LocalProjection(0, 0)
    planar = LineString([(1_000, 1_000), (2_000, 2_000)])
    result = projection.inverse(planar)
    assert not result.is_empty
    with pytest.raises(
        ValueError, match=r"LocalProjection.forward: geometry: geometry: coordinates outside"
    ):
        projection.forward(Point(181, 0))
    with pytest.raises(
        ValueError, match=r"LocalProjection.inverse: result: geometry: coordinates outside"
    ):
        projection.inverse(Point(0, 20_000_000))
