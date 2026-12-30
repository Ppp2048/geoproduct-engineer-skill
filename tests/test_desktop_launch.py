"""Exercise generated desktop launch entries with the SDK, without requiring GUI clients."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from mcp import ClientSession, StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("host", "relative"),
    [
        ("cursor", ".cursor/mcp.json"),
        ("antigravity", ".agents/mcp_config.json"),
        ("claude-desktop", None),
    ],
)
def test_desktop_launch_contract(host: str, relative: str | None, tmp_path: Path) -> None:
    work = tmp_path / "fixture workspace"
    work.mkdir()
    cmd = [sys.executable, str(ROOT / "tools/start.py"), "config", host, str(work)]
    if relative:
        cmd.append("--create")
        subprocess.run(cmd, cwd=tmp_path, check=True, timeout=30)
        target = tmp_path / relative
        raw = target.read_bytes()
        sentinel = b'{"mcpServers":{"other":{}}}'
        target.write_bytes(sentinel)
        repeat = subprocess.run(cmd, cwd=tmp_path, capture_output=True, timeout=30)
        assert repeat.returncode == 2
        assert target.read_bytes() == sentinel
    else:
        raw = subprocess.check_output(cmd, cwd=tmp_path, timeout=30)
        refused = subprocess.run([*cmd, "--create"], cwd=tmp_path, capture_output=True, timeout=30)
        assert refused.returncode == 2
        assert b"host editor" in refused.stderr
    entry = json.loads(raw)["mcpServers"]["geoproduct"]
    assert entry["args"] == ["--workspace", str(work.resolve())]
    assert Path(entry["command"]).is_absolute()
    asyncio.run(exercise(StdioServerParameters(**entry), work))


async def exercise(server: StdioServerParameters, work: Path) -> None:
    async with (
        asyncio.timeout(120),
        stdio_client(server) as streams,
        ClientSession(*streams) as client,
    ):
        await client.initialize()
        names = {t.name for t in (await client.list_tools()).tools}
        assert {
            "geocode",
            "run_geo_pipeline",
            "get_pipeline_status",
            "get_pipeline_results",
        } <= names
        error = await client.call_tool("geocode", {"provider": "missing-provider", "text": "Test"})
        assert error.is_error
        assert error.structured_content
        assert error.structured_content["error"]["code"] == "not_found"
        name = "Sample General Hospital"
        result = await client.call_tool("geocode", {"provider": "fixture", "text": name})
        assert not result.is_error
        assert name in str(result.content)
        spec = yaml.safe_load(
            (ROOT / "examples/pipelines/hospitals.yaml").read_text(encoding="utf8")
        )
        assert spec["params"]["provider"] == "fixture"
        started = await client.call_tool("run_geo_pipeline", {"spec": spec})
        assert not started.is_error
        assert started.structured_content
        run = started.structured_content["run_id"]
        while True:
            status = await client.call_tool("get_pipeline_status", {"run_id": run})
            assert not status.is_error
            assert status.structured_content
            if not status.structured_content["active"]:
                break
            await asyncio.sleep(0.1)
        results = await client.call_tool("get_pipeline_results", {"run_id": run})
        assert not results.is_error
        assert results.structured_content
        assert results.structured_content["status"] == "succeeded"
        (export,) = (work / "runs" / run / "stages" / "geojson").rglob("*.geojson")
        features = json.loads(export.read_bytes())["features"]
        assert len(features) == 5
        assert all(f["geometry"] for f in features)
