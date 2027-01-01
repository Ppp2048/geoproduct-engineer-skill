"""Opt-in partition pruning using Overture's release STAC items.

Only construct URLs from validated S3 paths. Never follow links in a response.
"""

import json
import math
import re
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from threading import Lock
from typing import Any

import httpx2

from geoproduct.errors import GeoProductError
from geoproduct.schemas import ErrorCode

MAX_FILES = 1024
MAX_SCAN = 32
MAX_OBJECT_BYTES = 8 * 1024**3
MAX_ITEM = 32768
_ROOT = "https://stac.overturemaps.org"
_S3 = "https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/"
_KEY = re.compile(
    r"s3://overturemaps-us-west-2/release/(\d{4}-\d\d-\d\d\.\d{1,4})/"
    r"theme=([a-z]+)/type=([a-z_]+)/part-([0-9]{5})-[a-zA-Z0-9._-]+\.parquet"
)
type Bounds = tuple[float, float, float, float]


class Budget:
    """One counter per scan, shared by listing, index threads and range reads."""

    def __init__(self, limit: int):
        self.remaining = limit
        self.lock = Lock()
        self.exhausted = False

    def charge(self, size: int) -> None:
        with self.lock:
            if size < 0 or size > self.remaining or self.exhausted:
                self.exhausted = True
                raise GeoProductError(ErrorCode.too_large, "Overture download budget exceeded.")
            self.remaining -= size

    def metadata(self, response: httpx2.Response, limit: int) -> bytes:
        if (
            response.status_code != 200
            or response.headers.get("content-encoding", "identity") != "identity"
        ):
            raise ValueError("unavailable Overture metadata")
        # Reserve before reading, even for chunked metadata. Concurrent readers
        # cannot each spend the same remaining bytes.
        expected = response.headers.get("content-length")
        reserved = int(expected) if expected is not None else limit
        if not 0 <= reserved <= limit:
            raise GeoProductError(ErrorCode.too_large, "Overture metadata exceeds item limit.")
        self.charge(reserved)
        body = bytearray()
        for chunk in response.iter_raw():
            if len(body) + len(chunk) > reserved:
                raise GeoProductError(ErrorCode.too_large, "Overture metadata exceeds item limit.")
            body.extend(chunk)
        if expected is not None and len(body) != reserved:
            raise ValueError("short Overture metadata")
        with self.lock:
            self.remaining += reserved - len(body)
        return bytes(body)


def _item(
    client: httpx2.Client, path: str, deadline: float, budget: Budget | None = None
) -> tuple[Bounds, int]:
    match = _KEY.fullmatch(path)
    if not match:
        raise ValueError("unsupported indexed partition")
    release, theme, kind, part = match.groups()
    url = f"{_ROOT}/{release}/{theme}/{kind}/{part}/{part}.json"
    budget = budget or Budget(MAX_ITEM)
    for attempt in range(2):
        if time.monotonic() >= deadline:
            raise TimeoutError
        try:
            with client.stream("GET", url) as response:
                if (
                    attempt
                    or response.status_code not in (502, 503, 504)
                    or "retry-after" in response.headers
                ):
                    body = budget.metadata(response, MAX_ITEM)
                    break
        except (httpx2.ConnectError, httpx2.ReadTimeout, httpx2.ConnectTimeout, httpx2.ReadError):
            if attempt:
                raise
        # One retry per idempotent lookup. Never reset the shared byte or time budget.
        if time.monotonic() + 0.25 >= deadline:
            raise TimeoutError
        time.sleep(0.25)
    if time.monotonic() >= deadline:
        raise TimeoutError
    item: dict[str, Any] = json.loads(body)
    asset = item["assets"]["aws"]
    size = asset["file:size"]
    bbox = item["bbox"]
    if (
        item["type"] != "Feature"
        or item["collection"] != kind
        or item["id"] != part
        or asset["href"] != _S3 + path.removeprefix("s3://overturemaps-us-west-2/")
        or type(size) is not int
        or size <= 0
        or not isinstance(bbox, list)
        or len(bbox) != 4
        or any(type(v) not in (float, int) or not math.isfinite(v) for v in bbox)
        or not -180 <= bbox[0] <= bbox[2] <= 180
        or not -90 <= bbox[1] <= bbox[3] <= 90
    ):
        raise ValueError("inconsistent Overture index")
    return (bbox[0], bbox[1], bbox[2], bbox[3]), size


def select_files(
    files: list[str], area: Bounds, agent: str, budget: Budget | None = None
) -> list[str]:
    west, south, east, north = area
    budget = budget or Budget(512 * 1024**2)
    total = 0
    deadline = time.monotonic() + 300
    with (
        httpx2.Client(
            headers={"User-Agent": agent, "Accept-Encoding": "identity"},
            timeout=12,
            follow_redirects=False,
        ) as client,
        ThreadPoolExecutor(max_workers=4) as pool,
    ):
        # Refill free slots as soon as they finish. One slow partition must not
        # hold up the next batch. Reconstruct listing order before scanning.
        pending = iter(enumerate(files))
        active: dict[Future[tuple[Bounds, int]], int] = {}
        kept: set[int] = set()
        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError
            while len(active) < 4:
                entry = next(pending, None)
                if entry is None:
                    break
                i, path = entry
                active[pool.submit(_item, client, path, deadline, budget)] = i
            if not active:
                break
            done, _ = wait(
                active, timeout=max(0, deadline - time.monotonic()), return_when=FIRST_COMPLETED
            )
            for job in done:
                i = active.pop(job)
                (left, bottom, right, top), size = job.result()
                if bottom > north or top < south:
                    continue
                # A wrapping query covers either side of the antimeridian.
                outside = (
                    (right < west or left > east) if west < east else (right < west and left > east)
                )
                if outside:
                    continue
                total += size
                kept.add(i)
                if total > MAX_OBJECT_BYTES or len(kept) > MAX_SCAN:
                    raise GeoProductError(
                        ErrorCode.too_large,
                        "Overture scan exceeds 32 files or 8 GiB of indexed objects. "
                        "Narrow the area or use a mirror.",
                    )
    return [files[i] for i in sorted(kept)]
