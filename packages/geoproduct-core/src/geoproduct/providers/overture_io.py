"""Public Overture I/O. DuckDB sees a read-only filesystem, never an S3 URL."""

import importlib
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from xml.etree import ElementTree

import httpx2

from geoproduct.errors import GeoProductError
from geoproduct.providers.overture_index import _S3, MAX_FILES, Budget
from geoproduct.schemas import ErrorCode

_BUCKET = "s3://overturemaps-us-west-2/"
_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"


def listing(client: httpx2.Client, pattern: str, budget: Budget) -> dict[str, tuple[int, str]]:
    prefix = pattern.removeprefix(_BUCKET).removesuffix("*.parquet")
    if pattern != _BUCKET + prefix + "*.parquet" or not re.fullmatch(
        r"release/[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]{1,4}/theme=[a-z]+/type=[a-z_]+/", prefix
    ):
        raise ValueError("invalid Overture prefix")
    params = {"list-type": "2", "prefix": prefix}
    objects = {}
    for _ in range(2):
        with client.stream("GET", _S3, params=params) as response:
            raw = budget.metadata(response, 1024**2)
        # Accept only UTF-8, entity-free S3 responses.
        text = raw.decode("utf-8")
        if "<!" in text:
            raise ValueError("unexpected S3 declaration")
        root = ElementTree.fromstring(text)
        if root.tag != _NS + "ListBucketResult" or root.findtext(_NS + "Prefix") != prefix:
            raise ValueError("unexpected S3 prefix")
        entries = root.findall(_NS + "Contents")
        if str(len(entries)) != root.findtext(_NS + "KeyCount"):
            raise ValueError("incomplete listing")
        for entry in entries:
            key = entry.findtext(_NS + "Key") or ""
            etag = entry.findtext(_NS + "ETag") or ""
            size = int(entry.findtext(_NS + "Size") or "0")
            path = _BUCKET + key
            if path in objects or size <= 0 or not re.fullmatch(r'"[0-9a-fA-F-]+"', etag):
                raise ValueError("duplicate or invalid S3 object")
            objects[path] = (size, etag)
            if len(objects) > MAX_FILES:
                raise GeoProductError(ErrorCode.too_large, "Overture listing exceeds 1024 files.")
        if root.findtext(_NS + "IsTruncated") == "false":
            return objects
        token = root.findtext(_NS + "NextContinuationToken")
        if not token or root.findtext(_NS + "IsTruncated") != "true":
            raise ValueError("incomplete S3 listing")
        params["continuation-token"] = token
    raise GeoProductError(ErrorCode.too_large, "Overture listing exceeds two pages.")


def read_range(
    client: httpx2.Client, budget: Budget, path: str, size: int, etag: str, start: int, end: int
) -> bytes:
    if not 0 <= start < end <= size:
        raise ValueError("invalid Overture range")
    length = end - start
    budget.charge(length)
    headers = {"If-Match": etag, "Range": f"bytes={start}-{end - 1}"}
    with client.stream("GET", _S3 + path.removeprefix(_BUCKET), headers=headers) as response:
        h = response.headers
        if (
            response.status_code != 206
            or h.get("content-range") != f"bytes {start}-{end - 1}/{size}"
            or h.get("content-length") != str(length)
            or h.get("etag") != etag
            or h.get("content-encoding", "identity") != "identity"
            or "transfer-encoding" in h
        ):
            raise ValueError("unexpected Overture range response")
        data = bytearray()
        for chunk in response.iter_raw():
            if len(data) + len(chunk) > length:
                raise ValueError("excess Overture bytes")
            data.extend(chunk)
        if len(data) != length:
            raise ValueError("short Overture response")
        return bytes(data)


@contextmanager
def partitions(db: Any, agent: str, pattern: str, budget: Budget) -> Iterator[dict[str, str]]:
    # Keep optional filesystem imports off the default install path.
    fs = importlib.import_module("fsspec.spec")
    with httpx2.Client(
        headers={"User-Agent": agent, "Accept-Encoding": "identity"},
        timeout=30,
        follow_redirects=False,
    ) as client:
        objects = listing(client, pattern, budget)
        keys = list(objects)
        names = {key: f"gpe://{i}.parquet" for i, key in enumerate(keys)}
        handles = {name.removeprefix("gpe://"): key for key, name in names.items()}

        class File(fs.AbstractBufferedFile):  # type: ignore[misc, name-defined]
            def _fetch_range(self, start: int, end: int) -> bytes:
                key = handles[self.path]
                return read_range(client, budget, key, *objects[key], start, end)

        class Files(fs.AbstractFileSystem):  # type: ignore[misc, name-defined]
            protocol = "gpe"
            cachable = False

            def modified(self, path: str) -> datetime:
                return datetime.fromtimestamp(0, UTC)

            def info(self, path: str, **kwargs: Any) -> dict[str, Any]:
                key = handles[path.removeprefix("gpe://")]
                return {"name": path, "size": objects[key][0], "type": "file"}

            def _open(self, path: str, mode: str = "rb", **kwargs: Any) -> Any:
                if mode != "rb":
                    raise ValueError("read only")
                return File(
                    self,
                    path,
                    size=objects[handles[path]][0],
                    cache_type="readahead",
                    block_size=65536,
                )

        db.register_filesystem(Files())
        try:
            yield names
        finally:
            # DuckDB translates Python filesystem errors into native IO exceptions.
            if budget.exhausted:
                raise GeoProductError(ErrorCode.too_large, "Overture download budget exceeded.")
