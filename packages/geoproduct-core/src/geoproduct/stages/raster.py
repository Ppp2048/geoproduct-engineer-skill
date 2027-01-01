"""Enrich validated records using one explicitly selected raster."""

from typing import Any

import shapely
from shapely.geometry.base import BaseGeometry

from geoproduct.engine.data import DataKind, RecordSet
from geoproduct.engine.fingerprint import canonical_json, sha256_json, short_id
from geoproduct.engine.stage import StageContext, StageResult, stage
from geoproduct.errors import GeoProductError
from geoproduct.providers.base import Capability
from geoproduct.providers.stac_settings import RasterQuery
from geoproduct.schemas import AttributeValue, Basis, ErrorCode, Evidence, ProviderUse, Source
from geoproduct.stages._common import provenance_index
from geoproduct.stages.geoprocess import Spatial, _inputs


def _origins(ctx: StageContext, data: RecordSet, q: RasterQuery, key: str) -> list[BaseGeometry]:
    if len(data.records) > 1000:
        raise GeoProductError(ErrorCode.too_large, "Use at most 1000 raster inputs.")
    try:
        shapes = _inputs(ctx, data, Spatial(crs=q.crs))
    except (ValueError, TypeError, shapely.errors.GEOSException) as exc:
        raise GeoProductError(
            ErrorCode.invalid_input, "Check 2D geometry and seam splits."
        ) from exc
    allowed = ("Point",) if key == "raster_sample" else ("Polygon", "MultiPolygon")
    w, s, e, n = q.bbox
    for shape, record in zip(shapes, data.records, strict=True):
        a, b, x, y = shape.bounds
        if (
            key in record.attributes
            or shape.geom_type not in allowed
            or not w <= a <= x <= e
            or not s <= b <= y <= n
        ):
            raise GeoProductError(
                ErrorCode.invalid_input,
                "Check input type, search extent and existing raster attributes.",
            )
    return shapes


def _enrich(ctx: StageContext, data: RecordSet, q: RasterQuery, key: str) -> StageResult:
    shapes = _origins(ctx, data, q, key)
    sources, evidence = provenance_index(data)
    provider = ctx.providers.require(q.provider, Capability.raster)
    from geoproduct.providers.cog import windows
    from geoproduct.providers.stac import Pages, StacProvider

    if not isinstance(provider, StacProvider):
        raise GeoProductError(ErrorCode.invalid_input, "Expected STAC provider.")
    ctx.check()
    asset = provider.search(q)
    shapely.prepare(asset.footprint)
    for shape in shapes:
        ctx.check()
        if not asset.footprint.covers(shape):
            raise GeoProductError(
                ErrorCode.invalid_input, "STAC footprint excludes input geometry."
            )
    pages = Pages(provider, asset, q, ctx.check)
    rows = windows(pages, q, shapes)
    ctx.check()
    info = provider.info
    request = q.model_dump(mode="json")
    if q.lookup == "search":
        request.pop("lookup")
    if q.point_utm_epsg is None:
        request.pop("point_utm_epsg")
    common = {
        "method": "enrich." + key,
        "request": request,
        "observed": asset.observed,
        "href": asset.href,
        "etag": pages.etag,
        "asset_bytes": pages.used,
        "item_sha256": asset.item_hash,
        "catalogue": info.endpoint,
        "values": "raw band, no scale or offset applied",
        "rule": "containing cell" if key == "raster_sample" else "pixel centre in or on zone",
    }
    source = Source(
        id=short_id("src", common, asset.retrieved.isoformat()),
        title=f"STAC {q.collection} / {q.item}",
        type=info.source_type,
        url_or_ref=asset.href,
        licence=info.licence,
        attribution=info.attribution,
        retrieved_at=asset.retrieved,
    )
    if sources.setdefault(source.id, source) != source:
        raise GeoProductError(ErrorCode.invalid_input, "Conflicting STAC source identity.")
    records = []
    for r, row in zip(data.records, rows, strict=True):
        ctx.check()
        value: dict[str, Any] = {
            **common,
            **row,
            "input_sha256": sha256_json(r.model_dump(mode="json")),
        }
        eid = short_id("ev", source.id, value)
        ev = Evidence(
            id=eid,
            source_id=source.id,
            supports=["attributes." + key],
            note=canonical_json(
                {
                    "method": common["method"],
                    "request": request,
                    "href": asset.href,
                    "etag": pages.etag,
                    "window": row["window"],
                    "status": row["status"],
                    "result_sha256": sha256_json(value),
                }
            ).decode(),
        )
        if evidence.setdefault(eid, ev) != ev:
            raise GeoProductError(ErrorCode.invalid_input, "Conflicting raster evidence identity.")
        attr = AttributeValue(value=value, basis=Basis.estimate, evidence_ids=[eid])
        records.append(r.model_copy(update={"attributes": {**r.attributes, key: attr}}))
        ctx.progress(len(records), len(rows))
    use = ProviderUse(
        provider=q.provider,
        endpoint=info.endpoint,
        requests=asset.requests + len(pages.cache),
        cache_hits=int(asset.cached),
        data_timestamp=asset.observed,
        licence=info.licence,
        attribution=info.attribution,
    )
    return StageResult(
        RecordSet(
            records=records, sources=list(sources.values()), evidence=list(evidence.values())
        ),
        providers=[use],
    )


@stage(
    version="2",
    name="enrich.raster_sample",
    params=RasterQuery,
    input=DataKind.records,
    output=DataKind.records,
    retry_safe=True,
    summary="Sample a pinned STAC COG at WGS84 points.",
)
def raster_sample(ctx: StageContext, data: RecordSet, params: RasterQuery) -> StageResult:
    return _enrich(ctx, data, params, "raster_sample")


@stage(
    version="2",
    name="enrich.zonal_stats",
    params=RasterQuery,
    input=DataKind.records,
    output=DataKind.records,
    retry_safe=True,
    summary="Summarize valid native cells by WGS84 polygon.",
)
def zonal_stats(ctx: StageContext, data: RecordSet, params: RasterQuery) -> StageResult:
    return _enrich(ctx, data, params, "zonal_stats")
