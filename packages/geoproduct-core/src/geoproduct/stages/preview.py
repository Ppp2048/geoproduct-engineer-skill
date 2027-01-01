"""Single-file, offline-first review map. Data is inert JSON, never markup."""

import base64
import gzip
import hashlib
import html
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal

from pydantic import StrictBool
from shapely.errors import GEOSException

from geoproduct.engine.data import DataKind, RecordSet
from geoproduct.engine.stage import StageContext, StageResult, stage
from geoproduct.errors import GeoProductError
from geoproduct.geo.coordinates import validate_geometry
from geoproduct.schemas import ErrorCode, Record
from geoproduct.schemas._base import ShortText
from geoproduct.stages.geoprocess import Spatial, _normalize
from geoproduct.stages.output import OutputParams, _publish, _stem

ROOT = Path(__file__).parent.parent / "preview"
MAX_DATA = 16 * 1024 * 1024


class Preview(OutputParams):
    title: ShortText = "Dataset review"
    color_by: Literal["confidence", "match"] = "confidence"
    pmtiles: StrictBool = False
    inspect_xyz: StrictBool = False
    basemap: StrictBool = False
    """Include operator-declared raster tile settings. Readers opt in before any request."""


def _tiles(enabled: bool) -> tuple[dict[str, str] | None, str]:
    if not enabled:
        return None, "'none'"
    url = os.getenv("GEOPRODUCT_PREVIEW_TILES", "")
    credit = os.getenv("GEOPRODUCT_PREVIEW_ATTRIBUTION", "").strip()
    match = re.fullmatch(
        r"(https://[A-Za-z0-9.-]+)(?:/[A-Za-z0-9_~-]+)*/\{z\}/\{x\}/\{y\}\.(?:png|jpg|webp)", url
    )
    if not match or len(url) > 300 or not 1 <= len(credit) <= 2000:
        raise ValueError(
            "Set GEOPRODUCT_PREVIEW_TILES to an approved HTTPS /{z}/{x}/{y}.png, "
            ".jpg or .webp template and GEOPRODUCT_PREVIEW_ATTRIBUTION."
        )
    return {"url": url, "credit": credit}, match[1]


def _entry(record: Record) -> dict[str, Any]:
    refs = set(record.evidence_ids + record.location.evidence_ids)
    for field in record.attributes.values():
        refs.update(field.evidence_ids)
    for conflict in record.conflicts:
        for value in conflict.values:
            refs.update(value.evidence_ids)
    # Generated geometry has its own citation. Keep input observations separate
    # so they are never presented as direct support for the derived boundary.
    inputs: set[str] = set()
    attr = record.attributes.get("geometry_derivation")
    if (
        attr
        and attr.basis == "estimate"
        and record.location.basis == "estimate"
        and attr.evidence_ids
        and attr.evidence_ids == record.location.evidence_ids
        and isinstance(attr.value, dict)
        and record.location.method
        and attr.value.get("method") == record.location.method
    ):
        ids = attr.value.get("input_evidence_ids")
        if isinstance(ids, list):
            inputs.update(item for item in ids if isinstance(item, str) and item not in refs)
    return {
        "inputRefs": sorted(inputs),
        "id": record.id,
        "name": record.name or record.id,
        "status": record.status,
        "confidence": record.confidence.level if record.confidence else "unscored",
        "match": record.building_match.status if record.building_match else "unchecked",
        "matchReasons": record.building_match.reasons if record.building_match else [],
        "reasons": record.confidence.reasons if record.confidence else [],
        "limits": record.limitations,
        "basis": record.location.basis,
        "method": record.location.method,
        "kind": record.location.kind,
        "conflicts": [c.field for c in record.conflicts],
        "refs": sorted(refs),
        "geometry": record.geometry.model_dump(mode="json") if record.geometry else None,
    }


def _vector_tiles(ctx: StageContext, data: RecordSet, inspect_xyz: bool) -> dict[str, str]:
    """Only decode an archive we just generated from the validated review layer."""
    from importlib import import_module

    from geoproduct.stages._common import provenance_index
    from geoproduct.stages.tiles import write_tiles

    provenance_index(data)
    result = {}
    size = 0
    with TemporaryDirectory() as folder:
        path = Path(folder) / "review.pmtiles"
        write_tiles(ctx, data, path, summarize=inspect_xyz, embed=inspect_xyz)
        reader = import_module("pmtiles.reader")
        for (z, x, y), compressed in reader.all_tiles(reader.MemorySource(path.read_bytes())):
            ctx.check()
            encoded = base64.b64encode(gzip.decompress(compressed)).decode("ascii")
            size += len(encoded)
            if size > MAX_DATA:
                raise GeoProductError(ErrorCode.too_large, "Embedded vector tiles exceed 16 MiB.")
            result[f"{z}/{x}/{y}"] = encoded
    return result


def _payload(
    ctx: StageContext, data: RecordSet, params: Preview, tiles: dict[str, str] | None
) -> str:
    if not data.records:
        raise ValueError("No records to preview")
    if len(data.records) > 10000:
        raise GeoProductError(ErrorCode.too_large, "Preview supports at most 10000 records.")
    for items in (data.records, data.sources, data.evidence):
        if len({item.id for item in items}) != len(items):
            raise ValueError("Duplicate preview identifier")
    rows = []
    for record in data.records:
        ctx.check()
        if record.geometry is not None:
            validate_geometry(record.geometry)
            if not hasattr(record.geometry, "model_dump"):
                raise ValueError("Use typed record geometry.")
        rows.append(_entry(record))
    geometries = [row["geometry"] for row in rows if row["geometry"] is not None]
    if params.inspect_xyz and not params.pmtiles:
        raise ValueError("inspect_xyz requires pmtiles: true")
    if geometries and not params.pmtiles:
        for shape in _normalize(ctx, geometries, Spatial(crs="EPSG:4326")):
            if max(abs(shape.bounds[1]), abs(shape.bounds[3])) > 85.0511287798066:
                raise ValueError("Latitude outside Web Mercator. No clipping applied.")
    referenced = {ref for row in rows for ref in row["refs"] + row["inputRefs"]}
    evidence = [
        e.model_dump(mode="json", exclude_none=True) for e in data.evidence if e.id in referenced
    ]
    sources = [
        s.model_dump(mode="json", include={"id", "title", "licence", "attribution", "url_or_ref"})
        for s in data.sources
    ]
    payload: dict[str, Any] = {
        "title": params.title,
        "color": params.color_by,
        "rows": rows,
        "sources": sources,
        "evidence": evidence,
        "tiles": tiles,
    }
    if params.pmtiles:
        payload["vectorTiles"] = _vector_tiles(ctx, data, params.inspect_xyz)
        payload["inspectXYZ"] = params.inspect_xyz
    text = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), allow_nan=False).replace(
        "<", r"\u003c"
    )
    if len(text) > MAX_DATA:
        raise GeoProductError(ErrorCode.too_large, "Preview exceeds 16 MiB of encoded review data.")
    return text


def _script_hash(script: str) -> str:
    digest = hashlib.sha256(script.encode()).digest()
    return "'sha256-" + base64.b64encode(digest).decode() + "'"


def _page(payload: str, origin: str) -> bytes:
    def read(name: str) -> str:
        return (ROOT / name).read_text(encoding="utf8")

    def vendor(suffix: str) -> str:
        return (
            gzip.decompress((ROOT / f"maplibre-gl.{suffix}.gz").read_bytes())
            .decode()
            .replace("\r\n", "\n")
        )

    runtime = vendor("js").split("//# sourceMappingURL=")[0]
    app = read("review.js")
    policy = (
        f"default-src 'none'; script-src {_script_hash(runtime)} {_script_hash(app)}; "
        f"connect-src {origin}; worker-src blob:; img-src data: blob:; "
        "style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
    )
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{policy}">'
        '<meta name="referrer" content="no-referrer">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>GeoProduct | Evidence map</title>"
        f"<style>{vendor('css')}\n{read('review.css')}</style></head><body>"
        f'{read("layout.html")}<template id="license">'
        f"{html.escape(read('MapLibre-LICENSE.txt'))}</template>"
        f'<script id="dataset" type="application/json">{payload}</script>'
        f"<script>{runtime}</script><script>{app}</script></body></html>"
    ).encode()


@stage(
    name="export.map_preview",
    version="3",
    params=Preview,
    input=DataKind.records,
    output=DataKind.files,
    retry_safe=False,
    summary="Export a self-contained HTML map with evidence, confidence and building matches.",
)
def export_map_preview(ctx: StageContext, data: RecordSet, params: Preview) -> StageResult:
    try:
        tiles, origin = _tiles(params.basemap)
        payload = _payload(ctx, data, params, tiles)
    except (ValueError, TypeError, GEOSException) as exc:
        raise GeoProductError(ErrorCode.invalid_input, f"Cannot preview: {str(exc)[:300]}") from exc
    content = _page(payload, origin)
    ctx.check()
    name = _stem(ctx, params, ".html") + ".html"
    return StageResult(
        _publish(ctx, params, [(name, content, "html", len(data.records))]),
        input_count=len(data.records),
    )
