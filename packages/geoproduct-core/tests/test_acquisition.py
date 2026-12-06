"""Offline acquisition and integrity regression tests."""

import json
from pathlib import Path

import pytest

from geoproduct.acquisition import (
    AcquisitionError,
    acquire_offline,
    execute_offline,
    read_artifact,
    validate_geojson,
)
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.project import create_project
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
    raw["temporal_coverage"] = "terms require review"
    path.write_text(json.dumps(raw))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    with pytest.raises(AcquisitionError, match="temporal conditions"):
        acquire_offline(project, request, UsageRequest(attribution_provided=True))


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
