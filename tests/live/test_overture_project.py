"""Opt-in public project acquisition. Review the operator catalogue before running."""

import os
from datetime import date
from pathlib import Path

import pytest

from geoproduct.acquisition import acquire_source, read_artifact
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.project import AreaOfInterest, OutputRequirements, ProjectSpec, create_project
from geoproduct.providers.base import Theme
from geoproduct.providers.overture_settings import from_env
from geoproduct.source_registry import LicenceTerms, SourceRecord, SourceRegistry, UsageRequest
from geoproduct.source_snapshots import snapshot_source


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("GEOPRODUCT_LIVE_OVERTURE_PROJECT") != "1",
    reason="requires separate project Overture approval",
)
@pytest.mark.parametrize(
    ("theme", "kind"),
    [("places", "place"), ("buildings", "building"), ("transportation", "segment")],
)
def test_project_capture(tmp_path: Path, theme: Theme, kind: str) -> None:
    _capture(tmp_path, theme, kind)


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("GEOPRODUCT_LIVE_DIVISIONS_PROJECT") != "1", reason="requires divisions approval"
)
def test_live_division_project(tmp_path: Path) -> None:
    _capture(tmp_path, "divisions", "division_area")


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("GEOPRODUCT_LIVE_TIME_PROJECT") != "1", reason="requires dated places approval"
)
def test_live_source_window(tmp_path: Path) -> None:
    _capture(tmp_path, "places", "place", dated=True)


def _capture(tmp_path: Path, theme: Theme, kind: str, *, dated: bool = False) -> None:
    catalog = from_env(os.environ)
    assert catalog
    terms = catalog.themes[theme]
    spec = ProjectSpec(
        name="Monaco check",
        description="Verify Overture capture",
        purpose="QA",
        audience="Developers",
        area=AreaOfInterest(
            bbox=(7.4174, 43.7292, 7.4285, 43.7331)
            if theme == "divisions"
            else (7.421, 43.731, 7.422, 43.732)
        ),
        crs="EPSG:4326",
        layers=[theme],
        map_category="thematic",
        style="none",
        output=OutputRequirements(formats=["geojson"]),
        quality="Check whole features",
        source_preferences=["Overture"],
        licensing=terms.licence,
        attribution="Use supplied credits",
        budget="Public data",
        privacy="Public AOI",
        offline=False,
        external_services="allowed",
    )
    project = create_project(tmp_path / "projects", spec)
    registry = SourceRegistry(tmp_path / "registry")
    registry.register(
        SourceRecord(
            source_id="monaco",
            name="Monaco",
            publisher="Overture Maps Foundation",
            category=theme,
            connector="overture",
            location=f"s3://overturemaps-us-west-2/release/{catalog.release}/theme={theme}/type={kind}/",
            coverage_bbox=AreaOfInterest(bbox=(-180, -90, 180, 90)),
            formats=["geojson"],
            crs="EPSG:4326",
            metadata={
                **({"temporal_basis": "any_source_update_utc"} if dated else {}),
                "release": catalog.release,
                "aoi_selection": "within",
                "spatial_index": "true",
            },
            licence=LicenceTerms(
                identifier=terms.licence,
                access="unrestricted",
                credentials="not_applicable",
                derivatives="unrestricted",
                attribution="restricted",
                attribution_text=terms.attribution,
            ),
        )
    )
    snapshot = snapshot_source(project, registry, "monaco")
    request = ExecutionRequest(
        project_id=spec.project_id,
        source_id="monaco",
        snapshot_digest=snapshot.digest,
        connector_id="overture",
        deadline_seconds=60,
        max_bytes=1_000_000,
        temporal_start=date(2026, 12, 7) if dated else None,
        temporal_end=date(2026, 12, 7) if dated else None,
    )
    artifact = acquire_source(
        project, request, UsageRequest(derivatives=True, attribution_provided=True)
    )
    result = read_artifact(project, artifact.artifact_id)
    assert result == artifact
    assert result.provenance_evidence
    assert result.qa_evidence
    assert result.qa_evidence.passed
    assert result.qa.feature_count > 0
    if dated:
        assert (
            int(result.provenance_evidence.processing_parameters["retrieval"]["excluded_time"]) > 0
        )
    print(
        theme,
        result.qa.feature_count,
        result.provenance_evidence.processing_parameters["retrieval"],
    )
