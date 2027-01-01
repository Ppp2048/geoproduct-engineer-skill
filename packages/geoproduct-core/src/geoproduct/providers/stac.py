"""Single-page STAC search and immutable, budgeted HTTP range access."""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

import httpx2
import shapely
from shapely.geometry.base import BaseGeometry

from geoproduct.engine.fingerprint import sha256_json
from geoproduct.errors import GeoProductError
from geoproduct.geo.antimeridian_v3 import normalize_feature_collection
from geoproduct.geo.shapes import to_shape
from geoproduct.providers.base import Provider, ProviderInfo
from geoproduct.providers.catalog import stac_info
from geoproduct.providers.http import HttpClient, Throttle
from geoproduct.providers.settings import HttpSettings
from geoproduct.providers.stac_settings import EXTRA, PAGE, RasterQuery, installed
from geoproduct.schemas import ErrorCode


@dataclass(frozen=True)
class Asset:
    href: str
    observed: str
    item_hash: str
    footprint: BaseGeometry
    retrieved: datetime
    cached: bool
    requests: int


def _selection(
    raw: Any, q: RasterQuery, config: dict[str, str]
) -> tuple[str, str, str, BaseGeometry]:
    if (
        raw["type"] != "FeatureCollection"
        or not isinstance(raw["features"], list)
        or len(raw["features"]) > 50
        or any(link["rel"] == "next" for link in raw.get("links", []))
    ):
        raise ValueError
    matches = [f for f in raw["features"] if f["id"] == q.item and f["collection"] == q.collection]
    if len(matches) != 1:
        raise ValueError
    item = matches[0]
    props = item["properties"]
    stamp = props["datetime"]
    observed = datetime.fromisoformat(stamp)
    asset = item["assets"][q.asset]
    if (
        item["type"] != "Feature"
        or not stamp.endswith("Z")
        or "T" not in stamp
        or len(stamp) > 36
        or not datetime.fromisoformat(q.start) <= observed <= datetime.fromisoformat(q.end)
        or any(
            obj.get("license", config["licence"]) != config["licence"]
            for obj in (item, props, asset)
        )
    ):
        raise ValueError
    href = asset["href"]
    root = config["asset_root"] + "/"
    if not href.startswith(root) or len(href) > 450:
        raise ValueError
    tail = href[len(root) :]
    if not re.fullmatch(r"[A-Za-z0-9_.~/-]+[.]tiff?", tail, re.I) or any(
        s in ("", ".", "..") for s in tail.split("/")
    ):
        raise ValueError
    geom = item["geometry"]
    if geom["type"] not in ("Polygon", "MultiPolygon") or "crs" in geom or "crs" in item:
        raise ValueError
    _, report = normalize_feature_collection(
        {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": geom}]}
    )
    footprint = to_shape(geom)
    if report["changed_features"] or shapely.get_coordinate_dimension(footprint) != 2:
        raise ValueError
    return href, stamp, sha256_json(item), footprint


class StacProvider(Provider):
    def __init__(
        self, config: dict[str, str], settings: HttpSettings, transport: httpx2.BaseTransport | None
    ):
        self.config = dict(config)
        self.http = HttpClient(
            "stac",
            replace(settings, max_bytes=1_000_000, max_retries=0, cache_dir=None),
            Throttle(5),
            transport=transport,
        )

    @property
    def info(self) -> ProviderInfo:
        return stac_info(self.config)

    def search(self, q: RasterQuery) -> Asset:
        if not installed():
            raise GeoProductError(ErrorCode.capability_unsupported, EXTRA)
        if not self.info.configured or q.collection != self.config["collection"]:
            raise GeoProductError(
                ErrorCode.policy_refused, "Check configured STAC collection and rights."
            )
        selected = []

        def check(data: Any) -> GeoProductError | None:
            try:
                if q.lookup == "item":
                    if any(link["rel"] == "next" for link in data.get("links", [])):
                        raise ValueError
                    data = {"type": "FeatureCollection", "features": [data]}
                selected.append(_selection(data, q, self.config))
            except (
                ValueError,
                TypeError,
                KeyError,
                IndexError,
                AttributeError,
                OverflowError,
                RecursionError,
                shapely.errors.GEOSException,
            ):
                return GeoProductError(
                    ErrorCode.provider_error,
                    "Check STAC item, time, licence and asset root. Narrow paginated searches.",
                )
            return None

        params = {
            "bbox": ",".join(map(str, q.bbox)),
            "datetime": q.start + "/" + q.end,
            "collections": q.collection,
            "limit": "50",
        }
        try:
            url = self.config["url"]
            if q.lookup == "item":
                result = self.http.get_json(
                    f"{url}/collections/{q.collection}/items/{q.item}", {}, check=check
                )
            else:
                result = self.http.get_json(url + "/search", params, check=check)
        except GeoProductError as exc:
            raise GeoProductError(exc.code, str(exc)) from None
        return Asset(*selected[0], result.retrieved_at, result.from_cache, result.requests)


class Pages:
    """Cache pages within a stage. Never mix revisions or follow redirects."""

    def __init__(
        self, provider: StacProvider, asset: Asset, q: RasterQuery, check: Callable[[], None]
    ):
        self.http = provider.http
        self.href = asset.href
        self.check = check
        self.limit = q.max_bytes
        self.cache: dict[int, bytes] = {}
        self.size = 0
        self.etag = ""
        self.used = 0
        self.failure: GeoProductError | None = None
        self.page(0)
        if self.cache[0][:4] not in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
            raise GeoProductError(ErrorCode.provider_error, "Expected a TIFF asset.")

    def page(self, offset: int) -> bytes:
        if self.failure:
            raise self.failure
        if offset in self.cache:
            return self.cache[offset]
        try:
            self.check()
            if self.used + min(PAGE, self.size - offset if self.size else PAGE) > self.limit:
                raise GeoProductError(
                    ErrorCode.too_large, "STAC asset exceeds the approved range budget."
                )
            page = self._fetch(offset)
            self.used += len(page)
            self.cache[offset] = page
            return page
        except GeoProductError as exc:
            self.failure = exc
            raise
        except (httpx2.HTTPError, ValueError, OverflowError):
            self.failure = GeoProductError(
                ErrorCode.provider_error,
                "Invalid or changed STAC byte range. Require HTTP 206 and a strong ETag.",
            )
            raise self.failure from None

    def _fetch(self, offset: int) -> bytes:
        end = min(offset + PAGE, self.size or PAGE) - 1
        headers = {
            "Range": f"bytes={offset}-{end}",
            "Accept-Encoding": "identity",
            "Accept": "image/tiff",
        }
        if self.etag:
            headers["If-Match"] = self.etag
        with (
            self.http.throttle.slot(),
            self.http._http().stream("GET", self.href, headers=headers) as response,
        ):
            h = response.headers
            tag = h.get("etag", "")
            match = re.fullmatch(r"bytes ([0-9]+)-([0-9]+)/([0-9]+)", h.get("content-range", ""))
            if (
                response.status_code != 206
                or not match
                or h.get("content-encoding", "identity") != "identity"
                or not re.fullmatch(r'"[A-Za-z0-9_.:-]{1,128}"', tag)
                or (self.etag and tag != self.etag)
            ):
                raise ValueError
            start, last, total = map(int, match.groups())
            if (
                not 0 <= start == offset <= last == min(end, total - 1)
                or total > 2**44
                or (self.size and total != self.size)
            ):
                raise ValueError
            self.size, self.etag = total, tag
            expected = last - start + 1
            if int(h.get("content-length", expected)) != expected:
                raise ValueError
            buf = bytearray()
            for chunk in response.iter_bytes():
                self.check()
                if len(buf) + len(chunk) > expected:
                    raise ValueError
                buf.extend(chunk)
            if len(buf) != expected:
                raise ValueError
            return bytes(buf)
