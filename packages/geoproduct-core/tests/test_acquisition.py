"""Offline acquisition and integrity regression tests."""

import hashlib
import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from geoproduct.acquisition import (
    AcquisitionError,
    ArtifactCompatibilityError,
    Lifecycle,
    acquire_offline,
    execute_offline,
    inspect_operation,
    list_operations,
    read_artifact,
    recover_acquisition_publication,
    recover_operation,
    validate_geojson,
    web_mercator_to_wgs84,
)
from geoproduct.acquisition_lifecycle import OperationRecordError
from geoproduct.acquisition_qa import assess
from geoproduct.artifact_migration import migrate_artifact, read_migration
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.project import AreaOfInterest, create_project
from geoproduct.source_registry import SourceRegistry, UsageRequest
from geoproduct.source_snapshots import read_snapshot, snapshot_source

from .test_project import complete
from .test_source_registry import example


def setup_project(tmp_path: Path) -> tuple[Path, SourceRegistry, ExecutionRequest]:
    spec = complete()
    spec.source_ids = ["example"]
    folder = create_project(tmp_path / "projects", spec)
    registry = SourceRegistry(tmp_path / "registry")
    source = example()
    source.connector = "offline-fixture"
    source.category = "synthetic"
    source.coverage_bbox = spec.area
    registry.register(source)
    snapshot = snapshot_source(folder, registry, "example")
    request = ExecutionRequest(
        project_id=spec.project_id,
        source_id="example",
        snapshot_digest=snapshot.digest,
        deadline_seconds=5,
    )
    return folder, registry, request


def legacy_artifact(project: Path, request: ExecutionRequest) -> Path:
    current = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    current_path = project / "data" / "artifacts" / f"{current.artifact_id}.json"
    data = json.loads(current_path.read_text())
    identifier = f"artifact_{uuid4().hex}"
    data["artifact_id"] = identifier
    data["provenance"]["artifact_id"] = identifier
    data["schema_version"] = "geoproduct-artifact/v1"
    data.pop("operation_id", None)
    data.pop("qa_evidence", None)
    data.pop("provenance_evidence", None)
    result = current_path.with_name(f"{identifier}.json")
    result.write_text(json.dumps(data), encoding="utf-8")
    return result


def test_detailed_qa_records_failures_and_warnings() -> None:
    area = AreaOfInterest(bbox=(0, 0, 2, 2))
    data = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": "a",
                "properties": {},
                "geometry": {"type": "Point", "coordinates": [1, 1]},
            },
            {
                "type": "Feature",
                "id": "b",
                "properties": {},
                "geometry": {"type": "Point", "coordinates": [1, 1]},
            },
            {
                "type": "Feature",
                "id": "c",
                "properties": {},
                "geometry": {"type": "Point", "coordinates": [3, 1]},
            },
        ],
    }
    report = assess(
        data,
        "EPSG:4326",
        area,
        area,
        datetime.now(UTC),
        temporal_supported=False,
        source_consistent=True,
    )
    checks = {check.check_id: check for check in report.checks}
    assert not report.passed
    assert checks["geometry.duplicate"].outcome == "warning"
    assert checks["geometry.duplicate"].feature_ids == ["b"]
    assert checks["area.bounds"].outcome == "fail"
    assert checks["area.bounds"].feature_ids == ["c"]
    assert checks["temporal.constraints"].outcome == "fail"
    assert all(check.timestamp == report.timestamp for check in report.checks)


@pytest.mark.parametrize(
    "field", ["missing_check", "provenance", "missing_evidence", "missing_version"]
)
def test_v3_evidence_tampering_rejected(tmp_path: Path, field: str) -> None:
    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert artifact.qa_evidence is not None
    assert {check.check_id for check in artifact.qa_evidence.checks} >= {
        "geojson.collection",
        "geometry.valid",
        "feature.ids",
        "source.coverage",
        "temporal.constraints",
        "source.provenance",
    }
    target = project / "data" / "artifacts" / f"{artifact.artifact_id}.json"
    payload = json.loads(target.read_text())
    if field == "missing_check":
        payload["qa_evidence"]["checks"].pop()
    elif field == "provenance":
        payload["provenance_evidence"]["output_crs"] = "EPSG:3857"
    elif field == "missing_version":
        del payload["provenance_evidence"]["version"]
    else:
        payload.pop("qa_evidence")
    target.write_text(json.dumps(payload))
    # Rebind the outer bundle digest to exercise the inner evidence checks.
    operation = project / "metadata" / "acquisition-operations" / f"{artifact.operation_id}.json"
    record = json.loads(operation.read_text())
    record["bundle_digest"] = hashlib.sha256(target.read_bytes()).hexdigest()
    operation.write_text(json.dumps(record))
    with pytest.raises(AcquisitionError) as exc:
        read_artifact(project, artifact.artifact_id)
    assert exc.value.code in {
        "qa_evidence_mismatch",
        "provenance_evidence_mismatch",
        "missing_artifact_evidence",
    }


def test_migration_preserves_original_and_is_repeatable(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    legacy = legacy_artifact(project, request)
    original = legacy.read_bytes()
    result = migrate_artifact(project, legacy.stem)
    assert result.status == "migrated"
    assert result.source_version == "geoproduct-artifact/v1"
    assert legacy.read_bytes() == original
    assert migrate_artifact(project, legacy.stem) == result
    assert read_migration(project, result.source_sha256) == result
    legacy.write_bytes(original + b" ")
    with pytest.raises(ArtifactCompatibilityError, match="changed or digest"):
        read_migration(project, result.source_sha256)


def test_migration_cli_reports_representation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from geoproduct.cli import main

    project, _, request = setup_project(tmp_path)
    legacy = legacy_artifact(project, request)
    args = ["--workspace", str(project.parent.parent)]
    assert main([*args, "artifact", project.name, legacy.stem]) == 0
    before = json.loads(capsys.readouterr().out)
    assert before["compatibility_status"] == "legacy_supported"
    assert before["migration_status"] == "not_migrated"
    assert main([*args, "artifact-migrate", project.name, legacy.stem]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "migrated"
    assert main([*args, "artifact-migration", project.name, output["source_sha256"]]) == 0
    assert json.loads(capsys.readouterr().out) == output
    assert main([*args, "artifact", project.name, legacy.stem]) == 0
    assert json.loads(capsys.readouterr().out)["migration_status"] == "migrated"


def test_migrate_v2_and_reject_changed_migration(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    path = project / "data" / "artifacts" / f"{artifact.artifact_id}.json"
    data = json.loads(path.read_text())
    data["schema_version"] = "geoproduct-artifact/v2"
    data.pop("qa_evidence")
    data.pop("provenance_evidence")
    path.write_text(json.dumps(data))
    record_path = project / "metadata" / "acquisition-operations" / f"{artifact.operation_id}.json"
    record = json.loads(record_path.read_text())
    record["bundle_digest"] = hashlib.sha256(path.read_bytes()).hexdigest()
    record_path.write_text(json.dumps(record))
    original = path.read_bytes()
    result = migrate_artifact(project, artifact.artifact_id)
    assert result.source_version == "geoproduct-artifact/v2"
    assert path.read_bytes() == original
    migration = project / "data" / "artifact-migrations" / f"{result.source_sha256}.json"
    altered = json.loads(migration.read_text())
    altered["qa"]["checks"].pop()
    migration.write_text(json.dumps(altered))
    with pytest.raises(ArtifactCompatibilityError, match="migration evidence"):
        read_migration(project, result.source_sha256)
    assert path.read_bytes() == original


def test_migration_rejects_insufficient_and_corrupt_original(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    legacy = legacy_artifact(project, request)
    payload = json.loads(legacy.read_text())
    del payload["provenance"]["project_spec_digest"]
    legacy.write_text(json.dumps(payload))
    before = legacy.read_bytes()
    with pytest.raises(ArtifactCompatibilityError) as exc:
        migrate_artifact(project, legacy.stem)
    assert exc.value.code == "insufficient_legacy_evidence"
    assert legacy.read_bytes() == before
    payload["provenance"]["project_spec_digest"] = "0" * 64
    payload["data"]["features"][0]["geometry"]["coordinates"] = [0, 0]
    legacy.write_text(json.dumps(payload))
    before = legacy.read_bytes()
    with pytest.raises(ValueError, match="checksum"):
        migrate_artifact(project, legacy.stem)
    assert legacy.read_bytes() == before


def test_interrupted_migration_recovers_without_changing_original(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    legacy = legacy_artifact(project, request)
    original = legacy.read_bytes()
    marker = tmp_path / "migration.marker"
    config = tmp_path / "migration.json"
    config.write_text(
        json.dumps(
            {
                "phase": "migration_installed",
                "project": str(project),
                "artifact_id": legacy.stem,
                "marker": str(marker),
            }
        )
    )
    child = subprocess.Popen(
        [sys.executable, str(Path(__file__).with_name("acquisition_crash_probe.py")), str(config)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 30
        while not marker.exists() and time.monotonic() < deadline:
            if child.poll() is not None:
                pytest.fail(f"migration exited: {child.communicate()}")
            time.sleep(0.02)
        assert marker.exists()
    finally:
        child.kill()
        child.communicate(timeout=10)
    assert legacy.read_bytes() == original
    recover_acquisition_publication(project)
    result = migrate_artifact(project, legacy.stem)
    assert result == migrate_artifact(project, legacy.stem)
    assert legacy.read_bytes() == original


@pytest.mark.parametrize(
    "phase",
    [
        "requested",
        "acquiring",
        "prepared",
        "artifact_staging",
        "installed",
        "published",
        "lifecycle_install",
        "lifecycle_final_install",
    ],
)
def test_crash_recovery_preserves_existing_artifact(tmp_path: Path, phase: str) -> None:
    project, _, request = setup_project(tmp_path)
    existing = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    request = request.model_copy(update={"request_id": f"request_{uuid4().hex}"})
    existing_path = project / "data" / "artifacts" / f"{existing.artifact_id}.json"
    original = existing_path.read_bytes()
    marker = tmp_path / "marker"
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "phase": phase,
                "marker": str(marker),
                "project": str(project),
                "request": request.model_dump(mode="json"),
            }
        )
    )
    child = subprocess.Popen(
        [sys.executable, str(Path(__file__).with_name("acquisition_crash_probe.py")), str(config)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 30
        while not marker.exists() and time.monotonic() < deadline:
            if child.poll() is not None:
                pytest.fail(f"probe exited: {child.communicate()}")
            time.sleep(0.02)
        assert marker.exists(), "probe did not reach interruption boundary"
    finally:
        child.kill()
        child.communicate(timeout=10)
    if phase == "lifecycle_final_install":
        record_paths = list(
            (project / "metadata" / "acquisition-operations").glob("operation_*.json")
        )
        raw = [json.loads(path.read_text()) for path in record_paths]
        interrupted = next(item for item in raw if item["artifact_id"] != existing.artifact_id)
        with pytest.raises(AcquisitionError, match="publication requires recovery"):
            read_artifact(project, interrupted["artifact_id"])
    operations = [
        op
        for op in recover_acquisition_publication(project)
        if op.artifact_id != existing.artifact_id
    ]
    assert len(operations) == 1
    if phase == "prepared":
        marker.unlink()
        config.write_text(
            json.dumps(
                {
                    "phase": "recovery_required",
                    "marker": str(marker),
                    "project": str(project),
                    "operation_id": operations[0].operation_id,
                }
            )
        )
        child = subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).with_name("acquisition_crash_probe.py")),
                str(config),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            deadline = time.monotonic() + 30
            while not marker.exists() and time.monotonic() < deadline:
                if child.poll() is not None:
                    pytest.fail(f"recovery probe exited: {child.communicate()}")
                time.sleep(0.02)
            assert marker.exists(), "recovery did not reach interruption boundary"
        finally:
            child.kill()
            child.communicate(timeout=10)
        assert inspect_operation(project, operations[0].operation_id).state == "recovery_required"
        script = (
            "from pathlib import Path; import sys; "
            "from geoproduct.acquisition import recover_operation; "
            "print(recover_operation(Path(sys.argv[1]), sys.argv[2]).state)"
        )
        competitors = [
            subprocess.Popen(
                [sys.executable, "-c", script, str(project), operations[0].operation_id],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for _ in range(2)
        ]
        for competitor in competitors:
            output, errors = competitor.communicate(timeout=30)
            assert competitor.returncode == 0, errors
            assert output.strip() == "abandoned"
    operation = recover_operation(project, operations[0].operation_id)
    assert operation.state == (
        "validated"
        if phase in {"installed", "published", "lifecycle_final_install"}
        else "abandoned"
    )
    assert inspect_operation(project, operation.operation_id) == operation
    assert recover_operation(project, operation.operation_id) == operation
    assert existing_path.read_bytes() == original
    assert read_artifact(project, existing.artifact_id) == existing
    if operation.state == "validated":
        assert read_artifact(project, operation.artifact_id).operation_id == operation.operation_id
    else:
        assert not (project / "data" / "artifacts" / f"{operation.artifact_id}.json").exists()


def test_corrupt_record_fails_closed_and_preserves_artifact(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert artifact.operation_id is not None
    record = project / "metadata" / "acquisition-operations" / f"{artifact.operation_id}.json"
    target = project / "data" / "artifacts" / f"{artifact.artifact_id}.json"
    before = target.read_bytes()
    record.write_text('{"version":', encoding="utf-8")
    corrupt = record.read_bytes()
    with pytest.raises(OperationRecordError, match="Expecting value"):
        recover_operation(project, artifact.operation_id)
    assert record.read_bytes() == corrupt
    assert target.read_bytes() == before


def test_cli_reports_corrupt_operation_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from geoproduct.cli import main

    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert artifact.operation_id is not None
    record = project / "metadata" / "acquisition-operations" / f"{artifact.operation_id}.json"
    record.write_text('{"version":', encoding="utf-8")
    assert (
        main(
            [
                "--json",
                "--workspace",
                str(project.parent.parent),
                "acquisition-operation",
                project.name,
                artifact.operation_id,
            ]
        )
        != 0
    )
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "invalid_operation_record"


def test_incomplete_operation_record_is_rejected(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert artifact.operation_id is not None
    record = project / "metadata" / "acquisition-operations" / f"{artifact.operation_id}.json"
    target = project / "data" / "artifacts" / f"{artifact.artifact_id}.json"
    original = target.read_bytes()
    payload = json.loads(record.read_text())
    payload["bundle_digest"] = None
    record.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="missing its bundle digest"):
        recover_operation(project, artifact.operation_id)
    assert target.read_bytes() == original


def test_duplicate_request_is_idempotent_and_conflicts_fail(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    usage = UsageRequest(attribution_provided=True)
    artifact = acquire_offline(project, request, usage)
    assert acquire_offline(project, request, usage) == artifact
    changed = request.model_copy(update={"max_bytes": 1})
    with pytest.raises(AcquisitionError, match="different completed request") as error:
        acquire_offline(project, changed, usage)
    assert error.value.code == "request_conflict"
    assert len(list_operations(project)) == 1


@pytest.mark.parametrize("conflicting", [False, True])
def test_same_request_independent_processes(tmp_path: Path, conflicting: bool) -> None:
    project, _, request = setup_project(tmp_path)
    probe = Path(__file__).with_name("acquisition_crash_probe.py")
    marker = tmp_path / "first.marker"
    first_config = tmp_path / "first.json"
    first_config.write_text(
        json.dumps(
            {
                "project": str(project),
                "request": request.model_dump(mode="json"),
                "phase": "acquiring",
                "marker": str(marker),
                "release": True,
            }
        )
    )
    first = subprocess.Popen(
        [sys.executable, str(probe), str(first_config)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    second = None
    try:
        deadline = time.monotonic() + 30
        while not marker.exists() and time.monotonic() < deadline:
            if first.poll() is not None:
                pytest.fail(f"first process exited: {first.communicate()}")
            time.sleep(0.02)
        assert marker.exists()
        second_request = request.model_copy(update={"max_bytes": 99999}) if conflicting else request
        second_config = tmp_path / "second.json"
        second_config.write_text(
            json.dumps(
                {
                    "project": str(project),
                    "request": second_request.model_dump(mode="json"),
                    "phase": "none",
                    "marker": str(tmp_path / "unused"),
                    "started": str(tmp_path / "second.started"),
                }
            )
        )
        second = subprocess.Popen(
            [sys.executable, str(probe), str(second_config)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 30
        while not (tmp_path / "second.started").exists() and time.monotonic() < deadline:
            if second.poll() is not None:
                pytest.fail(f"second process exited: {second.communicate()}")
            time.sleep(0.02)
        assert (tmp_path / "second.started").exists()
        assert first.stdin is not None
        first.stdin.write("continue\n")
        first.stdin.flush()
        output, errors = first.communicate(timeout=30)
        assert first.returncode == 0, errors
        other_output, other_errors = second.communicate(timeout=30)
        if conflicting:
            assert second.returncode != 0
            assert "different completed request" in other_errors
        else:
            assert second.returncode == 0, other_errors
            assert json.loads(output)["artifact_id"] == json.loads(other_output)["artifact_id"]
        assert len(list_operations(project)) == 1
    finally:
        for child in (first, second):
            if child is not None and child.poll() is None:
                child.kill()
                child.communicate(timeout=10)


@pytest.mark.parametrize("conflicting", [False, True])
def test_interrupted_competing_acquisition_can_be_retried(
    tmp_path: Path, conflicting: bool
) -> None:
    project, _, request = setup_project(tmp_path)
    usage = UsageRequest(attribution_provided=True)
    previous = acquire_offline(project, request, usage)
    previous_path = project / "data" / "artifacts" / f"{previous.artifact_id}.json"
    original = previous_path.read_bytes()
    request = request.model_copy(update={"request_id": f"request_{uuid4().hex}"})
    probe = Path(__file__).with_name("acquisition_crash_probe.py")
    marker, started = tmp_path / "first.marker", tmp_path / "second.started"
    first_config, second_config = tmp_path / "first.json", tmp_path / "second.json"
    first_config.write_text(
        json.dumps(
            {
                "project": str(project),
                "request": request.model_dump(mode="json"),
                "phase": "prepared",
                "marker": str(marker),
            }
        )
    )
    second_request = request.model_copy(update={"max_bytes": 99999}) if conflicting else request
    second_config.write_text(
        json.dumps(
            {
                "project": str(project),
                "request": second_request.model_dump(mode="json"),
                "phase": "none",
                "marker": str(tmp_path / "unused"),
                "started": str(started),
            }
        )
    )
    first = subprocess.Popen(
        [sys.executable, str(probe), str(first_config)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    second = None
    try:
        deadline = time.monotonic() + 30
        while not marker.exists() and time.monotonic() < deadline:
            if first.poll() is not None:
                pytest.fail(f"first exited: {first.communicate()}")
            time.sleep(0.02)
        assert marker.exists()
        second = subprocess.Popen(
            [sys.executable, str(probe), str(second_config)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 30
        while not started.exists() and time.monotonic() < deadline:
            if second.poll() is not None:
                pytest.fail(f"second exited: {second.communicate()}")
            time.sleep(0.02)
        assert started.exists()
        first.kill()
        first.communicate(timeout=10)
        output, errors = second.communicate(timeout=40)
        if conflicting:
            assert second.returncode != 0
            assert "different completed request or attempt" in errors
        else:
            assert second.returncode == 0, errors
            assert json.loads(output)["artifact_id"]
        recovered = acquire_offline(project, request, usage)
        assert read_artifact(project, recovered.artifact_id) == recovered
        matching = [op for op in list_operations(project) if op.request_id == request.request_id]
        assert sorted(op.state for op in matching) == ["abandoned", "validated"]
        assert previous_path.read_bytes() == original
        assert read_artifact(project, previous.artifact_id) == previous
    finally:
        for child in (first, second):
            if child is not None and child.poll() is None:
                child.kill()
                child.communicate(timeout=10)


def test_recovery_rejects_changed_artifact_without_overwriting_it(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert artifact.operation_id is not None
    path = project / "data" / "artifacts" / f"{artifact.artifact_id}.json"
    payload = json.loads(path.read_text())
    payload["data"]["features"][0]["geometry"]["coordinates"] = [0, 0]
    path.write_text(json.dumps(payload))
    changed = path.read_bytes()
    with pytest.raises(ValueError, match="checksum"):
        recover_operation(project, artifact.operation_id)
    assert path.read_bytes() == changed


def test_concurrent_process_recovery_is_idempotent(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert artifact.operation_id is not None
    script = (
        "from pathlib import Path; import sys; "
        "from geoproduct.acquisition import recover_operation; "
        "print(recover_operation(Path(sys.argv[1]), sys.argv[2]).state)"
    )
    children = [
        subprocess.Popen(
            [sys.executable, "-c", script, str(project), artifact.operation_id],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(2)
    ]
    for child in children:
        output, errors = child.communicate(timeout=30)
        assert child.returncode == 0, errors
        assert output.strip() == "validated"
    assert read_artifact(project, artifact.artifact_id) == artifact


def test_lifecycle_cli_inspection_and_recovery(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from geoproduct.cli import main

    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert artifact.operation_id is not None
    args = ["--workspace", str(project.parent.parent)]
    assert main([*args, "acquisition-operations", project.name]) == 0
    assert json.loads(capsys.readouterr().out)[0]["state"] == "validated"
    assert main([*args, "acquisition-operation", project.name, artifact.operation_id]) == 0
    assert json.loads(capsys.readouterr().out)["artifact_id"] == artifact.artifact_id
    assert main([*args, "acquisition-recover", project.name, artifact.operation_id]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "validated"


def test_acquire_reopen_and_detect_tampering(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert artifact.qa.status == "validated"
    assert read_artifact(project, artifact.artifact_id) == artifact
    path = project / "data" / "artifacts" / f"{artifact.artifact_id}.json"
    value = json.loads(path.read_text())
    value["data"]["features"][0]["geometry"]["coordinates"] = [3, 4]
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="checksum"):
        read_artifact(project, artifact.artifact_id)


@pytest.mark.parametrize("field", ["temporal_start", "area", "max_bytes"])
def test_reopen_rejects_inconsistent_request_constraints(tmp_path: Path, field: str) -> None:
    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    target = project / "data" / "artifacts" / f"{artifact.artifact_id}.json"
    payload = json.loads(target.read_text())
    recorded = payload["provenance"]["request"]
    recorded[field] = {
        "temporal_start": "2020-01-01",
        "area": {"bbox": [0, 0, 1, 1]},
        "max_bytes": 1,
    }[field]
    target.write_text(json.dumps(payload))
    before = target.read_bytes()
    with pytest.raises(ValueError, match="acquisition constraints mismatch"):
        read_artifact(project, artifact.artifact_id)
    assert target.read_bytes() == before


def test_reopen_rejects_unrecorded_transformation(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    target = project / "data" / "artifacts" / f"{artifact.artifact_id}.json"
    payload = json.loads(target.read_text())
    payload["provenance"]["transformations"] = ["fabricated"]
    target.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="acquisition constraints mismatch"):
        read_artifact(project, artifact.artifact_id)


@pytest.mark.parametrize(
    ("case", "code"),
    [("future", "unsupported_artifact_version"), ("legacy", "insufficient_legacy_evidence")],
)
def test_incompatible_artifact_is_preserved(tmp_path: Path, case: str, code: str) -> None:
    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    path = project / "data" / "artifacts" / f"{artifact.artifact_id}.json"
    payload = json.loads(path.read_text())
    if case == "future":
        payload["schema_version"] = "geoproduct-artifact/v99"
    else:
        del payload["provenance"]["project_spec_digest"]
    path.write_text(json.dumps(payload))
    before = path.read_bytes()
    with pytest.raises(ArtifactCompatibilityError) as caught:
        read_artifact(project, artifact.artifact_id)
    assert caught.value.code == code
    assert path.read_bytes() == before


def test_snapshot_refresh_and_policy_rejection(tmp_path: Path) -> None:
    project, registry, request = setup_project(tmp_path)
    old = read_snapshot(project, "example", request.snapshot_digest)
    record = registry.root / "example.json"
    data = json.loads(record.read_text())
    data["name"] = "Changed"
    record.write_text(json.dumps(data))
    new = snapshot_source(project, registry, "example")
    assert old.digest != new.digest
    assert read_snapshot(project, "example", old.digest) == old
    with pytest.raises(AcquisitionError, match="attribution"):
        acquire_offline(project, request, UsageRequest())
    assert not (project / "data" / "artifacts").exists()


def test_cancellation_and_output_bound(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    with pytest.raises(AcquisitionError, match="cancelled"):
        acquire_offline(
            project, request, UsageRequest(attribution_provided=True), cancelled=lambda: True
        )
    result = execute_offline(
        project, request, UsageRequest(attribution_provided=True), cancelled=lambda: True
    )
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code == "cancelled"
    request.request_id = f"request_{uuid4().hex}"
    request.max_bytes = 1
    with pytest.raises(AcquisitionError, match="output limit"):
        acquire_offline(project, request, UsageRequest(attribution_provided=True))


def test_missing_snapshot_and_provenance_are_rejected(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    snapshot_path = (
        project / "metadata" / "source-snapshots" / "example" / f"{request.snapshot_digest}.json"
    )
    raw = snapshot_path.read_bytes()
    snapshot_path.write_bytes(raw.replace(b"Example publisher", b"Altered publisher"))
    with pytest.raises(ValueError, match="digest mismatch"):
        acquire_offline(project, request, UsageRequest(attribution_provided=True))
    snapshot_path.write_bytes(raw)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    target = project / "data" / "artifacts" / f"{artifact.artifact_id}.json"
    bundle = json.loads(target.read_text())
    del bundle["provenance"]
    target.write_text(json.dumps(bundle))
    with pytest.raises(ValueError, match="provenance"):
        read_artifact(project, artifact.artifact_id)


def test_synthetic_connector_rejects_real_source_and_temporal_terms(tmp_path: Path) -> None:
    project, registry, request = setup_project(tmp_path)
    path = registry.root / "example.json"
    raw = json.loads(path.read_text())
    raw["category"] = "roads"
    path.write_text(json.dumps(raw))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    with pytest.raises(AcquisitionError, match="source category"):
        acquire_offline(project, request, UsageRequest(attribution_provided=True))
    raw["category"] = "synthetic"
    request.request_id = f"request_{uuid4().hex}"
    raw["temporal_coverage"] = "terms require review"
    path.write_text(json.dumps(raw))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    with pytest.raises(AcquisitionError, match="temporal conditions"):
        acquire_offline(project, request, UsageRequest(attribution_provided=True))


@pytest.mark.parametrize("field", ["coverage_start", "coverage_end"])
def test_source_temporal_dates_require_review_before_acquisition(
    tmp_path: Path, field: str
) -> None:
    project, registry, request = setup_project(tmp_path)
    path = registry.root / "example.json"
    source = json.loads(path.read_text())
    source[field] = "2020-01-01"
    path.write_text(json.dumps(source))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    result = execute_offline(project, request, UsageRequest(attribution_provided=True))
    assert result.error is not None
    assert result.error.code == "temporal_review_required"
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


@pytest.mark.parametrize("field", ["coverage_start", "coverage_end"])
def test_artifact_reopening_rejects_source_temporal_dates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    from datetime import date

    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    snapshot = read_snapshot(project, request.source_id, request.snapshot_digest)
    setattr(snapshot.source, field, date(2020, 1, 1))
    monkeypatch.setattr("geoproduct.acquisition.read_snapshot", lambda *args: snapshot)
    with pytest.raises(ValueError, match="provenance acquisition constraints mismatch"):
        read_artifact(project, artifact.artifact_id)


@pytest.mark.parametrize("point", [[77.2, 28.6], [-0.12, 51.5], [151.2, -33.9]])
def test_synthetic_cross_region_qa(point: list[float]) -> None:
    data = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": "one",
                "properties": {},
                "geometry": {"type": "Point", "coordinates": point},
            }
        ],
    }
    assert validate_geojson(data, "EPSG:4326").status == "validated"
    data["features"].append(data["features"][0])
    assert validate_geojson(data, "EPSG:4326").status == "rejected"


def test_unknown_coverage_and_provenance_policy_fail_closed(tmp_path: Path) -> None:
    project, registry, request = setup_project(tmp_path)
    path = registry.root / "example.json"
    source = json.loads(path.read_text())
    source["coverage_bbox"] = None
    path.write_text(json.dumps(source))
    unknown = snapshot_source(project, registry, "example")
    request.snapshot_digest = unknown.digest
    with pytest.raises(AcquisitionError, match="coverage is unknown"):
        acquire_offline(project, request, UsageRequest(attribution_provided=True))
    source["coverage_bbox"] = {"bbox": [10, 10, 11, 11]}
    request.request_id = f"request_{uuid4().hex}"
    path.write_text(json.dumps(source))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    with pytest.raises(AcquisitionError, match="exceeds declared source coverage"):
        acquire_offline(project, request, UsageRequest(attribution_provided=True))


def test_project_artifact_directory_symlink_is_rejected(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    external = tmp_path / "external"
    external.mkdir()
    link = project / "data" / "artifacts"
    try:
        link.symlink_to(external, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks unavailable")
    with pytest.raises(ValueError, match="symbolic links"):
        acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert not list(external.iterdir())


def test_cli_snapshot_refresh(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from geoproduct.cli import main

    project, registry, request = setup_project(tmp_path)
    workspace = project.parent.parent
    # CLI uses its own workspace registry location.
    target = workspace / "source-registry"
    target.mkdir()
    (target / "example.json").write_bytes((registry.root / "example.json").read_bytes())
    args = ["--workspace", str(workspace), "source"]
    assert main([*args, "snapshots", project.name, "example"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["digest"] == request.snapshot_digest
    assert main([*args, "snapshot", project.name, "example", request.snapshot_digest]) == 0
    assert json.loads(capsys.readouterr().out)["digest"] == request.snapshot_digest
    assert main([*args, "refresh", project.name, "example"]) == 0
    assert json.loads(capsys.readouterr().out)["digest"] == request.snapshot_digest


@pytest.mark.parametrize("coordinates", [[181, 0], [True, 0], []])
def test_qa_rejects_invalid_coordinates(coordinates: list[object]) -> None:
    data = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": "x",
                "properties": {},
                "geometry": {"type": "Point", "coordinates": coordinates},
            }
        ],
    }
    assert validate_geojson(data, "EPSG:4326").status == "rejected"
    assert validate_geojson(data, None).status == "rejected"


def test_lifecycle_and_projected_crs() -> None:
    lifecycle = Lifecycle()
    with pytest.raises(ValueError, match="invalid artifact transition"):
        lifecycle.transition("validated")
    lifecycle.transition("acquiring")
    lifecycle.transition("persisted")
    lifecycle.transition("validated")
    with pytest.raises(ValueError, match="invalid artifact transition"):
        lifecycle.transition("failed")
    data = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": "x",
                "properties": {},
                "geometry": {"type": "Point", "coordinates": [1113194.9079327357, 0]},
            }
        ],
    }
    assert validate_geojson(data, "EPSG:3857").status == "validated"
    assert validate_geojson(data, "EPSG:4326").status == "rejected"
    assert validate_geojson(data, "EPSG:9999").status == "rejected"
    lon, lat = web_mercator_to_wgs84(1113194.9079327357, 0)
    assert lon == pytest.approx(10)
    assert lat == pytest.approx(0)


def test_missing_provenance_version_and_project_changes_rejected(tmp_path: Path) -> None:
    project, _, request = setup_project(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    target = project / "data" / "artifacts" / f"{artifact.artifact_id}.json"
    before = target.read_bytes()
    data = json.loads(before)
    del data["provenance"]["schema_version"]
    target.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="provenance or QA version"):
        read_artifact(project, artifact.artifact_id)
    target.write_bytes(before)
    metadata = project / "metadata" / "project.json"
    spec = json.loads(metadata.read_text())
    spec["description"] = "A changed project description"
    metadata.write_text(json.dumps(spec))
    with pytest.raises(ValueError, match="provenance mismatch"):
        read_artifact(project, artifact.artifact_id)
