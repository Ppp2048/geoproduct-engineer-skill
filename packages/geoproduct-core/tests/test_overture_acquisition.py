"""Project lifecycle with real Overture normalization and no public requests."""

import base64
import hashlib
import json

import pytest
from shapely.geometry import LineString, Point, box

from geoproduct import acquisition, overture_acquisition
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.project import create_project
from geoproduct.providers import overture, overture_worker
from geoproduct.source_registry import LicenceTerms, SourceRecord, SourceRegistry, UsageRequest
from geoproduct.source_snapshots import snapshot_source

from .test_project import complete

RELEASE = "2026-12-16.0"
USAGE = UsageRequest(derivatives=True, attribution_provided=True)


def setup(tmp_path, monkeypatch, theme="places", *, online=True, **changes):
    spec = complete()
    spec.offline = not online
    spec.external_services = "approval_required" if online else "prohibited"
    spec.source_ids = ["example"]
    project = create_project(tmp_path / "projects", spec)
    terms = {
        "licence": "ODbL-1.0" if theme != "places" else "CC0-1.0",
        "attribution": "Example credit",
    }
    source = SourceRecord(
        source_id="example",
        name="Test",
        publisher="Test",
        category=theme,
        connector="overture",
        location=f"s3://overturemaps-us-west-2/release/{RELEASE}/theme={theme}/type={overture._TYPES[theme]}/",
        coverage_bbox=spec.area,
        formats=["geojson"],
        crs=spec.crs,
        metadata={"release": RELEASE, "spatial_index": "true", "aoi_selection": "within"},
        licence=LicenceTerms(
            identifier=terms["licence"],
            attribution="restricted",
            attribution_text=terms["attribution"],
            derivatives="unrestricted",
            credentials="not_applicable",
            access="unrestricted",
        ),
    )
    for k, v in changes.items():
        setattr(source, k, v)
    reg = SourceRegistry(tmp_path / "registry")
    reg.register(source)
    snapshot = snapshot_source(project, reg, "example")
    monkeypatch.setenv("GEOPRODUCT_USER_AGENT", "tests/1")
    monkeypatch.setenv(
        "GEOPRODUCT_OVERTURE_CATALOG",
        json.dumps(
            dict(
                release=RELEASE,
                themes={theme: terms},
                network=True,
                spatial_index=True,
                max_download_bytes=8192,
            )
        ),
    )
    monkeypatch.setattr(overture_acquisition, "installed", lambda: True)
    monkeypatch.setattr(
        overture_worker, "execute", lambda *_a, **_kw: pytest.fail("unapproved worker")
    )
    return project, ExecutionRequest(
        project_id=spec.project_id,
        connector_id="overture",
        source_id="example",
        snapshot_digest=snapshot.digest,
        deadline_seconds=10,
    )


def fixture(monkeypatch, geometry):
    calls = []

    def scan(*args):
        for i, geom in enumerate(geometry):
            yield {"id": f"a{i}", "geometry": geom.wkb, "sources": [{"record_id": str(i)}]}

    def execute(job, deadline, *, check):
        check()
        calls.append(job)
        return overture.collect_bytes(job)

    monkeypatch.setattr(overture, "_scan", scan)
    monkeypatch.setattr(overture_worker, "execute", execute)
    return calls


@pytest.mark.parametrize(
    ("theme", "geometry"),
    [
        ("places", [Point(0, 51)]),
        ("buildings", [box(-0.1, 50.1, 0.1, 50.3), box(0.5, 51, 2, 51.2)]),
        ("divisions", [box(-1, 50, 1, 52)]),
        ("transportation", [LineString([(0, 51), (1, 52)]), LineString([(0, 51), (2, 51)])]),
    ],
)
def test_capture_reopen_without_catalogue(tmp_path, monkeypatch, theme, geometry):
    project, request = setup(tmp_path, monkeypatch, theme)
    calls = fixture(monkeypatch, geometry)
    artifact = acquisition.acquire_source(project, request, USAGE)
    assert artifact.state == "validated"
    assert artifact.qa.feature_count == 1
    feature = artifact.data["features"][0]
    assert feature["id"] == feature["properties"]["gers"] == "a0"
    assert feature["properties"]["overture_sources"] == [{"record_id": "0"}]
    assert artifact.provenance.licence["attribution_text"] == "Example credit"
    params = artifact.provenance_evidence.processing_parameters
    assert params["retrieval"]["excluded"] == str(len(geometry) - 1)
    captured = base64.b64decode(params["captured_input_base64"])
    assert hashlib.sha256(captured).hexdigest() == artifact.provenance_evidence.input_checksum
    assert len(json.loads(captured)) == len(geometry)
    assert calls[0].max_download_bytes == 8192
    assert calls[0].max_result_bytes == request.max_bytes
    monkeypatch.delenv("GEOPRODUCT_OVERTURE_CATALOG")
    assert acquisition.read_artifact(project, artifact.artifact_id) == artifact
    assert acquisition.acquire_source(project, request, USAGE) == artifact
    assert len(calls) == 1
    path = project / "data" / "artifacts" / f"{artifact.artifact_id}.json"
    data = json.loads(path.read_bytes())
    data["provenance_evidence"]["processing_parameters"]["captured_input_base64"] = "W10="
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=r"capture|evidence|digest"):
        acquisition.read_artifact(project, artifact.artifact_id)


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("offline", "network_not_allowed"),
        ("project", "network_policy_rejected"),
        ("origin", "invalid_source_location"),
        ("terms", "policy_rejected"),
        ("catalog", "policy_rejected"),
        ("derivatives", "policy_rejected"),
        ("credits", "policy_rejected"),
        ("temporal", "unsupported_temporal_query"),
        ("cancel", "cancelled"),
        ("missing", "missing_extra"),
    ],
)
def test_no_worker_before_approval(tmp_path, monkeypatch, case, code):
    options = {"location": "https://example.org"} if case == "origin" else {}
    project, request = setup(tmp_path, monkeypatch, online=case != "project", **options)
    if case == "terms":
        key = "GEOPRODUCT_OVERTURE_CATALOG"
        import os

        monkeypatch.setenv(key, os.environ[key].replace("Example credit", "Other"))
    if case == "catalog":
        monkeypatch.delenv("GEOPRODUCT_OVERTURE_CATALOG")
    if case == "temporal":
        from datetime import date

        request.temporal_start = request.temporal_end = date(2026, 1, 1)
    if case == "missing":
        monkeypatch.setattr(overture_acquisition, "installed", lambda: False)
    usage = UsageRequest(derivatives=case != "derivatives", attribution_provided=case != "credits")
    execute = acquisition.execute_offline if case == "offline" else acquisition.execute_source
    result = execute(project, request, usage, cancelled=lambda: case == "cancel")
    assert result.error.code == code
    assert not list((project / "data" / "artifacts").glob("*.json"))


def test_reject_truncation_and_retry(tmp_path, monkeypatch):
    project, request = setup(tmp_path, monkeypatch)
    monkeypatch.setattr(overture_acquisition, "LIMIT", 1)
    fixture(monkeypatch, [Point(0, 51), Point(0.1, 51)])
    assert acquisition.execute_source(project, request, USAGE).error.code == "too_large"
    assert not list((project / "data" / "artifacts").glob("*.json"))
    fixture(monkeypatch, [Point(0, 51)])
    assert acquisition.acquire_source(project, request, USAGE).state == "validated"


def test_cli_scope_and_reuse(tmp_path, monkeypatch, capsys):
    from geoproduct.cli import main

    project, request = setup(tmp_path, monkeypatch)
    calls = fixture(monkeypatch, [Point(0, 51)])
    path = tmp_path / "request.json"
    path.write_text(request.model_dump_json())
    args = [
        "--workspace",
        str(tmp_path),
        "acquire",
        project.name,
        str(path),
        "--usage",
        USAGE.model_dump_json(),
    ]
    assert main(args) != 0
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "network_not_allowed"
    assert main([*args, "--allow-network"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "succeeded"
    assert acquisition.read_artifact(project, result["artifact_id"]).qa.feature_count == 1
    assert len(calls) == 1


def test_explicit_empty_host_environment_rejects_ambient_approval(tmp_path, monkeypatch):
    project, request = setup(tmp_path, monkeypatch)
    with pytest.raises(acquisition.AcquisitionError) as exc:
        acquisition.acquire_source(project, request, USAGE, operator_env={})
    assert exc.value.code == "policy_rejected"


def test_project_cancellation_kills_worker(tmp_path, monkeypatch):
    import subprocess
    import sys
    from pathlib import Path

    original_execute = overture_worker.execute
    project, request = setup(tmp_path, monkeypatch)
    monkeypatch.setattr(overture_worker, "execute", original_execute)
    children = []
    launch = subprocess.Popen

    def start(cmd, **kwargs):
        child = launch(
            [sys.executable, "-I", "-c", "import time;time.sleep(90)", cmd[-1]], **kwargs
        )
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", start)
    result = acquisition.execute_source(project, request, USAGE, cancelled=lambda: bool(children))
    assert result.error.code == "cancelled"
    assert children[0].returncode is not None
    assert not Path(children[0].args[-1]).exists()
    assert not list((project / "data" / "artifacts").glob("*.json"))


def test_project_overrun_preserves_timeout_and_retry(tmp_path, monkeypatch):
    from geoproduct.errors import GeoProductError
    from geoproduct.schemas import ErrorCode

    project, request = setup(tmp_path, monkeypatch)

    def timed_out(*args, **kwargs):
        raise GeoProductError(ErrorCode.timeout, "private worker detail")

    monkeypatch.setattr(overture_worker, "execute", timed_out)
    with pytest.raises(
        acquisition.AcquisitionError, match="Overture scan deadline expired"
    ) as error:
        acquisition.acquire_source(project, request, USAGE)
    assert error.value.code == "timeout"
    assert "private worker" not in str(error.value)
    assert not list((project / "data" / "artifacts").glob("*.json"))
    fixture(monkeypatch, [Point(0, 51)])
    assert acquisition.acquire_source(project, request, USAGE).state == "validated"
