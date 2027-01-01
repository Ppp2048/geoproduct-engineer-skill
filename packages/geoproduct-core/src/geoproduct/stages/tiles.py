"""Bounded PMTiles v3 preview. The original records travel alongside the archive."""

import gzip
import html
import json
import math
from collections.abc import Iterator
from contextlib import closing
from importlib import import_module
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

from geoproduct.engine.data import RecordSet
from geoproduct.engine.stage import StageContext
from geoproduct.errors import GeoProductError
from geoproduct.geo.antimeridian_v3 import MAX_COMPONENTS
from geoproduct.geo.shapes import from_shape, to_shape
from geoproduct.schemas import ErrorCode, Record
from geoproduct.stages.geoprocess import Spatial, _inputs

EXTENT = 4096
MAX_ZOOM = 10
MAX_RECORDS = 5000
MAX_GROUP_BYTES = 64 * 1024**2
MAX_METADATA = 8 * 1024**2
MAX_PAYLOAD = 128 * 1024**2
MAX_FEATURES = 20000
MAX_TILES = 10000
MAX_LAT = math.degrees(math.atan(math.sinh(math.pi)))


def _positions(values: Any) -> Iterator[list[float]]:
    if not isinstance(values[0], list):
        yield values
        return
    for child in values:
        yield from _positions(child)


def _validated_shapes(
    ctx: StageContext, data: RecordSet, heights: dict[str, dict[str, float]], summarize: bool
) -> Iterator[BaseGeometry]:
    # Apply aggregate limits before GEOS conversion. Never let a constructor
    # close an open ring or drop a mismatched closing Z on our behalf.
    batch: list[Record] = []
    components = positions = 0
    params = Spatial(crs="EPSG:4326")
    for record in data.records:
        ctx.check()
        geometry = record.geometry
        if geometry is None or geometry.type == "GeometryCollection":
            raise ValueError("Expected a simple or multipart geometry")
        coords = geometry.model_dump(mode="json")["coordinates"]
        count = len(coords) if geometry.type.startswith("Multi") else 1
        if components + count > MAX_COMPONENTS and batch:
            yield from _inputs(ctx, data.model_copy(update={"records": batch}), params)
            batch = []
            components = 0
        components += count
        if geometry.type in ("Polygon", "MultiPolygon"):
            for polygon in [coords] if geometry.type == "Polygon" else coords:
                if any(len(ring) < 4 or ring[0] != ring[-1] for ring in polygon):
                    raise ValueError("Unclosed polygon ring")
        dims = set()
        z = []
        for pos in _positions(coords):
            positions += 1
            if positions > 100_000:
                raise GeoProductError(
                    ErrorCode.too_large, "PMTiles exceeds 100000 input positions."
                )
            dims.add(len(pos))
            if len(pos) == 3:
                z.append(pos[2])
        if dims == {2}:
            batch.append(record)
        elif dims == {3} and summarize:
            heights[record.id] = {"z_min": min(z), "z_max": max(z)}
            xy = from_shape(shapely.force_2d(to_shape(geometry)))
            batch.append(record.model_copy(update={"geometry": xy}))
        else:
            raise ValueError("Inconsistent dimensions or missing XYZ opt-in")
    if batch:
        yield from _inputs(ctx, data.model_copy(update={"records": batch}), params)


def write_tiles(
    ctx: StageContext,
    data: RecordSet,
    path: Path,
    *,
    min_zoom: int = 0,
    large: bool = False,
    summarize: bool = False,
    embed: bool = False,
) -> None:
    """Encode XYZ tiles. Points on the outer edge belong to the last tile."""
    if not data.records:
        raise GeoProductError(ErrorCode.invalid_input, "PMTiles needs at least one record.")
    limit = 100000 if large else MAX_RECORDS
    if len(data.records) > limit:
        raise GeoProductError(ErrorCode.too_large, f"PMTiles preview exceeds {limit} records.")
    try:
        tile = import_module("pmtiles.tile")
        writer = import_module("pmtiles.writer")
        mvt = import_module("mapbox_vector_tile")
    except (ImportError, OSError) as exc:
        raise GeoProductError(
            ErrorCode.capability_unsupported,
            "PMTiles requires the tiles extra.",
            hint="Run uv sync --locked --all-packages --extra tiles.",
        ) from exc

    try:
        heights: dict[str, dict[str, float]] = {}
        shapes = list(_validated_shapes(ctx, data, heights, summarize))
        if any(g.geom_type == "GeometryCollection" or not g.is_valid for g in shapes):
            raise ValueError("invalid or mixed geometry")
        bounds = shapely.total_bounds(shapes)
        if max(abs(bounds[1]), abs(bounds[3])) > MAX_LAT:
            raise GeoProductError(ErrorCode.invalid_input, "Geometry outside Web Mercator.")
        header = {
            "tile_type": tile.TileType.MVT,
            "tile_compression": tile.Compression.GZIP,
            "min_lon_e7": math.floor(bounds[0] * 1e7),
            "max_lon_e7": math.ceil(bounds[2] * 1e7),
            "min_lat_e7": math.floor(bounds[1] * 1e7),
            "max_lat_e7": math.ceil(bounds[3] * 1e7),
        }
        credits = dict.fromkeys(html.escape(s.attribution or s.title) for s in data.sources)
        metadata: dict[str, Any] = {
            "attribution": " | ".join(credits),
            "scheme": "xyz",
            "minzoom": min_zoom,
            "maxzoom": MAX_ZOOM,
            "name": path.stem,
            "format": "pbf",
            "vector_layers": [
                {
                    "id": "records",
                    "fields": {
                        "record_id": "String",
                        "status": "String",
                        "index": "Number",
                        "confidence": "String",
                        "match": "String",
                    },
                }
            ],
        }
        if heights:
            metadata["vector_layers"][0]["fields"].update(z_min="Number", z_max="Number")
            metadata["height_summary"] = (
                "Whole-record source Z range. Exact positions in provenance sidecar."
            )
        if embed:
            metadata["geoproduct_xyz_v1"] = {
                r.id: r.geometry.model_dump(mode="json")
                for r in data.records
                if r.id in heights and r.geometry is not None
            }
        properties = {
            r.id: {
                "index": i,
                "match": r.building_match.status.value if r.building_match else "unchecked",
                "confidence": r.confidence.level.value if r.confidence else "unscored",
                **heights.get(r.id, {}),
            }
            for i, r in enumerate(data.records)
        }
        parts = []
        for r, g in zip(data.records, shapes, strict=True):
            for part in shapely.get_parts(g):
                world = shapely.transform(part, _project)
                if not world.is_valid or world.is_empty:
                    raise ValueError("invalid projected geometry")
                parts.append((r.id, r.status.value, world))
        with path.open("xb") as stream:
            archive = writer.Writer(stream)
            with closing(archive.tile_f):
                _encode(ctx, parts, tile, mvt, archive, metadata, properties, min_zoom, large)
                if len(json.dumps(metadata)) > MAX_METADATA:
                    raise GeoProductError(ErrorCode.too_large, "PMTiles metadata exceeds 8 MiB.")
                archive.finalize(header, metadata)
    except (ValueError, TypeError, shapely.errors.GEOSException) as exc:
        raise GeoProductError(
            ErrorCode.invalid_input,
            "Expected valid 2D points, lines or polygons with antimeridian splits.",
        ) from exc


def _project(coords: Any) -> Any:
    coords[:, 0] = (coords[:, 0] + 180) / 360
    coords[:, 1] = (1 - np.arcsinh(np.tan(np.radians(coords[:, 1]))) / np.pi) / 2
    return coords


def _cells(lo: float, hi: float, n: int) -> range:
    first = min(n - 1, max(0, math.floor(lo * n)))
    return range(first, max(first + 1, min(n, math.ceil(hi * n))))


def _fragments(g: BaseGeometry, kind: str) -> Iterator[BaseGeometry]:
    if g.is_empty:
        return
    if g.geom_type == kind:
        yield g
    elif g.geom_type.startswith("Multi") or g.geom_type == "GeometryCollection":
        for part in shapely.get_parts(g):
            yield from _fragments(part, kind)


def _quantize(piece: BaseGeometry, col: int, row: int, size: int) -> BaseGeometry:
    origin = np.array([col, row])

    def grid(xy: Any) -> Any:
        return np.rint((xy * size - origin) * EXTENT)

    return shapely.transform(piece, grid)


def _encode(
    ctx: StageContext,
    parts: list[tuple[str, str, BaseGeometry]],
    tile: Any,
    mvt: Any,
    archive: Any,
    metadata: dict[str, Any],
    properties: dict[str, dict[str, Any]],
    min_zoom: int,
    large: bool,
) -> None:
    payload = 0
    written = 0
    visits = 0
    work = 0
    skipped: dict[str, int] = {}
    for zoom in range(min_zoom, MAX_ZOOM + 1):
        groups: dict[int, list[tuple[int, bytes]]] = {}
        buffered = 0
        size = 1 << zoom
        for index, (rid, _, shape) in enumerate(parts):
            ctx.check()
            x, y, x2, y2 = shape.bounds
            cols, rows = _cells(x, x2, size), _cells(y, y2, size)
            visits += len(cols) * len(rows)
            work += len(cols) * len(rows) * int(shapely.get_num_coordinates(shape))
            if visits > (1200000 if large else 150_000) or work > 5_000_000:
                raise GeoProductError(
                    ErrorCode.too_large, "Narrow the PMTiles extent or vertex count."
                )
            visible = False
            for col in cols:
                for row in rows:
                    ctx.check()
                    key = tile.zxy_to_tileid(zoom, col, row)
                    pieces: list[BaseGeometry]
                    if shape.geom_type == "Point":
                        xy = [round((x * size - col) * EXTENT), round((y * size - row) * EXTENT)]
                        pieces = [shapely.Point(xy)]
                    else:
                        window = shapely.box(
                            col / size, row / size, (col + 1) / size, (row + 1) / size
                        )
                        clipped = shape.intersection(window)
                        pieces = list(_fragments(clipped, shape.geom_type))
                    for piece in pieces:
                        if piece.geom_type != "Point":
                            piece = _quantize(piece, col, row, size)
                            if piece.is_valid:
                                piece = shapely.remove_repeated_points(piece)
                            if piece.is_empty or not piece.is_valid:
                                skipped[str(zoom)] = skipped.get(str(zoom), 0) + 1
                                continue
                        visible = True
                        fragment = piece.wkb
                        buffered += len(fragment) + 128
                        bucket = groups.setdefault(key, [])
                        if buffered > MAX_GROUP_BYTES or len(bucket) >= MAX_FEATURES:
                            raise GeoProductError(
                                ErrorCode.too_large,
                                "PMTiles fragment budget exceeded. Raise min_zoom or split input.",
                            )
                        bucket.append((index, fragment))
                        if written + len(groups) > MAX_TILES:
                            raise GeoProductError(
                                ErrorCode.too_large, "PMTiles preview exceeds 10000 tiles."
                            )
            if not visible and zoom == MAX_ZOOM:
                raise GeoProductError(
                    ErrorCode.invalid_input,
                    f"Geometry on {rid} cannot be represented at maximum PMTiles zoom.",
                )
        written += len(groups)
        for key, bucket in sorted(groups.items()):
            ctx.check()
            features = []
            for index, fragment in bucket:
                rid, status, _ = parts[index]
                features.append(
                    {
                        "geometry": shapely.from_wkb(fragment),
                        "properties": {"record_id": rid, "status": status, **properties[rid]},
                    }
                )
            raw = mvt.encode(
                {"name": "records", "features": features},
                default_options={"y_coord_down": True, "extents": EXTENT},
            )
            if len(raw) > 1024**2:
                raise GeoProductError(ErrorCode.too_large, "Preview tile exceeds 1 MiB.")
            compressed = gzip.compress(raw, mtime=0)
            payload += len(compressed)
            if payload > MAX_PAYLOAD:
                raise GeoProductError(ErrorCode.too_large, "PMTiles payload exceeds 128 MiB.")
            archive.write_tile(key, compressed)
    metadata["omitted_fragments_by_zoom"] = skipped
