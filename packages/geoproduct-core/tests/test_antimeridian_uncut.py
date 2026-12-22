"""Explicit shortest-path splitting and replay of uncut local geometries."""

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from shapely.geometry import shape

from geoproduct.acquisition import execute_offline, read_artifact
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.source_registry import SourceRegistry, UsageRequest
from geoproduct.source_snapshots import snapshot_source

from .test_antimeridian_multipart import setup_wrapped


def setup_opt_in(
    tmp_path: Path, geometry: dict[str, Any]
) -> tuple[Path, ExecutionRequest, dict[str, Any]]:
    project, request, data = setup_wrapped(tmp_path, geometry)
    registry = SourceRegistry(tmp_path / "registry")
    source_path = registry.root / "example.json"
    source = json.loads(source_path.read_text())
    source["metadata"]["antimeridian_mode"] = "shortest-path/v1"
    source["licence"]["derivatives"] = "unrestricted"
    source_path.write_text(json.dumps(source))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    return project, request, data


@pytest.mark.parametrize(
    ("geometry", "expected_type"),
    [
        ({"type": "LineString", "coordinates": [[179, 0], [-179, 2]]}, "MultiLineString"),
        ({"type": "LineString", "coordinates": [[-179, 0], [179, 2]]}, "MultiLineString"),
        (
            {
                "type": "Polygon",
                "coordinates": [
                    [[175, -4], [-175, -4], [-175, 4], [175, 4], [175, -4]],
                    [[176, -1], [177, -1], [177, 1], [176, 1], [176, -1]],
                ],
            },
            "MultiPolygon",
        ),
    ],
)
def test_explicit_split_is_published_and_replayable(
    tmp_path: Path, geometry: dict[str, Any], expected_type: str
) -> None:
    project, request, original = setup_opt_in(tmp_path, geometry)
    raw = (project / "inputs" / "data.geojson").read_bytes()
    result = execute_offline(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.status == "succeeded"
    assert result.artifact_id is not None
    artifact = read_artifact(project, result.artifact_id)
    output = artifact.data["features"][0]["geometry"]
    assert output["type"] == expected_type
    assert len(output["coordinates"]) == 2
    assert shape(output).is_valid
    if expected_type == "MultiPolygon":
        assert shape(output).area == pytest.approx(78)
        assert sum(len(part) - 1 for part in output["coordinates"]) == 1
    assert artifact.provenance.transformations == ["antimeridian-shortest-path-split/v1"]
    assert artifact.provenance_evidence is not None
    evidence = artifact.provenance_evidence
    assert evidence.input_checksum == hashlib.sha256(raw).hexdigest()
    assert (
        json.loads(base64.b64decode(evidence.processing_parameters["captured_input_base64"]))
        == original
    )
    assert evidence.processing_parameters["antimeridian_normalization"]["changed_features"] == 1
    assert artifact.qa_evidence is not None
    assert artifact.qa_evidence.passed


@pytest.mark.parametrize(
    "geometry",
    [
        {"type": "LineString", "coordinates": [[0, 0], [180, 0]]},
        {"type": "LineString", "coordinates": [[179, 0, 1], [-179, 0, 2]]},
        {"type": "LineString", "coordinates": [[179, 0], [-179, 1], [179, 2]]},
        {"type": "LineString", "coordinates": [[180, 0], [-179, 1]]},
        {"type": "MultiLineString", "coordinates": [[[179, 0], [-179, 0]]]},
        {
            "type": "Polygon",
            "coordinates": [
                [[175, -4], [-175, -4], [-175, 4], [175, 4], [175, -4]],
                [[179, -1], [-179, -1], [-179, 1], [179, 1], [179, -1]],
            ],
        },
    ],
)
def test_ambiguous_or_unsupported_normalization_fails_closed(
    tmp_path: Path, geometry: dict[str, Any]
) -> None:
    project, request, _ = setup_opt_in(tmp_path, geometry)
    result = execute_offline(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.error is not None
    assert result.error.code == "antimeridian_rejected"
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


@pytest.mark.parametrize("permission", ["undeclared", "denied"])
def test_split_requires_explicit_allowed_derivatives(tmp_path: Path, permission: str) -> None:
    geometry = {"type": "LineString", "coordinates": [[179, 0], [-179, 0]]}
    project, request, _ = setup_opt_in(tmp_path, geometry)
    if permission == "denied":
        registry = SourceRegistry(tmp_path / "registry")
        source_path = registry.root / "example.json"
        source = json.loads(source_path.read_text())
        source["licence"]["derivatives"] = "restricted"
        source_path.write_text(json.dumps(source))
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


def test_tampered_original_input_is_rejected(tmp_path: Path) -> None:
    geometry = {"type": "LineString", "coordinates": [[179, 0], [-179, 0]]}
    project, request, _ = setup_opt_in(tmp_path, geometry)
    result = execute_offline(
        project, request, UsageRequest(attribution_provided=True, derivatives=True)
    )
    assert result.artifact_id is not None
    path = project / "data" / "artifacts" / f"{result.artifact_id}.json"
    payload = json.loads(path.read_text())
    payload["provenance_evidence"]["processing_parameters"]["captured_input_base64"] = (
        base64.b64encode(b"{}").decode()
    )
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="antimeridian source evidence"):
        read_artifact(project, result.artifact_id)


def test_normalization_publication_failure_preserves_existing_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from uuid import uuid4

    geometry = {"type": "LineString", "coordinates": [[179, 0], [-179, 0]]}
    project, request, _ = setup_opt_in(tmp_path, geometry)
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
