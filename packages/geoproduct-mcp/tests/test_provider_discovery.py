"""Verify real server startup and plan inspection in a fresh interpreter."""

import subprocess
import sys
from pathlib import Path


def test_pipeline_preview_keeps_provider_runtimes_unloaded(tmp_path: Path) -> None:
    spec = Path(__file__).resolve().parents[3] / "examples/pipelines/hospitals.yaml"
    script = """
import sys
from pathlib import Path
from geoproduct.engine import load_spec_file
from geoproduct.workspace import Workspace
from geoproduct_mcp.server import create_server
from geoproduct_mcp.tools.common import ServerState
from geoproduct_mcp.tools.pipelines import estimate

state = ServerState(Workspace(Path(sys.argv[1])), env={})
server = create_server(state)
assert {i.name for i in state.providers.infos()} == {
    "fixture", "nominatim", "overpass", "overture", "routing", "stac"}
calls, warnings = estimate(state, state.runner.plan(load_spec_file(Path(sys.argv[2]))))
assert not warnings and calls.network_calls == 0
sample = Path(sys.argv[2]).with_name("overture-osm-crosscheck.yaml")
calls, warnings = estimate(state, state.runner.plan(load_spec_file(sample)))
assert not calls.needs_confirmation and calls.network_calls == 0
assert bool(warnings) != state.providers.describe("overture").configured
for name in ("fixture", "overture", "http", "stac", "routing", "osm", "overpass", "nominatim"):
    assert "geoproduct.providers." + name not in sys.modules, name
assert "rasterio" not in sys.modules
assert "duckdb" not in sys.modules
"""
    subprocess.run([sys.executable, "-c", script, str(tmp_path), str(spec)], check=True, timeout=60)
