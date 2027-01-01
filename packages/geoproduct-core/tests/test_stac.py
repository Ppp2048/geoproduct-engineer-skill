"""Real TIFF decoding through an in-memory HTTP server. No external network."""

import json
from pathlib import Path
from threading import Event
from typing import Any

import httpx2
import numpy as np
import pytest
from pydantic import ValidationError
from shapely.geometry import Point, Polygon, box

from geoproduct.engine import RecordSet, StandaloneContext
from geoproduct.errors import GeoProductError
from geoproduct.geo.shapes import from_shape
from geoproduct.providers.registry import builtin_providers
from geoproduct.providers.stac_settings import HARD_BYTES, HARD_PIXELS, PAGE, RasterQuery
from geoproduct.schemas import Basis, ErrorCode, Record
from geoproduct.stages import builtin_registry
from geoproduct.workspace import Workspace

STAGES = {s.name: s for s in builtin_registry()}
URL = "https://images.invalid/approved/scene.tif"
ENV = {
    "GEOPRODUCT_STAC_" + k: v
    for k, v in {
        "URL": "https://catalog.invalid",
        "ASSET_ROOT": "https://images.invalid/approved",
        "COLLECTION": "synthetic",
        "LICENCE": "CC0-1.0",
        "ATTRIBUTION": "Synthetic grid",
    }.items()
}
QUERY = dict(
    crs="EPSG:4326",
    bbox=[0, 0, 8, 8],
    collection="synthetic",
    item="scene",
    asset="dem",
    start="2025-01-01T00:00:00Z",
    end="2025-01-03T00:00:00Z",
)


def test_budgets_and_contract() -> None:
    for bad in [
        dict(bbox=[1, 2, 0, 3]),
        dict(bbox=[True, 0, 2, 4]),
        dict(start="2025"),
        dict(end="2024-01-01T00:00:00Z"),
        dict(max_pixels=1000001),
        dict(max_bytes=9000000),
        dict(confirm_large=True, max_bytes=HARD_BYTES + 1),
        dict(max_pixels=HARD_PIXELS + 1, confirm_large=True),
        dict(href=URL),
        dict(band=0),
        dict(resampling="cubic"),
    ]:
        with pytest.raises(ValidationError):
            RasterQuery.model_validate({**QUERY, **bad})
    assert RasterQuery.model_validate(
        {**QUERY, "max_pixels": HARD_PIXELS, "confirm_large": True}
    ).confirm_large


def test_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    from geoproduct.providers import stac_settings
    from geoproduct.providers.base import Capability

    monkeypatch.setattr(stac_settings, "installed", lambda: False)
    with pytest.raises(GeoProductError, match="extra raster"):
        builtin_providers(env=ENV).require("stac", Capability.raster)
    for url in (
        "file:///grid",
        "https://u:p@site.invalid",
        "https://example.invalid?key=abc",
        "https://example.invalid/../file",
    ):
        with pytest.raises(GeoProductError):
            builtin_providers(env={**ENV, "GEOPRODUCT_STAC_URL": url})


def tile(size: int = 8, epsg: int = 4326) -> bytes:
    rio = pytest.importorskip("rasterio")
    values = np.arange(size * size, dtype="int32").reshape(size, size)
    values[0, 0] = -1
    with rio.io.MemoryFile() as f:
        with f.open(
            driver="COG",
            width=size,
            height=size,
            count=1,
            dtype="int32",
            crs=f"EPSG:{epsg}",
            transform=rio.transform.from_origin(
                0,
                8 if epsg == 4326 else 800000,
                8 / size if epsg == 4326 else 100000,
                8 / size if epsg == 4326 else 100000,
            ),
            nodata=-1,
            blocksize=128,
            compress="NONE",
        ) as ds:
            ds.write(values, 1)
        return bytes(f.read())


class Host:
    def __init__(self, blob: bytes):
        self.blob = blob
        self.href = URL
        self.licence = "CC0-1.0"
        self.time = "2025-01-02T00:00:00Z"
        self.requests: list[httpx2.Request] = []
        self.mode = ""
        self.cancel = Event()

    def __call__(self, r: httpx2.Request) -> httpx2.Response:
        self.requests.append(r)
        if r.url.path == "/collections/synthetic/items/scene":
            assert not r.url.query
            return httpx2.Response(
                200,
                json={
                    "type": "Feature",
                    "collection": "synthetic",
                    "id": "other" if self.mode == "wrong" else "scene",
                    "geometry": box(0, 0, 8, 8).__geo_interface__,
                    "properties": {"datetime": self.time, "license": self.licence},
                    "assets": {"dem": {"href": self.href}},
                },
            )
        if r.url.path == "/search":
            assert r.url.host == "catalog.invalid"
            assert r.url.params["collections"] == "synthetic"
            assert r.url.params["bbox"] == "0.0,0.0,8.0,8.0"
            assert r.url.params["datetime"] == QUERY["start"] + "/" + QUERY["end"]
            item = {
                "type": "Feature",
                "id": "scene",
                "collection": "synthetic",
                "geometry": box(0, 0, 1 if self.mode == "footprint" else 8, 8).__geo_interface__,
                "properties": {"datetime": self.time, "license": self.licence},
                "assets": {"dem": {"href": self.href}},
            }
            return httpx2.Response(
                200,
                json={
                    "type": "FeatureCollection",
                    "features": [item],
                    "links": [{"rel": "next"}] if self.mode == "more" else [],
                },
            )
        assert str(r.url) == URL
        start, end = map(int, r.headers["range"][6:].split("-"))
        last = min(end, len(self.blob) - 1)
        if start:
            assert r.headers["if-match"] == '"one"'
        if self.mode == "cancel":
            self.cancel.set()
        headers = {
            "content-range": f"bytes {start}-{last}/{len(self.blob)}",
            "etag": '"two"' if start and self.mode == "changed" else '"one"',
        }
        return httpx2.Response(
            200 if self.mode == "no-range" else 206,
            headers=headers,
            content=self.blob[start : last + 1],
        )

    def run(self, tmp: Path, *shapes: Any, **options: Any) -> Any:
        ws = Workspace(tmp)
        providers = builtin_providers(ws, ENV, transport=httpx2.MockTransport(self))
        stage = STAGES[
            "enrich.raster_sample" if shapes[0].geom_type == "Point" else "enrich.zonal_stats"
        ]
        ctx = StandaloneContext(ws, tmp, providers=providers, cancel=self.cancel)
        data = RecordSet(
            records=[Record(id=f"p{i}", geometry=from_shape(g)) for i, g in enumerate(shapes)]
        )
        return stage(ctx, data, stage.params.model_validate({**QUERY, **options}))


def test_sample_and_cache(tmp_path: Path) -> None:
    host = Host(tile())
    result = host.run(tmp_path, Point(0.5, 7.5), Point(1.5, 6.5))
    assert result.providers[0].requests == 2
    assert result.data.sources[0].licence == "CC0-1.0"
    from geoproduct.engine.data import DataKind, load, save

    folder = tmp_path / "persisted"
    folder.mkdir()
    save(result.data, folder)
    assert load(DataKind.records, folder) == result.data
    attrs = [r.attributes["raster_sample"] for r in result.data.records]
    assert attrs[0].value["status"] == "nodata"
    assert attrs[0].value["sample"] is None
    assert attrs[1].value["sample"] == 9
    assert attrs[1].basis == Basis.estimate
    assert attrs[1].value["request"]["resampling"] == "nearest"
    note = json.loads(result.data.evidence[1].note)
    assert note["href"] == URL
    assert note["window"] == [1, 1, 1, 1]
    # Both points reuse the same range. Never persist raw catalogue responses,
    # which may contain unrelated signed asset links.
    assert len(host.requests) == 2
    assert host.run(tmp_path, Point(2, 2)).providers[0].cache_hits == 0
    assert len(host.requests) == 4


def test_zone(tmp_path: Path) -> None:
    zone = Polygon(box(0, 5, 3, 8).exterior, [box(1, 6, 2, 7).exterior])
    result = Host(tile()).run(tmp_path, zone, box(1.1, 1.1, 1.2, 1.2))
    stat, empty = [r.attributes["zonal_stats"].value for r in result.data.records]
    assert stat["count"] == 7
    assert stat["nodata_count"] == 1
    assert stat["min"] == 1
    assert stat["max"] == 18
    assert stat["mean"] == pytest.approx((1 + 2 + 8 + 10 + 16 + 17 + 18) / 7)
    assert empty["status"] == "no_pixel_centres"
    assert empty["mean"] is None


def test_projected(tmp_path: Path) -> None:
    result = Host(tile(epsg=3857)).run(tmp_path, Point(1, 6))
    attr = result.data.records[0].attributes["raster_sample"]
    assert attr.value["sample"] == 9
    assert attr.value["raster_crs"] == "EPSG:3857"


@pytest.mark.parametrize("mode", ["", "changed", "budget"])
def test_sparse_ranges(tmp_path: Path, mode: str) -> None:
    host = Host(tile(1024))
    host.mode = mode
    if mode:
        with pytest.raises(GeoProductError) as err:
            host.run(
                tmp_path,
                Point(8 - 4 / 1024, 4 / 1024),
                max_bytes=PAGE if mode == "budget" else PAGE * 4,
            )
        assert err.value.code == (
            ErrorCode.too_large if mode == "budget" else ErrorCode.provider_error
        )
    else:
        result = host.run(tmp_path, Point(8 - 4 / 1024, 4 / 1024))
        value = result.data.records[0].attributes["raster_sample"].value
        assert value["sample"] == 1024**2 - 1
        assert value["asset_bytes"] < len(host.blob)
        assert value["asset_bytes"] <= 3 * PAGE


@pytest.mark.parametrize(
    "href",
    [
        "https://images.invalid/approved/../file.tif",
        "https://images.invalid/approved/%2e%2e/file.tif",
        URL + "?sig=hidden",
        "https://else.invalid/x.tif",
        "file:///x.tif",
    ],
)
def test_unsafe_asset(tmp_path: Path, href: str) -> None:
    host = Host(tile())
    host.href = href
    with pytest.raises(GeoProductError):
        host.run(tmp_path, Point(1, 1))
    assert len(host.requests) == 1


@pytest.mark.parametrize(
    "mode",
    [
        "footprint",
        "cancel",
        "no-range",
        "more",
        "license",
        "time",
        "corrupt",
        "pixels",
        "outside",
        "collection",
    ],
)
def test_refusals(tmp_path: Path, mode: str) -> None:
    host = Host(tile())
    host.mode = mode
    options = {}
    if mode == "license":
        host.licence = "other"
    if mode == "time":
        host.time = "2026-01-01T00:00:00Z"
    if mode == "corrupt":
        host.blob = b"not a tiff"
    if mode == "pixels":
        options["max_pixels"] = 2
    if mode == "collection":
        options["collection"] = "unapproved"
    with pytest.raises(GeoProductError) as caught:
        host.run(tmp_path, box(0, 0, 9 if mode == "outside" else 3, 3), **options)
    if mode == "pixels":
        assert caught.value.code == ErrorCode.too_large
    if mode in ("outside", "collection"):
        assert not host.requests
    if mode in ("license", "time", "more", "footprint"):
        assert len(host.requests) == 1


def test_planner() -> None:
    from geoproduct.routing import route

    plan = route("Sample elevation from a STAC raster offline", {}, set(), cli=True, server=False)
    assert plan["providers"] == ["stac"]
    assert "asset" in plan["questions"]
    assert plan["blockers"]
    assert not plan["executed"]


def test_unknown_grid_or_band(tmp_path: Path) -> None:
    with pytest.raises(GeoProductError, match="north-up"):
        Host(tile(epsg=32631)).run(tmp_path, Point(1, 1))
    with pytest.raises(GeoProductError, match="north-up"):
        Host(tile()).run(tmp_path, Point(1, 1), band=2)


def test_outside_grid(tmp_path: Path) -> None:
    with pytest.raises(GeoProductError, match="No clipping"):
        Host(tile()).run(tmp_path, Point(8, 0))


def test_direct_item_utm(tmp_path: Path) -> None:
    host = Host(tile(epsg=32631))
    # Central meridian of zone 31 gives easting 500000. Use a position off grid edges.
    result = host.run(tmp_path, Point(3.1, 6.1), lookup="item", point_utm_epsg=32631)
    attr = result.data.records[0].attributes["raster_sample"].value
    assert attr["sample"] == 13
    assert attr["raster_crs"] == "EPSG:32631"
    assert attr["request"]["lookup"] == "item"
    for epsg in (None, 32632):
        with pytest.raises(GeoProductError):
            host.run(tmp_path, Point(3.1, 6.1), lookup="item", point_utm_epsg=epsg)
    with pytest.raises(GeoProductError):
        host.run(tmp_path, box(3, 6, 4, 7), lookup="item", point_utm_epsg=32631)
    with pytest.raises(ValidationError):
        RasterQuery.model_validate({**QUERY, "point_utm_epsg": 99999})


@pytest.mark.parametrize("mode", ["wrong", "credit", "root", "date"])
def test_direct_item_policy(tmp_path: Path, mode: str) -> None:
    host = Host(tile())
    host.mode = mode
    if mode == "credit":
        host.licence = "different"
    if mode == "root":
        host.href = "https://other.invalid/stolen.tif"
    if mode == "date":
        host.time = "2024-01-01T00:00:00Z"
    with pytest.raises(GeoProductError):
        host.run(tmp_path, Point(1, 2), lookup="item")
    assert len(host.requests) == 1
