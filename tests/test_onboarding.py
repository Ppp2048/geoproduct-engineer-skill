"""Offline harness routing and host configuration boundaries."""

import json
import runpy
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "tools/start.py"
api = runpy.run_path(str(SCRIPT))


@pytest.mark.parametrize(
    ("task", "intent"),
    [
        ("Explain geocoding", "advice"),
        ("validate GeoJSON", "validate"),
        ("geocode five addresses", "geocode"),
        ("generate buffers", "buffer"),
        ("weekly inventory", "recurring"),
        ("research hospitals nationwide", "research"),
        ("something else", "clarify"),
    ],
)
def test_route(task: str, intent: str) -> None:
    plan = api["route"](task, {}, set())
    assert plan["intent"] == intent
    assert not plan["executed"]
    if intent == "advice":
        assert plan["components"] == ["skill"]
        assert not plan["questions"]


def test_constraints() -> None:
    route = api["route"]
    assert route("check file", {"input": "ds_abc"}, {"validate_dataset"})["questions"] == {}
    assert route("check file", {"input": "a.geojson"}, set())["questions"].keys() == {"crs"}
    assert route("offline geocode", {}, {"geocode"})["providers"] == []
    with pytest.raises(ValueError, match="Conflicting"):
        route("offline geocode", {"external_services": "allowed"}, set())
    assert route("geocode addresses", {"input": "supplied"}, {"geocode"})["blockers"]


def test_configs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = tmp_path / "server with spaces"
    app.touch()
    config = api["config"]
    monkeypatch.setitem(config.__globals__, "executable", lambda _: app)
    for host in api["HOSTS"]:
        snippet = config(host, tmp_path, [])
        if host == "codex":
            entry = tomllib.loads(snippet)["mcp_servers"]["geoproduct"]
        else:
            entry = json.loads(snippet)["mcpServers"]["geoproduct"]
        assert entry["command"] == str(app)
        assert entry["args"] == ["--workspace", str(tmp_path.resolve())]
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["start", "config", "claude-code", str(tmp_path), "--create"])
    assert api["main"]() == 0
    target = tmp_path / ".mcp.json"
    target.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        api["main"]()
    assert target.read_bytes() == b"existing"


def test_advice_without_packages() -> None:
    result = subprocess.run(
        [sys.executable, "-S", str(SCRIPT), "plan", "Explain a map"],
        capture_output=True,
        check=True,
    )
    assert json.loads(result.stdout)["components"] == ["skill"]


def test_file(tmp_path: Path) -> None:
    path = tmp_path / "points.geojson"
    for lon, status in [(1, "validated"), (181, "rejected")]:
        path.write_text(
            json.dumps(
                {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "id": "one",
                            "properties": {},
                            "geometry": {"type": "Point", "coordinates": [lon, 2]},
                        }
                    ],
                }
            )
        )
        assert api["check"](path, "EPSG:4326")["qa"]["status"] == status
    path.write_bytes(b" " * 1000001)
    with pytest.raises(ValueError, match="1 MB"):
        api["check"](path, "EPSG:4326")


def test_network_requirements() -> None:
    route = api["route"]
    assert "external_services" in route("weekly inventory", {}, set())["questions"]
    assert "external_services" not in route("offline weekly inventory", {}, set())["questions"]
    with pytest.raises(ValueError, match="Unknown network permission"):
        route("research", {"external_services": ["allowed"]}, set())
    assert (
        "External lookup needs explicit permission."
        in route("research", {"external_services": "approval_required"}, set())["blockers"]
    )


def test_project_route_requires_discovery() -> None:
    route = api["route"]
    assert route("Start an offline project", {}, set())["components"] == ["cli:plan"]
    assert route("Start an offline project", {}, {"create_project_draft"})["components"] == [
        "mcp:create_project_draft"
    ]


def test_overture_route(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEOPRODUCT_OVERTURE_CATALOG", raising=False)
    monkeypatch.delenv("GEOPRODUCT_USER_AGENT", raising=False)
    route = api["route"]
    assert route("Explain Overture", {}, set())["components"] == ["skill"]
    plan = route("Collect Overture places", {}, set())
    assert plan["providers"] == ["overture"]
    assert "pipeline" in plan["components"]
    assert {"release", "theme", "access", "licensing", "area"} <= plan["questions"].keys()
    assert not plan["executed"]
    remote = route("Get Overture buildings", {"access": "network"}, set())
    assert "external_services" in remote["questions"]
    assert "External lookup needs explicit permission." in remote["blockers"]
    assert any("USER_AGENT" in blocker for blocker in remote["blockers"])
    with pytest.raises(ValueError, match="offline"):
        route("Get Overture buildings offline", {"access": "network"}, set())
    for invalid in ({"release": "latest"}, {"theme": "sql"}, {"access": "other"}):
        with pytest.raises(ValueError, match="Overture"):
            route("Get Overture places", invalid, set())
    sample = route("Get Overture places", {"release": "sample-town-v1", "theme": "places"}, set())
    assert sample["offline"]
    assert sample["questions"].keys() == {"area"}


def test_overture_doctor_and_check_agree() -> None:
    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args], text=True, capture_output=True, timeout=30
        )

    diagnosis = json.loads(run("doctor").stdout)["overture"]
    probe = run("check", "--provider", "overture")
    assert json.loads(probe.stdout) == diagnosis
    assert probe.returncode == int(bool(diagnosis["missing"]))
    assert diagnosis["available"] == (not diagnosis["missing"])
    assert run("check", "--provider", "overture", "input.geojson").returncode == 2
    assert run("check", "input.geojson").returncode == 2


@pytest.mark.parametrize("missing", ["duckdb_extension_httpfs", "fsspec"])
def test_partial_overture_install(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    import importlib.util

    monkeypatch.setattr(importlib.util, "find_spec", lambda n: None if n == missing else object())
    assert api["doctor"]()["overture"]["missing"] == [missing]
    plan = api["route"]("Collect Overture", {}, set())
    assert any("extra overture" in blocker for blocker in plan["blockers"])


def test_pdf_route_respects_offline_and_discovery() -> None:
    route = api["route"]
    tools = {"register_source", "fetch_source_data", "create_dataset"}
    remote = {"input": "https://example.org/report.pdf"}
    assert "external_services" in route("Check a PDF", remote, tools)["questions"]
    plan = route("Verify PDF offline", remote, tools)
    assert any("local copy" in message for message in plan["blockers"])
    assert plan["executed"] is False
    assert route("Explain PDF extraction", {}, tools)["intent"] == "advice"
    assert route("Read a PDF", {}, tools)["intent"] == "pdf"
    assert "tools/list" in route("Read a PDF", {}, set())["blockers"][-1]


def test_metric_buffer_route() -> None:
    plan = api["route"](
        "Buffer these roads by 100 metres", {}, {"create_geo_pipeline", "run_geo_pipeline"}
    )
    assert plan["requirements"]["distance"] == "100 m"
    assert plan["questions"].keys() == {"crs", "input"}
    assert not plan["blockers"]
    assert "spatial.buffer" in plan["reason"]
    assert not plan["executed"]
    assert "distance" in api["route"]("Buffer roads by -1 m", {}, set())["questions"]
    assert "distance" in api["route"]("Buffer 100 or 200 metres", {}, set())["questions"]
    assert api["route"]("Buffer roads by 100 m", {"crs": "EPSG:3857"}, set())["blockers"]


def test_planner_parity(tmp_path: Path) -> None:
    import anyio
    from mcp import Client

    from geoproduct.workspace import Workspace
    from geoproduct_mcp.server import create_server
    from geoproduct_mcp.tools.common import ServerState

    cases = {
        "formats": [
            "Make a GeoParquet file",
            "Create a gpkg",
            "Produce GeoPackage",
            "Give me parquet",
            "Make vector tiles",
            "PMTiles",
            "save to Geo Parquet",
            "write a parquet file",
        ],
        "diff": [
            "Compare this month's buildings with last month's",
            "Compare trees with last week",
            "compare this with a previous run",
            "compare parcels with an earlier snapshot",
            "what changed since 2020",
            "changes since yesterday",
        ],
        "pdf": ["compare two PDFs", "verify a PDF"],
        "buffer": ["buffer the routes", "buffers around roads"],
        "preview": ["show it on a map", "map of the results", "interactive map"],
        "raster": [
            "Average rainfall per district from satellite data",
            "sample elevation",
            "Read DEM",
            "calculate NDVI",
            "temperature from imagery",
            "mean temperature per polygon",
            "average rainfall by district",
            "satellite imagery",
            "get elevation",
        ],
        "clarify": [
            "compare prices",
            "make a file",
            "give me flooring",
            "a satellite phone",
            "map of ideas",
            "district budget",
        ],
        "project": ["start a raster project"],
        "advice": ["explain vector tiles", "how do I compare two PDFs"],
        "validate": ["validate my GeoParquet"],
        "travel": ["route between sites"],
    }

    async def check() -> None:
        state = ServerState(Workspace(tmp_path).ensure(), env={})
        async with Client(create_server(state, groups=["projects"])) as client:
            for intent, goals in cases.items():
                for goal in goals:
                    assert api["route"](goal, {}, set())["intent"] == intent, goal
                    result = await client.get_prompt("plan_geographic_project", {"goal": goal})
                    assert f'"intent": "{intent}"' in str(result.messages[0].content), goal

    anyio.run(check)
