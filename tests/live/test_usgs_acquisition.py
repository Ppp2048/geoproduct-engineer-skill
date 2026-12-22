"""Opt-in, single-request live USGS acquisition and artifact verification."""

import os
from pathlib import Path

import pytest

from geoproduct.acquisition import execute_source, read_artifact
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.project import AreaOfInterest, OutputRequirements, ProjectSpec, create_project
from geoproduct.source_registry import LicenceTerms, SourceRecord, SourceRegistry, UsageRequest
from geoproduct.source_snapshots import snapshot_source

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("GEOPRODUCT_USGS_LIVE") != "1", reason="live USGS opt-in"),
]


def test_live_usgs_capture_and_reopen(tmp_path: Path) -> None:
    world = AreaOfInterest(bbox=(-180, -90, 180, 90))
    spec = ProjectSpec(
        name="USGS live verification",
        description="Read-only provider smoke test",
        purpose="Verify acquisition",
        audience="Developers",
        area=world,
        crs="EPSG:4326",
        layers=["earthquakes"],
        map_category="thematic",
        style="none",
        output=OutputRequirements(formats=["geojson"]),
        quality="Validate structure and provenance",
        source_preferences=["USGS"],
        licensing="Review USGS and contributing-network terms",
        attribution="Credit USGS and contributing sources",
        budget="No paid services",
        external_services="allowed",
        privacy="No personal data",
        offline=False,
    )
    project = create_project(tmp_path / "projects", spec)
    registry = SourceRegistry(tmp_path / "registry")
    registry.register(
        SourceRecord(
            source_id="usgs-live",
            name="USGS earthquake summary",
            publisher="USGS",
            category="earthquakes",
            location="https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_week.geojson",
            coverage_bbox=world,
            formats=["geojson"],
            crs="EPSG:4326",
            connector="usgs-earthquake-feed",
            metadata={"snapshot_mode": "capture"},
            licence=LicenceTerms(
                name="USGS information policy; contributor terms require review",
                reference="https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits",
                access="unrestricted",
                credentials="not_applicable",
                attribution="restricted",
                attribution_text="USGS and contributing seismic networks",
            ),
        )
    )
    snapshot = snapshot_source(project, registry, "usgs-live")
    request = ExecutionRequest(
        project_id=spec.project_id,
        source_id="usgs-live",
        snapshot_digest=snapshot.digest,
        connector_id="usgs-earthquake-feed",
        deadline_seconds=60,
        max_bytes=1_000_000,
    )
    result = execute_source(project, request, UsageRequest(attribution_provided=True))
    assert result.status == "succeeded", result.error
    assert result.artifact_id is not None
    artifact = read_artifact(project, result.artifact_id)
    assert artifact.qa_evidence is not None
    assert artifact.qa_evidence.passed
    assert artifact.provenance_evidence is not None
    assert artifact.provenance_evidence.input_checksum
    assert artifact.provenance_evidence.processing_parameters["captured_input_base64"]
    print(
        f"USGS live: {artifact.qa.feature_count} features, "
        f"input {artifact.provenance_evidence.input_checksum}"
    )
