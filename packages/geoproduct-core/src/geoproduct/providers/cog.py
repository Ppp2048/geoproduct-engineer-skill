"""Read only requested native windows. Never pass a remote href to GDAL."""

import io
import math
from collections.abc import Callable
from importlib import import_module
from typing import Any
from uuid import uuid4

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

from geoproduct.errors import GeoProductError
from geoproduct.providers.stac import Pages
from geoproduct.providers.stac_settings import PAGE, RasterQuery
from geoproduct.schemas import ErrorCode


class Cursor(io.RawIOBase):
    def __init__(self, pages: Pages):
        super().__init__()
        self.pages = pages
        self.pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = 0) -> int:
        new = (0, self.pos, self.pages.size)[whence] + offset
        if new < 0:
            raise OSError("Negative seek")
        self.pos = new
        return new

    def read(self, size: int | None = -1) -> bytes:
        remaining = self.pages.size - self.pos
        count = remaining if size is None or size < 0 else min(size, remaining)
        if count > self.pages.limit:
            self.pages.failure = GeoProductError(
                ErrorCode.too_large, "Raster read exceeds byte budget."
            )
            return b""
        buf = bytearray()
        while count > 0:
            base = self.pos // PAGE * PAGE
            try:
                chunk = self.pages.page(base)[self.pos - base : self.pos - base + count]
            except GeoProductError:
                # A Python exception crossing the GDAL callback can be lost.
                # Signal a short read and re-raise the latched failure in windows().
                return b""
            if not chunk:
                self.pages.failure = GeoProductError(ErrorCode.provider_error, "Short COG read.")
                return b""
            self.pos += len(chunk)
            count -= len(chunk)
            buf.extend(chunk)
        return bytes(buf)


def _window(src: Any, shape: BaseGeometry, epsg: int) -> tuple[int, int, int, int]:
    left, bottom, right, top = shape.bounds
    if epsg not in (4326, 3857):
        if (
            shape.geom_type != "Point"
            or not -80 <= bottom <= 84
            or (epsg >= 32701 and bottom > 0)
            or (epsg <= 32660 and bottom < 0)
        ):
            raise ValueError("Expected point in UTM hemisphere")
        east, north = import_module("rasterio.warp").transform(
            "EPSG:4326", f"EPSG:{epsg}", [left], [bottom]
        )
        left = right = east[0]
        bottom = top = north[0]
    if epsg == 3857:
        if max(abs(bottom), abs(top)) > 85.0511287798066:
            raise ValueError
        left, right = [6378137 * math.radians(v) for v in (left, right)]
        bottom, top = [6378137 * math.asinh(math.tan(math.radians(v))) for v in (bottom, top)]
    tr = src.transform
    x0, y0 = (left - tr.c) / tr.a, (top - tr.f) / tr.e
    x1, y1 = (right - tr.c) / tr.a, (bottom - tr.f) / tr.e
    col, row = math.floor(x0), math.floor(y0)
    stop_x, stop_y = (
        (col + 1, row + 1) if shape.geom_type == "Point" else (math.ceil(x1), math.ceil(y1))
    )
    if not (0 <= col < stop_x <= src.width and 0 <= row < stop_y <= src.height):
        raise GeoProductError(ErrorCode.invalid_input, "Geometry outside raster grid. No clipping.")
    return col, row, stop_x - col, stop_y - row


def _read(
    src: Any, q: RasterQuery, shapes: list[BaseGeometry], check: Callable[[], None]
) -> list[dict[str, Any]]:
    epsg = src.crs.to_epsg() if src.crs else None
    tr = src.transform
    if (
        epsg is None
        or (
            epsg not in (4326, 3857)
            if q.point_utm_epsg is None
            else (epsg != q.point_utm_epsg or any(g.geom_type != "Point" for g in shapes))
        )
        or tr.b
        or tr.d
        or not tr.a > 0
        or not tr.e < 0
        or src.tags(ns="IMAGE_STRUCTURE").get("LAYOUT") != "COG"
        or not q.band <= src.count <= 16
        or max(max(b) for b in src.block_shapes) > 1024
        or src.dtypes[q.band - 1]
        not in {"uint8", "int8", "uint16", "int16", "uint32", "int32", "float32", "float64"}
    ):
        raise GeoProductError(
            ErrorCode.invalid_input,
            "Expected a north-up EPSG:4326, 3857 or pinned UTM point COG.",
        )
    windows = [_window(src, g, epsg) for g in shapes]
    if sum(w * h for _, _, w, h in windows) > q.max_pixels:
        raise GeoProductError(ErrorCode.too_large, "Raster windows exceed approved pixel budget.")
    output = []
    nodata = src.nodatavals[q.band - 1]
    for shape, (x, y, w, h) in zip(shapes, windows, strict=True):
        check()
        block = src.read(q.band, window=((y, y + h), (x, x + w)), masked=True)
        check()
        if block.shape != (h, w):
            raise ValueError
        included = np.ones((h, w), dtype=bool)
        if shape.geom_type != "Point":
            xs = tr.c + tr.a * (np.arange(x, x + w) + 0.5)
            ys = tr.f + tr.e * (np.arange(y, y + h) + 0.5)
            if epsg == 3857:
                xs = np.degrees(xs / 6378137)
                ys = np.degrees(np.arctan(np.sinh(ys / 6378137)))
            included = shapely.intersects_xy(shape, xs[None, :], ys[:, None])
        valid = included & ~np.ma.getmaskarray(block)
        if nodata is not None:
            valid &= ~np.isnan(block.data) if math.isnan(nodata) else block.data != nodata
        values = block.data[valid].astype(np.float64)
        if not np.isfinite(values).all():
            raise ValueError
        count = int(values.size)
        summary: dict[str, Any] = {
            "count": count,
            "nodata_count": int(included.sum()) - count,
            "window": [x, y, w, h],
            "raster_crs": f"EPSG:{epsg}",
            "transform": list(tr)[:6],
            "nodata": str(nodata) if nodata is not None and not math.isfinite(nodata) else nodata,
            "scale": src.scales[q.band - 1],
            "offset": src.offsets[q.band - 1],
            "unit": src.units[q.band - 1],
            "status": "ok" if count else "nodata" if included.any() else "no_pixel_centres",
        }
        if shape.geom_type == "Point":
            summary["sample"] = float(values[0]) if count else None
        else:
            summary.update(
                min=float(values.min()) if count else None,
                max=float(values.max()) if count else None,
                mean=float(values.mean()) if count else None,
            )
        if any(isinstance(v, float) and not math.isfinite(v) for v in summary.values()):
            raise ValueError
        output.append(summary)
    return output


def windows(pages: Pages, q: RasterQuery, shapes: list[BaseGeometry]) -> list[dict[str, Any]]:
    try:
        rio = import_module("rasterio")
    except (ImportError, OSError):
        raise GeoProductError(
            ErrorCode.capability_unsupported, "Check the raster extra and GDAL."
        ) from None
    name = f"asset-{uuid4().hex}.tif"

    def opener(path: str, mode: str = "rb") -> Cursor:
        if str(path) != name or mode not in ("r", "rb"):
            raise FileNotFoundError
        return Cursor(pages)

    try:
        with (
            rio.Env(
                GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_PAM_ENABLED="NO", PROJ_NETWORK="OFF"
            ),
            rio.open(name, driver="GTiff", opener=opener) as src,
        ):
            output = _read(src, q, shapes, pages.check)
    except (
        ValueError,
        TypeError,
        OSError,
        RuntimeError,
        ArithmeticError,
        rio.errors.RasterioError,
        GeoProductError,
    ) as exc:
        if pages.failure:
            raise pages.failure from None
        if isinstance(exc, GeoProductError):
            raise
        raise GeoProductError(
            ErrorCode.provider_error, "Invalid or unreadable COG window."
        ) from None
    if pages.failure:
        raise pages.failure
    return output
