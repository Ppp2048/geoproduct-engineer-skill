"""Versioned 3D, crossing-hole and multi-cut antimeridian regressions."""

import base64
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
from shapely.geometry import shape

from geoproduct.acquisition import execute_offline, read_artifact
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.source_registry import SourceRegistry, UsageRequest
from geoproduct.source_snapshots import snapshot_source

from .test_antimeridian_uncut import setup_opt_in


def setup_v2(tmp_path: Path, geometry: dict[str, Any]) -> tuple[Path, ExecutionRequest]:
    project, request, _ = setup_opt_in(tmp_path, geometry)
    registry = SourceRegistry(tmp_path / "registry")
    source_path = registry.root / "example.json"
    source = json.loads(source_path.read_text())
    source["metadata"]["antimeridian_mode"] = "shortest-path/v2"
    source_path.write_text(json.dumps(source))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    return project, request


def run_geometry(tmp_path: Path, geometry: dict[str, Any]) -> tuple[Path, Any]:
    project, request = setup_v2(tmp_path, geometry)
    result = execute_offline(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.status == "succeeded", result.error
    assert result.artifact_id is not None
    return project, read_artifact(project, result.artifact_id)


def test_3d_line_interpolates_seam_and_retains_original(tmp_path: Path) -> None:
    geometry = {"type": "LineString", "coordinates": [[179, 0, 10], [-179, 2, 20]]}
    project, artifact = run_geometry(tmp_path, geometry)
    output = artifact.data["features"][0]["geometry"]
    assert output["type"] == "MultiLineString"
    assert output["coordinates"] == [
        [[179, 0, 10], [180, 1, 15]],
        [[-180, 1, 15], [-179, 2, 20]],
    ]
    assert artifact.provenance.transformations == ["antimeridian-shortest-path-split/v2"]
    assert artifact.provenance_evidence is not None
    raw = base64.b64decode(
        artifact.provenance_evidence.processing_parameters["captured_input_base64"]
    )
    assert raw == (project / "inputs" / "data.geojson").read_bytes()


@pytest.mark.skipif(
    importlib.util.find_spec("geoproduct_engine") is None, reason="optional Rust engine not built"
)
def test_v2_3d_output_uses_rust_when_available(tmp_path: Path) -> None:
    geometry = {"type": "LineString", "coordinates": [[179, 0, 10], [-179, 2, 20]]}
    _, artifact = run_geometry(tmp_path, geometry)
    assert artifact.provenance_evidence is not None
    inspection = artifact.provenance_evidence.processing_parameters["inspection"]
    assert inspection["engine"] == "rust"
    assert inspection["position_count"] == 4


def test_3d_coplanar_polygon_with_crossing_hole(tmp_path: Path) -> None:
    geometry = {
        "type": "Polygon",
        "coordinates": [
            [[175, -4, 175], [-175, -4, 185], [-175, 4, 185], [175, 4, 175], [175, -4, 175]],
            [[179, -1, 179], [-179, -1, 181], [-179, 1, 181], [179, 1, 179], [179, -1, 179]],
        ],
    }
    _, artifact = run_geometry(tmp_path, geometry)
    output = artifact.data["features"][0]["geometry"]
    assert output["type"] == "MultiPolygon"
    assert shape(output).is_valid
    assert shape(output).area == pytest.approx(76)
    for polygon in output["coordinates"]:
        for ring in polygon:
            for x, _, z in ring:
                assert z == pytest.approx(x if x >= 0 else x + 360)


def test_multiple_line_crossings_are_split_without_loss(tmp_path: Path) -> None:
    geometry = {"type": "LineString", "coordinates": [[175, -3], [-175, -2], [175, -1], [-175, 0]]}
    _, artifact = run_geometry(tmp_path, geometry)
    output = artifact.data["features"][0]["geometry"]
    assert output["type"] == "MultiLineString"
    assert len(output["coordinates"]) == 4
    assert shape(output).is_valid


def test_complex_polygon_cut_preserves_area(tmp_path: Path) -> None:
    geometry = {
        "type": "Polygon",
        "coordinates": [
            [
                [175, -4],
                [-175, -4],
                [-175, -3],
                [178, -3],
                [178, -2],
                [-175, -2],
                [-175, -1],
                [175, -1],
                [175, -4],
            ]
        ],
    }
    _, artifact = run_geometry(tmp_path, geometry)
    output = artifact.data["features"][0]["geometry"]
    assert output["type"] == "MultiPolygon"
    assert len(output["coordinates"]) == 3
    assert shape(output).is_valid
    assert shape(output).area == pytest.approx(23)


@pytest.mark.parametrize(
    "geometry",
    [
        {"type": "LineString", "coordinates": [[179, 0, 1], [-179, 1]]},
        {"type": "LineString", "coordinates": [[0, 0, 1], [180, 0, 2]]},
        {"type": "LineString", "coordinates": [[180, 0, 1], [-179, 1, 2]]},
        {
            "type": "LineString",
            "coordinates": [[179, 0, 1], [-179, 2, 2], [179, 2, 3], [-179, 0, 4]],
        },
        {
            "type": "Polygon",
            "coordinates": [[[175, -4, 0], [-175, -4, 0], [-175, 4, 1], [175, 4, 0], [175, -4, 0]]],
        },
        {
            "type": "Polygon",
            "coordinates": [[[174, 0, 0], [176, 0, 0], [176, 2, 1], [174, 2, 0], [174, 0, 0]]],
        },
    ],
)
def test_ambiguous_3d_or_topology_is_rejected(tmp_path: Path, geometry: dict[str, Any]) -> None:
    project, request = setup_v2(tmp_path, geometry)
    result = execute_offline(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.error is not None
    assert result.error.code == "antimeridian_rejected"
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


def test_v2_rejects_tampered_transformation_evidence(tmp_path: Path) -> None:
    geometry = {"type": "LineString", "coordinates": [[179, 0, 10], [-179, 2, 20]]}
    project, artifact = run_geometry(tmp_path, geometry)
    path = project / "data" / "artifacts" / f"{artifact.artifact_id}.json"
    payload = json.loads(path.read_text())
    payload["provenance_evidence"]["processing_parameters"]["antimeridian_normalization"][
        "version"
    ] = "antimeridian-shortest-path-split/v1"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="provenance"):
        read_artifact(project, artifact.artifact_id)


@pytest.mark.parametrize("limit", ["positions", "interpolation", "crossings", "parts"])
def test_v2_enforces_work_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    geometry = {"type": "LineString", "coordinates": [[179, 0, 10], [-179, 2, 20]]}
    project, request = setup_v2(tmp_path, geometry)
    if limit == "positions":
        monkeypatch.setattr("geoproduct.geo.antimeridian_v2.MAX_FEATURE_POSITIONS", 1)
    elif limit == "interpolation":
        monkeypatch.setattr("geoproduct.geo.antimeridian_v2.MAX_Z_COMPARISONS", 1)
    elif limit == "crossings":
        monkeypatch.setattr("geoproduct.geo.antimeridian_v2.MAX_CROSSINGS", 0)
    else:
        monkeypatch.setattr("geoproduct.geo.antimeridian_v2.MAX_PARTS", 1)
    result = execute_offline(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.error is not None
    assert result.error.code == "antimeridian_rejected"
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


@pytest.mark.parametrize("permission", ["undeclared", "denied"])
def test_v2_requires_permitted_derivatives(tmp_path: Path, permission: str) -> None:
    geometry = {"type": "LineString", "coordinates": [[179, 0, 10], [-179, 2, 20]]}
    project, request = setup_v2(tmp_path, geometry)
    if permission == "denied":
        registry = SourceRegistry(tmp_path / "registry")
        path = registry.root / "example.json"
        source = json.loads(path.read_text())
        source["licence"]["derivatives"] = "restricted"
        path.write_text(json.dumps(source))
        request.snapshot_digest = snapshot_source(project, registry, "example").digest
    result = execute_offline(
        project,
        request,
        UsageRequest(attribution_provided=True, derivatives=permission == "denied"),
    )
    assert result.error is not None
    assert result.error.code == (
        "derivatives_required" if permission == "undeclared" else "policy_rejected"
    )
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


def test_v2_failed_publication_preserves_existing_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from uuid import uuid4

    geometry = {"type": "LineString", "coordinates": [[179, 0, 10], [-179, 2, 20]]}
    project, request = setup_v2(tmp_path, geometry)
    usage = UsageRequest(attribution_provided=True, derivatives=True)
    first = execute_offline(project, request, usage)
    assert first.artifact_id is not None
    existing = read_artifact(project, first.artifact_id)
    request.request_id = f"request_{uuid4().hex}"

    def fail_publication(*args: Any, **kwargs: Any) -> None:
        raise OSError("injected publication failure")

    monkeypatch.setattr("geoproduct.acquisition.Workspace.publish_files", fail_publication)
    result = execute_offline(project, request, usage)
    assert result.error is not None
    assert result.error.code == "acquisition_failed"
    assert read_artifact(project, first.artifact_id) == existing
    assert len(list((project / "data" / "artifacts").glob("artifact_*.json"))) == 1
