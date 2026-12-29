"""Offline topology, provenance and boundary tests for derived geometries."""

import json
from pathlib import Path
from threading import Event
from typing import Any

import pytest
from pydantic import ValidationError
from shapely.geometry import LineString, Point, box

from geoproduct.engine import RecordSet, StandaloneContext
from geoproduct.engine.stage import StageResult
from geoproduct.errors import GeoProductError
from geoproduct.geo.metric import haversine_m
from geoproduct.geo.shapes import from_shape, to_shape
from geoproduct.schemas import Basis, ErrorCode, Record, Source, SourceType
from geoproduct.stages import builtin_registry
from geoproduct.workspace import Workspace

CRS = "EPSG:4326"
STAGES = {s.name: s for s in builtin_registry()}


def layer(*shapes: Any) -> RecordSet:
    return RecordSet(
        records=[Record(id=f"r{i}", geometry=from_shape(shape)) for i, shape in enumerate(shapes)]
    )


def execute(
    tmp: Path, op: str, data: RecordSet, mask: RecordSet | None = None, **kwargs: Any
) -> StageResult:
    stage = STAGES["spatial." + op]
    assert stage.retry_safe
    if mask is not None:
        kwargs.update(mask={"stage": "zones"}, mask_crs=CRS)
    ctx = StandaloneContext(Workspace(tmp), tmp, refs={"zones": mask} if mask else {})
    return stage(ctx, data, stage.params.model_validate(dict(crs=CRS, **kwargs)))


def result(stage: StageResult) -> Any:
    assert isinstance(stage.data, RecordSet)
    record = stage.data.records[0]
    assert record.location.basis == Basis.estimate
    attr = record.attributes["geometry_derivation"]
    assert attr.basis == Basis.estimate
    assert record.location.evidence_ids == attr.evidence_ids
    ev = next(e for e in stage.data.evidence if e.id in attr.evidence_ids)
    assert ev.source_id in {s.id for s in stage.data.sources}
    assert json.loads(ev.note or "")["method"] == record.location.method
    geom = to_shape(record.geometry)
    assert geom.is_valid
    return geom


def test_metric_buffer_and_lineage(tmp_path: Path) -> None:
    data = layer(Point(10, 60), LineString([(10, 60), (10.001, 60)]))
    original = data.model_dump()
    stage = execute(tmp_path, "buffer", data, distance_m=100)
    poly = result(stage)
    for x, y in poly.exterior.coords:
        assert haversine_m(10, 60, x, y) == pytest.approx(100, abs=0.01)
    assert isinstance(stage.data, RecordSet)
    assert len(stage.data.records) == 2
    assert to_shape(stage.data.records[1].geometry).covers(to_shape(data.records[1].geometry))
    evidence = json.loads(stage.data.evidence[0].note or "")
    assert evidence["lon_0"] == 10
    assert evidence["lat_0"] == 60
    assert evidence["units"] == "m"
    assert evidence["parameters"]["distance_m"] == 100
    assert execute(tmp_path, "buffer", data, distance_m=100).data == stage.data
    assert data.model_dump() == original


def test_overlays_preserve_holes_reject_empty_and_keep_both_credits(tmp_path: Path) -> None:
    data = layer(box(0, 0, 5, 5), Point(8, 8))
    mask = layer(box(1, 1, 3, 3), box(2, 1, 4, 3))
    for name, source in (("input", data), ("zones", mask)):
        source.sources.append(
            Source(
                id=name, title=name, type=SourceType.user_file, url_or_ref=name, attribution=name
            )
        )
    intersection = execute(tmp_path, "intersect", data, mask)
    assert result(intersection).equals(box(1, 1, 4, 3))
    assert [r.record_id for r in intersection.rejects] == ["r1"]
    assert isinstance(intersection.data, RecordSet)
    assert {"input", "zones"} <= {s.attribution for s in intersection.data.sources}
    difference = result(execute(tmp_path, "difference", data, mask))
    assert len(difference.interiors) == 1
    assert difference.area == pytest.approx(19)
    assert difference.intersection(result(intersection)).area == 0
    empty = execute(tmp_path, "difference", mask, mask)
    assert len(empty.rejects) == 2
    assert not empty.data.records
    mask.sources[0].id = "input"
    with pytest.raises(GeoProductError, match="conflicting"):
        execute(tmp_path, "intersect", data, mask)


def test_union_and_coverage(tmp_path: Path) -> None:
    union = result(
        execute(tmp_path, "dissolve", layer(box(0, 0, 2, 2), box(1, 1, 3, 3), box(5, 5, 6, 6)))
    )
    assert union.area == 8
    assert union.geom_type == "MultiPolygon"
    coverage = result(
        execute(
            tmp_path,
            "coverage",
            layer(Point(0, 0), Point(0.001, 0), Point(0.005, 0)),
            distance_m=100,
        )
    )
    assert coverage.geom_type == "MultiPolygon"
    assert len(coverage.geoms) == 2
    assert coverage.contains(Point(0.0005, 0))
    assert not coverage.contains(Point(0.003, 0))


@pytest.mark.parametrize(
    "shape", [Point(0, 91), Point(0, 0, 1), Point(1, 85), LineString([(0, 0), (1, 0)])]
)
def test_buffer_refusals(tmp_path: Path, shape: Any) -> None:
    with pytest.raises(GeoProductError):
        execute(tmp_path, "buffer", layer(shape), distance_m=1)


def test_no_repair(tmp_path: Path) -> None:
    for ring in ([[0, 0], [2, 2], [2, 0], [0, 2], [0, 0]], [[0, 0], [1, 0], [1, 1], [0, 1]]):
        record = Record.model_validate(
            {"id": "bad", "geometry": {"type": "Polygon", "coordinates": [ring]}}
        )
        with pytest.raises(GeoProductError):
            execute(tmp_path, "dissolve", RecordSet(records=[record]))
    with pytest.raises(GeoProductError, match="missing geometry"):
        execute(tmp_path, "buffer", RecordSet(records=[Record(id="none")]), distance_m=10)
    with pytest.raises(GeoProductError, match="polygons"):
        execute(tmp_path, "intersect", layer(Point(0, 0)), layer(Point(0, 0)))


def test_explicit_parameters() -> None:
    for name, stage in STAGES.items():
        if name.startswith("spatial."):
            with pytest.raises(ValidationError, match="crs"):
                stage.params.model_validate({})
    for value in (0, -1, True, "10", float("nan"), 10001):
        with pytest.raises(ValidationError):
            STAGES["spatial.buffer"].params.model_validate({"crs": CRS, "distance_m": value})
    with pytest.raises(ValidationError):
        STAGES["spatial.dissolve"].params.model_validate({"crs": "EPSG:3857"})
    with pytest.raises(ValidationError, match="mask_crs"):
        STAGES["spatial.intersect"].params.model_validate({"crs": CRS, "mask": {"stage": "zones"}})


def test_seam_requires_consent(tmp_path: Path) -> None:
    for data in (layer(Point(179.9998, 0)), layer(LineString([(179.999, 0), (-179.999, 0)]))):
        with pytest.raises(GeoProductError, match="antimeridian"):
            execute(tmp_path, "buffer", data, distance_m=100)
        split = result(
            execute(tmp_path, "buffer", data, distance_m=100, antimeridian_mode="shortest-path/v3")
        )
        assert split.geom_type == "MultiPolygon"
        assert split.contains(Point(179.9998, 0))
        assert split.contains(Point(-179.9998, 0))
        assert not split.contains(Point(0, 0))
    with pytest.raises(GeoProductError, match="ambiguous"):
        execute(
            tmp_path,
            "dissolve",
            layer(LineString([(0, 0), (180, 0)])),
            antimeridian_mode="shortest-path/v3",
        )


def test_cancel(tmp_path: Path) -> None:
    cancel = Event()
    cancel.set()
    ctx = StandaloneContext(Workspace(tmp_path), tmp_path, cancel=cancel)
    stage = STAGES["spatial.dissolve"]
    with pytest.raises(GeoProductError) as err:
        stage(ctx, layer(Point(1, 1)), stage.params.model_validate({"crs": CRS}))
    assert err.value.code == ErrorCode.cancelled


def test_seam_polygon_and_wrapped_mask(tmp_path: Path) -> None:
    zone = layer(box(-179.999, -0.001, 179.999, 0.001))
    options = {"antimeridian_mode": "shortest-path/v3"}
    with pytest.raises(GeoProductError, match="antimeridian"):
        execute(tmp_path, "dissolve", zone)
    split = result(execute(tmp_path, "buffer", zone, distance_m=10, **options))
    assert split.geom_type == "MultiPolygon"
    assert not split.contains(Point(0, 0))
    assert split.contains(Point(-179.9995, 0))
    intersect = execute(
        tmp_path, "intersect", layer(Point(-179.9995, 0), Point(0, 0)), zone, **options
    )
    assert result(intersect).equals(Point(-179.9995, 0))
    assert [r.record_id for r in intersect.rejects] == ["r1"]


def test_unsafe_and_ambiguous_inputs(tmp_path: Path) -> None:
    data = layer(Point(0, 0))
    data.records[0] = data.records[0].model_copy(
        update={"geometry": {"type": "Point", "coordinates": [True, 0]}}
    )
    with pytest.raises(GeoProductError):
        execute(tmp_path, "buffer", data, distance_m=1)
    identical = layer(Point(1, 1), Point(2, 2))
    identical.records[1].id = identical.records[0].id
    with pytest.raises(GeoProductError, match="duplicate"):
        execute(tmp_path, "dissolve", identical)
    with pytest.raises(GeoProductError, match="empty"):
        execute(tmp_path, "coverage", RecordSet(), distance_m=1)
