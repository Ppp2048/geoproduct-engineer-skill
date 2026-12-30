"""Release mirror integrity and explicit Overture update-time semantics."""

import json
import shutil
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest
from shapely.geometry import Point

from geoproduct import acquisition
from geoproduct import overture_acquisition as adapter
from geoproduct.cli import main
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.errors import GeoProductError
from geoproduct.local_geojson import LocalConnectorError
from geoproduct.overture_mirror import ROOT, mirror_digest
from geoproduct.project import AreaOfInterest, create_project
from geoproduct.providers import overture, overture_worker
from geoproduct.source_registry import LicenceTerms, SourceRecord, SourceRegistry
from geoproduct.source_snapshots import snapshot_source

from .test_overture_acquisition import RELEASE, USAGE, setup
from .test_project import complete

DAY = date(2026, 12, 7)
META = {
    "release": RELEASE,
    "aoi_selection": "within",
    "spatial_index": "true",
    "temporal_basis": adapter.TIME_BASIS,
}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-12-06T23:15:00-01:00", True),
        ("2026-12-07T23:59:59.999Z", True),
        ("2026-12-07T00:15:00+01:00", False),
        ("2026-12-08T00:00:00Z", False),
    ],
)
def test_utc_days(value, expected):
    assert adapter.matches([{"update_time": value}], (DAY, DAY)) is expected


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "2026-12-07",
        "2026-12-07T09:00:00",
        "2026-12-07T00:01:00-00:00",
        "2026-02-30T00:00:00Z",
        True,
    ],
)
def test_no_guessing(value):
    with pytest.raises(LocalConnectorError, match=r"timestamp|update_time"):
        adapter.matches(
            [{"update_time": "2026-12-07T00:00:00Z"}, {"update_time": value}], (DAY, DAY)
        )


def test_filter_and_replay(tmp_path, monkeypatch):
    project, request = setup(tmp_path, monkeypatch, metadata=META)
    request.temporal_start = request.temporal_end = DAY

    def scan(*args):
        old = {"update_time": "2026-12-01T00:00:00Z"}
        yield {"id": "a", "geometry": Point(0, 51).wkb, "sources": [old]}
        yield {
            "id": "b",
            "geometry": Point(0.2, 51).wkb,
            "sources": [old, {"update_time": "2026-12-07T12:00:00Z"}],
        }

    monkeypatch.setattr(overture, "_scan", scan)
    monkeypatch.setattr(
        overture_worker, "execute", lambda job, *a, **k: overture.collect_bytes(job)
    )
    result = acquisition.acquire_source(project, request, USAGE)
    assert acquisition.read_artifact(project, result.artifact_id) == result
    assert [f["id"] for f in result.data["features"]] == ["b"]
    assert result.provenance_evidence.processing_parameters["retrieval"]["excluded_time"] == "1"
    check = next(q for q in result.qa_evidence.checks if q.check_id == "temporal.constraints")
    assert check.expected == [DAY.isoformat(), DAY.isoformat()]


def test_window_requires_both_dates(tmp_path, monkeypatch):
    project, request = setup(tmp_path, monkeypatch, metadata=META)
    for start, end in [(None, None), (DAY, None), (DAY, date(2026, 12, 6))]:
        request.request_id = "request_" + uuid4().hex
        request.temporal_start, request.temporal_end = start, end
        assert (
            acquisition.execute_source(project, request, USAGE).error.code
            == "invalid_temporal_range"
        )


def mirror(tmp_path, monkeypatch):
    spec = complete()
    spec.area = AreaOfInterest(bbox=(0.003, 0.003, 0.005, 0.005))
    project = create_project(tmp_path / "projects", spec)
    suffix = f"{RELEASE}/theme=places/type=place"
    folder = project / "inputs" / "overture" / suffix
    folder.mkdir(parents=True)
    part = folder / "sample.parquet"
    shutil.copyfile(Path(overture.__file__).with_name("sample_town") / "places.parquet", part)
    digest, _ = mirror_digest(project, RELEASE, "places")
    registry = SourceRegistry(tmp_path / "registry")
    registry.register(
        SourceRecord(
            source_id="mirror",
            name="Synthetic",
            publisher="Test",
            category="places",
            connector="overture-mirror",
            location=f"{ROOT}/{suffix}/",
            coverage_bbox=spec.area,
            formats=["geojson"],
            crs=spec.crs,
            metadata={
                "release": RELEASE,
                "aoi_selection": "within",
                "spatial_index": "false",
                "mirror_sha256": digest,
            },
            licence=LicenceTerms(
                identifier="CC0-1.0",
                attribution="restricted",
                attribution_text="Sample Town",
                derivatives="unrestricted",
                credentials="not_applicable",
                access="unrestricted",
            ),
        )
    )
    snapshot = snapshot_source(project, registry, "mirror")
    monkeypatch.setenv(
        "GEOPRODUCT_OVERTURE_CATALOG",
        json.dumps(
            dict(
                release=RELEASE,
                directory=ROOT,
                themes={"places": {"licence": "CC0-1.0", "attribution": "Sample Town"}},
            )
        ),
    )
    monkeypatch.delenv("GEOPRODUCT_USER_AGENT", raising=False)
    request = ExecutionRequest(
        project_id=spec.project_id,
        source_id="mirror",
        snapshot_digest=snapshot.digest,
        connector_id="overture-mirror",
        deadline_seconds=60,
        max_bytes=1_000_000,
    )
    return project, request, part, digest


def test_mirror_cli_and_unsafe_file(tmp_path, monkeypatch, capsys):
    project, request, part, digest = mirror(tmp_path, monkeypatch)
    assert (
        main(
            ["--workspace", str(tmp_path), "overture-digest", request.project_id, RELEASE, "places"]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["mirror_sha256"] == digest
    part.with_name("extra.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="unexpected"):
        mirror_digest(project, RELEASE, "places")


def test_mirror_inventory_limit(tmp_path, monkeypatch):
    project, _, part, _ = mirror(tmp_path, monkeypatch)
    for i in range(32):
        part.with_name(f"extra-{i}.parquet").write_bytes(b"data")
    with pytest.raises(GeoProductError, match="32 files"):
        mirror_digest(project, RELEASE, "places")


def test_mirror_policy(tmp_path, monkeypatch):
    project, request, _, _ = mirror(tmp_path, monkeypatch)
    monkeypatch.delenv("GEOPRODUCT_OVERTURE_CATALOG")
    assert acquisition.execute_offline(project, request, USAGE).error.code == "policy_rejected"


def test_mirror_worker_and_tampering(tmp_path, monkeypatch):
    if not adapter.installed():
        pytest.skip("install [overture]")
    project, request, part, digest = mirror(tmp_path, monkeypatch)
    result = acquisition.acquire_offline(project, request, USAGE)
    assert result.state == "validated"
    assert result.provenance_evidence.processing_parameters["retrieval"]["mirror_sha256"] == digest
    part.write_bytes(b"replaced")

    request.request_id = "request_" + uuid4().hex
    assert acquisition.execute_offline(project, request, USAGE).error.code == "invalid_input"
    monkeypatch.delenv("GEOPRODUCT_OVERTURE_CATALOG")
    assert result.provenance.request.request_id != request.request_id
    assert acquisition.read_artifact(project, result.artifact_id) == result
    assert len(list((project / "data" / "artifacts").glob("*.json"))) == 1
