"""Explicit, replayable AOI selection from captured USGS point feeds."""

import base64
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from geoproduct.acquisition import OfflineFixtureConnector, execute_source, read_artifact
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.fetch import Fetched, Fetcher
from geoproduct.project import AreaOfInterest
from geoproduct.source_registry import SourceRegistry, UsageRequest
from geoproduct.source_snapshots import snapshot_source

from .test_usgs_feed import capture_setup, fetched


def point(identifier: str, coordinates: list[float]) -> dict[str, Any]:
    return {
        "type": "Feature",
        "id": identifier,
        "properties": {"source": "fixture"},
        "geometry": {"type": "Point", "coordinates": coordinates},
    }


def selection_setup(tmp_path: Path) -> tuple[Path, ExecutionRequest, dict[str, Any]]:
    project, request, _ = capture_setup(tmp_path)
    registry = SourceRegistry(tmp_path / "registry")
    path = registry.root / "example.json"
    source = json.loads(path.read_text())
    source["metadata"]["aoi_selection"] = "within"
    source["licence"]["derivatives"] = "unrestricted"
    path.write_text(json.dumps(source))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    feed = {
        "type": "FeatureCollection",
        "metadata": {"count": 4},
        "bbox": [-1, 50, 2, 52],
        "features": [
            point("west", [-1, 50, 8]),
            point("inside", [0, 51, -2]),
            point("east", [1, 52, 3]),
            point("outside", [2, 51, 4]),
        ],
    }
    return project, request, feed


def test_explicit_selection_records_replayable_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, request, feed = selection_setup(tmp_path)
    raw = json.dumps(feed).encode()
    monkeypatch.setattr(Fetcher, "fetch", lambda *args, **kwargs: fetched(raw))
    usage = UsageRequest(attribution_provided=True, derivatives=True)
    result = execute_source(project, request, usage)
    assert result.status == "succeeded"
    assert result.artifact_id is not None
    artifact = read_artifact(project, result.artifact_id)
    assert artifact.data == {"type": "FeatureCollection", "features": feed["features"][:3]}
    assert artifact.provenance.transformations == ["usgs-aoi-point-selection/v1"]
    assert artifact.provenance_evidence is not None
    evidence = artifact.provenance_evidence
    assert evidence.input_checksum == hashlib.sha256(raw).hexdigest()
    assert base64.b64decode(evidence.processing_parameters["captured_input_base64"]) == raw
    assert evidence.processing_parameters["aoi_selection"] == {
        "version": "usgs-aoi-point-selection/v1",
        "bbox": [-1, 50, 1, 52],
        "input_count": 4,
        "selected_count": 3,
        "excluded_count": 1,
    }
    assert evidence.transformations == artifact.provenance.transformations
    assert artifact.qa_evidence is not None
    assert artifact.qa_evidence.passed


@pytest.mark.skipif(
    importlib.util.find_spec("geoproduct_engine") is None, reason="optional Rust engine not built"
)
def test_aoi_output_uses_rust_when_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, request, feed = selection_setup(tmp_path)
    monkeypatch.setattr(
        Fetcher, "fetch", lambda *args, **kwargs: fetched(json.dumps(feed).encode())
    )
    result = execute_source(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.artifact_id is not None
    artifact = read_artifact(project, result.artifact_id)
    assert artifact.provenance_evidence is not None
    assert artifact.provenance_evidence.processing_parameters["inspection"]["engine"] == "rust"
    assert artifact.provenance_evidence.processing_parameters["inspection"]["position_count"] == 3


@pytest.mark.parametrize("case", ["undeclared", "denied", "pinned", "unknown"])
def test_selection_requires_explicit_permitted_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    project, request, feed = selection_setup(tmp_path)
    registry = SourceRegistry(tmp_path / "registry")
    path = registry.root / "example.json"
    source = json.loads(path.read_text())
    if case == "denied":
        source["licence"]["derivatives"] = "restricted"
    elif case == "pinned":
        source["metadata"]["snapshot_mode"] = "pinned"
        source["metadata"]["sha256"] = hashlib.sha256(json.dumps(feed).encode()).hexdigest()
    elif case == "unknown":
        source["metadata"]["aoi_selection"] = "unknown"
    path.write_text(json.dumps(source))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    calls: list[str] = []

    def fetch(self: Fetcher, url: str, **kwargs: Any) -> Fetched:
        calls.append(url)
        return fetched(json.dumps(feed).encode())

    monkeypatch.setattr(Fetcher, "fetch", fetch)
    result = execute_source(
        project, request, UsageRequest(attribution_provided=True, derivatives=case != "undeclared")
    )
    assert result.error is not None
    assert (
        result.error.code
        == {
            "undeclared": "derivatives_required",
            "denied": "policy_rejected",
            "pinned": "invalid_aoi_selection",
            "unknown": "invalid_aoi_selection",
        }[case]
    )
    assert calls == []
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


@pytest.mark.parametrize("case", ["invalid_outside", "nonpoint_outside", "empty", "duplicate"])
def test_selection_does_not_hide_bad_feed_or_publish_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    project, request, feed = selection_setup(tmp_path)
    if case == "invalid_outside":
        feed["features"][-1]["geometry"]["coordinates"] = [181, 51]
    elif case == "nonpoint_outside":
        feed["features"][-1]["geometry"] = {"type": "LineString", "coordinates": [[2, 51], [3, 51]]}
    elif case == "empty":
        feed["features"] = [feed["features"][-1]]
    else:
        feed["features"][-1]["id"] = "inside"
    monkeypatch.setattr(
        Fetcher, "fetch", lambda *args, **kwargs: fetched(json.dumps(feed).encode())
    )
    result = execute_source(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.error is not None
    assert (
        result.error.code
        == {
            "invalid_outside": "source_qa_rejected",
            "nonpoint_outside": "unsupported_source_geometry",
            "empty": "qa_rejected",
            "duplicate": "source_qa_rejected",
        }[case]
    )
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


@pytest.mark.parametrize("field", ["counts", "bbox", "transformation"])
def test_reopening_rejects_tampered_selection_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    project, request, feed = selection_setup(tmp_path)
    monkeypatch.setattr(
        Fetcher, "fetch", lambda *args, **kwargs: fetched(json.dumps(feed).encode())
    )
    result = execute_source(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.artifact_id is not None
    path = project / "data" / "artifacts" / f"{result.artifact_id}.json"
    artifact = json.loads(path.read_text())
    if field == "counts":
        artifact["provenance_evidence"]["processing_parameters"]["aoi_selection"][
            "selected_count"
        ] = 4
    elif field == "bbox":
        artifact["provenance_evidence"]["processing_parameters"]["aoi_selection"]["bbox"] = [
            0,
            0,
            1,
            1,
        ]
    else:
        artifact["provenance"]["transformations"] = []
    path.write_text(json.dumps(artifact))
    with pytest.raises(ValueError, match="provenance"):
        read_artifact(project, result.artifact_id)


def test_antimeridian_selection_preserves_points_and_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, request, feed = selection_setup(tmp_path)
    spec_path = project / "metadata" / "project.json"
    spec = json.loads(spec_path.read_text())
    spec["area"] = {"bbox": [170, -10, -170, 10]}
    spec_path.write_text(json.dumps(spec))
    registry = SourceRegistry(tmp_path / "registry")
    source_path = registry.root / "example.json"
    source = json.loads(source_path.read_text())
    source["coverage_bbox"] = {"bbox": [160, -20, -160, 20]}
    source_path.write_text(json.dumps(source))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    feed["features"] = [
        point("west-boundary", [170, 0]),
        point("east-boundary", [-170, 0]),
        point("east-side", [179, 1]),
        point("west-side", [-179, -1]),
        point("positive-seam", [180, 0]),
        point("negative-seam", [-180, 0]),
        point("outside", [0, 0]),
        point("outside-latitude", [175, 11]),
    ]
    raw = json.dumps(feed).encode()
    monkeypatch.setattr(Fetcher, "fetch", lambda *args, **kwargs: fetched(raw))
    result = execute_source(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.status == "succeeded"
    assert result.artifact_id is not None
    artifact = read_artifact(project, result.artifact_id)
    assert [item["id"] for item in artifact.data["features"]] == [
        "west-boundary",
        "east-boundary",
        "east-side",
        "west-side",
        "positive-seam",
        "negative-seam",
    ]
    assert artifact.provenance_evidence is not None
    selection = artifact.provenance_evidence.processing_parameters["aoi_selection"]
    assert selection["bbox"] == [170, -10, -170, 10]
    assert selection["selected_count"] == 6
    assert selection["excluded_count"] == 2
    assert (
        base64.b64decode(
            artifact.provenance_evidence.processing_parameters["captured_input_base64"]
        )
        == raw
    )


@pytest.mark.parametrize(
    ("coverage", "target", "expected"),
    [
        ((-180, -90, 180, 90), (170, -10, -170, 10), True),
        ((160, -20, -160, 20), (170, -10, -170, 10), True),
        ((160, -20, 180, 20), (170, -10, -170, 10), False),
        ((160, -20, -160, 20), (-175, -10, -165, 10), True),
        ((160, -20, -160, 20), (-175, -10, -150, 10), False),
    ],
)
def test_coverage_contains_wrapped_areas(
    coverage: tuple[float, float, float, float],
    target: tuple[float, float, float, float],
    expected: bool,
) -> None:
    assert AreaOfInterest(bbox=coverage).contains_area(AreaOfInterest(bbox=target)) is expected


def test_wrapped_area_boundaries_and_synthetic_midpoint() -> None:
    area = AreaOfInterest(bbox=(170, -10, -170, 10))
    for x in (170, 179, 180, -180, -179, -170):
        assert area.contains_point(x, 0)
    assert not area.contains_point(0, 0)
    assert not area.contains_point(179, 11)
    assert area.contains_bounds((175, -1, 179, 1))
    assert area.contains_bounds((-179, -1, -175, 1))
    assert not area.contains_bounds((-179, -1, 179, 1))
    seam = AreaOfInterest(bbox=(180, -1, -170, 1))
    assert seam.contains_point(180, 0)
    assert seam.contains_point(-180, 0)
    data = OfflineFixtureConnector().execute(area.bbox)
    longitude, latitude = data["features"][0]["geometry"]["coordinates"]
    assert abs(longitude) == 180
    assert area.contains_point(longitude, latitude)


@pytest.mark.parametrize("setting", ["offline", "prohibited"])
def test_project_network_policy_stops_fetch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    project, request, feed = selection_setup(tmp_path)
    spec_path = project / "metadata" / "project.json"
    spec = json.loads(spec_path.read_text())
    if setting == "offline":
        spec["offline"] = True
        spec["external_services"] = "prohibited"
    else:
        spec["offline"] = False
        spec["external_services"] = "prohibited"
    spec_path.write_text(json.dumps(spec))
    calls: list[str] = []

    def fetch(self: Fetcher, url: str, **kwargs: Any) -> Fetched:
        calls.append(url)
        return fetched(json.dumps(feed).encode())

    monkeypatch.setattr(Fetcher, "fetch", fetch)
    result = execute_source(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.error is not None
    assert result.error.code == "network_policy_rejected"
    assert calls == []
