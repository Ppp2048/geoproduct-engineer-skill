"""Multipart normalization, provenance replay, safety and resource limits."""

import importlib.util
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from shapely.geometry import shape

from geoproduct.acquisition import execute_offline, read_artifact
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.source_registry import SourceRegistry, UsageRequest
from geoproduct.source_snapshots import snapshot_source

from .test_antimeridian_v2 import setup_v2


def setup_v3(tmp_path: Path, geometry: dict[str, Any]) -> tuple[Path, ExecutionRequest]:
    project, request = setup_v2(tmp_path, geometry)
    registry = SourceRegistry(tmp_path / "registry")
    path = registry.root / "example.json"
    source = json.loads(path.read_text())
    source["metadata"]["antimeridian_mode"] = "shortest-path/v3"
    path.write_text(json.dumps(source))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    return project, request


def run_v3(tmp_path: Path, geometry: dict[str, Any]) -> tuple[Path, Any]:
    project, request = setup_v3(tmp_path, geometry)
    result = execute_offline(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.status == "succeeded", result.error
    assert result.artifact_id is not None
    return project, read_artifact(project, result.artifact_id)


def test_multiline_3d_is_split_and_replayed(tmp_path: Path) -> None:
    geometry = {
        "type": "MultiLineString",
        "coordinates": [[[179, 0, 10], [-179, 2, 20]], [[175, 4, 1], [176, 5, 2]]],
    }
    _, artifact = run_v3(tmp_path, geometry)
    output = artifact.data["features"][0]["geometry"]
    assert output["type"] == "MultiLineString"
    assert len(output["coordinates"]) == 3
    assert output["coordinates"][0] == [[179, 0, 10], [180, 1, 15]]
    assert output["coordinates"][1] == [[-180, 1, 15], [-179, 2, 20]]
    assert output["coordinates"][2] == geometry["coordinates"][1]
    assert artifact.provenance.transformations == ["antimeridian-shortest-path-split/v3"]
    assert artifact.provenance_evidence is not None
    assert artifact.provenance_evidence.processing_parameters["antimeridian_normalization"] == {
        "version": "antimeridian-shortest-path-split/v3",
        "changed_features": 1,
        "changed_components": 1,
    }


def test_multipolygon_with_seam_crossing_hole_preserves_area(tmp_path: Path) -> None:
    geometry = {
        "type": "MultiPolygon",
        "coordinates": [
            [
                [[175, -4], [-175, -4], [-175, 4], [175, 4], [175, -4]],
                [[179, -1], [-179, -1], [-179, 1], [179, 1], [179, -1]],
            ],
            [[[-179, 5], [-177, 5], [-177, 7], [-179, 7], [-179, 5]]],
        ],
    }
    _, artifact = run_v3(tmp_path, geometry)
    output = artifact.data["features"][0]["geometry"]
    assert output["type"] == "MultiPolygon"
    assert len(output["coordinates"]) == 3
    assert shape(output).is_valid
    assert shape(output).area == pytest.approx(80)


def test_nested_collection_preserves_structure(tmp_path: Path) -> None:
    geometry = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "MultiPoint", "coordinates": [[179, 0], [-179, 0]]},
            {
                "type": "GeometryCollection",
                "geometries": [
                    {"type": "LineString", "coordinates": [[179, 1], [-179, 2]]},
                    {"type": "Point", "coordinates": [175, 3]},
                ],
            },
        ],
    }
    _, artifact = run_v3(tmp_path, geometry)
    output = artifact.data["features"][0]["geometry"]
    assert output["type"] == "GeometryCollection"
    assert output["geometries"][0] == geometry["geometries"][0]
    assert output["geometries"][1]["type"] == "GeometryCollection"
    assert output["geometries"][1]["geometries"][0]["type"] == "MultiLineString"


@pytest.mark.skipif(
    importlib.util.find_spec("geoproduct_engine") is None, reason="optional Rust engine not built"
)
def test_v3_uses_rust_inspector_when_available(tmp_path: Path) -> None:
    geometry = {"type": "MultiLineString", "coordinates": [[[179, 0, 10], [-179, 2, 20]]]}
    _, artifact = run_v3(tmp_path, geometry)
    assert artifact.provenance_evidence is not None
    assert artifact.provenance_evidence.processing_parameters["inspection"]["engine"] == "rust"


@pytest.mark.parametrize(
    "case", ["bad_component", "overlap", "component_limit", "part_limit", "shared_work"]
)
def test_invalid_or_excessive_multipart_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    geometry: dict[str, Any] = {
        "type": "MultiLineString",
        "coordinates": [[[179, 0, 10], [-179, 2, 20]], [[175, 4, 1], [176, 5, 2]]],
    }
    if case == "bad_component":
        geometry["coordinates"][1] = [[0, 0], [180, 0]]
    elif case == "overlap":
        ring = [[174, 0], [176, 0], [176, 2], [174, 2], [174, 0]]
        geometry = {"type": "MultiPolygon", "coordinates": [[ring], [ring]]}
    project, request = setup_v3(tmp_path, geometry)
    if case == "component_limit":
        monkeypatch.setattr("geoproduct.geo.antimeridian_v3.MAX_COMPONENTS", 1)
    elif case == "part_limit":
        monkeypatch.setattr("geoproduct.geo.antimeridian_v3.MAX_OUTPUT_PARTS", 1)
    elif case == "shared_work":
        monkeypatch.setattr("geoproduct.geo.antimeridian_v2.MAX_Z_COMPARISONS", 1)
    result = execute_offline(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.error is not None
    assert result.error.code == "antimeridian_rejected"
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


def test_v3_tampering_and_publication_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    geometry = {"type": "MultiLineString", "coordinates": [[[179, 0], [-179, 1]]]}
    project, request = setup_v3(tmp_path, geometry)
    usage = UsageRequest(attribution_provided=True, derivatives=True)
    first = execute_offline(project, request, usage)
    assert first.artifact_id is not None
    original = read_artifact(project, first.artifact_id)
    request.request_id = f"request_{uuid4().hex}"

    def fail_publication(*args: Any, **kwargs: Any) -> None:
        raise OSError("injected publication failure")

    monkeypatch.setattr("geoproduct.acquisition.Workspace.publish_files", fail_publication)
    failure = execute_offline(project, request, usage)
    assert failure.error is not None
    assert failure.error.code == "acquisition_failed"
    assert read_artifact(project, first.artifact_id) == original
    path = project / "data" / "artifacts" / f"{first.artifact_id}.json"
    payload = json.loads(path.read_text())
    payload["provenance_evidence"]["processing_parameters"]["antimeridian_normalization"][
        "changed_components"
    ] = 0
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="provenance"):
        read_artifact(project, first.artifact_id)


@pytest.mark.parametrize("limit", ["positions", "interpolation"])
def test_limits_are_shared_across_individually_valid_components(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    geometry = {
        "type": "MultiLineString",
        "coordinates": [
            [[179, 0, 10], [-179, 2, 20]],
            [[179, 3, 30], [-179, 5, 40]],
        ],
    }
    project, request = setup_v3(tmp_path, geometry)
    if limit == "positions":
        monkeypatch.setattr("geoproduct.geo.antimeridian_v2.MAX_POSITIONS", 3)
    else:
        monkeypatch.setattr("geoproduct.geo.antimeridian_v2.MAX_Z_COMPARISONS", 6)
    result = execute_offline(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.error is not None
    assert result.error.code == "antimeridian_rejected"
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


def test_v3_requires_explicit_derivatives_permission(tmp_path: Path) -> None:
    geometry = {"type": "MultiLineString", "coordinates": [[[179, 0], [-179, 1]]]}
    project, request = setup_v3(tmp_path, geometry)
    result = execute_offline(project, request, UsageRequest(attribution_provided=True))
    assert result.error is not None
    assert result.error.code == "derivatives_required"
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))
