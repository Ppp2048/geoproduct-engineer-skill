"""Opt-in public S3 scan. See docs/configuration.md for terms and transfer caveats."""

import json
import os
from pathlib import Path

import pytest
from shapely.geometry import box

from geoproduct.engine import RecordSet, Runner, parse_spec
from geoproduct.geo.shapes import to_shape
from geoproduct.providers.overture_settings import from_env
from geoproduct.providers.registry import builtin_providers
from geoproduct.schemas import RunStatus
from geoproduct.workspace import Workspace


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("GEOPRODUCT_LIVE_OVERTURE") != "1",
    reason="public Overture scan requires GEOPRODUCT_LIVE_OVERTURE=1",
)
def test_live_divisions(tmp_path: Path) -> None:
    catalog = from_env(os.environ)
    assert catalog
    assert catalog.network
    assert not catalog.directory
    assert catalog.release != "sample-town-v1"
    assert "divisions" in catalog.themes
    terms = catalog.themes["divisions"]
    bbox = (7.421, 43.731, 7.422, 43.732)
    spec = parse_spec(f"""
apiVersion: geoproduct/v1
kind: Pipeline
name: monaco-divisions
stages:
  - id: divisions
    uses: collect.features
    with:
      provider: overture
      theme: divisions
      release: "{catalog.release}"
      area: {{bbox: {list(bbox)}}}
      tags: {{type: division_area}}
      limit: 20
""")
    workspace = Workspace(tmp_path)
    runner = Runner(workspace, providers=builtin_providers(workspace, os.environ))
    run = runner.run(spec)
    assert run.status == RunStatus.succeeded, run.error
    manifest = tmp_path / "runs" / run.run_id / "stages/divisions/manifest.json"
    (usage,) = json.loads(manifest.read_bytes())["providers"]
    assert usage["requests"] == 1
    assert not usage["cache_hits"]
    assert usage["data_timestamp"] == catalog.release
    assert usage["licence"] == terms.licence == "ODbL-1.0"
    assert usage["attribution"] == terms.attribution
    output = Runner(workspace).output(run.run_id, "divisions")
    assert isinstance(output, RecordSet)
    records = output.records
    assert records
    assert len({r.external_ids["gers"] for r in records}) == len(records)
    for record in records:
        assert record.geometry is not None
        shape = to_shape(record.geometry)
        assert shape.is_valid
        assert shape.intersects(box(*bbox))
        assert record.attributes["overture_sources"].evidence_ids
    print(f"{catalog.release}: reopened {len(records)} division areas")
