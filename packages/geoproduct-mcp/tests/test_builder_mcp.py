import json
from pathlib import Path

import anyio
from mcp import Client

from geoproduct_mcp.server import create_server


def test_builder(state):
    brief = json.loads(
        (Path(__file__).resolve().parents[3] / "examples/builder-brief.json").read_bytes()
    )
    brief["goal"] = "Validate clinics bbox [72,18,73,20]"

    async def exercise():
        async with Client(create_server(state, groups=["builder"])) as client:
            assert {t.name for t in (await client.list_tools()).tools} == {
                "preview_local_project",
                "build_local_project",
            }
            proposed = await client.call_tool("preview_local_project", {"brief": brief})
            assert not proposed.is_error, proposed.content
            rejected = await client.call_tool(
                "build_local_project", {"brief": brief, "approval": "wrong"}
            )
            assert rejected.is_error
            result = await client.call_tool(
                "build_local_project",
                {"brief": brief, "approval": proposed.structured_content["approval"]},
            )
            assert not result.is_error, result.content
            assert result.structured_content["features"] == 1

    anyio.run(exercise)
