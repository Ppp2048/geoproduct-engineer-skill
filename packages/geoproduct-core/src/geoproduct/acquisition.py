"""Policy-aware acquisition, core QA, and immutable artifact bundles."""

import base64
import binascii
import hashlib
import importlib.util
import json
import math
import re
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import Field, ValidationError, model_validator
from shapely.errors import GEOSException
from shapely.geometry import shape

from geoproduct import overture_acquisition
from geoproduct.acquisition_lifecycle import (
    Operation,
    Transition,
    journal_dir,
    load_operation,
    operation_path,
    save_operation,
)
from geoproduct.acquisition_qa import DetailedQA, QACheck, assess
from geoproduct.connector_contract import (
    NETWORK_CONNECTORS,
    Connector,
    ConnectorError,
    ConnectorInfo,
    ConnectorQuery,
    ConnectorResult,
    ExecutionRequest,
    ExecutionResult,
)
from geoproduct.geo.antimeridian import TRANSFORMATION as ANTIMERIDIAN_TRANSFORMATION
from geoproduct.geo.antimeridian import normalize_feature_collection
from geoproduct.geo.antimeridian_v2 import TRANSFORMATION as ANTIMERIDIAN_TRANSFORMATION_V2
from geoproduct.geo.antimeridian_v2 import (
    normalize_feature_collection as normalize_feature_collection_v2,
)
from geoproduct.geo.antimeridian_v3 import TRANSFORMATION as ANTIMERIDIAN_TRANSFORMATION_V3
from geoproduct.geo.antimeridian_v3 import (
    normalize_feature_collection as normalize_feature_collection_v3,
)
from geoproduct.geo.coordinates import validate_geometry
from geoproduct.geo.engine import inspect_geojson_rust, summarize_validated_geojson
from geoproduct.local_geojson import (
    LocalConnectorError,
    LocalGeoJSONConnector,
    expected_digest,
    parse_geojson,
)
from geoproduct.project import AreaOfInterest, open_project
from geoproduct.project_paths import project_path
from geoproduct.publish_lock import destination_locks
from geoproduct.schemas._base import Contract
from geoproduct.source_registry import UsageRequest, check_usage
from geoproduct.source_snapshots import read_snapshot
from geoproduct.usgs_feed import (
    USGSEarthquakeConnector,
    aoi_selection_mode,
    snapshot_mode,
    validate_feed_url,
)
from geoproduct.workspace import Workspace


class AcquisitionError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


_ANTIMERIDIAN_MODES = {
    "shortest-path/v1": (ANTIMERIDIAN_TRANSFORMATION, normalize_feature_collection),
    "shortest-path/v2": (ANTIMERIDIAN_TRANSFORMATION_V2, normalize_feature_collection_v2),
    "shortest-path/v3": (ANTIMERIDIAN_TRANSFORMATION_V3, normalize_feature_collection_v3),
}


class ArtifactCompatibilityError(ValueError):
    """An artifact cannot be opened safely under the supported contract."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class QAReport(Contract):
    version: Literal["geojson-qa/v1"] = "geojson-qa/v1"
    status: Literal["validated", "rejected"]
    errors: list[str]
    warnings: list[str]
    feature_count: int
    checks: dict[str, Literal["pass", "fail", "not_assessed"]] = Field(default_factory=dict)
    declared_crs: str | None = None


ArtifactState = Literal["requested", "acquiring", "persisted", "validated", "rejected", "failed"]


class Lifecycle(Contract):
    state: ArtifactState = "requested"

    def transition(self, target: ArtifactState) -> None:
        allowed = {
            "requested": {"acquiring", "failed"},
            "acquiring": {"persisted", "failed"},
            "persisted": {"validated", "rejected", "failed"},
            "validated": set(),
            "rejected": set(),
            "failed": set(),
        }
        if target not in allowed[self.state]:
            raise ValueError(f"invalid artifact transition: {self.state} to {target}")
        self.state = target


class Provenance(Contract):
    schema_version: Literal["geoproduct-provenance/v1"] = "geoproduct-provenance/v1"
    artifact_id: str
    project_id: str
    source_id: str
    snapshot_digest: str
    licence: dict[str, Any]
    policy: dict[str, Any]
    connector: Literal[
        "offline-fixture/1",
        "local-geojson/1",
        "usgs-earthquake-feed/1",
        "overture/1",
        "overture-mirror/1",
    ] = "offline-fixture/1"
    checksum: str
    acquired_at: str
    qa: QAReport
    transformations: list[str] = Field(default_factory=list)
    request: ExecutionRequest
    usage: UsageRequest
    project_spec_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class ProvenanceEvidence(Contract):
    version: Literal["geoproduct-acquisition-provenance/v2"] = (
        "geoproduct-acquisition-provenance/v2"
    )
    project_id: str
    project_spec_digest: str
    artifact_id: str
    artifact_version: Literal["geoproduct-artifact/v3"] = "geoproduct-artifact/v3"
    artifact_format: Literal["geojson"] = "geojson"
    operation_id: str
    request_id: str
    source_id: str
    snapshot_digest: str
    source_metadata: dict[str, Any]
    licence: dict[str, Any]
    policy: dict[str, Any]
    connector: str
    acquired_at: str
    input_checksum: str | None = None
    output_checksum: str
    source_crs: str | None
    output_crs: str
    transformations: list[str]
    processing_parameters: dict[str, Any]
    qa_version: str
    qa_digest: str


class Artifact(Contract):
    schema_version: Literal[
        "geoproduct-artifact/v1", "geoproduct-artifact/v2", "geoproduct-artifact/v3"
    ] = "geoproduct-artifact/v1"
    artifact_id: str = Field(pattern=r"^artifact_[0-9a-f]{32}$")
    project_id: str
    source_id: str
    snapshot_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    connector_id: Literal[
        "offline-fixture", "local-geojson", "usgs-earthquake-feed", "overture", "overture-mirror"
    ] = "offline-fixture"
    connector_version: Literal["1"] = "1"
    acquired_at: str
    checksum: str = Field(pattern=r"^[0-9a-f]{64}$")
    format: Literal["geojson"] = "geojson"
    crs: Literal["EPSG:4326"] = "EPSG:4326"
    size_bytes: int = Field(ge=0)
    data: dict[str, Any]
    qa: QAReport
    provenance: Provenance
    state: Literal["validated", "rejected"]
    operation_id: str | None = Field(default=None, pattern=r"^operation_[0-9a-f]{32}$")
    qa_evidence: DetailedQA | None = None
    provenance_evidence: ProvenanceEvidence | None = None

    @model_validator(mode="after")
    def state_matches_qa(self) -> "Artifact":
        if self.state != self.qa.status:
            raise ValueError("artifact state does not match QA")
        if (
            self.schema_version in {"geoproduct-artifact/v2", "geoproduct-artifact/v3"}
            and self.operation_id is None
        ):
            raise ValueError("artifact requires an operation identifier")
        if self.schema_version == "geoproduct-artifact/v3" and (
            self.qa_evidence is None or self.provenance_evidence is None
        ):
            raise ValueError("v3 artifact requires QA and provenance evidence")
        return self


class OfflineFixtureConnector(Connector):
    """Built-in synchronous fixture connector; executes no user-supplied code."""

    @property
    def info(self) -> ConnectorInfo:
        return ConnectorInfo(
            connector_id="offline-fixture",
            version="1",
            categories=["synthetic"],
            formats=["geojson"],
            output_metadata=["crs"],
            propagates_licence=True,
            propagates_attribution=True,
            bounded_execution=True,
            cancellation=True,
        )

    def describe_offline(self, query: ConnectorQuery) -> ConnectorResult:
        return ConnectorResult(source=query.source, metadata={"crs": "EPSG:4326"})

    def execute(self, bbox: tuple[float, float, float, float]) -> dict[str, Any]:
        west, south, east, north = bbox
        longitude = (
            (west + east) / 2 if west < east else ((west + east + 360) / 2 + 180) % 360 - 180
        )
        return {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "id": "synthetic-1",
                    "properties": {"synthetic": True},
                    "geometry": {
                        "type": "Point",
                        "coordinates": [longitude, (south + north) / 2],
                    },
                }
            ],
        }


def available_connectors() -> list[ConnectorInfo]:
    """Describe built-in connector capabilities without accessing a source."""
    return [
        OfflineFixtureConnector().info,
        LocalGeoJSONConnector().info,
        USGSEarthquakeConnector().info,
        overture_acquisition.OvertureConnector().info,
        overture_acquisition.OvertureConnector(mirror=True).info,
    ]


def _bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def validate_geojson(data: Any, crs: str | None) -> QAReport:
    errors: list[str] = []
    warnings: list[str] = []
    if crs not in ("EPSG:4326", "EPSG:3857"):
        errors.append("CRS must be explicitly EPSG:4326 or EPSG:3857")
    features = data.get("features") if isinstance(data, dict) else None
    if (
        not isinstance(data, dict)
        or data.get("type") != "FeatureCollection"
        or not isinstance(features, list)
    ):
        return QAReport(
            status="rejected",
            errors=[*errors, "expected GeoJSON FeatureCollection"],
            warnings=[],
            feature_count=0,
            declared_crs=crs,
            checks={"structure": "fail", "geometry": "not_assessed"},
        )
    if not features:
        errors.append("empty dataset")
    ids: set[str] = set()
    geometries: set[bytes] = set()
    for index, feature in enumerate(features):
        try:
            if not isinstance(feature, dict) or feature.get("type") != "Feature":
                raise ValueError("expected Feature")
            feature_id = feature.get("id")
            if not isinstance(feature_id, str) or not feature_id:
                raise ValueError("missing feature id")
            if feature_id in ids:
                raise ValueError("duplicate feature id")
            ids.add(feature_id)
            if not isinstance(feature.get("properties"), dict):
                raise ValueError("missing properties")
            geom = feature.get("geometry")
            if geom is None:
                raise ValueError("missing geometry")
            validate_geometry(geom, require_geographic_range=crs != "EPSG:3857")
            geometry = shape(geom)
            if geometry.is_empty or not geometry.is_valid:
                raise ValueError("empty or invalid geometry")
            if crs == "EPSG:3857" and any(abs(v) > 20037508.342789244 for v in geometry.bounds):
                raise ValueError("coordinates outside EPSG:3857 bounds")
            key = _bytes(geom)
            if key in geometries:
                warnings.append(f"feature {index}: duplicate geometry")
            geometries.add(key)
        except (ValueError, TypeError, KeyError) as exc:
            errors.append(f"feature {index}: {exc}")
    return QAReport(
        status="rejected" if errors else "validated",
        errors=errors,
        warnings=warnings,
        feature_count=len(features),
        declared_crs=crs,
        checks={
            "structure": "fail" if errors else "pass",
            "geometry": "fail" if errors else "pass",
            "crs": "pass" if crs in ("EPSG:4326", "EPSG:3857") else "not_assessed",
        },
    )


_USGS_AOI_TRANSFORMATION = "usgs-aoi-point-selection/v1"


def _select_usgs_aoi(
    data: dict[str, Any], area: AreaOfInterest
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Select complete WGS84 points, with inclusive boundaries and no coordinate edits."""
    if validate_geojson(data, "EPSG:4326").status != "validated":
        raise AcquisitionError(
            "source_qa_rejected", "captured feed failed structural or geometry QA"
        )
    features = data["features"]
    selected: list[dict[str, Any]] = []
    for feature in features:
        geometry = feature["geometry"]
        if geometry["type"] != "Point":
            raise AcquisitionError("unsupported_source_geometry", "AOI selection requires points")
        x, y = geometry["coordinates"][:2]
        if area.contains_point(x, y):
            selected.append(feature)
    return {"type": "FeatureCollection", "features": selected}, {
        "version": _USGS_AOI_TRANSFORMATION,
        "bbox": list(area.bbox),
        "input_count": len(features),
        "selected_count": len(selected),
        "excluded_count": len(features) - len(selected),
    }


def web_mercator_to_wgs84(x: float, y: float) -> tuple[float, float]:
    """Transform a bounded EPSG:3857 position into longitude and latitude."""
    if not all(
        not isinstance(v, bool) and math.isfinite(v) and abs(v) <= 20037508.342789244
        for v in (x, y)
    ):
        raise ValueError("coordinates outside EPSG:3857 bounds")
    radius = 6378137.0
    return math.degrees(x / radius), math.degrees(math.atan(math.sinh(y / radius)))


def _acquisition_boundary(phase: str) -> None:
    """Test seam for deterministic process interruption."""


def _require_recovered_publication(project: Path) -> None:
    journal = journal_dir(project)
    if journal.exists() and any(journal.glob(".geoproduct-publish-*.json*")):
        raise AcquisitionError("recovery_required", "acquisition publication requires recovery")


def acquire_offline(
    project: Path,
    request: ExecutionRequest,
    usage: UsageRequest,
    *,
    cancelled: Callable[[], bool] = lambda: False,
) -> Artifact:
    if request.connector_id in NETWORK_CONNECTORS:
        raise AcquisitionError("network_not_allowed", "use the explicit network acquisition API")
    return acquire_source(project, request, usage, cancelled=cancelled)


def acquire_source(
    project: Path,
    request: ExecutionRequest,
    usage: UsageRequest,
    *,
    cancelled: Callable[[], bool] = lambda: False,
    operator_env: Mapping[str, str] | None = None,
) -> Artifact:
    """Acquire a registered source; network connectors require this explicit API."""
    # A caller may reuse a request object for another date window. Its next
    # edit must not change an existing operation or its returned evidence.
    request = request.model_copy(deep=True)
    usage = usage.model_copy(deep=True)
    spec = open_project(project)
    if not re.fullmatch(r"request_[0-9a-f]{32}", request.request_id):
        raise AcquisitionError("invalid_request", "invalid acquisition request identifier")
    request_digest = hashlib.sha256(
        _bytes({"request": request.model_dump(mode="json"), "usage": usage.model_dump(mode="json")})
    ).hexdigest()
    request_lock = project_path(project, "metadata", "acquisition-requests", request.request_id)
    with destination_locks([request_lock]):
        for previous in list_operations(project):
            if previous.request_id != request.request_id:
                continue
            if previous.request_digest != request_digest:
                raise AcquisitionError(
                    "request_conflict",
                    "request identifier already has a different completed request or attempt",
                )
            if previous.state not in {"validated", "rejected", "abandoned"}:
                previous = recover_operation(project, previous.operation_id)
            if previous.state == "abandoned":
                continue
            return read_artifact(project, previous.artifact_id, require_validated=False)
        return _start_acquisition(
            project, request, usage, spec.project_id, request_digest, cancelled, operator_env
        )


def _start_acquisition(
    project: Path,
    request: ExecutionRequest,
    usage: UsageRequest,
    project_id: str,
    request_digest: str,
    cancelled: Callable[[], bool],
    operator_env: Mapping[str, str] | None = None,
) -> Artifact:
    operation = Operation(
        operation_id=f"operation_{uuid4().hex}",
        request_id=request.request_id,
        project_id=project_id,
        artifact_id=f"artifact_{uuid4().hex}",
        request_digest=request_digest,
        transitions=[Transition(previous=None, state="requested", timestamp=datetime.now(UTC))],
    )
    with destination_locks([operation_path(project, operation.operation_id)]):
        save_operation(project, operation)
        _acquisition_boundary("requested")
        try:
            operation.advance("acquiring")
            save_operation(project, operation)
            _acquisition_boundary("acquiring")
            return _acquire_offline_impl(
                project, request, usage, operation, cancelled=cancelled, operator_env=operator_env
            )
        except Exception:
            if operation.state not in {"validated", "rejected", "recovery_required"}:
                operation.advance("recovery_required", "acquisition failed or was interrupted")
                save_operation(project, operation)
            raise


def _acquire_offline_impl(
    project: Path,
    request: ExecutionRequest,
    usage: UsageRequest,
    operation: Operation,
    *,
    cancelled: Callable[[], bool] = lambda: False,
    operator_env: Mapping[str, str] | None = None,
) -> Artifact:
    """Run an approved built-in connector under the acquisition lifecycle."""
    # Windows Python 3.12 monotonic ticks can span an entire local read.
    start = time.perf_counter()
    lifecycle = Lifecycle()
    spec = open_project(project)
    if spec.project_id != request.project_id:
        raise AcquisitionError("project_mismatch", "request project does not match")
    if request.connector_id in NETWORK_CONNECTORS and (
        spec.offline is not False or spec.external_services not in {"allowed", "approval_required"}
    ):
        raise AcquisitionError("network_policy_rejected", "project does not allow network access")
    snapshot = read_snapshot(project, request.source_id, request.snapshot_digest)
    decision = check_usage(snapshot.source, usage)
    if not decision.allowed:
        raise AcquisitionError("policy_rejected", "; ".join(decision.reasons))
    if snapshot.source.connector != request.connector_id:
        raise AcquisitionError("unsupported_connector", "source requires a different connector")
    if snapshot.source.crs not in (
        (None, "EPSG:4326") if request.connector_id == "offline-fixture" else ("EPSG:4326",)
    ):
        raise AcquisitionError("source_crs_mismatch", "source must use EPSG:4326")
    if snapshot.source.formats and "geojson" not in snapshot.source.formats:
        raise AcquisitionError("source_format_mismatch", "source does not declare GeoJSON")
    if request.connector_id != "offline-fixture" and "geojson" not in snapshot.source.formats:
        raise AcquisitionError("source_format_mismatch", "source must declare GeoJSON")
    if (
        snapshot.source.temporal_coverage is not None
        or snapshot.source.coverage_start is not None
        or snapshot.source.coverage_end is not None
    ):
        raise AcquisitionError(
            "temporal_review_required", "source temporal conditions require review"
        )
    connector: (
        OfflineFixtureConnector
        | LocalGeoJSONConnector
        | USGSEarthquakeConnector
        | overture_acquisition.OvertureConnector
    )
    select_aoi = False
    normalize_antimeridian = False
    if request.connector_id == "offline-fixture":
        connector = OfflineFixtureConnector()
    elif request.connector_id == "local-geojson":
        connector = LocalGeoJSONConnector()
        mode = snapshot.source.metadata.get("antimeridian_mode", "none")
        if mode != "none" and mode not in _ANTIMERIDIAN_MODES:
            raise AcquisitionError("invalid_antimeridian_mode", "unsupported antimeridian mode")
        normalize_antimeridian = mode != "none"
        if normalize_antimeridian and not usage.derivatives:
            raise AcquisitionError(
                "derivatives_required", "antimeridian normalization requires derivatives use"
            )
    elif request.connector_id in overture_acquisition.CONNECTORS:
        connector = overture_acquisition.OvertureConnector(
            mirror=request.connector_id == "overture-mirror"
        )
        if spec.source_ids and request.source_id not in spec.source_ids:
            raise AcquisitionError("policy_rejected", "Source not selected by project.")
    else:
        connector = USGSEarthquakeConnector()
        if snapshot.source.category != "earthquakes":
            raise AcquisitionError(
                "unsupported_category", "USGS feed requires earthquakes category"
            )
        if snapshot.source.licence.credentials == "restricted":
            raise AcquisitionError(
                "credentials_unsupported", "USGS feed credentials are unsupported"
            )
        try:
            select_aoi = aoi_selection_mode(snapshot.source) == "within"
        except LocalConnectorError as exc:
            raise AcquisitionError(exc.code, str(exc)) from exc
        if select_aoi and not usage.derivatives:
            raise AcquisitionError(
                "derivatives_required", "AOI selection requires an authorized derivatives use"
            )
    if (
        request.connector_id == "offline-fixture"
        and snapshot.source.category not in connector.info.categories
    ):
        raise AcquisitionError("unsupported_category", "fixture does not support source category")
    if request.output_format not in connector.info.formats:
        raise AcquisitionError("unsupported_format", "fixture does not support output format")
    if spec.area is None:
        raise AcquisitionError("missing_area", "project needs an area of interest")
    if request.area is not None and request.area != spec.area:
        raise AcquisitionError("area_mismatch", "request area must match the project area")
    coverage = snapshot.source.coverage_bbox
    if coverage is None:
        raise AcquisitionError("coverage_review_required", "source coverage is unknown")
    if not coverage.contains_area(spec.area):
        raise AcquisitionError("outside_coverage", "project area exceeds declared source coverage")
    if request.temporal_start or request.temporal_end:
        if (
            not request.temporal_start
            or not request.temporal_end
            or request.temporal_start > request.temporal_end
        ):
            raise AcquisitionError("invalid_temporal_range", "provide an ordered temporal range")
        if request.connector_id not in overture_acquisition.CONNECTORS:
            raise AcquisitionError(
                "unsupported_temporal_query", "Connector does not support temporal queries"
            )
    dates = None
    if request.connector_id in overture_acquisition.CONNECTORS:
        try:
            dates = overture_acquisition.window(snapshot.source, request)
        except LocalConnectorError as exc:
            raise AcquisitionError(exc.code, str(exc)) from exc
    if spec.crs != "EPSG:4326":
        raise AcquisitionError("unsupported_crs", "fixture requires EPSG:4326")

    def check() -> None:
        if cancelled():
            raise AcquisitionError("cancelled", "acquisition was cancelled")
        if time.perf_counter() - start >= request.deadline_seconds:
            raise AcquisitionError("timeout", "acquisition deadline elapsed")

    check()
    lifecycle.transition("acquiring")
    input_checksum: str | None = None
    retrieval: dict[str, str] | None = None
    captured_input: bytes | None = None
    if isinstance(connector, LocalGeoJSONConnector):
        try:
            if normalize_antimeridian:
                data, input_checksum, captured_input = connector.execute_with_capture(
                    project, snapshot.source, request.max_bytes, check
                )
            else:
                data, input_checksum = connector.execute(
                    project, snapshot.source, request.max_bytes, check
                )
        except LocalConnectorError as exc:
            raise AcquisitionError(exc.code, str(exc)) from exc
    elif isinstance(connector, overture_acquisition.OvertureConnector):
        try:
            data, input_checksum, retrieval, captured_input = connector.execute(
                snapshot.source,
                usage,
                spec.area,
                request,
                request.deadline_seconds - (time.perf_counter() - start),
                check,
                project,
                operator_env,
            )
            check()
        except LocalConnectorError as exc:
            raise AcquisitionError(exc.code, str(exc)) from exc
    elif isinstance(connector, USGSEarthquakeConnector):
        try:
            remaining = request.deadline_seconds - (time.perf_counter() - start)
            check()
            data, input_checksum, retrieval, captured_input = connector.execute_with_capture(
                snapshot.source, request.max_bytes, remaining, cancelled
            )
            check()
        except LocalConnectorError as exc:
            raise AcquisitionError(exc.code, str(exc)) from exc
    else:
        data = connector.execute(spec.area.bbox)
    selection: dict[str, Any] | None = None
    transformations = [_USGS_AOI_TRANSFORMATION] if select_aoi else []
    if request.connector_id in overture_acquisition.CONNECTORS:
        transformations.append(overture_acquisition.TRANSFORM)
        if dates:
            transformations.append(overture_acquisition.TIME_TRANSFORM)
    antimeridian_evidence: dict[str, int | str] | None = None
    if normalize_antimeridian:
        try:
            transformation, normalize = _ANTIMERIDIAN_MODES[mode]
            data, antimeridian_evidence = normalize(data, check)
        except AcquisitionError:
            raise
        except (ValueError, TypeError, KeyError, GEOSException) as exc:
            raise AcquisitionError("antimeridian_rejected", str(exc)) from exc
        transformations.append(transformation)
        check()
    if select_aoi:
        data, selection = _select_usgs_aoi(data, spec.area)
        check()
    content = _bytes(data)
    if len(content) > request.max_bytes:
        raise AcquisitionError("output_too_large", "fixture exceeds output limit")
    qa = validate_geojson(data, spec.crs)
    check()
    checksum = hashlib.sha256(content).hexdigest()
    stamp = datetime.now(UTC).isoformat()
    artifact_id = operation.artifact_id
    detailed = assess(
        data,
        spec.crs,
        spec.area,
        coverage,
        datetime.fromisoformat(stamp),
        update_window=dates,
        temporal_supported=dates is not None
        or not (
            request.temporal_start or request.temporal_end or snapshot.source.temporal_coverage
        ),
        source_consistent=snapshot.source_id == request.source_id
        and snapshot.digest == request.snapshot_digest
        and snapshot.source.connector == request.connector_id
        and decision.allowed,
    )
    if not detailed.passed:
        raise AcquisitionError("qa_rejected", "required structured QA checks failed")
    summary = summarize_validated_geojson(data)
    engine = "python"
    if importlib.util.find_spec("geoproduct_engine") is not None:
        check()
        try:
            native_summary = inspect_geojson_rust(content.decode(), max_bytes=request.max_bytes)
        except (ValueError, RuntimeError) as exc:
            raise AcquisitionError("engine_error", f"Rust inspection failed: {exc}") from exc
        if native_summary != summary:
            raise AcquisitionError("engine_mismatch", "Rust and Python structural summaries differ")
        engine = "rust"
        check()
    processing_parameters: dict[str, Any] = {
        "request": request.model_dump(mode="json"),
        "usage": usage.model_dump(mode="json"),
        "inspection": {
            "engine": engine,
            "feature_count": summary.feature_count,
            "position_count": summary.position_count,
            "bounds": list(summary.bounds) if summary.bounds is not None else None,
        },
    }
    if retrieval is not None:
        processing_parameters["retrieval"] = retrieval
    if selection is not None:
        processing_parameters["aoi_selection"] = selection
    if antimeridian_evidence is not None:
        processing_parameters["antimeridian_normalization"] = antimeridian_evidence
    if captured_input is not None:
        processing_parameters["captured_input_base64"] = base64.b64encode(captured_input).decode(
            "ascii"
        )
    evidence = ProvenanceEvidence(
        project_id=spec.project_id,
        project_spec_digest=hashlib.sha256(_bytes(spec.model_dump(mode="json"))).hexdigest(),
        artifact_id=artifact_id,
        operation_id=operation.operation_id,
        request_id=request.request_id,
        source_id=snapshot.source_id,
        snapshot_digest=snapshot.digest,
        source_metadata=snapshot.source.model_dump(mode="json"),
        licence=snapshot.source.licence.model_dump(mode="json"),
        policy=decision.model_dump(mode="json"),
        connector=f"{request.connector_id}/{request.connector_version}",
        acquired_at=stamp,
        input_checksum=input_checksum,
        output_checksum=checksum,
        source_crs=snapshot.source.crs,
        output_crs=spec.crs,
        transformations=transformations,
        processing_parameters=processing_parameters,
        qa_version=detailed.version,
        qa_digest=hashlib.sha256(_bytes(detailed.model_dump(mode="json"))).hexdigest(),
    )
    lifecycle.transition("persisted")
    lifecycle.transition(qa.status)
    artifact = Artifact(
        schema_version="geoproduct-artifact/v3",
        artifact_id=artifact_id,
        connector_id=request.connector_id,
        project_id=spec.project_id,
        source_id=snapshot.source_id,
        snapshot_digest=snapshot.digest,
        acquired_at=stamp,
        checksum=checksum,
        size_bytes=len(content),
        data=data,
        qa=qa,
        state=qa.status,
        operation_id=operation.operation_id,
        qa_evidence=detailed,
        provenance_evidence=evidence,
        provenance=Provenance(
            artifact_id=artifact_id,
            project_id=spec.project_id,
            source_id=snapshot.source_id,
            snapshot_digest=snapshot.digest,
            licence=snapshot.source.licence.model_dump(mode="json"),
            policy=decision.model_dump(mode="json"),
            checksum=checksum,
            acquired_at=stamp,
            qa=qa,
            transformations=transformations,
            connector={
                "offline-fixture": "offline-fixture/1",
                "local-geojson": "local-geojson/1",
                "usgs-earthquake-feed": "usgs-earthquake-feed/1",
                "overture": "overture/1",
                "overture-mirror": "overture-mirror/1",
            }[request.connector_id],
            request=request,
            usage=usage,
            project_spec_digest=hashlib.sha256(_bytes(spec.model_dump(mode="json"))).hexdigest(),
        ),
    )
    check()
    bundle = _bytes(artifact.model_dump(mode="json"))
    operation.bundle_digest = hashlib.sha256(bundle).hexdigest()
    operation.advance("prepared")
    save_operation(project, operation)
    _acquisition_boundary("prepared")
    target = project_path(project, "data", "artifacts", f"{artifact.artifact_id}.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    with destination_locks([target]):
        if target.exists():
            raise FileExistsError("artifact destination already exists")
        Workspace.publish_files(journal_dir(project), {target: bundle})
    _acquisition_boundary("installed")
    operation.advance("published")
    save_operation(project, operation)
    _acquisition_boundary("published")
    _read_artifact(project, artifact.artifact_id, require_validated=False)
    operation.advance(qa.status)
    save_operation(project, operation)
    return artifact


def read_artifact(project: Path, artifact_id: str, *, require_validated: bool = True) -> Artifact:
    artifact = _read_artifact(project, artifact_id, require_validated=require_validated)
    if artifact.operation_id:
        with destination_locks([operation_path(project, artifact.operation_id)]):
            _require_recovered_publication(project)
            artifact = _read_artifact(project, artifact_id, require_validated=require_validated)
            if artifact.operation_id is None:
                raise AcquisitionError(
                    "incomplete_operation", "artifact operation identity changed"
                )
            operation = load_operation(project, artifact.operation_id, artifact.project_id)
            _check_operation_artifact(project, artifact, operation)
    return artifact


def _check_operation_artifact(project: Path, artifact: Artifact, operation: Operation) -> None:
    artifact_id = artifact.artifact_id
    path = project_path(project, "data", "artifacts", f"{artifact_id}.json")
    if (
        artifact.operation_id != operation.operation_id
        or operation.artifact_id != artifact_id
        or operation.request_id != artifact.provenance.request.request_id
        or operation.request_digest
        != hashlib.sha256(
            _bytes(
                {
                    "request": artifact.provenance.request.model_dump(mode="json"),
                    "usage": artifact.provenance.usage.model_dump(mode="json"),
                }
            )
        ).hexdigest()
        or operation.state != artifact.state
        or operation.bundle_digest != hashlib.sha256(path.read_bytes()).hexdigest()
    ):
        raise AcquisitionError(
            "incomplete_operation", "artifact operation is incomplete or inconsistent"
        )


def _read_artifact(project: Path, artifact_id: str, *, require_validated: bool = True) -> Artifact:
    if not re.fullmatch(r"artifact_[0-9a-f]{32}", artifact_id):
        raise ValueError("invalid artifact identifier")
    spec = open_project(project)
    payload = json.loads(
        project_path(project, "data", "artifacts", f"{artifact_id}.json").read_bytes()
    )
    if not isinstance(payload, dict):
        raise ArtifactCompatibilityError("corrupt_artifact", "artifact must be an object")
    if payload.get("schema_version") not in (
        "geoproduct-artifact/v1",
        "geoproduct-artifact/v2",
        "geoproduct-artifact/v3",
    ):
        raise ArtifactCompatibilityError(
            "unsupported_artifact_version", "missing or unsupported artifact schema version"
        )
    if (
        not isinstance(payload.get("provenance"), dict)
        or payload["provenance"].get("schema_version") != "geoproduct-provenance/v1"
        or not isinstance(payload.get("qa"), dict)
        or payload["qa"].get("version") != "geojson-qa/v1"
    ):
        raise ArtifactCompatibilityError(
            "unsupported_contract", "missing or unsupported provenance or QA version"
        )
    if "state" not in payload or "project_spec_digest" not in payload["provenance"]:
        raise ArtifactCompatibilityError(
            "insufficient_legacy_evidence",
            "legacy artifact lacks lifecycle state or project specification digest; "
            "safe migration requires the original evidence",
        )
    if payload.get("schema_version") == "geoproduct-artifact/v3" and (
        not isinstance(payload.get("qa_evidence"), dict)
        or not isinstance(payload.get("provenance_evidence"), dict)
        or payload["qa_evidence"].get("version") != "geoproduct-acquisition-qa/v2"
        or payload["provenance_evidence"].get("version") != "geoproduct-acquisition-provenance/v2"
    ):
        raise AcquisitionError("missing_artifact_evidence", "v3 artifact lacks required evidence")
    if payload.get("schema_version") == "geoproduct-artifact/v3":
        qa_raw = payload["qa_evidence"]
        provenance_raw = payload["provenance_evidence"]
        checks_raw = qa_raw.get("checks")
        if (
            not set(DetailedQA.model_fields) <= set(qa_raw)
            or not set(ProvenanceEvidence.model_fields) <= set(provenance_raw)
            or not isinstance(checks_raw, list)
            or any(
                not isinstance(item, dict) or not set(QACheck.model_fields) <= set(item)
                for item in checks_raw
            )
        ):
            raise AcquisitionError(
                "missing_artifact_evidence", "v3 artifact evidence is incomplete"
            )
    try:
        artifact = Artifact.model_validate(payload)
    except ValidationError as exc:
        if payload.get("schema_version") == "geoproduct-artifact/v3":
            raise AcquisitionError(
                "invalid_artifact_evidence", "v3 artifact evidence is malformed"
            ) from exc
        raise
    snapshot = read_snapshot(project, artifact.source_id, artifact.snapshot_digest)
    content = _bytes(artifact.data)
    if (
        artifact.project_id != spec.project_id
        or artifact.artifact_id != artifact_id
        or hashlib.sha256(content).hexdigest() != artifact.checksum
        or len(content) != artifact.size_bytes
    ):
        raise ValueError("artifact identity or checksum mismatch")
    if (
        artifact.provenance.snapshot_digest != snapshot.digest
        or artifact.provenance.checksum != artifact.checksum
        or artifact.provenance.licence != snapshot.source.licence.model_dump(mode="json")
        or artifact.provenance.source_id != artifact.source_id
        or artifact.provenance.project_id != artifact.project_id
        or artifact.provenance.artifact_id != artifact.artifact_id
        or artifact.provenance.acquired_at != artifact.acquired_at
        or artifact.provenance.connector != f"{artifact.connector_id}/{artifact.connector_version}"
        or artifact.provenance.qa != artifact.qa
        or artifact.provenance.project_spec_digest
        != hashlib.sha256(_bytes(spec.model_dump(mode="json"))).hexdigest()
        or artifact.provenance.policy.get("allowed") is not True
        or artifact.provenance.request.project_id != artifact.project_id
        or artifact.provenance.request.source_id != artifact.source_id
        or artifact.provenance.request.snapshot_digest != artifact.snapshot_digest
        or artifact.provenance.request.connector_id != artifact.connector_id
        or artifact.provenance.request.connector_version != artifact.connector_version
        or artifact.provenance.policy
        != check_usage(snapshot.source, artifact.provenance.usage).model_dump(mode="json")
    ):
        raise ValueError("provenance mismatch")
    if artifact.qa != validate_geojson(artifact.data, artifact.crs):
        raise ValueError("artifact QA mismatch")
    # Re-evaluate the acquisition constraints as well as the recorded decision. A
    # correctly hashed bundle can otherwise describe a request that this connector
    # could never have executed under the current project and snapshot.
    request = artifact.provenance.request
    source = snapshot.source
    dates = (
        overture_acquisition.window(source, request)
        if request.connector_id in overture_acquisition.CONNECTORS
        else None
    )
    select_aoi = (
        artifact.connector_id == "usgs-earthquake-feed" and aoi_selection_mode(source) == "within"
    )
    transformations = [_USGS_AOI_TRANSFORMATION] if select_aoi else []
    if request.connector_id in overture_acquisition.CONNECTORS:
        transformations.append(overture_acquisition.TRANSFORM)
        if dates:
            transformations.append(overture_acquisition.TIME_TRANSFORM)
    local_mode = source.metadata.get("antimeridian_mode", "none")
    if (
        artifact.connector_id == "local-geojson"
        and local_mode != "none"
        and local_mode not in _ANTIMERIDIAN_MODES
    ):
        raise ValueError("unsupported antimeridian mode")
    normalize_antimeridian = artifact.connector_id == "local-geojson" and local_mode != "none"
    if normalize_antimeridian:
        transformations.append(_ANTIMERIDIAN_MODES[local_mode][0])
    if (
        spec.area is None
        or spec.crs != artifact.crs
        or (request.area is not None and request.area != spec.area)
        or (
            dates is None
            and (request.temporal_start is not None or request.temporal_end is not None)
        )
        or source.temporal_coverage is not None
        or source.coverage_start is not None
        or source.coverage_end is not None
        or source.connector != artifact.connector_id
        or (artifact.connector_id == "offline-fixture" and source.category != "synthetic")
        or (artifact.connector_id == "usgs-earthquake-feed" and source.category != "earthquakes")
        or (
            artifact.connector_id in NETWORK_CONNECTORS
            and (
                spec.offline is not False
                or spec.external_services not in {"allowed", "approval_required"}
            )
        )
        or (
            artifact.connector_id in NETWORK_CONNECTORS | {"overture-mirror"}
            and artifact.schema_version != "geoproduct-artifact/v3"
        )
        or (
            artifact.connector_id in NETWORK_CONNECTORS
            and source.licence.credentials == "restricted"
        )
        or source.crs
        not in (
            (None, artifact.crs) if artifact.connector_id == "offline-fixture" else (artifact.crs,)
        )
        or artifact.provenance.transformations != transformations
        or (select_aoi and not artifact.provenance.usage.derivatives)
        or (
            normalize_antimeridian
            and (
                artifact.schema_version != "geoproduct-artifact/v3"
                or not artifact.provenance.usage.derivatives
            )
        )
        or (source.formats and artifact.format not in source.formats)
        or (artifact.connector_id != "offline-fixture" and artifact.format not in source.formats)
        or request.output_format != artifact.format
        or artifact.size_bytes > request.max_bytes
        or source.coverage_bbox is None
    ):
        raise ValueError("provenance acquisition constraints mismatch")
    if not source.coverage_bbox.contains_area(spec.area):
        raise ValueError("provenance source coverage mismatch")
    if artifact.schema_version == "geoproduct-artifact/v3":
        detailed = artifact.qa_evidence
        evidence = artifact.provenance_evidence
        if detailed is None or evidence is None or artifact.operation_id is None:
            raise AcquisitionError(
                "missing_artifact_evidence", "v3 artifact lacks required evidence"
            )
        expected_qa = assess(
            artifact.data,
            artifact.crs,
            spec.area,
            source.coverage_bbox,
            detailed.timestamp,
            update_window=dates,
            temporal_supported=dates is not None
            or not (request.temporal_start or request.temporal_end or source.temporal_coverage),
            source_consistent=snapshot.source_id == request.source_id
            and snapshot.digest == request.snapshot_digest
            and source.connector == request.connector_id
            and check_usage(source, artifact.provenance.usage).allowed,
        )
        if (
            detailed != expected_qa
            or not detailed.passed
            or detailed.timestamp != datetime.fromisoformat(artifact.acquired_at)
        ):
            raise AcquisitionError(
                "qa_evidence_mismatch", "structured QA evidence does not match artifact"
            )
        parameters: dict[str, Any] = {
            "request": request.model_dump(mode="json"),
            "usage": artifact.provenance.usage.model_dump(mode="json"),
        }
        inspection = evidence.processing_parameters.get("inspection")
        if inspection is not None:
            summary = summarize_validated_geojson(artifact.data)
            if not isinstance(inspection, dict) or inspection.get("engine") not in (
                "python",
                "rust",
            ):
                raise AcquisitionError(
                    "provenance_evidence_mismatch", "invalid inspection evidence"
                )
            parameters["inspection"] = {
                "engine": inspection["engine"],
                "feature_count": summary.feature_count,
                "position_count": summary.position_count,
                "bounds": list(summary.bounds) if summary.bounds is not None else None,
            }
        input_checksum: str | None = (
            expected_digest(source) if artifact.connector_id == "local-geojson" else None
        )
        if normalize_antimeridian:
            try:
                encoded = evidence.processing_parameters.get("captured_input_base64")
                if not isinstance(encoded, str) or len(encoded) > 4 * (
                    (request.max_bytes + 2) // 3
                ):
                    raise ValueError("invalid captured input size")
                raw = base64.b64decode(encoded, validate=True)
                if (
                    len(raw) > request.max_bytes
                    or hashlib.sha256(raw).hexdigest() != input_checksum
                ):
                    raise ValueError("captured input digest mismatch")
                normalize = _ANTIMERIDIAN_MODES[local_mode][1]
                parsed, normalization = normalize(parse_geojson(raw))
                if _bytes(parsed) != _bytes(artifact.data):
                    raise ValueError("normalized output mismatch")
                parameters["captured_input_base64"] = base64.b64encode(raw).decode("ascii")
                parameters["antimeridian_normalization"] = normalization
            except (ValueError, TypeError, KeyError, binascii.Error, GEOSException) as exc:
                raise AcquisitionError(
                    "provenance_evidence_mismatch", "invalid antimeridian source evidence"
                ) from exc
        if artifact.connector_id == "usgs-earthquake-feed":
            retrieval = evidence.processing_parameters.get("retrieval")
            if not isinstance(retrieval, dict) or set(retrieval) != {"url", "retrieved_at"}:
                raise AcquisitionError("provenance_evidence_mismatch", "missing retrieval evidence")
            try:
                validate_feed_url(source.location)
                validate_feed_url(retrieval["url"])
                retrieved_at = datetime.fromisoformat(retrieval["retrieved_at"])
                acquired_at = datetime.fromisoformat(artifact.acquired_at)
                if retrieved_at.tzinfo is None or retrieved_at > acquired_at:
                    raise ValueError("invalid retrieval time")
            except (TypeError, ValueError, KeyError) as exc:
                raise AcquisitionError(
                    "provenance_evidence_mismatch", "invalid retrieval evidence"
                ) from exc
            parameters["retrieval"] = retrieval
            try:
                mode = snapshot_mode(source)
                if mode == "capture":
                    encoded = evidence.processing_parameters.get("captured_input_base64")
                    if not isinstance(encoded, str) or len(encoded) > 4 * (
                        (request.max_bytes + 2) // 3
                    ):
                        raise ValueError("invalid captured input size")
                    raw = base64.b64decode(encoded, validate=True)
                    if len(raw) > request.max_bytes:
                        raise ValueError("captured input exceeds limit")
                    parsed = parse_geojson(raw)
                    if select_aoi:
                        parsed, selection = _select_usgs_aoi(parsed, spec.area)
                        parameters["aoi_selection"] = selection
                    if _bytes(parsed) != _bytes(artifact.data):
                        raise ValueError("captured input does not match artifact")
                    input_checksum = hashlib.sha256(raw).hexdigest()
                    parameters["captured_input_base64"] = base64.b64encode(raw).decode("ascii")
                else:
                    input_checksum = expected_digest(source)
            except (ValueError, TypeError, binascii.Error) as exc:
                raise AcquisitionError(
                    "provenance_evidence_mismatch", "invalid captured source evidence"
                ) from exc
        if artifact.connector_id in overture_acquisition.CONNECTORS:
            try:
                if spec.source_ids and source.source_id not in spec.source_ids:
                    raise ValueError("source not selected")
                encoded = evidence.processing_parameters["captured_input_base64"]
                if not isinstance(encoded, str) or len(encoded) > 4 * (
                    (request.max_bytes + 2) // 3
                ):
                    raise ValueError("invalid capture size")
                raw = base64.b64decode(encoded, validate=True)
                if len(raw) > request.max_bytes:
                    raise ValueError("capture exceeds limit")
                stamp = evidence.processing_parameters["retrieval"]["retrieved_at"]
                timestamp = datetime.fromisoformat(stamp)
                if timestamp.tzinfo is None or timestamp > datetime.fromisoformat(
                    artifact.acquired_at
                ):
                    raise ValueError("invalid retrieval time")
                replayed, details = overture_acquisition.replay(
                    source, artifact.provenance.usage, spec.area, raw, stamp, request
                )
                if _bytes(replayed) != _bytes(artifact.data):
                    raise ValueError("capture mismatch")
                input_checksum = hashlib.sha256(raw).hexdigest()
                parameters["retrieval"] = details
                parameters["captured_input_base64"] = base64.b64encode(raw).decode("ascii")
            except (KeyError, TypeError, ValueError, binascii.Error, GEOSException) as exc:
                raise AcquisitionError(
                    "provenance_evidence_mismatch", "Invalid Overture capture"
                ) from exc
        expected_evidence = ProvenanceEvidence(
            project_id=spec.project_id,
            project_spec_digest=hashlib.sha256(_bytes(spec.model_dump(mode="json"))).hexdigest(),
            artifact_id=artifact.artifact_id,
            operation_id=artifact.operation_id,
            request_id=request.request_id,
            source_id=snapshot.source_id,
            snapshot_digest=snapshot.digest,
            source_metadata=source.model_dump(mode="json"),
            licence=source.licence.model_dump(mode="json"),
            policy=check_usage(source, artifact.provenance.usage).model_dump(mode="json"),
            connector=f"{artifact.connector_id}/{artifact.connector_version}",
            acquired_at=artifact.acquired_at,
            input_checksum=input_checksum,
            output_checksum=artifact.checksum,
            source_crs=source.crs,
            output_crs=artifact.crs,
            transformations=transformations,
            processing_parameters=parameters,
            qa_version=detailed.version,
            qa_digest=hashlib.sha256(_bytes(detailed.model_dump(mode="json"))).hexdigest(),
        )
        if evidence != expected_evidence:
            raise AcquisitionError(
                "provenance_evidence_mismatch", "structured provenance does not match artifact"
            )
    if require_validated and artifact.qa.status != "validated":
        raise ValueError("artifact is not validated")
    return artifact


def inspect_operation(project: Path, operation_id: str) -> Operation:
    """Read and validate an operation record without initiating recovery."""
    with destination_locks([operation_path(project, operation_id)]):
        _require_recovered_publication(project)
        return load_operation(project, operation_id, open_project(project).project_id)


def list_operations(project: Path) -> list[Operation]:
    _require_recovered_publication(project)
    open_project(project)
    root = project_path(project, "metadata", "acquisition-operations")
    if not root.exists():
        return []
    return [inspect_operation(project, path.stem) for path in sorted(root.glob("operation_*.json"))]


def recover_acquisition_publication(project: Path) -> list[Operation]:
    """Resolve pending journal transactions before listing operation records."""
    open_project(project)
    Workspace.recover_publish_transactions(journal_dir(project))
    return list_operations(project)


def recover_operation(project: Path, operation_id: str) -> Operation:
    """Recover publication and verify its artifact, preserving ambiguous evidence."""
    spec = open_project(project)
    with destination_locks([operation_path(project, operation_id)]):
        Workspace.recover_publish_transactions(journal_dir(project))
        operation = load_operation(project, operation_id, spec.project_id)
        if operation.state in {"validated", "rejected", "abandoned"}:
            if operation.state != "abandoned":
                artifact = _read_artifact(project, operation.artifact_id, require_validated=False)
                _check_operation_artifact(project, artifact, operation)
            return operation
        if operation.state != "recovery_required":
            operation.advance("recovery_required", "operation interrupted")
            save_operation(project, operation)
            _acquisition_boundary("recovery_required")
        path = project_path(project, "data", "artifacts", f"{operation.artifact_id}.json")
        if not path.exists():
            operation.advance("abandoned", "no published artifact")
            save_operation(project, operation)
            return operation
        if (
            operation.bundle_digest is None
            or hashlib.sha256(path.read_bytes()).hexdigest() != operation.bundle_digest
        ):
            raise AcquisitionError(
                "ambiguous_recovery", "artifact evidence is missing or inconsistent"
            )
        artifact = _read_artifact(project, operation.artifact_id, require_validated=False)
        if (
            artifact.operation_id != operation_id
            or artifact.provenance.request.request_id != operation.request_id
            or operation.request_digest
            != hashlib.sha256(
                _bytes(
                    {
                        "request": artifact.provenance.request.model_dump(mode="json"),
                        "usage": artifact.provenance.usage.model_dump(mode="json"),
                    }
                )
            ).hexdigest()
        ):
            raise AcquisitionError("ambiguous_recovery", "artifact operation identity mismatch")
        operation.advance(artifact.state, "artifact verified during recovery")
        save_operation(project, operation)
        return operation


def execute_offline(
    project: Path,
    request: ExecutionRequest,
    usage: UsageRequest,
    *,
    cancelled: Callable[[], bool] = lambda: False,
) -> ExecutionResult:
    return _execute(project, request, usage, cancelled=cancelled, allow_network=False)


def execute_source(
    project: Path,
    request: ExecutionRequest,
    usage: UsageRequest,
    *,
    cancelled: Callable[[], bool] = lambda: False,
) -> ExecutionResult:
    """Execute an acquisition explicitly allowing registered network connectors."""
    return _execute(project, request, usage, cancelled=cancelled, allow_network=True)


def _execute(
    project: Path,
    request: ExecutionRequest,
    usage: UsageRequest,
    *,
    cancelled: Callable[[], bool],
    allow_network: bool,
) -> ExecutionResult:
    """Return a safe structured result without exposing filesystem errors or secrets."""
    started = datetime.now(UTC).isoformat()
    error = None
    artifact = None
    try:
        acquire = acquire_source if allow_network else acquire_offline
        artifact = acquire(project, request, usage, cancelled=cancelled)
        if artifact.qa.status != "validated":
            error = ConnectorError(code="qa_rejected", message="Acquired data failed QA")
    except AcquisitionError as exc:
        error = ConnectorError(code=exc.code, message="Acquisition did not complete")
    except (OSError, ValueError):
        error = ConnectorError(code="acquisition_failed", message="Acquisition did not complete")
    return ExecutionResult(
        request_id=request.request_id,
        connector_id=request.connector_id,
        connector_version=request.connector_version,
        source_id=request.source_id,
        snapshot_digest=request.snapshot_digest,
        status="failed" if error else "succeeded",
        error=error,
        artifact_id=artifact.artifact_id if artifact else None,
        checksum=artifact.checksum if artifact else None,
        size_bytes=artifact.size_bytes if artifact else None,
        format=artifact.format if artifact else None,
        started_at=started,
        completed_at=datetime.now(UTC).isoformat(),
        warnings=artifact.qa.warnings if artifact else [],
    )
