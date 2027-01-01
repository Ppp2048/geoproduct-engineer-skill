"""Project Overture acquisition and offline replay of normalized provider records."""

import hashlib
import os
import re
import time
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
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
from geoproduct.overture_mirror import ROOT
from geoproduct.project import AreaOfInterest
from geoproduct.providers.base import FeatureQuery, Release, Theme
from geoproduct.providers.overture_settings import from_env, installed
from geoproduct.providers.settings import HttpSettings
from geoproduct.schemas import Area, ErrorCode, Record
from geoproduct.source_registry import SourceRecord, UsageRequest, check_usage

TRANSFORM = "overture-whole-features-within/v1"
LIMIT = 1000

CONNECTORS = frozenset({"overture", "overture-mirror"})
TIME_BASIS = "any_source_update_utc"
TIME_TRANSFORM = "overture-source-update-window/v1"


def window(source: SourceRecord, request: ExecutionRequest) -> tuple[date, date] | None:
    start, end = request.temporal_start, request.temporal_end
    basis = source.metadata.get("temporal_basis")
    if basis is None and start is None and end is None:
        return None
    if source.connector not in CONNECTORS or basis != TIME_BASIS:
        raise LocalConnectorError(
            "unsupported_temporal_query", "Pin an explicit Overture source-update time basis."
        )
    if start is None or end is None or start > end:
        raise LocalConnectorError("invalid_temporal_range", "Provide both ordered UTC dates.")
    return start, end


def matches(sources: Any, dates: tuple[date, date]) -> bool:
    """Any contributing source update qualifies. Require explicit, zoned times."""
    if not isinstance(sources, list) or not sources:
        raise LocalConnectorError("missing_update_time", "Missing source list.")
    selected = False
    for source in sources:
        value = source.get("update_time") if isinstance(source, dict) else None
        if (
            not isinstance(value, str)
            or not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
                value,
            )
            or value.endswith("-00:00")
        ):
            raise LocalConnectorError(
                "missing_update_time", "Each source needs a zoned update_time."
            )
        try:
            day = datetime.fromisoformat(value).astimezone(UTC).date()
        except (ValueError, OverflowError) as exc:
            raise LocalConnectorError("invalid_update_time", "Invalid source timestamp.") from exc
        selected |= dates[0] <= day <= dates[1]
    return selected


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
    mirror = source.connector == "overture-mirror"
    fields = {"release", "spatial_index", "aoi_selection"}
    if "temporal_basis" in meta:
        fields.add("temporal_basis")
    if mirror:
        fields.add("mirror_sha256")
        if meta.get("spatial_index") != "false" or not re.fullmatch(
            "[a-f0-9]{64}", meta.get("mirror_sha256", "")
        ):
            raise LocalConnectorError(
                "invalid_snapshot_mode", "Pin mirror_sha256 and disable indexing."
            )
    if (
        set(meta) != fields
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
    root = ROOT if mirror else _BUCKET
    expected = f"{root}/{release}/theme={theme}/type={_TYPES[theme]}/"
    if release == SAMPLE or source.location != expected:
        raise LocalConnectorError(
            "invalid_source_location", "Expected the exact approved Overture release prefix."
        )
    if theme != "places" and terms.identifier != "ODbL-1.0":
        raise LocalConnectorError("policy_rejected", "Expected ODbL-1.0 for this theme.")
    return release, theme, meta["spatial_index"] == "true"


def replay(
    source: SourceRecord,
    usage: UsageRequest,
    area: AreaOfInterest,
    raw: bytes,
    stamp: str,
    request: ExecutionRequest,
) -> tuple[dict[str, Any], dict[str, str]]:
    from geoproduct.providers.overture import _GEOMETRIES

    release, theme, indexed = settings(source, usage)
    records = TypeAdapter(list[Record]).validate_json(raw)
    if len(records) > LIMIT:
        raise LocalConnectorError(
            "too_large", "Narrow the project area. Truncated captures are rejected."
        )
    dates = window(source, request)
    excluded_time = 0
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
            if dates:
                sources = record.attributes.get("overture_sources")
                if not matches(sources.value if sources else None, dates):
                    excluded_time += 1
                    continue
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
        **(
            {
                "temporal_basis": TIME_BASIS,
                "start": dates[0].isoformat(),
                "end": dates[1].isoformat(),
                "excluded_time": str(excluded_time),
                "excluded_spatial": str(len(records) - len(features) - excluded_time),
            }
            if dates
            else {}
        ),
        **(
            {"mirror_sha256": source.metadata["mirror_sha256"]}
            if source.connector == "overture-mirror"
            else {}
        ),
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
    def __init__(self, mirror: bool = False) -> None:
        self.mirror = mirror

    @property
    def info(self) -> ConnectorInfo:
        return ConnectorInfo(
            connector_id="overture-mirror" if self.mirror else "overture",
            version="1",
            categories=["places", "buildings", "transportation", "divisions"],
            formats=["geojson"],
            configuration=[
                "Project mirror with pinned digest"
                if self.mirror
                else "Pinned public release, theme and catalogue",
                "aoi_selection=within",
            ],
            network=not self.mirror,
            filesystem=self.mirror,
            temporal_query=True,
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
        project: Path,
        operator_env: Mapping[str, str] | None = None,
    ) -> tuple[dict[str, Any], str, dict[str, str], bytes]:
        from geoproduct.providers.overture import _THROTTLE, OvertureProvider
        from geoproduct.providers.overture_worker import Scan, execute

        start = time.monotonic()
        release, theme, indexed = settings(source, usage)
        window(source, request)
        if self.mirror != (source.connector == "overture-mirror"):
            raise LocalConnectorError("unsupported_connector", "Overture access mode mismatch.")
        try:
            env = os.environ if operator_env is None else operator_env
            catalog = from_env(env)
            if (
                not catalog
                or catalog.release != release
                or theme not in catalog.themes
                or catalog.spatial_index != indexed
                or catalog.network == self.mirror
                or (catalog.directory != ROOT if self.mirror else catalog.directory is not None)
            ):
                raise LocalConnectorError(
                    "policy_rejected", "Approve matching release, access mode and index settings."
                )
            terms = catalog.themes[theme]
            if (terms.licence, terms.attribution) != (
                source.licence.identifier,
                source.licence.attribution_text,
            ) or any(
                value.strip().lower() in {"", "unknown", "none", "unspecified"}
                for value in (terms.licence, terms.attribution)
            ):
                raise LocalConnectorError(
                    "policy_rejected", "Snapshot and catalogue credits must match."
                )
            paths: list[str] = []
            agent = None
            if not self.mirror:
                http = HttpSettings.from_env(env, None)
                paths, _, _ = OvertureProvider(http, catalog, None)._source(release, theme)
                agent = http.header()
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
                agent=agent,
                mirror_project=str(project.resolve(strict=True)) if self.mirror else None,
                mirror_sha256=source.metadata.get("mirror_sha256"),
                indexed=indexed,
                max_download_bytes=catalog.max_download_bytes,
                max_result_bytes=request.max_bytes,
            )
            with _THROTTLE.slot(deadline=deadline, check=check):
                check()
                raw = execute(scan, deadline, check=check)
        except GeoProductError as exc:
            if exc.code == ErrorCode.timeout:
                raise LocalConnectorError(
                    "timeout",
                    "Overture scan deadline expired. Retry later or use a verified project mirror.",
                ) from exc
            raise LocalConnectorError(exc.code.value, "Overture scan refused or failed.") from exc
        check()
        if len(raw) > request.max_bytes:
            raise LocalConnectorError("too_large", "Capture exceeds project byte limit.")
        try:
            data, retrieval = replay(
                source, usage, area, raw, datetime.now(UTC).isoformat(), request
            )
        except LocalConnectorError:
            raise
        except ValueError as exc:
            raise LocalConnectorError("invalid_source_data", "Invalid Overture capture.") from exc
        return data, hashlib.sha256(raw).hexdigest(), retrieval, raw
