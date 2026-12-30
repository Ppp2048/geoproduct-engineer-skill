"""Offline transfer, native read and killable deadline contracts."""

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx2
import pytest
from pydantic import ValidationError

from geoproduct.errors import GeoProductError
from geoproduct.providers import overture, overture_io, overture_worker
from geoproduct.providers.base import FeatureQuery
from geoproduct.providers.http import Throttle
from geoproduct.providers.overture_index import Budget, _item
from geoproduct.providers.overture_settings import Catalog
from geoproduct.schemas import Area, ErrorCode

PREFIX = "release/2026-12-16.0/theme=places/type=place/"
KEY = PREFIX + "part-00001-test.parquet"
PATH = "s3://overturemaps-us-west-2/" + KEY
GLOB = PATH.rsplit("/", 1)[0] + "/*.parquet"
ETAG = '"abcd"'
BOX = (0.003, 0.003, 0.005, 0.005)


def request():
    return overture_worker.Scan(
        query=FeatureQuery(
            area=Area(bbox=BOX), tags={"type": None}, release="2026-12-16.0", theme="places"
        ),
        theme="places",
        paths=[GLOB],
        agent="test/1",
        indexed=False,
        max_download_bytes=1024,
        max_result_bytes=4096,
    )


def xml(size):
    return (
        f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        f"<Prefix>{PREFIX}</Prefix><IsTruncated>false</IsTruncated><KeyCount>1</KeyCount>"
        f"<Contents><Key>{KEY}</Key><Size>{size}</Size><ETag>{ETAG}</ETag></Contents></ListBucketResult>"
    ).encode()


def reply(data, headers=None, status=200):
    return httpx2.Response(
        status,
        stream=httpx2.ByteStream(data),
        headers={"content-length": str(len(data)), **(headers or {})},
    )


def transport(data, calls):
    def handler(req):
        calls.append(str(req.url))
        if req.url.path == "/":
            assert req.url.params["prefix"] == PREFIX
            return reply(xml(len(data)))
        assert req.url.path == "/" + KEY
        assert req.headers["if-match"] == ETAG
        first, last = map(int, req.headers["range"].removeprefix("bytes=").split("-"))
        return reply(
            data[first : last + 1],
            {"content-range": f"bytes {first}-{last}/{len(data)}", "etag": ETAG},
            206,
        )

    return httpx2.MockTransport(handler)


def test_aggregate_listing_index_and_repeated_ranges():
    calls = []
    item = json.dumps(
        {
            "type": "Feature",
            "collection": "place",
            "id": "00001",
            "bbox": list(BOX),
            "assets": {
                "aws": {
                    "href": "https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/" + KEY,
                    "file:size": 5,
                }
            },
        }
    ).encode()
    budget = Budget(len(xml(5)) + len(item) + 4)
    with httpx2.Client(transport=transport(b"abcde", calls)) as client:
        assert overture_io.listing(client, GLOB, budget) == {PATH: (5, ETAG)}
        with httpx2.Client(transport=httpx2.MockTransport(lambda _: reply(item))) as stac:
            _item(stac, PATH, time.monotonic() + 30, budget)
        for _ in range(2):
            assert overture_io.read_range(client, budget, PATH, 5, ETAG, 1, 3) == b"bc"
        assert budget.remaining == 0
        with pytest.raises(GeoProductError) as exc:
            overture_io.read_range(client, budget, PATH, 5, ETAG, 0, 1)
        assert exc.value.code == ErrorCode.too_large
        assert len(calls) == 3


def test_concurrent_charges():
    budget = Budget(7)

    def spend(_):
        try:
            budget.charge(1)
        except GeoProductError:
            return 0
        return 1

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(spend, range(20))) == 7


@pytest.mark.parametrize(
    ("status", "headers"),
    [
        (200, {}),
        (302, {}),
        (206, {"etag": '"changed"'}),
        (206, {"content-range": "bytes 1-2/3"}),
        (206, {"content-length": "4"}),
        (206, {"content-encoding": "gzip"}),
    ],
)
def test_fail_closed_on_invalid_ranges(status, headers):
    response = reply(b"abc", {"etag": ETAG, "content-range": "bytes 0-2/3", **headers}, status)
    with (
        httpx2.Client(transport=httpx2.MockTransport(lambda _: response)) as client,
        pytest.raises(ValueError, match="range response"),
    ):
        overture_io.read_range(client, Budget(3), PATH, 3, ETAG, 0, 3)


@pytest.mark.parametrize(
    "body",
    [
        xml(3).replace(b"false", b"true"),
        xml(3).replace(b"Count>1", b"Count>2"),
        b"<!DOCTYPE xml>" + xml(3),
    ],
)
def test_bad_listing(body):
    with (
        httpx2.Client(transport=httpx2.MockTransport(lambda _: reply(body))) as client,
        pytest.raises(ValueError, match=r"incomplete|declaration"),
    ):
        overture_io.listing(client, GLOB, Budget(4096))


def test_listing_budget_refused_before_body_read():
    class Stream(httpx2.SyncByteStream):
        def __iter__(self):
            pytest.fail("body was read")
            yield b"x"

    with pytest.raises(GeoProductError) as caught:
        Budget(1).metadata(
            httpx2.Response(200, headers={"content-length": "2"}, stream=Stream()), 100
        )
    assert caught.value.code == ErrorCode.too_large


def test_real_duckdb_range_budget(monkeypatch):
    for extra in ("duckdb", "duckdb_extension_spatial", "fsspec"):
        pytest.importorskip(extra)
    data = Path(overture.__file__).with_name("sample_town").joinpath("places.parquet").read_bytes()
    calls = []
    client = httpx2.Client
    monkeypatch.setattr(
        httpx2, "Client", lambda **kw: client(transport=transport(data, calls), **kw)
    )
    with pytest.raises(GeoProductError) as caught:
        list(overture._scan([GLOB], BOX, "tests/1", False, Budget(len(xml(len(data))) + 1)))
    assert caught.value.code == ErrorCode.too_large
    assert len(calls) == 1
    assert list(overture._scan([GLOB], BOX, "tests/1", False, Budget(1024**2)))
    assert len(calls) > 2


@pytest.mark.parametrize(
    "options",
    [
        {"timeout_seconds": 0},
        {"timeout_seconds": True},
        {"max_download_bytes": -1},
        {"max_download_bytes": 9 * 1024**3},
    ],
)
def test_invalid_operator_budget(options):
    with pytest.raises(ValidationError):
        Catalog(release="2026-12-16.0", themes={}, network=True, **options)


def test_throttle_wait_consumes_deadline():
    throttle = Throttle(1)
    with (
        throttle.slot(),
        pytest.raises(GeoProductError) as exc,
        throttle.slot(deadline=time.monotonic()),
    ):
        pytest.fail("entered occupied slot")
    assert exc.value.code == ErrorCode.timeout
    assert not exc.value.error.retryable


def test_worker_killed_reaped_and_partial_result_removed(monkeypatch):
    original = subprocess.Popen
    processes = []

    def launch(cmd, **kw):
        code = (
            "from pathlib import Path;import sys,time;"
            "Path(sys.argv[1],'result').write_bytes(b'[]');time.sleep(90)"
        )
        child = original([sys.executable, "-I", "-c", code, cmd[-1]], **kw)
        processes.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", launch)
    start = time.monotonic()
    with pytest.raises(GeoProductError) as caught:
        overture_worker.execute(request(), start + 2)
    assert caught.value.code == ErrorCode.timeout
    assert not caught.value.error.retryable
    assert time.monotonic() - start < 15
    assert processes[0].returncode is not None
    assert not Path(processes[0].args[-1]).exists()
