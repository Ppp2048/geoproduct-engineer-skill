"""Offline acquisition with source policy, core QA, and immutable artifact bundles."""

import hashlib
import json
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import Field
from shapely.geometry import shape

from geoproduct.connector_contract import (
    Connector,
    ConnectorError,
    ConnectorInfo,
    ConnectorQuery,
    ConnectorResult,
    ExecutionRequest,
    ExecutionResult,
)
from geoproduct.geo.coordinates import validate_geometry
from geoproduct.project import open_project
from geoproduct.project_paths import project_path
from geoproduct.schemas._base import Contract
from geoproduct.source_registry import UsageRequest, check_usage, write_new
from geoproduct.source_snapshots import read_snapshot


class AcquisitionError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class QAReport(Contract):
    version: Literal["geojson-qa/v1"] = "geojson-qa/v1"
    status: Literal["validated", "rejected"]
    errors: list[str]
    warnings: list[str]
    feature_count: int


class Provenance(Contract):
    schema_version: Literal["geoproduct-provenance/v1"] = "geoproduct-provenance/v1"
    artifact_id: str
    project_id: str
    source_id: str
    snapshot_digest: str
    licence: dict[str, Any]
    policy: dict[str, Any]
    connector: Literal["offline-fixture/1"] = "offline-fixture/1"
    checksum: str
    acquired_at: str
    qa: QAReport
    transformations: list[str] = Field(default_factory=list)
    request: ExecutionRequest
    usage: UsageRequest


class Artifact(Contract):
    schema_version: Literal["geoproduct-artifact/v1"] = "geoproduct-artifact/v1"
    artifact_id: str = Field(pattern=r"^artifact_[0-9a-f]{32}$")
    project_id: str
    source_id: str
    snapshot_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    connector_id: Literal["offline-fixture"] = "offline-fixture"
    connector_version: Literal["1"] = "1"
    acquired_at: str
    checksum: str = Field(pattern=r"^[0-9a-f]{64}$")
    format: Literal["geojson"] = "geojson"
    crs: Literal["EPSG:4326"] = "EPSG:4326"
    size_bytes: int = Field(ge=0)
    data: dict[str, Any]
    qa: QAReport
    provenance: Provenance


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
        return {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "id": "synthetic-1",
                    "properties": {"synthetic": True},
                    "geometry": {
                        "type": "Point",
                        "coordinates": [(west + east) / 2, (south + north) / 2],
                    },
                }
            ],
        }


def _bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def validate_geojson(data: Any, crs: str | None) -> QAReport:
    errors: list[str] = []
    warnings: list[str] = []
    if crs != "EPSG:4326":
        errors.append("CRS must be explicitly EPSG:4326; other CRSs are not assessed")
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
            validate_geometry(geom)
            geometry = shape(geom)
            if geometry.is_empty or not geometry.is_valid:
                raise ValueError("empty or invalid geometry")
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
    )


def acquire_offline(
    project: Path,
    request: ExecutionRequest,
    usage: UsageRequest,
    *,
    cancelled: Callable[[], bool] = lambda: False,
) -> Artifact:
    """Run the built-in fixed-cost fixture connector; no third-party code is loaded."""
    start = time.monotonic()
    spec = open_project(project)
    if spec.project_id != request.project_id:
        raise AcquisitionError("project_mismatch", "request project does not match")
    snapshot = read_snapshot(project, request.source_id, request.snapshot_digest)
    decision = check_usage(snapshot.source, usage)
    if not decision.allowed:
        raise AcquisitionError("policy_rejected", "; ".join(decision.reasons))
    if snapshot.source.connector != "offline-fixture":
        raise AcquisitionError("unsupported_connector", "source requires a different connector")
    if snapshot.source.temporal_coverage is not None:
        raise AcquisitionError(
            "temporal_review_required", "source temporal conditions require review"
        )
    connector = OfflineFixtureConnector()
    if snapshot.source.category not in connector.info.categories:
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
    west, south, east, north = spec.area.bbox
    cw, cs, ce, cn = coverage.bbox
    if west < cw or south < cs or east > ce or north > cn:
        raise AcquisitionError("outside_coverage", "project area exceeds declared source coverage")
    if request.temporal_start or request.temporal_end:
        if (
            not request.temporal_start
            or not request.temporal_end
            or request.temporal_start > request.temporal_end
        ):
            raise AcquisitionError("invalid_temporal_range", "provide an ordered temporal range")
        raise AcquisitionError(
            "unsupported_temporal_query", "fixture does not support temporal queries"
        )
    if spec.crs != "EPSG:4326":
        raise AcquisitionError("unsupported_crs", "fixture requires EPSG:4326")

    def check() -> None:
        if cancelled():
            raise AcquisitionError("cancelled", "acquisition was cancelled")
        if time.monotonic() - start >= request.deadline_seconds:
            raise AcquisitionError("timeout", "acquisition deadline elapsed")

    check()
    data = connector.execute(spec.area.bbox)
    content = _bytes(data)
    if len(content) > request.max_bytes:
        raise AcquisitionError("output_too_large", "fixture exceeds output limit")
    qa = validate_geojson(data, spec.crs)
    check()
    checksum = hashlib.sha256(content).hexdigest()
    stamp = datetime.now(UTC).isoformat()
    artifact_id = f"artifact_{uuid4().hex}"
    artifact = Artifact(
        artifact_id=artifact_id,
        project_id=spec.project_id,
        source_id=snapshot.source_id,
        snapshot_digest=snapshot.digest,
        acquired_at=stamp,
        checksum=checksum,
        size_bytes=len(content),
        data=data,
        qa=qa,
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
            request=request,
            usage=usage,
        ),
    )
    check()
    write_new(
        project_path(project, "data", "artifacts", f"{artifact.artifact_id}.json"),
        _bytes(artifact.model_dump(mode="json")),
    )
    return artifact


def read_artifact(project: Path, artifact_id: str, *, require_validated: bool = True) -> Artifact:
    if not re.fullmatch(r"artifact_[0-9a-f]{32}", artifact_id):
        raise ValueError("invalid artifact identifier")
    spec = open_project(project)
    artifact = Artifact.model_validate_json(
        project_path(project, "data", "artifacts", f"{artifact_id}.json").read_bytes()
    )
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
        or artifact.provenance.qa != artifact.qa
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
    if require_validated and artifact.qa.status != "validated":
        raise ValueError("artifact is not validated")
    return artifact


def execute_offline(
    project: Path,
    request: ExecutionRequest,
    usage: UsageRequest,
    *,
    cancelled: Callable[[], bool] = lambda: False,
) -> ExecutionResult:
    """Return a safe structured result without exposing filesystem errors or secrets."""
    started = datetime.now(UTC).isoformat()
    error = None
    artifact = None
    try:
        artifact = acquire_offline(project, request, usage, cancelled=cancelled)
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
