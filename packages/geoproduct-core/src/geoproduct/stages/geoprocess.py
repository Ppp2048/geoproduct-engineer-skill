"""Bounded, explicit WGS84 geometry derivations. No automatic geometry repair."""

from typing import Any, Literal

import shapely
from pydantic import Field
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import split

from geoproduct.engine.data import DataKind, RecordSet
from geoproduct.engine.fingerprint import canonical_json, sha256_json, short_id
from geoproduct.engine.stage import Reject, StageContext, StageRef, StageResult, stage
from geoproduct.errors import GeoProductError
from geoproduct.geo.antimeridian_v3 import normalize_feature_collection
from geoproduct.geo.coordinates import validate_geometry, validate_shapely_geometry
from geoproduct.geo.metric import EARTH_RADIUS_M, LocalProjection
from geoproduct.geo.shapes import from_shape, to_shape
from geoproduct.schemas import (
    AttributeValue,
    Basis,
    Contract,
    ErrorCode,
    Evidence,
    Location,
    LocationKind,
    Record,
    Source,
    SourceType,
)


class Spatial(Contract):
    crs: Literal["EPSG:4326"]
    """Explicit WGS84 longitude, latitude. No CRS guessing or automatic reprojection."""
    antimeridian_mode: Literal["none", "shortest-path/v3"] = "none"
    """Opt in to shortest-path splitting for uncut input or derived seam crossings."""


class Buffer(Spatial):
    distance_m: float = Field(strict=True, gt=0, le=10000, allow_inf_nan=False)
    """Positive radius in metres, at most 10 km."""


class Overlay(Spatial):
    mask: StageRef
    """A records stage containing polygonal masks."""
    mask_crs: Literal["EPSG:4326"]


def _check_members(member: dict[str, Any]) -> None:
    if member["type"] == "GeometryCollection":
        if not member["geometries"]:
            raise ValueError("empty geometry collection")
        for child in member["geometries"]:
            _check_members(child)


def _normalize(
    ctx: StageContext, geometries: list[dict[str, Any]], params: Spatial
) -> list[BaseGeometry]:
    for geometry in geometries:
        ctx.check()
        validate_geometry(geometry)
        _check_members(geometry)
    normalized, report = normalize_feature_collection(
        {
            "type": "FeatureCollection",
            "features": [{"type": "Feature", "geometry": g} for g in geometries],
        },
        ctx.check,
    )
    if report["changed_features"] and params.antimeridian_mode == "none":
        raise ValueError("antimeridian crossing requires explicit shortest-path/v3")
    shapes = []
    for feature in normalized["features"]:
        shape = to_shape(feature["geometry"])
        if shapely.get_coordinate_dimension(shape) != 2:
            raise ValueError("only 2D geometry is supported")
        shapes.append(shape)
    return shapes


def _inputs(ctx: StageContext, data: RecordSet, params: Spatial) -> list[BaseGeometry]:
    if not data.records:
        raise ValueError("empty input layer")
    if len({r.id for r in data.records}) != len(data.records):
        raise ValueError("duplicate record IDs")
    geometries: list[dict[str, Any]] = []
    for record in data.records:
        ctx.check()
        if record.geometry is None:
            raise ValueError(f"missing geometry on {record.id}")
        raw = (
            record.geometry.model_dump(mode="json")
            if hasattr(record.geometry, "model_dump")
            else record.geometry
        )
        if not isinstance(raw, dict):
            raise ValueError("invalid geometry")
        geometries.append(raw)
    return _normalize(ctx, geometries, params)


def _unproject(geom: BaseGeometry, projection: LocalProjection, params: Buffer) -> BaseGeometry:
    """Cut a generated polygon in metres before longitude wrapping can invert it."""
    seam = projection.forward(Point(180, projection.lat0)).bounds[0]
    left, _, right, _ = geom.bounds
    if not left <= seam <= right:
        return projection.inverse(geom)
    if left < seam < right and params.antimeridian_mode == "none":
        raise ValueError("antimeridian crossing requires explicit shortest-path/v3")
    cutter = LineString([(seam, -60000), (seam, 60000)])
    pieces = list(split(geom, cutter).geoms)
    # The inserted cut vertex on a curved buffer's chord may differ by a few ulps.
    # Check the actual footprint as well as total area before mapping either side.
    tolerance = geom.area * 1e-12
    if (
        not 1 <= len(pieces) <= 64
        or abs(sum(p.area for p in pieces) - geom.area) > tolerance
        or geom.symmetric_difference(shapely.union_all(pieces)).area > tolerance
    ):
        raise ValueError("antimeridian cut did not preserve the buffer")
    polygons = []
    for part in pieces:
        if (
            part.geom_type != "Polygon"
            or part.is_empty
            or not part.is_valid
            or part.bounds[0] < seam < part.bounds[2]
        ):
            raise ValueError("invalid antimeridian cut")
        geographic = projection.inverse(part)
        coords = shapely.get_coordinates(geographic)
        # Keep identical seam vertices on the correct side of each output ring.
        coords[(shapely.get_coordinates(part)[:, 0] == seam) | (abs(coords[:, 0]) == 180), 0] = (
            180 if part.bounds[2] <= seam else -180
        )
        mapped = shapely.set_coordinates(geographic, coords)
        if not isinstance(mapped, Polygon) or not mapped.is_valid:
            raise ValueError("unrepresentable seam polygon")
        polygons.append(mapped)
    return polygons[0] if len(polygons) == 1 else MultiPolygon(polygons)


def _buffer(
    ctx: StageContext, shapes: list[BaseGeometry], params: Buffer
) -> tuple[BaseGeometry, dict[str, Any]]:
    # Anchor longitude on an actual vertex, never the centroid of a seam-cut shape.
    lon, lat = shapely.get_coordinates(shapes[0])[0]
    projection = LocalProjection(float(lon), float(lat))
    parts = []
    for shape in shapes:
        ctx.check()
        left, bottom, right, top = projection.forward(shape).bounds
        if (
            max(abs(left), abs(right), abs(top), abs(bottom)) + params.distance_m > 50000
            or abs(lat) > 80
        ):
            raise ValueError(
                "local buffer exceeds 50 km per axis or centre exceeds 80 degrees latitude"
            )
        # Reunite seam-cut parts before buffering. Separate round caps at the cut
        # would introduce false vertices and tiny overlapping edges at the seam.
        for part in shapely.get_parts(shape):
            ctx.check()
            projected = projection.forward(part)
            source = shapely.get_coordinates(part)
            coords = shapely.get_coordinates(projected)
            coords[abs(source[:, 0]) == 180, 0] = projection.forward(Point(180, lat)).bounds[0]
            parts.append(shapely.set_coordinates(projected, coords))
    merged = shapely.union_all(parts)
    ctx.check()
    merged = merged.buffer(params.distance_m, quad_segs=16)
    ctx.check()
    return _unproject(merged, projection, params), {
        "projection": "local equirectangular",
        "units": "m",
        "lon_0": projection.lon0,
        "lat_0": projection.lat0,
        "radius_m": EARTH_RADIUS_M,
        "quad_segs": 16,
    }


def _derive(ctx: StageContext, data: RecordSet, params: Spatial, method: str) -> StageResult:
    shapes = _inputs(ctx, data, params)
    sources: dict[str, Source] = {}
    evidence: dict[str, Evidence] = {}

    def inherit(layer: RecordSet) -> None:
        for source in layer.sources:
            if sources.setdefault(source.id, source) != source:
                raise ValueError(f"conflicting source ID {source.id}")
        for item in layer.evidence:
            if evidence.setdefault(item.id, item) != item:
                raise ValueError(f"conflicting evidence ID {item.id}")

    inherit(data)
    common: dict[str, Any] = {
        "method": method,
        "basis": "estimate",
        "version": "1",
        "parameters": params.model_dump(mode="json"),
        "input_sha256": sha256_json(data.model_dump(mode="json")),
        "engine": f"GEOS {shapely.geos_version_string}",
    }
    mask = None
    if isinstance(params, Overlay):
        layer = ctx.load(params.mask)
        if not isinstance(layer, RecordSet):
            raise ValueError("mask must be a records stage")
        masks = _inputs(ctx, layer, params)
        if any(g.geom_type not in ("Polygon", "MultiPolygon") for g in masks):
            raise ValueError("mask must contain only polygons")
        inherit(layer)
        common["mask_count"] = len(masks)
        common["mask_sha256"] = sha256_json(layer.model_dump(mode="json"))
        mask = shapely.union_all(masks)
        ctx.check()
    source_id = short_id("src", common)
    citation = Source(
        id=source_id,
        title=f"{method} geometry estimate",
        type=SourceType.other,
        url_or_ref=f"calculation:{sha256_json(common)}",
    )
    if sources.setdefault(source_id, citation) != citation:
        raise ValueError("conflicting calculation source")
    records = []
    rejects = []
    aggregate = method in {"spatial.coverage", "spatial.dissolve"}
    total = 1 if aggregate else len(shapes)
    vertices = 0
    for i in range(total):
        ctx.check()
        details = common.copy()
        if isinstance(params, Buffer):
            geom, projection = _buffer(ctx, shapes if aggregate else [shapes[i]], params)
            details.update(projection)
        elif mask is not None:
            geom = (
                shapes[i].intersection(mask)
                if method == "spatial.intersect"
                else shapes[i].difference(mask)
            )
        else:
            geom = shapely.union_all(shapes)
        ctx.check()
        if geom.is_empty:
            if mask is None:
                raise ValueError("unexpected empty geometry")
            rejects.append(
                Reject(index=i, record_id=data.records[i].id, reason=f"{method}: empty result")
            )
            continue
        validate_shapely_geometry(geom)
        vertices += int(shapely.get_num_coordinates(geom))
        if vertices > 100000:
            raise ValueError("derived layer exceeds 100000 positions")
        result = _normalize(ctx, [from_shape(geom).model_dump(mode="json")], params)[0]
        parents = [r.id for r in data.records] if aggregate else [data.records[i].id]
        details["input_count"] = len(parents)
        if not aggregate:
            details["input_id"] = parents[0]
        eid = short_id("ev", details)
        ev = Evidence(
            id=eid,
            source_id=source_id,
            supports=["geometry"],
            note=canonical_json(details).decode(),
        )
        if evidence.setdefault(eid, ev) != ev:
            raise ValueError("conflicting calculation evidence")
        details["input_ids"] = parents
        inputs = data.records if aggregate else [data.records[i]]
        details["input_evidence_ids"] = sorted(
            {eid for r in inputs for eid in r.location.evidence_ids}
        )
        records.append(
            Record(
                id=short_id("derived", eid),
                geometry=from_shape(result),
                location=Location(
                    method=method,
                    basis=Basis.estimate,
                    kind=LocationKind.approximate,
                    evidence_ids=[eid],
                ),
                attributes={
                    "geometry_derivation": AttributeValue(
                        value=details, basis=Basis.estimate, evidence_ids=[eid]
                    )
                },
                limitations=["Derived geometry. Input accuracy and uncertainty still apply."],
            )
        )
        ctx.progress(i + 1, total)
    ctx.check()
    return StageResult(
        RecordSet(
            records=records, sources=list(sources.values()), evidence=list(evidence.values())
        ),
        rejects=rejects,
    )


def _run(ctx: StageContext, data: RecordSet, params: Spatial, method: str) -> StageResult:
    try:
        return _derive(ctx, data, params, method)
    except (ValueError, TypeError, shapely.errors.GEOSException) as exc:
        raise GeoProductError(ErrorCode.invalid_input, f"{method}: {str(exc)[:500]}") from exc


@stage(
    name="spatial.buffer",
    params=Buffer,
    input=DataKind.records,
    output=DataKind.records,
    retry_safe=True,
    summary="Buffer each feature in a recorded local projection. Positive metres only.",
)
def spatial_buffer(ctx: StageContext, data: RecordSet, params: Buffer) -> StageResult:
    return _run(ctx, data, params, "spatial.buffer")


@stage(
    name="spatial.intersect",
    params=Overlay,
    input=DataKind.records,
    output=DataKind.records,
    retry_safe=True,
    ref_kinds=frozenset({DataKind.records}),
    summary="Intersect each input with the union of polygon masks. Report empty results.",
)
def spatial_intersect(ctx: StageContext, data: RecordSet, params: Overlay) -> StageResult:
    return _run(ctx, data, params, "spatial.intersect")


@stage(
    name="spatial.difference",
    params=Overlay,
    input=DataKind.records,
    output=DataKind.records,
    retry_safe=True,
    ref_kinds=frozenset({DataKind.records}),
    summary="Subtract the union of polygon masks from each input. Report empty results.",
)
def spatial_difference(ctx: StageContext, data: RecordSet, params: Overlay) -> StageResult:
    return _run(ctx, data, params, "spatial.difference")


@stage(
    name="spatial.dissolve",
    params=Spatial,
    input=DataKind.records,
    output=DataKind.records,
    retry_safe=True,
    summary="Union all records into one derived geometry, without grouping.",
)
def spatial_dissolve(ctx: StageContext, data: RecordSet, params: Spatial) -> StageResult:
    return _run(ctx, data, params, "spatial.dissolve")


@stage(
    name="spatial.coverage",
    params=Buffer,
    input=DataKind.records,
    output=DataKind.records,
    retry_safe=True,
    summary="Union local metric buffers into one estimated coverage polygon or multipolygon.",
)
def spatial_coverage(ctx: StageContext, data: RecordSet, params: Buffer) -> StageResult:
    return _run(ctx, data, params, "spatial.coverage")
