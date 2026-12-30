"""Project Overture acquisition and offline replay of normalized provider records."""

import hashlib
import os
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from pydantic import TypeAdapter

from geoproduct.acquisition_qa import _geometry_within_area
from geoproduct.connector_contract import (
    Connector,
    ConnectorInfo,
    ConnectorQuery,
    ConnectorResult,
    ExecutionRequest,
)
from geoproduct.errors import GeoProductError
from geoproduct.geo.coordinates import validate_shapely_geometry
from geoproduct.geo.shapes import to_shape
from geoproduct.local_geojson import LocalConnectorError
from geoproduct.project import AreaOfInterest
from geoproduct.providers.base import FeatureQuery, Release, Theme
from geoproduct.providers.overture_settings import from_env, installed
from geoproduct.providers.settings import HttpSettings
from geoproduct.schemas import Area, Record
from geoproduct.source_registry import SourceRecord, UsageRequest, check_usage

TRANSFORM = "overture-whole-features-within/v1"
LIMIT = 1000


def settings(source: SourceRecord, usage: UsageRequest) -> tuple[str, Theme, bool]:
    from geoproduct.providers.overture import _BUCKET, _TYPES, SAMPLE

    if (
        not check_usage(source, usage).allowed
        or not usage.derivatives
        or not usage.attribution_provided
    ):
        raise LocalConnectorError(
            "policy_rejected", "Declare derivatives use and supply attribution."
        )
    terms = source.licence
    if terms.credentials == "restricted" or not terms.attribution_text or not terms.identifier:
        raise LocalConnectorError("policy_rejected", "Public access and explicit terms required.")
    meta = source.metadata
    if (
        set(meta) != {"release", "spatial_index", "aoi_selection"}
        or meta["spatial_index"] not in {"true", "false"}
        or meta["aoi_selection"] != "within"
    ):
        raise LocalConnectorError(
            "invalid_snapshot_mode", "Pin release, spatial_index and within selection."
        )
    try:
        theme = TypeAdapter(Theme).validate_python(source.category)
        release = TypeAdapter(Release).validate_python(meta["release"])
    except ValueError as exc:
        raise LocalConnectorError(
            "invalid_source_location", "Invalid Overture release or theme."
        ) from exc
    expected = f"{_BUCKET}/{release}/theme={theme}/type={_TYPES[theme]}/"
    if release == SAMPLE or source.location != expected:
        raise LocalConnectorError(
            "invalid_source_location", "Expected the exact public Overture release prefix."
        )
    if theme != "places" and terms.identifier != "ODbL-1.0":
        raise LocalConnectorError("policy_rejected", "Expected ODbL-1.0 for this theme.")
    return release, theme, meta["spatial_index"] == "true"


def replay(
    source: SourceRecord, usage: UsageRequest, area: AreaOfInterest, raw: bytes, stamp: str
) -> tuple[dict[str, Any], dict[str, str]]:
    from geoproduct.providers.overture import _GEOMETRIES

    release, theme, indexed = settings(source, usage)
    records = TypeAdapter(list[Record]).validate_json(raw)
    if len(records) > LIMIT:
        raise LocalConnectorError(
            "too_large", "Narrow the project area. Truncated captures are rejected."
        )
    seen = set()
    features = []
    for record in records:
        key = record.external_ids.get("gers")
        if (
            not key
            or key in seen
            or record.external_ids.get("overture") != key
            or record.id != f"overture:{key}"
            or not record.geometry
            or not record.location
            or record.location.method != f"overture:{theme}"
        ):
            raise LocalConnectorError("invalid_source_data", "Invalid Overture record identity.")
        seen.add(key)
        if any(not key.startswith("overture_") for key in record.attributes):
            raise LocalConnectorError("invalid_source_data", "Unexpected Overture attribute.")
        geom = to_shape(record.geometry)
        validate_shapely_geometry(geom)
        if geom.is_empty or not geom.is_valid or geom.geom_type not in _GEOMETRIES[theme]:
            raise LocalConnectorError("invalid_source_data", "Invalid Overture geometry.")
        if _geometry_within_area(area, geom):
            features.append(
                {
                    "type": "Feature",
                    "id": key,
                    "geometry": record.geometry.model_dump(mode="json"),
                    "properties": {
                        "gers": key,
                        "theme": theme,
                        **{k: v.value for k, v in record.attributes.items()},
                    },
                }
            )
    return {"type": "FeatureCollection", "features": features}, {
        "url": source.location,
        "retrieved_at": stamp,
        "release": release,
        "theme": theme,
        "spatial_index": str(indexed).lower(),
        "captured": str(len(records)),
        "selected": str(len(features)),
        "excluded": str(len(records) - len(features)),
        "capture": "overture-records/v1",
    }


class OvertureConnector(Connector):
    @property
    def info(self) -> ConnectorInfo:
        return ConnectorInfo(
            connector_id="overture",
            version="1",
            categories=["places", "buildings", "transportation", "divisions"],
            formats=["geojson"],
            configuration=["Pinned public release, theme and catalogue", "aoi_selection=within"],
            network=True,
            spatial_query=True,
            output_metadata=["crs", "sha256", "release", "theme", "gers"],
            propagates_licence=True,
            propagates_attribution=True,
            bounded_execution=False,
            cancellation=True,
        )

    def describe_offline(self, query: ConnectorQuery) -> ConnectorResult:
        return ConnectorResult(
            source=query.source,
            metadata={"availability": "not_checked" if installed() else "missing_extra"},
        )

    def execute(
        self,
        source: SourceRecord,
        usage: UsageRequest,
        area: AreaOfInterest,
        request: ExecutionRequest,
        remaining: float,
        check: Callable[[], None],
        operator_env: Mapping[str, str] | None = None,
    ) -> tuple[dict[str, Any], str, dict[str, str], bytes]:
        from geoproduct.providers.overture import _THROTTLE, OvertureProvider
        from geoproduct.providers.overture_worker import Scan, execute

        start = time.monotonic()
        release, theme, indexed = settings(source, usage)
        try:
            env = os.environ if operator_env is None else operator_env
            catalog = from_env(env)
            if (
                not catalog
                or not catalog.network
                or catalog.directory
                or catalog.spatial_index != indexed
            ):
                raise LocalConnectorError(
                    "policy_rejected", "Approve matching public catalogue and index settings."
                )
            http = HttpSettings.from_env(env, None)
            provider = OvertureProvider(http, catalog, None)
            paths, terms, remote = provider._source(release, theme)
            if not remote or (terms.licence, terms.attribution) != (
                source.licence.identifier,
                source.licence.attribution_text,
            ):
                raise LocalConnectorError(
                    "policy_rejected", "Snapshot and catalogue credits must match."
                )
            if not installed():
                raise LocalConnectorError("missing_extra", "Install the Overture extra.")
            deadline = start + min(remaining, catalog.timeout_seconds)
            query = FeatureQuery(
                area=Area(bbox=area.bbox),
                theme=theme,
                release=release,
                tags={"type": None},
                limit=LIMIT,
            )
            scan = Scan(
                query=query,
                theme=theme,
                paths=paths,
                agent=http.header(),
                indexed=indexed,
                max_download_bytes=catalog.max_download_bytes,
                max_result_bytes=request.max_bytes,
            )
            with _THROTTLE.slot(deadline=deadline, check=check):
                check()
                raw = execute(scan, deadline, check=check)
        except GeoProductError as exc:
            raise LocalConnectorError(exc.code.value, "Overture scan refused or failed.") from exc
        check()
        if len(raw) > request.max_bytes:
            raise LocalConnectorError("too_large", "Capture exceeds project byte limit.")
        try:
            data, retrieval = replay(source, usage, area, raw, datetime.now(UTC).isoformat())
        except LocalConnectorError:
            raise
        except ValueError as exc:
            raise LocalConnectorError("invalid_source_data", "Invalid Overture capture.") from exc
        return data, hashlib.sha256(raw).hexdigest(), retrieval, raw
