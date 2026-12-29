"""Offline end-to-end tests for snapshot-pinned user GeoJSON ingestion."""

import hashlib
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest

from geoproduct.acquisition import (
    acquire_offline,
    available_connectors,
    execute_offline,
    read_artifact,
    recover_acquisition_publication,
    recover_operation,
)
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.project import open_project
from geoproduct.source_registry import SourceRegistry, UsageRequest
from geoproduct.source_snapshots import snapshot_source

from .test_acquisition import setup_project


def local_setup(tmp_path: Path) -> tuple[Path, ExecutionRequest, bytes]:
    project, registry, request = setup_project(tmp_path)
    area = open_project(project).area
    assert area is not None
    west, south, east, north = area.bbox
    x1, x2 = west + (east - west) * 0.25, west + (east - west) * 0.75
    y1, y2 = south + (north - south) * 0.25, south + (north - south) * 0.75
    features = [
        {
            "type": "Feature",
            "id": "point",
            "properties": {"name": "A"},
            "geometry": {"type": "Point", "coordinates": [x1, y1]},
        },
        {
            "type": "Feature",
            "id": "line",
            "properties": {},
            "geometry": {"type": "LineString", "coordinates": [[x1, y1], [x2, y2]]},
        },
        {
            "type": "Feature",
            "id": "polygon",
            "properties": {},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[x1, y1], [x2, y1], [x2, y2], [x1, y2], [x1, y1]]],
            },
        },
    ]
    raw = json.dumps({"type": "FeatureCollection", "features": features}).encode()
    inputs = project / "inputs"
    inputs.mkdir()
    (inputs / "data.geojson").write_bytes(raw)
    source_path = registry.root / "example.json"
    source = json.loads(source_path.read_text())
    source.update(
        connector="local-geojson",
        category="roads",
        location="project:inputs/data.geojson",
        crs="EPSG:4326",
        formats=["geojson"],
        metadata={"sha256": hashlib.sha256(raw).hexdigest()},
    )
    source_path.write_text(json.dumps(source))
    request = request.model_copy(
        update={
            "connector_id": "local-geojson",
            "snapshot_digest": snapshot_source(project, registry, "example").digest,
        }
    )
    return project, request, raw


def test_local_connector_end_to_end_and_immutable_evidence(tmp_path: Path) -> None:
    project, request, raw = local_setup(tmp_path)
    assert {c.connector_id for c in available_connectors()} >= {"offline-fixture", "local-geojson"}
    result = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert result.connector_id == "local-geojson"
    assert [f["geometry"]["type"] for f in result.data["features"]] == [
        "Point",
        "LineString",
        "Polygon",
    ]
    assert result.provenance_evidence is not None
    assert result.provenance_evidence.input_checksum == hashlib.sha256(raw).hexdigest()
    assert result.qa_evidence is not None
    assert result.qa_evidence.passed
    (project / "inputs" / "data.geojson").write_text("changed")
    assert read_artifact(project, result.artifact_id) == result
    assert acquire_offline(project, request, UsageRequest(attribution_provided=True)) == result


@pytest.mark.skipif(
    importlib.util.find_spec("geoproduct_engine") is None, reason="optional Rust engine not built"
)
def test_local_acquisition_uses_rust_and_reopens_without_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, request, _ = local_setup(tmp_path)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert artifact.provenance_evidence is not None
    inspection = artifact.provenance_evidence.processing_parameters["inspection"]
    assert inspection["engine"] == "rust"
    assert inspection["feature_count"] == 3
    assert inspection["position_count"] == 8
    monkeypatch.setattr("geoproduct.acquisition.importlib.util.find_spec", lambda _: None)
    assert read_artifact(project, artifact.artifact_id) == artifact


def test_engine_disagreement_prevents_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from geoproduct.geo.engine import GeoJSONSummary

    project, request, _ = local_setup(tmp_path)
    monkeypatch.setattr("geoproduct.acquisition.importlib.util.find_spec", lambda _: object())
    monkeypatch.setattr(
        "geoproduct.acquisition.inspect_geojson_rust",
        lambda *args, **kwargs: GeoJSONSummary(999, 0, None),
    )
    result = execute_offline(project, request, UsageRequest(attribution_provided=True))
    assert result.error is not None
    assert result.error.code == "engine_mismatch"
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


def test_local_acquisition_falls_back_without_rust(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, request, _ = local_setup(tmp_path)
    monkeypatch.setattr("geoproduct.acquisition.importlib.util.find_spec", lambda _: None)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert artifact.provenance_evidence is not None
    inspection = artifact.provenance_evidence.processing_parameters["inspection"]
    assert inspection["engine"] == "python"
    assert inspection["feature_count"] == 3
    assert inspection["position_count"] == 8
    assert read_artifact(project, artifact.artifact_id) == artifact


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("missing", "source_unavailable"),
        ("changed", "source_digest_mismatch"),
        ("large", "input_too_large"),
        ("cancel", "cancelled"),
        ("licence", "policy_rejected"),
    ],
)
def test_local_connector_failure_codes(tmp_path: Path, case: str, code: str) -> None:
    project, request, _ = local_setup(tmp_path)
    source = project / "inputs" / "data.geojson"
    if case == "missing":
        source.rename(source.with_suffix(".saved"))
    if case == "changed":
        source.write_text("changed")
    if case == "large":
        request.max_bytes = 2
    result = execute_offline(
        project,
        request,
        UsageRequest(attribution_provided=case != "licence"),
        cancelled=lambda: case == "cancel",
    )
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code == code
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


def test_local_connector_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from geoproduct.cli import main

    project, request, _ = local_setup(tmp_path)
    request_file = tmp_path / "request.json"
    request_file.write_text(request.model_dump_json())
    args = ["--workspace", str(project.parent.parent)]
    assert main([*args, "connectors"]) == 0
    assert "local-geojson" in {x["connector_id"] for x in json.loads(capsys.readouterr().out)}
    assert (
        main(
            [
                *args,
                "acquire",
                project.name,
                str(request_file),
                "--usage",
                '{"attribution_provided":true}',
            ]
        )
        == 0
    )
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "succeeded"
    assert read_artifact(project, output["artifact_id"]).connector_id == "local-geojson"


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("path", "invalid_source_location"),
        ("crs", "source_crs_mismatch"),
        ("format", "source_format_mismatch"),
        ("coverage", "outside_coverage"),
        ("temporal", "temporal_review_required"),
        ("digest", "source_digest_missing"),
        ("invalid_json", "invalid_source_data"),
        ("duplicate_keys", "invalid_source_data"),
        ("coordinates", "qa_rejected"),
    ],
)
def test_local_source_validation_before_publication(tmp_path: Path, case: str, code: str) -> None:
    project, request, raw = local_setup(tmp_path)
    registry = SourceRegistry(tmp_path / "registry")
    source_path = registry.root / "example.json"
    source = json.loads(source_path.read_text())
    if case == "path":
        source["location"] = "project:../outside.geojson"
    elif case == "crs":
        source["crs"] = None
    elif case == "format":
        source["formats"] = []
    elif case == "coverage":
        source["coverage_bbox"] = {"bbox": [10, 10, 11, 11]}
    elif case == "temporal":
        source["temporal_coverage"] = "requires review"
    elif case == "digest":
        source["metadata"] = {}
    else:
        data = json.loads(raw)
        if case == "coordinates":
            data["features"][0]["geometry"]["coordinates"] = [181, 0]
            raw = json.dumps(data).encode()
        elif case == "duplicate_keys":
            raw = b'{"type":"FeatureCollection","type":"FeatureCollection","features":[]}'
        else:
            raw = b"not json"
        (project / "inputs" / "data.geojson").write_bytes(raw)
        source["metadata"]["sha256"] = hashlib.sha256(raw).hexdigest()
    source_path.write_text(json.dumps(source))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    request.request_id = f"request_{uuid4().hex}"
    result = execute_offline(project, request, UsageRequest(attribution_provided=True))
    assert result.error is not None
    assert result.error.code == code
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


def test_local_cancellation_during_read_and_deadline(tmp_path: Path) -> None:
    project, request, _ = local_setup(tmp_path)
    calls = 0

    def cancelled() -> bool:
        nonlocal calls
        calls += 1
        return calls >= 3

    result = execute_offline(
        project, request, UsageRequest(attribution_provided=True), cancelled=cancelled
    )
    assert calls >= 3
    assert result.error is not None
    assert result.error.code == "cancelled"
    request.request_id = f"request_{uuid4().hex}"
    request.deadline_seconds = 1e-12
    result = execute_offline(project, request, UsageRequest(attribution_provided=True))
    assert result.error is not None
    assert result.error.code == "timeout"
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


@pytest.mark.parametrize("phase", ["prepared", "installed"])
def test_local_process_interruption_recovers(tmp_path: Path, phase: str) -> None:
    project, request, raw = local_setup(tmp_path)
    marker, config = tmp_path / "marker", tmp_path / "probe.json"
    config.write_text(
        json.dumps(
            {
                "phase": phase,
                "project": str(project),
                "marker": str(marker),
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
        assert marker.exists()
    finally:
        child.kill()
        child.communicate(timeout=10)
    operations = recover_acquisition_publication(project)
    assert len(operations) == 1
    operation = recover_operation(project, operations[0].operation_id)
    assert operation.state == ("validated" if phase == "installed" else "abandoned")
    if phase == "installed":
        assert read_artifact(project, operation.artifact_id).connector_id == "local-geojson"
    else:
        assert not list((project / "data" / "artifacts").glob("artifact_*.json"))
    assert (project / "inputs" / "data.geojson").read_bytes() == raw


def test_local_retry_after_source_restored(tmp_path: Path) -> None:
    project, request, raw = local_setup(tmp_path)
    path = project / "inputs" / "data.geojson"
    path.write_bytes(b"changed")
    result = execute_offline(project, request, UsageRequest(attribution_provided=True))
    assert result.error is not None
    assert result.error.code == "source_digest_mismatch"
    path.write_bytes(raw)
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert read_artifact(project, artifact.artifact_id) == artifact


def test_local_source_symlink_is_rejected(tmp_path: Path) -> None:
    project, request, raw = local_setup(tmp_path)
    source = project / "inputs" / "data.geojson"
    outside = tmp_path / "outside.geojson"
    outside.write_bytes(raw)
    source.rename(source.with_suffix(".saved"))
    try:
        source.symlink_to(outside)
    except OSError:
        pytest.skip("file symlink creation unavailable")
    result = execute_offline(project, request, UsageRequest(attribution_provided=True))
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code in {"unsafe_source_path", "invalid_source_location"}
    assert outside.read_bytes() == raw


def test_local_geometry_collection_and_polygon_hole(tmp_path: Path) -> None:
    project, request, raw = local_setup(tmp_path)
    data = json.loads(raw)
    ring = data["features"][2]["geometry"]["coordinates"][0]
    x1, y1 = ring[0]
    x2, y2 = ring[2]
    left, right = x1 + (x2 - x1) * 0.25, x1 + (x2 - x1) * 0.75
    bottom, top = y1 + (y2 - y1) * 0.25, y1 + (y2 - y1) * 0.75
    data["features"][2]["geometry"]["coordinates"].append(
        [[left, bottom], [left, top], [right, top], [right, bottom], [left, bottom]]
    )
    data["features"].append(
        {
            "type": "Feature",
            "id": "collection",
            "properties": {},
            "geometry": {
                "type": "GeometryCollection",
                "geometries": [{"type": "Point", "coordinates": [(x1 + x2) / 2, (y1 + y2) / 2]}],
            },
        }
    )
    raw = json.dumps(data).encode()
    (project / "inputs" / "data.geojson").write_bytes(raw)
    registry = SourceRegistry(tmp_path / "registry")
    source_path = registry.root / "example.json"
    source = json.loads(source_path.read_text())
    source["metadata"]["sha256"] = hashlib.sha256(raw).hexdigest()
    source_path.write_text(json.dumps(source))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    artifact = acquire_offline(project, request, UsageRequest(attribution_provided=True))
    assert len(artifact.data["features"][2]["geometry"]["coordinates"]) == 2
    assert artifact.data["features"][3]["geometry"]["type"] == "GeometryCollection"
    assert read_artifact(project, artifact.artifact_id) == artifact


def test_deadline_with_coarse_windows_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A local read can finish between two ticks of Windows GetTickCount64."""
    from types import SimpleNamespace

    project, request, _ = local_setup(tmp_path)
    request.deadline_seconds = 0.001
    ticks = iter((10.0, 10.002))
    clock = SimpleNamespace(monotonic=lambda: 10.0, perf_counter=lambda: next(ticks, 10.002))
    monkeypatch.setattr("geoproduct.acquisition.time", clock)
    result = execute_offline(project, request, UsageRequest(attribution_provided=True))
    assert result.error is not None
    assert result.error.code == "timeout"
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))
