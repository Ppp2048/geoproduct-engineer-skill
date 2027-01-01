"""Reject ambiguous provenance before contacting a provider or publishing files."""

from pathlib import Path

import pytest

from geoproduct.engine import RecordSet, StandaloneContext
from geoproduct.errors import GeoProductError
from geoproduct.schemas import ErrorCode
from geoproduct.stages import builtin_registry
from geoproduct.workspace import Workspace

STAGES = {s.name: s for s in builtin_registry()}
RASTER = dict(
    crs="EPSG:4326",
    bbox=[0, 0, 8, 8],
    collection="synthetic",
    item="scene",
    asset="dem",
    start="2025-01-01T00:00:00Z",
    end="2025-01-03T00:00:00Z",
)
ROUTE = dict(crs="EPSG:4326", engine="valhalla", profile="pedestrian", data_version="v1")


@pytest.mark.parametrize(
    ("name", "params"),
    [
        ("enrich.route", {**ROUTE, "destination": [1, 2]}),
        ("spatial.isochrone", {**ROUTE, "minutes": 5}),
        ("enrich.raster_sample", RASTER),
        ("enrich.zonal_stats", RASTER),
        ("export.geopackage", {}),
        ("export.geoparquet", {}),
        ("export.pmtiles", {}),
        ("report.diff", {"baseline": {"stage": "old"}}),
    ],
)
@pytest.mark.parametrize("kind", ["source", "evidence"])
def test_duplicate_provenance(
    tmp_path: Path, name: str, params: dict[str, object], kind: str
) -> None:
    source = dict(id="s", type="user_file", title="List", url_or_ref="fixture")
    ev = dict(id="e", source_id="s", supports=["name"])
    geom = {"type": "Point", "coordinates": [1, 1]}
    if name == "enrich.zonal_stats":
        geom = {"type": "Polygon", "coordinates": [[[1, 1], [2, 1], [2, 2], [1, 1]]]}
    data = RecordSet.model_validate(
        dict(
            records=[dict(id="x", geometry=geom)],
            sources=[source, {**source, "title": "Other"}] if kind == "source" else [source],
            evidence=[ev, {**ev, "supports": ["geometry"]}] if kind == "evidence" else [ev],
        )
    )
    out = tmp_path / "out"
    out.mkdir()
    ctx = StandaloneContext(Workspace(tmp_path / "ws").ensure(), out, refs={"old": RecordSet()})
    stage = STAGES[name]
    with pytest.raises(GeoProductError, match=f"Duplicate {kind} id") as exc:
        stage(ctx, data, stage.params.model_validate(params))
    assert exc.value.code == ErrorCode.invalid_input
    assert not list(out.iterdir())
