"""Non-destructive, journaled representations of verified legacy artifacts."""

import base64
import binascii
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from geoproduct.acquisition import (
    AcquisitionError,
    Artifact,
    ArtifactCompatibilityError,
    read_artifact,
)
from geoproduct.acquisition_lifecycle import journal_dir
from geoproduct.acquisition_qa import DetailedQA, assess
from geoproduct.project import open_project
from geoproduct.project_paths import project_path
from geoproduct.publish_lock import destination_locks
from geoproduct.schemas._base import Contract
from geoproduct.source_registry import check_usage
from geoproduct.source_snapshots import read_snapshot
from geoproduct.workspace import Workspace


class MigratedArtifact(Contract):
    version: Literal["geoproduct-migrated-artifact/v1"] = "geoproduct-migrated-artifact/v1"
    status: Literal["migrated"] = "migrated"
    source_artifact_id: str = Field(pattern=r"^artifact_[0-9a-f]{32}$")
    source_version: Literal["geoproduct-artifact/v1", "geoproduct-artifact/v2"]
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    original_base64: str
    assessed_at: datetime
    qa: DetailedQA


def _verified_original(project: Path, artifact_id: str) -> Artifact:
    try:
        return read_artifact(project, artifact_id)
    except (AcquisitionError, ArtifactCompatibilityError):
        raise
    except ValueError as exc:
        raise ArtifactCompatibilityError(
            "migration_source_invalid", f"original artifact failed validation: {exc}"
        ) from exc


def _migration_path(project: Path, digest: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("invalid migration digest")
    return project_path(project, "data", "artifact-migrations", f"{digest}.json")


def _assess_original(project: Path, artifact_id: str, timestamp: datetime) -> DetailedQA:
    artifact = _verified_original(project, artifact_id)
    spec = open_project(project)
    snapshot = read_snapshot(project, artifact.source_id, artifact.snapshot_digest)
    if spec.area is None or snapshot.source.coverage_bbox is None:
        raise ArtifactCompatibilityError(
            "insufficient_legacy_evidence", "area or source coverage is unavailable"
        )
    request = artifact.provenance.request
    report = assess(
        artifact.data,
        artifact.crs,
        spec.area,
        snapshot.source.coverage_bbox,
        timestamp,
        temporal_supported=not (
            request.temporal_start or request.temporal_end or snapshot.source.temporal_coverage
        ),
        source_consistent=snapshot.source_id == request.source_id
        and snapshot.digest == request.snapshot_digest
        and snapshot.source.connector == request.connector_id
        and check_usage(snapshot.source, artifact.provenance.usage).allowed,
    )
    if not report.passed:
        raise ArtifactCompatibilityError("migration_qa_failed", "legacy artifact fails current QA")
    return report


def read_migration(project: Path, digest: str) -> MigratedArtifact:
    target = _migration_path(project, digest)
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ArtifactCompatibilityError(
            "migration_corrupt", "migration representation is malformed"
        ) from exc
    if (
        not isinstance(payload, dict)
        or payload.get("version") != "geoproduct-migrated-artifact/v1"
        or not set(MigratedArtifact.model_fields) <= set(payload)
    ):
        raise ArtifactCompatibilityError(
            "migration_corrupt", "migration representation is incomplete or unsupported"
        )
    try:
        result = MigratedArtifact.model_validate(payload)
    except ValidationError as exc:
        raise ArtifactCompatibilityError(
            "migration_corrupt", "migration representation is malformed"
        ) from exc
    try:
        original = base64.b64decode(result.original_base64, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ArtifactCompatibilityError("migration_corrupt", "invalid preserved original") from exc
    source = project_path(project, "data", "artifacts", f"{result.source_artifact_id}.json")
    if (
        hashlib.sha256(original).hexdigest() != digest
        or result.source_sha256 != digest
        or source.read_bytes() != original
    ):
        raise ArtifactCompatibilityError(
            "migration_source_mismatch", "original artifact changed or digest mismatched"
        )
    artifact = _verified_original(project, result.source_artifact_id)
    if artifact.schema_version != result.source_version or result.qa != _assess_original(
        project, result.source_artifact_id, result.assessed_at
    ):
        raise ArtifactCompatibilityError(
            "migration_evidence_mismatch", "migration evidence does not match original"
        )
    return result


def migrate_artifact(project: Path, artifact_id: str) -> MigratedArtifact:
    """Reassess a verified v1/v2 artifact without overwriting it or inventing history."""
    open_project(project)
    Workspace.recover_publish_transactions(journal_dir(project))
    artifact = _verified_original(project, artifact_id)
    if artifact.schema_version not in {"geoproduct-artifact/v1", "geoproduct-artifact/v2"}:
        raise ArtifactCompatibilityError(
            "migration_not_applicable", "only legacy v1/v2 artifacts can be migrated"
        )
    source = project_path(project, "data", "artifacts", f"{artifact_id}.json")
    raw = source.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    target = _migration_path(project, digest)
    target.parent.mkdir(parents=True, exist_ok=True)
    with destination_locks([target]):
        Workspace.recover_publish_transactions(journal_dir(project))
        if target.exists():
            return read_migration(project, digest)
        now = datetime.now(UTC)
        report = _assess_original(project, artifact_id, now)
        if source.read_bytes() != raw:
            raise ArtifactCompatibilityError(
                "migration_source_mismatch", "original artifact changed during migration"
            )
        result = MigratedArtifact(
            source_artifact_id=artifact_id,
            source_version=artifact.schema_version,
            source_sha256=digest,
            original_base64=base64.b64encode(raw).decode("ascii"),
            assessed_at=now,
            qa=report,
        )
        content = json.dumps(
            result.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        ).encode()
        Workspace.publish_files(journal_dir(project), {target: content})
        return read_migration(project, digest)
