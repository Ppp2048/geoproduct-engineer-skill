"""Read real archives independently of the exporter and check delivery boundaries."""

import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from geoproduct.engine import RecordSet
from geoproduct.errors import GeoProductError
from geoproduct.routing import route
from geoproduct.schemas import Record
from geoproduct.schemas.geometry import Point
from geoproduct.stages import tiles

from .test_formats import run, sample


@pytest.mark.parametrize(
    ("text", "stage"),
    [
        ("make a GeoParquet file", "geoparquet"),
        ("Give me a Geo Package", "geopackage"),
        ("generate PMTiles", "pmtiles"),
        ("I need a Geo-Parquet export", "geoparquet"),
        ("turn this into a GPKG", "geopackage"),
    ],
)
def test_delivery_wording(text: str, stage: str) -> None:
    plan = route(text, {}, set(), cli=True, server=False)
    assert "export." + stage in plan["reason"]
    assert not plan["executed"]


def test_no_implied_export() -> None:
    assert (
        route("explain how to make a GeoParquet file", {}, set(), cli=True, server=False)["intent"]
        == "advice"
    )
    assert route("validate my geoparquet", {}, set(), cli=True, server=False)["intent"] != "formats"


def points() -> RecordSet:
    data = sample()
    data.records = data.records[:1]
    data.records[0].geometry = Point(coordinates=[-90, 45])
    data.records.append(Record(id="other", geometry=Point(coordinates=[180, -45])))
    return data


def test_archive(tmp_path: Path) -> None:
    reader = pytest.importorskip("pmtiles.reader")
    mvt = pytest.importorskip("mapbox_vector_tile")
    data = points()
    path = run(tmp_path, "pmtiles", data)
    blob = path.read_bytes()
    archive = reader.Reader(reader.MemorySource(blob))
    assert archive.header()["max_zoom"] == 10
    assert archive.metadata()["vector_layers"][0]["id"] == "records"
    features = mvt.decode(
        gzip.decompress(archive.get(0, 0, 0)), default_options={"y_coord_down": True}
    )["records"]["features"]
    assert [f["properties"]["record_id"] for f in features] == ["p", "other"]
    assert features[0]["geometry"]["coordinates"] == [1024, 1473]
    assert archive.get(10, 1023, 655)
    assert archive.get(10, 256, 368)
    manifest = json.loads(Path(str(path) + ".manifest.json").read_bytes())
    for f in manifest["files"]:
        assert hashlib.sha256((path.parent / f["path"]).read_bytes()).hexdigest() == f["sha256"]
    assert RecordSet.model_validate_json(Path(str(path) + ".provenance.json").read_bytes()) == data
    data.records.pop()
    with pytest.raises(GeoProductError):
        run(tmp_path, "pmtiles", data)
    assert path.read_bytes() == blob


def test_bounds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("pmtiles")
    pytest.importorskip("mapbox_vector_tile")
    for r in [
        sample().records[0],
        sample().records[3],
        Record(id="pole", geometry=Point(coordinates=[0, 90])),
    ]:
        data = points()
        data.records = [r]
        with pytest.raises(GeoProductError, match=r"2D point|Mercator"):
            run(tmp_path, "pmtiles", data)
    monkeypatch.setattr(tiles, "MAX_TILES", 1)
    with pytest.raises(GeoProductError, match="tiles"):
        run(tmp_path, "pmtiles", points())
    assert not list(tmp_path.rglob("*.pmtiles"))


def test_missing_extra(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> None:
        raise ImportError(name)

    monkeypatch.setattr(tiles, "import_module", missing)
    with pytest.raises(GeoProductError, match="tiles extra"):
        run(tmp_path, "pmtiles", points())


def test_conversion_only_names_destination() -> None:
    plan = route("Convert GeoPackage to GeoParquet", {}, set(), cli=True, server=False)
    assert "export.geoparquet" in plan["reason"]
    assert "export.geopackage" not in plan["reason"]


def vectors(tmp_path: Path, geometries: list[dict[str, Any]]) -> Any:
    reader = pytest.importorskip("pmtiles.reader")
    pytest.importorskip("mapbox_vector_tile")
    data = RecordSet.model_validate(
        {"records": [{"id": f"r{i}", "geometry": g} for i, g in enumerate(geometries)]}
    )
    path = run(tmp_path, "pmtiles", data)
    assert RecordSet.model_validate_json(Path(str(path) + ".provenance.json").read_bytes()) == data
    return reader.Reader(reader.MemorySource(path.read_bytes()))


def decode(archive: Any, z: int, x: int, y: int) -> list[Any]:
    from shapely.geometry import shape

    codec = pytest.importorskip("mapbox_vector_tile")
    layer = codec.decode(
        gzip.decompress(archive.get(z, x, y)), default_options={"y_coord_down": True}
    )["records"]
    return [(f["properties"]["record_id"], shape(f["geometry"])) for f in layer["features"]]


def test_clipped_lines_polygons_and_holes(tmp_path: Path) -> None:
    from shapely.geometry import Point as ShapePoint
    from shapely.geometry import box

    exterior = list(box(-0.25, -0.25, 0.25, 0.25).exterior.coords)
    interior = list(box(-0.1, -0.1, 0.1, 0.1).exterior.coords)
    archive = vectors(
        tmp_path,
        [
            {"type": "LineString", "coordinates": [[-0.25, 0.12], [0.25, 0.12]]},
            {"type": "Polygon", "coordinates": [exterior, interior]},
            {"type": "Point", "coordinates": [0, 0]},
        ],
    )
    world = dict(decode(archive, 0, 0, 0))
    assert world["r0"].geom_type == "LineString"
    assert len(world["r1"].interiors) == 1
    assert world["r1"].is_valid
    assert world["r2"].geom_type == "Point"
    west, east = [dict(decode(archive, 10, x, 511)) for x in (511, 512)]
    assert west["r0"].coords[-1][0] == 4096
    assert east["r0"].coords[0][0] == 0
    assert west["r0"].coords[-1][1] == east["r0"].coords[0][1]
    for cell in (west, east):
        assert cell["r1"].is_valid
        assert cell["r1"].area > 0
        assert box(0, 0, 4096, 4096).covers(cell["r1"])
    assert not west["r1"].covers(ShapePoint(4000, 4000))


def test_multi_features_and_quantization(tmp_path: Path) -> None:
    from shapely.geometry import box

    rings = [[list(box(x, 0.01, x + 0.03, 0.04).exterior.coords)] for x in (-0.2, 0.1)]
    archive = vectors(
        tmp_path,
        [
            {"type": "MultiPolygon", "coordinates": rings},
            {
                "type": "MultiLineString",
                "coordinates": [[[-180, 1], [-179.9, 1]], [[179.9, 1], [180, 1]]],
            },
            {"type": "MultiPoint", "coordinates": [[-90, -45], [90, 45]]},
        ],
    )
    assert archive.metadata()["omitted_fragments_by_zoom"]
    assert any(k == "r0" for k, _ in decode(archive, 10, 512, 511))
    assert any(k == "r0" for k, _ in decode(archive, 10, 511, 511))
    assert [k for k, _ in decode(archive, 0, 0, 0)].count("r1") == 2
    assert [k for k, _ in decode(archive, 0, 0, 0)].count("r2") == 2


@pytest.mark.parametrize(
    "geometry",
    [
        {"type": "LineString", "coordinates": [[179, 1], [-179, 1]]},
        {"type": "LineString", "coordinates": [[1, 2], [1.000000001, 2]]},
        {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [0, 1], [1, 0], [0, 0]]]},
    ],
)
def test_unrepresentable_vectors_fail_closed(tmp_path: Path, geometry: dict[str, Any]) -> None:
    with pytest.raises(GeoProductError, match=r"2D|maximum|geometry"):
        vectors(tmp_path, [geometry])
    assert not list(tmp_path.rglob("*.pmtiles"))


def test_height_summary(tmp_path: Path) -> None:
    reader = pytest.importorskip("pmtiles.reader")
    mvt = pytest.importorskip("mapbox_vector_tile")
    geometries = [
        {"type": "Point", "coordinates": [1, 2, 5]},
        {"type": "LineString", "coordinates": [[1, 2, -3], [2, 3, 10]]},
        {"type": "Polygon", "coordinates": [[[1, 2, 6], [2, 2, 8], [1, 3, 9], [1, 2, 6]]]},
        {"type": "Point", "coordinates": [2, 3]},
    ]
    data = RecordSet.model_validate(
        {"records": [{"id": str(i), "geometry": g} for i, g in enumerate(geometries)]}
    )
    original = data.model_dump(mode="json")
    path = run(tmp_path, "pmtiles", data, z_mode="summary")
    archive = reader.Reader(reader.MemorySource(path.read_bytes()))
    assert archive.metadata()["vector_layers"][0]["fields"]["z_min"] == "Number"
    features = mvt.decode(gzip.decompress(archive.get(0, 0, 0)))["records"]["features"]
    assert [(f["properties"].get("z_min"), f["properties"].get("z_max")) for f in features] == [
        (5, 5),
        (-3, 10),
        (6, 9),
        (None, None),
    ]
    assert (
        RecordSet.model_validate_json(Path(str(path) + ".provenance.json").read_bytes()).model_dump(
            mode="json"
        )
        == original
        == data.model_dump(mode="json")
    )


def test_scale_opt_in(tmp_path: Path) -> None:
    reader = pytest.importorskip("pmtiles.reader")
    mvt = pytest.importorskip("mapbox_vector_tile")
    data = RecordSet(
        records=[
            Record(id=str(i), geometry=Point(coordinates=[1 + i % 100 / 1000, 1 + i // 100 / 1000]))
            for i in range(5001)
        ]
    )
    with pytest.raises(GeoProductError, match="5000"):
        run(tmp_path, "pmtiles", data)
    path = run(tmp_path, "pmtiles", data, large=True, min_zoom=10)
    archive = reader.Reader(reader.MemorySource(path.read_bytes()))
    assert archive.header()["min_zoom"] == 10
    assert archive.get(0, 0, 0) is None
    features = [
        f
        for x in (514, 515)
        for y in (508, 509)
        if (blob := archive.get(10, x, y))
        for f in mvt.decode(gzip.decompress(blob))["records"]["features"]
    ]
    assert {f["properties"]["record_id"] for f in features} == {r.id for r in data.records}


@pytest.mark.parametrize("cap", ["MAX_FEATURES", "MAX_PAYLOAD", "MAX_GROUP_BYTES"])
def test_capacity_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cap: str) -> None:
    pytest.importorskip("pmtiles.reader")
    pytest.importorskip("mapbox_vector_tile")
    monkeypatch.setattr(tiles, cap, 1)
    with pytest.raises(GeoProductError, match=r"budget|payload"):
        run(tmp_path, "pmtiles", points())
    assert not list(tmp_path.rglob("*.pmtiles*"))


def test_mixed_positions_rejected(tmp_path: Path) -> None:
    pytest.importorskip("pmtiles.reader")
    pytest.importorskip("mapbox_vector_tile")
    data = RecordSet.model_validate(
        {
            "records": [
                {
                    "id": "line",
                    "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 2, 3]]},
                }
            ]
        }
    )
    with pytest.raises(GeoProductError):
        run(tmp_path, "pmtiles", data, z_mode="summary")
    assert not list(tmp_path.rglob("*.pmtiles*"))


@pytest.mark.parametrize("end", [[0, 0, 4], [0, 1, 1]])
def test_no_auto_closing_xyz(tmp_path: Path, end: list[int]) -> None:
    pytest.importorskip("pmtiles.reader")
    pytest.importorskip("mapbox_vector_tile")
    data = RecordSet.model_validate(
        {
            "records": [
                {
                    "id": "poly",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[0, 0, 1], [2, 0, 2], [2, 2, 3], end]],
                    },
                }
            ]
        }
    )
    with pytest.raises(GeoProductError):
        run(tmp_path, "pmtiles", data, z_mode="summary")
    assert not list(tmp_path.rglob("*.pmtiles*"))


def test_portable_xyz(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reader = pytest.importorskip("pmtiles.reader")
    pytest.importorskip("mapbox_vector_tile")
    data = RecordSet.model_validate(
        {
            "records": [
                {
                    "id": "a",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[0, 0, -2], [1, 2, 3], [4, 5, 7]],
                    },
                }
            ]
        }
    )
    out = run(tmp_path, "pmtiles", data, z_mode="embed", min_zoom=5)
    archive = reader.Reader(reader.MemorySource(out.read_bytes()))
    meta = archive.metadata()
    assert meta["geoproduct_xyz_v1"]["a"] == data.model_dump(mode="json")["records"][0]["geometry"]
    assert (meta["scheme"], meta["minzoom"], meta["maxzoom"]) == ("xyz", 5, 10)
    desc = json.loads(Path(str(out) + ".manifest.json").read_bytes())["description"]
    assert "Display only" in desc
    assert "5-10" in desc
    assert "rounded" in desc
    monkeypatch.setattr(tiles, "MAX_METADATA", 1)
    with pytest.raises(GeoProductError, match="metadata"):
        run(tmp_path / "small", "pmtiles", data, z_mode="embed")
    assert not list((tmp_path / "small").rglob("*.pmtiles*"))


def test_tile_credits_match_and_offline_preview(tmp_path: Path) -> None:
    reader = pytest.importorskip("pmtiles.reader")
    codec = pytest.importorskip("mapbox_vector_tile")
    from .test_map_preview import payload, records, render

    data = records()
    data.records.pop()
    out = run(tmp_path, "pmtiles", data)
    archive = reader.Reader(reader.MemorySource(out.read_bytes()))
    credit = archive.metadata()["attribution"]
    assert "&lt;script" in credit
    assert "<script" not in credit
    page = render(tmp_path / "offline", data, pmtiles=True)
    assert "connect-src 'none'" in page
    import base64

    raw = base64.b64decode(payload(page)["vectorTiles"]["0/0/0"])
    assert raw == gzip.decompress(archive.get(0, 0, 0))
    props = codec.decode(raw)["records"]["features"][0]["properties"]
    assert (props["index"], props["match"], props["confidence"]) == (0, "none", "medium")


def test_xyz_review_opt_in(tmp_path: Path) -> None:
    pytest.importorskip("pmtiles.reader")
    pytest.importorskip("mapbox_vector_tile")
    from .test_map_preview import payload, render

    coords = [[0, 1, -10], [1, 2, 7], [3, 4, 1]]
    data = RecordSet.model_validate(
        {"records": [{"id": "xyz", "geometry": {"type": "LineString", "coordinates": coords}}]}
    )
    with pytest.raises(GeoProductError, match="inspect_xyz"):
        render(tmp_path, data, inspect_xyz=True)
    with pytest.raises(GeoProductError):
        render(tmp_path, data, pmtiles=True)
    page = payload(render(tmp_path, data, pmtiles=True, inspect_xyz=True))
    assert page["inspectXYZ"] is True
    assert page["rows"][0]["geometry"]["coordinates"] == coords
    assert page["vectorTiles"]["0/0/0"]
