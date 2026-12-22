"""Preserve and validate explicitly split antimeridian geometries."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from geoproduct.acquisition import execute_offline, read_artifact
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.source_registry import SourceRegistry, UsageRequest
from geoproduct.source_snapshots import snapshot_source

from .test_local_geojson import local_setup


def setup_wrapped(
    tmp_path: Path, geometry: dict[str, Any]
) -> tuple[Path, ExecutionRequest, dict[str, Any]]:
    project, request, _ = local_setup(tmp_path)
    spec_path = project / "metadata" / "project.json"
    spec = json.loads(spec_path.read_text())
    spec["area"] = {"bbox": [170, -10, -170, 10]}
    spec_path.write_text(json.dumps(spec))
    data = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "id": "test", "properties": {}, "geometry": geometry}],
    }
    raw = json.dumps(data).encode()
    (project / "inputs" / "data.geojson").write_bytes(raw)
    registry = SourceRegistry(tmp_path / "registry")
    source_path = registry.root / "example.json"
    source = json.loads(source_path.read_text())
    source["coverage_bbox"] = {"bbox": [160, -20, -160, 20]}
    source["metadata"]["sha256"] = hashlib.sha256(raw).hexdigest()
    source_path.write_text(json.dumps(source))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    return project, request, data


@pytest.mark.parametrize(
    "geometry",
    [
        {"type": "MultiPoint", "coordinates": [[179, 0], [-179, 0]]},
        {
            "type": "MultiLineString",
            "coordinates": [[[179, 1], [180, 1]], [[-180, 1], [-179, 1]]],
        },
        {
            "type": "MultiPolygon",
            "coordinates": [
                [
                    [[174, -4], [180, -4], [180, 4], [174, 4], [174, -4]],
                    [[175, -1], [176, -1], [176, 1], [175, 1], [175, -1]],
                ],
                [[[-180, -4], [-174, -4], [-174, 4], [-180, 4], [-180, -4]]],
            ],
        },
        {
            "type": "GeometryCollection",
            "geometries": [
                {"type": "LineString", "coordinates": [[179, 0], [180, 0]]},
                {
                    "type": "GeometryCollection",
                    "geometries": [{"type": "LineString", "coordinates": [[-180, 0], [-179, 0]]}],
                },
                {"type": "Point", "coordinates": [-175, 2]},
            ],
        },
    ],
)
def test_split_geometry_is_preserved_through_publication(
    tmp_path: Path, geometry: dict[str, Any]
) -> None:
    project, request, data = setup_wrapped(tmp_path, geometry)
    result = execute_offline(project, request, UsageRequest(attribution_provided=True))
    assert result.status == "succeeded"
    assert result.artifact_id is not None
    artifact = read_artifact(project, result.artifact_id)
    assert artifact.data == data
    assert artifact.qa_evidence is not None
    assert artifact.qa_evidence.passed


@pytest.mark.parametrize(
    "geometry",
    [
        {"type": "LineString", "coordinates": [[179, 0], [-179, 0]]},
        {
            "type": "Polygon",
            "coordinates": [[[179, -1], [-179, -1], [-179, 1], [179, 1], [179, -1]]],
        },
        {"type": "MultiLineString", "coordinates": [[[179, 0], [180, 0]], [[0, 0], [1, 0]]]},
        {"type": "GeometryCollection", "geometries": [{"type": "Point", "coordinates": [0, 0]}]},
        {"type": "LineString", "coordinates": [[179, 0], [181, 0]]},
        {"type": "GeometryCollection", "geometries": []},
    ],
)
def test_ambiguous_or_outside_geometry_is_not_published(
    tmp_path: Path, geometry: dict[str, Any]
) -> None:
    project, request, _ = setup_wrapped(tmp_path, geometry)
    result = execute_offline(project, request, UsageRequest(attribution_provided=True))
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code == "qa_rejected"
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))
