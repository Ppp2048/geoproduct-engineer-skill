"""Offline contracts for optional spatial indexing of public Overture partitions."""

import json
from dataclasses import replace

import httpx2
import pytest
from shapely.geometry import Point

from geoproduct.errors import GeoProductError
from geoproduct.providers import overture
from geoproduct.providers import overture_index as index
from geoproduct.providers.base import FeatureQuery
from geoproduct.providers.registry import builtin_providers
from geoproduct.schemas import Area, ErrorCode
from geoproduct.workspace import Workspace

ROOT = "release/2026-12-16.0/theme=places/type=place/"
KEY = ROOT + "part-00001-abc.zstd.parquet"
PATH = "s3://overturemaps-us-west-2/" + KEY
URL = "https://stac.overturemaps.org/2026-12-16.0/places/place/00001/00001.json"
AREA = (1, 2, 3, 4)


def item():
    return {
        "type": "Feature",
        "id": "00001",
        "collection": "place",
        "bbox": [1, 2, 3, 4],
        "assets": {
            "aws": {
                "href": "https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/" + KEY,
                "file:size": 138,
            }
        },
    }


def mock_index(monkeypatch, body, status=200):
    client = httpx2.Client

    def handler(request):
        assert str(request.url) == URL
        assert request.headers["user-agent"] == "tests/1"
        return httpx2.Response(
            status, stream=httpx2.ByteStream(body), headers={"location": "https://example.com/"}
        )

    monkeypatch.setattr(
        index.httpx2, "Client", lambda **kw: client(transport=httpx2.MockTransport(handler), **kw)
    )


@pytest.mark.parametrize(
    ("bounds", "expected"),
    [
        (AREA, True),
        ((3, 4, 4, 5), True),
        ((5, 6, 7, 8), False),
        ((170, 0, -170, 10), False),
        ((1, 0, -170, 10), True),
        ((170, 0, 2, 10), True),
    ],
)
def test_inclusive_pruning(monkeypatch, bounds, expected):
    mock_index(monkeypatch, json.dumps(item()).encode())
    assert index.select_files([PATH], bounds, "tests/1") == ([PATH] if expected else [])


@pytest.mark.parametrize(
    "bad", ["href", "size", "id", "collection", "bounds", "boolean", "redirect", "timeout"]
)
def test_index_rejects_inconsistent_or_unavailable_items(monkeypatch, bad):
    data = item()
    if bad == "href":
        data["assets"]["aws"]["href"] = "https://example.com/other.parquet"
    elif bad == "size":
        data["assets"]["aws"]["file:size"] = False
    elif bad in ("id", "collection"):
        data[bad] = "other"
    elif bad == "bounds":
        data["bbox"] = [2, 1, -1, 3]
    elif bad == "boolean":
        data["bbox"][1] = True
    mock_index(monkeypatch, json.dumps(data).encode(), 302 if bad == "redirect" else 200)
    if bad == "timeout":
        with (
            httpx2.Client(headers={"User-Agent": "tests/1"}) as client,
            pytest.raises(TimeoutError),
        ):
            index._item(client, PATH, 0)
    else:
        with pytest.raises(ValueError, match=r"index|metadata"):
            index.select_files([PATH], AREA, "tests/1")


@pytest.mark.parametrize("cap", ["MAX_ITEM", "MAX_SCAN", "MAX_OBJECT_BYTES"])
def test_budget_exhaustion_is_not_partial_success(monkeypatch, cap):
    mock_index(monkeypatch, json.dumps(item()).encode())
    monkeypatch.setattr(index, cap, 0)
    with pytest.raises(GeoProductError) as caught:
        index.select_files([PATH], AREA, "tests/1")
    assert caught.value.code == ErrorCode.too_large


def query():
    return FeatureQuery(
        area=Area(bbox=AREA), tags={"type": None}, release="2026-12-16.0", theme="places"
    )


def test_empty_address_fields_keep_source_evidence():
    raw = [{"freeform": "", "postcode": "", "locality": "Monaco", "country": "MC"}]
    record = overture._convert(
        {"id": "a", "geometry": Point(2, 3).wkb, "addresses": raw}, "places", query()
    )
    assert record.address.full is None
    assert record.address.postcode is None
    assert record.address.country_code == "MC"
    assert record.attributes["overture_addresses"].value == raw
    assert overture._address({"addresses": [{"freeform": " "}]}) is None
    with pytest.raises(ValueError, match="text"):
        overture._address({"addresses": [{"postcode": False}]})


def test_result_budget_rejects_without_caching(tmp_path, monkeypatch):
    env = {
        "GEOPRODUCT_USER_AGENT": "tests/1",
        "GEOPRODUCT_OVERTURE_CATALOG": json.dumps(
            {
                "release": query().release,
                "themes": {"places": {"licence": "CC0-1.0", "attribution": "fixture"}},
                "network": True,
            }
        ),
    }
    provider = builtin_providers(Workspace(tmp_path), env).get("overture")
    calls = []

    def scan(*args):
        calls.append(args)
        yield {"id": "abc", "geometry": Point(2, 3).wkb}

    monkeypatch.setattr(overture, "execute", lambda scan, deadline: overture.collect_bytes(scan))
    monkeypatch.setattr(overture, "_scan", scan)
    original = provider.settings
    provider.settings = replace(original, max_bytes=2)
    with pytest.raises(GeoProductError) as caught:
        provider.features(query())
    assert caught.value.code == ErrorCode.too_large
    provider.settings = original
    assert not provider.features(query()).from_cache
    assert len(calls) == 2

    provider.settings = replace(original, max_bytes=2)
    with pytest.raises(GeoProductError) as cached:
        provider.features(query())
    assert cached.value.code == ErrorCode.too_large
    assert len(calls) == 2


def test_remote_scan_fails_before_parquet_without_permission(monkeypatch):
    from contextlib import nullcontext

    from geoproduct.providers import overture_io

    monkeypatch.setattr(overture_io, "partitions", lambda *_: nullcontext({PATH: PATH}))
    monkeypatch.setattr(overture, "_connection", lambda _: nullcontext(None))
    monkeypatch.setattr(overture, "MAX_SCAN", 0)
    pattern = PATH.rsplit("/", 1)[0] + "/*.parquet"
    with pytest.raises(GeoProductError) as caught:
        list(overture._scan([pattern], AREA, "tests/1", False, index.Budget(100)))
    assert caught.value.code == ErrorCode.too_large
    monkeypatch.setattr(overture, "select_files", lambda *_: [])
    assert list(overture._scan([pattern], AREA, "tests/1", True, index.Budget(100))) == []
    monkeypatch.setattr(overture, "MAX_FILES", 0)
    with pytest.raises(GeoProductError) as listing:
        list(overture._scan([pattern], AREA, "tests/1", True, index.Budget(100)))
    assert listing.value.code == ErrorCode.too_large


def test_rolling_index_keeps_order_and_four_slots(monkeypatch):
    from threading import Event, Lock

    lock = Lock()
    refill = Event()
    count = peak = 0

    def fetch(client, path, deadline, budget):
        nonlocal count, peak
        with lock:
            count += 1
            peak = max(count, peak)
        if path == "0":
            assert refill.wait(8)
        if path == "4":
            refill.set()
        with lock:
            count -= 1
        return AREA, 1

    monkeypatch.setattr(index, "_item", fetch)
    paths = list(map(str, range(8)))
    assert index.select_files(paths, AREA, "tests/1") == paths
    assert peak <= 4


@pytest.mark.parametrize(
    ("status", "headers", "expected"),
    [(503, {}, 2), (403, {}, 1), (429, {}, 1), (503, {"Retry-After": "5"}, 1)],
)
def test_bounded_index_retry(monkeypatch, status, headers, expected):
    import time

    calls = []

    def reply(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx2.Response(status, headers=headers)
        return httpx2.Response(200, stream=httpx2.ByteStream(json.dumps(item()).encode()))

    with httpx2.Client(transport=httpx2.MockTransport(reply)) as client:
        if expected == 2:
            assert index._item(client, PATH, time.monotonic() + 10)[1] == 138
        else:
            with pytest.raises(ValueError, match="unavailable Overture metadata"):
                index._item(client, PATH, time.monotonic() + 10)
    assert len(calls) == expected


def test_retry_respects_deadline_and_attempt_limit(monkeypatch):
    import time

    calls = []

    def unavailable(request):
        calls.append(request)
        raise httpx2.ConnectTimeout("offline")

    with httpx2.Client(transport=httpx2.MockTransport(unavailable)) as client:
        with pytest.raises(httpx2.ConnectTimeout):
            index._item(client, PATH, time.monotonic() + 5)
        assert len(calls) == 2
        monkeypatch.setattr(index.time, "monotonic", lambda: 10.0)
        with pytest.raises(TimeoutError):
            index._item(client, PATH, 10.1)
        assert len(calls) == 3
