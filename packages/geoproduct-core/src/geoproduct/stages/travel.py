"""One approved network query per explicit origin. No geometric fallback."""

from typing import Any, Literal

from pydantic import Field, field_validator

from geoproduct.engine.data import DataKind, RecordSet
from geoproduct.engine.fingerprint import canonical_json, sha256_json, short_id
from geoproduct.engine.stage import StageContext, StageResult, stage
from geoproduct.errors import GeoProductError
from geoproduct.geo.coordinates import validate_position
from geoproduct.providers.base import Capability
from geoproduct.providers.routing_settings import LIMIT
from geoproduct.schemas import (
    AttributeValue,
    Basis,
    Contract,
    ErrorCode,
    Evidence,
    Location,
    LocationKind,
    Record,
)
from geoproduct.schemas.geometry import Point
from geoproduct.stages._common import provenance_index, provider_source, provider_use


class Travel(Contract):
    provider: Literal["routing"] = "routing"
    crs: Literal["EPSG:4326"]
    profile: Literal["auto", "pedestrian", "bicycle", "walking", "cycling", "driving"]
    data_version: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,80}$")
    engine: Literal["osrm", "valhalla"]


class Route(Travel):
    destination: tuple[float, float]

    @field_validator("destination", mode="before")
    @classmethod
    def position(cls, v: Any) -> Any:
        validate_position(v)
        return v


class Contour(Travel):
    minutes: int = Field(strict=True, ge=1, le=60)


def _travel(ctx: StageContext, data: RecordSet, p: Route | Contour) -> StageResult:
    ctx.check()
    if not 1 <= len(data.records) <= LIMIT or len({r.id for r in data.records}) != len(
        data.records
    ):
        raise GeoProductError(
            ErrorCode.invalid_input, f"Expected 1 to {LIMIT} distinct origin records."
        )
    origins = []
    for r in data.records:
        ctx.check()
        geom = r.geometry
        if not isinstance(geom, Point) or len(geom.coordinates) != 2:
            raise GeoProductError(
                ErrorCode.invalid_input, "Supply explicit WGS84 2D Point origins."
            )
        try:
            validate_position(geom.coordinates)
        except ValueError as exc:
            raise GeoProductError(ErrorCode.invalid_input, "Invalid routing origin.") from exc
        if isinstance(p, Route) and "route" in r.attributes:
            raise GeoProductError(
                ErrorCode.invalid_input, "Refusing to overwrite an existing route."
            )
        origins.append((float(geom.coordinates[0]), float(geom.coordinates[1])))
    op = Capability.route if isinstance(p, Route) else Capability.isochrone
    method = "enrich.route" if isinstance(p, Route) else "spatial.isochrone"
    sources, evidence = provenance_index(data)
    provider = ctx.providers.require(p.provider, op)
    from geoproduct.providers.routing import RoutingProvider

    if not isinstance(provider, RoutingProvider):
        raise GeoProductError(ErrorCode.invalid_input, "Expected built-in routing provider.")
    provider.verify(p.engine, p.profile, p.data_version, op)
    info = provider.info
    records = []
    results = []
    for i, (record, origin) in enumerate(zip(data.records, origins, strict=True)):
        ctx.check()
        response = provider.query(
            origin,
            p.destination if isinstance(p, Route) else None,
            p.minutes if isinstance(p, Contour) else None,
        )
        ctx.check()
        results.append(response)
        item = response.items[0]
        request = {**p.model_dump(mode="json"), "origin": list(origin)}
        details: dict[str, Any] = {
            "request": request,
            "method": method,
            "basis": "estimate",
            "version_authority": "operator",
            "reported_data_version": item.reported_version,
            "input_id": record.id,
            "input_sha256": sha256_json(record.model_dump(mode="json")),
            "result_sha256": sha256_json(item.model_dump(mode="json")),
        }
        source = provider_source(
            info,
            op.value,
            {"endpoint": info.endpoint, "retrieved": str(response.retrieved_at), **request},
            response,
        )
        if sources.setdefault(source.id, source) != source:
            raise GeoProductError(ErrorCode.invalid_input, "Conflicting routing source identity.")
        eid = short_id("ev", source.id, details)
        ev = Evidence(
            id=eid,
            source_id=source.id,
            supports=["attributes.route"]
            if isinstance(p, Route)
            else ["geometry", "attributes.isochrone"],
            note=canonical_json(details).decode(),
        )
        if evidence.setdefault(eid, ev) != ev:
            raise GeoProductError(ErrorCode.invalid_input, "Conflicting routing evidence identity.")
        if isinstance(p, Route):
            details.update(distance_m=item.distance_m, duration_s=item.duration_s)
        attr = AttributeValue(
            value=details,
            basis=Basis.estimate,
            evidence_ids=[eid],
            note="Network estimate. Endpoints may snap. No live traffic guarantee.",
        )
        if isinstance(p, Route):
            records.append(
                record.model_copy(update={"attributes": {**record.attributes, "route": attr}})
            )
        else:
            records.append(
                Record(
                    id=short_id("iso", eid),
                    geometry=item.polygon,
                    attributes={"isochrone": attr},
                    location=Location(
                        kind=LocationKind.approximate,
                        basis=Basis.estimate,
                        method=method,
                        evidence_ids=[eid],
                    ),
                )
            )
        ctx.progress(i + 1, len(data.records))
    ctx.check()
    return StageResult(
        RecordSet(
            records=records, sources=list(sources.values()), evidence=list(evidence.values())
        ),
        providers=[provider_use(info, results)],
    )


@stage(
    version="2",
    name="enrich.route",
    params=Route,
    input=DataKind.records,
    output=DataKind.records,
    retry_safe=True,
    summary="Estimate network distance and time from each point to one destination.",
)
def enrich_route(ctx: StageContext, data: RecordSet, params: Route) -> StageResult:
    return _travel(ctx, data, params)


@stage(
    version="2",
    name="spatial.isochrone",
    params=Contour,
    input=DataKind.records,
    output=DataKind.records,
    retry_safe=True,
    summary="Estimate one Valhalla travel-time contour per point.",
)
def spatial_isochrone(ctx: StageContext, data: RecordSet, params: Contour) -> StageResult:
    return _travel(ctx, data, params)
