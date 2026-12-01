"""Characterize coordinate entry points pending a shared ingestion boundary."""

import json
from pathlib import Path

import pytest
from shapely.geometry import Point as ShapePoint
from shapely.geometry import box

from geoproduct.engine.data import DataKind, RecordSet, head, load, save
from geoproduct.errors import GeoProductError
from geoproduct.geo.buildings import BuildingIndex, MatchSettings, match_record
from geoproduct.geo.metric import distance_m, haversine_m
from geoproduct.geo.shapes import to_shape
from geoproduct.providers.base import BuildingFootprint
from geoproduct.providers.nominatim import candidate
from geoproduct.providers.osm import element_shape, rounded, to_footprint, to_record
from geoproduct.providers.overpass import OverpassProvider, incomplete
from geoproduct.resolve.dedupe import DedupeSettings, resolve
from geoproduct.schemas import Point, Record
from geoproduct.stages.prepare import _normalize


@pytest.mark.parametrize(("lon", "lat"), [(-180, -90), (180, 90)])
def test_osm_node_boundary_coordinates(lon: int, lat: int) -> None:
    shape = element_shape({"type": "node", "lon": lon, "lat": lat})
    assert shape is not None
    assert (shape.x, shape.y) == (lon, lat)


def test_osm_node_rejects_out_of_range() -> None:
    with pytest.raises(ValueError):  # noqa: PT011 -- error wording is not designed yet
        element_shape({"type": "node", "lon": 181, "lat": 0})


def test_osm_node_rejects_boolean() -> None:
    with pytest.raises(ValueError):  # noqa: PT011 -- error wording is not designed yet
        element_shape({"type": "node", "lon": True, "lat": 0})


def test_osm_way_rejects_mixed_invalid_coordinates() -> None:
    with pytest.raises(ValueError):  # noqa: PT011 -- error wording is not designed yet
        element_shape({"type": "way", "geometry": [{"lon": 0, "lat": 0}, {"lon": 0, "lat": 91}]})


def test_osm_node_rejects_nonfinite() -> None:
    with pytest.raises(ValueError):  # noqa: PT011 -- error wording is not designed yet
        element_shape({"type": "node", "lon": float("inf"), "lat": 0})


def test_geometry_model_rejects_boolean() -> None:
    with pytest.raises(ValueError):  # noqa: PT011 -- error wording is not designed yet
        Point(coordinates=[True, 0])


def test_normalization_rejects_out_of_range() -> None:
    record = Record.model_validate(
        {"id": "invalid", "geometry": {"type": "Point", "coordinates": [181, 0]}}
    )
    with pytest.raises(ValueError):  # noqa: PT011 -- error wording is not designed yet
        _normalize(record, {}, {}, 7)


@pytest.mark.parametrize("value", [True, "bad", "181", "nan", "inf", None])
def test_nominatim_invalid_longitudes(value: object) -> None:
    with pytest.raises(GeoProductError, match="invalid coordinates"):
        candidate({"lat": "0", "lon": value})


def test_nominatim_accepts_boundary_and_numeric_strings() -> None:
    result = candidate({"lat": "90", "lon": "-180"})
    assert result is not None
    assert (result.lon, result.lat) == (-180, 90)


@pytest.mark.parametrize("box", [["0", "1", "-181", "2"], [False, 1, 0, 1], [0, 1, 0]])
def test_nominatim_invalid_bounding_boxes(box: list[object]) -> None:
    with pytest.raises(GeoProductError, match="invalid bounding box"):
        candidate({"lat": "0", "lon": "0", "boundingbox": box})


def test_invalid_numeric_geometry_can_still_be_constructed_for_audit() -> None:
    assert Point(coordinates=[181, 0]).coordinates == [181, 0]


@pytest.mark.parametrize(
    "member",
    [
        {"type": "node", "lat": 0, "lon": True},
        {"type": "node", "lat": 91, "lon": 0},
        {"type": "node", "lon": 0},
        {"type": "way", "geometry": [{"lat": 0, "lon": 0}]},
        {"type": "way", "geometry": [{"lat": 0, "lon": float("nan")}, {"lat": 0, "lon": 0}]},
        {"type": "relation", "members": [{"type": "node", "lat": 100, "lon": 0}]},
        {"type": "unknown", "lon": 181, "lat": 0},
        None,
    ],
)
def test_relation_checks_members_before_selecting_geometry(member: object) -> None:
    relation = {
        "type": "relation",
        "members": [
            {"type": "way", "geometry": [{"lat": 0, "lon": 0}, {"lat": 1, "lon": 1}]},
            member,
        ],
    }
    with pytest.raises(ValueError, match="geometry"):
        element_shape(relation)


def test_direct_osm_shape_validates_before_rounding() -> None:
    with pytest.raises(ValueError, match="outside longitude/latitude"):
        rounded(ShapePoint(180.00000001, 0))


def test_direct_osm_record_and_footprint_reject_invalid_shapes() -> None:
    element = {"type": "way", "id": 1, "tags": {"building": "yes"}}
    invalid = box(180.00000001, 0, 181, 1)
    with pytest.raises(ValueError, match="outside longitude/latitude"):
        to_record(element, invalid)
    with pytest.raises(ValueError, match="outside longitude/latitude"):
        to_footprint(element, invalid)


def test_nominatim_missing_coordinates_and_reversed_bbox_are_errors() -> None:
    with pytest.raises(GeoProductError, match="invalid coordinates"):
        candidate({"display_name": "missing"})
    with pytest.raises(GeoProductError, match="invalid bounding box"):
        candidate({"lat": "0", "lon": "0", "boundingbox": ["2", "1", "0", "1"]})
    assert candidate({"error": "not found"}) is None


@pytest.mark.parametrize(
    "box_values",
    [[0, 1, 0, float("nan")], [0, 1, 0, float("inf")], [0, 1, -181, 0], [0, 1, 0, True]],
)
def test_nominatim_rejects_invalid_bbox_values(box_values: list[object]) -> None:
    with pytest.raises(GeoProductError, match="invalid bounding box"):
        candidate({"lat": "0", "lon": "0", "boundingbox": box_values})


def test_overpass_rejects_invalid_relation_before_spatial_filter() -> None:
    elements = [
        {"type": "node", "id": 1, "lon": 0, "lat": 0},
        {"type": "relation", "id": 2, "members": [{"type": "node", "lon": True, "lat": 0}]},
    ]
    with pytest.raises(GeoProductError, match="Invalid Overpass geometry") as caught:
        OverpassProvider._shapes(elements, box(-1, -1, 1, 1))
    assert caught.value.code.value == "provider_error"


def test_direct_resolve_rejects_copied_invalid_geometry() -> None:
    valid = Record.model_validate({"id": "r", "geometry": {"type": "Point", "coordinates": [0, 0]}})
    invalid = valid.model_copy(update={"geometry": Point(coordinates=[181, 0])})
    with pytest.raises(ValueError, match="outside longitude/latitude"):
        resolve([invalid], DedupeSettings())
    assert to_shape(invalid.geometry).x == 181  # shape-only inspection remains possible


def test_direct_resolve_rejects_raw_boolean_inserted_by_model_copy() -> None:
    record = Record.model_validate({"id": "r"}).model_copy(
        update={"geometry": {"type": "Point", "coordinates": [True, 0]}}
    )
    with pytest.raises(ValueError, match="finite numbers"):
        resolve([record], DedupeSettings())


def test_direct_building_index_and_query_validate_geometry() -> None:
    building = BuildingFootprint.model_validate(
        {
            "ref": {"provider": "test", "id": "b"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[181, 0], [181, 1], [180, 0], [181, 0]]],
            },
        }
    )
    with pytest.raises(ValueError, match="outside longitude/latitude"):
        BuildingIndex([building])
    index = BuildingIndex([])
    with pytest.raises(ValueError, match="outside longitude/latitude"):
        index.near(ShapePoint(181, 0), 10)
    valid = Record.model_validate({"id": "r"})
    with pytest.raises(ValueError, match="outside longitude/latitude"):
        match_record(valid, ShapePoint(181, 0), index, MatchSettings())


@pytest.mark.parametrize(
    "member",
    [{"type": "node", "ref": 1}, {"type": "way", "ref": 2}, {"type": "relation", "ref": 3}],
)
def test_unexpanded_relation_members_are_not_silently_omitted(member: dict[str, object]) -> None:
    with pytest.raises(
        ValueError, match=r"geometry: (relation .*unexpanded|nested relation reference)"
    ):
        element_shape({"type": "relation", "members": [member]})


def test_mixed_relation_does_not_silently_drop_nodes() -> None:
    members = [
        {"type": "node", "lon": 0, "lat": 0},
        {"type": "way", "geometry": [{"lon": 0, "lat": 0}, {"lon": 1, "lat": 1}]},
    ]
    with pytest.raises(ValueError, match="mixed node and way"):
        element_shape({"type": "relation", "members": members})


def test_overpass_invalid_element_envelope_is_refused_before_cache() -> None:
    error = incomplete({"elements": [{"type": "node", "id": 1}, None]})
    assert error is not None
    assert error.code.value == "provider_error"
    assert "non-object element" in str(error)


@pytest.mark.parametrize(
    "element",
    [
        {"type": "node"},
        {"type": "unknown", "id": 1},
        {"type": "way", "id": True},
        {"type": "way", "id": -1},
    ],
)
def test_overpass_rejects_invalid_element_metadata(element: dict[str, object]) -> None:
    error = incomplete({"elements": [element]})
    assert error is not None
    assert error.code.value == "provider_error"
    assert "invalid type or id" in str(error)


@pytest.mark.parametrize(
    ("metadata", "message"),
    [
        ({"address": []}, "invalid address"),
        ({"place_rank": "wrong"}, "invalid place rank"),
        ({"osm_type": "node"}, "incomplete OSM reference"),
    ],
)
def test_nominatim_rejects_malformed_metadata(metadata: dict[str, object], message: str) -> None:
    with pytest.raises(GeoProductError, match=message):
        candidate({"lat": "0", "lon": "0", **metadata})


def test_direct_haversine_rejects_invalid_input() -> None:
    with pytest.raises(ValueError, match="outside longitude/latitude"):
        haversine_m(181, 0, 0, 0)


def test_direct_distance_rejects_invalid_shape() -> None:
    with pytest.raises(ValueError, match="outside longitude/latitude"):
        distance_m(ShapePoint(181, 0), ShapePoint(0, 0))


def test_osm_invalid_relation_is_not_silently_repaired() -> None:
    ring = [{"lon": x, "lat": y} for x, y in [(0, 0), (1, 1), (0, 1), (1, 0), (0, 0)]]
    relation = {
        "type": "relation",
        "tags": {"type": "multipolygon"},
        "members": [{"type": "way", "role": "outer", "geometry": ring}],
    }
    with pytest.raises(ValueError, match="geometry"):
        element_shape(relation)


def test_intersecting_relation_segments_are_not_silently_repaired() -> None:
    pairs = [((0, 0), (1, 1)), ((1, 1), (0, 1)), ((0, 1), (1, 0)), ((1, 0), (0, 0))]
    members = [
        {"type": "way", "role": "outer", "geometry": [{"lon": x, "lat": y} for x, y in pair]}
        for pair in pairs
    ]
    with pytest.raises(ValueError, match="geometry"):
        element_shape({"type": "relation", "tags": {"type": "multipolygon"}, "members": members})


def test_preview_checks_only_read_features(tmp_path: Path) -> None:
    good = Record.model_validate(
        {"id": "good", "geometry": {"type": "Point", "coordinates": [0, 0]}}
    )
    bad = Record.model_validate(
        {"id": "bad", "geometry": {"type": "Point", "coordinates": [181, 0]}}
    )
    folder = tmp_path / "stage"
    with pytest.raises(GeoProductError, match=r"bad.*invalid geometry"):
        save(RecordSet(records=[good, bad]), folder)
    save(RecordSet(records=[good, good.model_copy(update={"id": "bad"})]), folder)
    path = folder / "records.geojson"
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["features"][1]["geometry"] = {"type": "Point", "coordinates": [181, 0]}
    path.write_text(json.dumps(raw, separators=(",", ":")), encoding="utf-8")
    assert raw["features"][1]["geometry"]["coordinates"][0] == 181
    result = head(DataKind.records, folder, 1)
    assert result.inspected == 1
    assert result.validation == "partial"
    assert isinstance(result.data, RecordSet)
    assert len(result.data.records) == 1
    with pytest.raises(GeoProductError, match=r"bad.*invalid geometry"):
        load(DataKind.records, folder)
    with pytest.raises(GeoProductError, match=r"bad.*invalid geometry"):
        head(DataKind.records, folder, 2)
