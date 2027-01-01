"""Discovery, budgets and operator policy. No native imports."""

import re
from collections.abc import Mapping
from datetime import datetime
from importlib.util import find_spec
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, StrictBool, model_validator

from geoproduct.errors import GeoProductError
from geoproduct.providers.settings import endpoint_from_env
from geoproduct.schemas import Contract, ErrorCode

KEYS = [
    "GEOPRODUCT_STAC_" + k for k in ("URL", "ASSET_ROOT", "COLLECTION", "LICENCE", "ATTRIBUTION")
]
EXTRA = "Install raster support: uv sync --locked --all-packages --extra raster"
PAGE = 256 * 1024
SOFT_BYTES = 8 * 1024 * 1024
HARD_BYTES = 32 * 1024 * 1024
SOFT_PIXELS = 1_000_000
HARD_PIXELS = 4_000_000


def installed() -> bool:
    return find_spec("rasterio") is not None


def from_env(env: Mapping[str, str]) -> dict[str, str]:
    cfg = {key.removeprefix("GEOPRODUCT_STAC_").lower(): env.get(key, "").strip() for key in KEYS}
    for key in KEYS[:2]:
        url = endpoint_from_env(env, key, "")
        parts = urlsplit(url)
        if url and (
            parts.scheme != "https"
            or len(url) > 180
            or not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]+)?(?:/[A-Za-z0-9_.~-]+)*", url)
            or any(s in (".", "..") for s in parts.path.split("/"))
        ):
            raise GeoProductError(
                ErrorCode.invalid_input, "STAC requires clean operator-approved HTTPS roots."
            )
        cfg[key.removeprefix("GEOPRODUCT_STAC_").lower()] = url
    if any(
        len(v) > 200
        or not v.isprintable()
        or v.lower()
        in {"unknown", "none", "other", "proprietary", "various", "unverified", "pending", "n/a"}
        for v in cfg.values()
    ):
        raise GeoProductError(
            ErrorCode.policy_refused, "Check STAC collection rights and settings."
        )
    return cfg


Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")]
Coordinate = Annotated[float, Field(strict=True, allow_inf_nan=False)]
Stamp = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")]


class RasterQuery(Contract):
    provider: Literal["stac"] = "stac"
    crs: Literal["EPSG:4326"]
    bbox: tuple[Coordinate, Coordinate, Coordinate, Coordinate]
    collection: Key
    start: Stamp
    end: Stamp
    item: Key
    asset: Key
    lookup: Literal["search", "item"] = "search"
    point_utm_epsg: int | None = Field(default=None, strict=True)
    band: int = Field(default=1, ge=1, le=16, strict=True)
    resampling: Literal["nearest"] = "nearest"
    max_pixels: int = Field(default=SOFT_PIXELS, ge=1, le=HARD_PIXELS, strict=True)
    max_bytes: int = Field(default=SOFT_BYTES, ge=PAGE, le=HARD_BYTES, strict=True)
    confirm_large: StrictBool = False

    @model_validator(mode="after")
    def bounds(self) -> Self:
        if self.point_utm_epsg is not None and not (
            32601 <= self.point_utm_epsg <= 32660 or 32701 <= self.point_utm_epsg <= 32760
        ):
            raise ValueError("Expected a WGS84 UTM zone for point sampling")
        w, s, e, n = self.bbox
        if (
            not -180 <= w < e <= 180
            or not -90 <= s < n <= 90
            or datetime.fromisoformat(self.start) > datetime.fromisoformat(self.end)
        ):
            raise ValueError("Expected ordered WGS84 bbox and UTC time bounds")
        if not self.confirm_large and (
            self.max_pixels > SOFT_PIXELS or self.max_bytes > SOFT_BYTES
        ):
            raise ValueError("Review higher raster budgets and set confirm_large=true")
        return self
