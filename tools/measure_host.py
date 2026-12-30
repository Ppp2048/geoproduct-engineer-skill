"""Run with uv run --with psutil --with tiktoken python tools/measure_host.py [GROUP]."""

import asyncio
import json
import os
import sys
import tempfile
import time
from importlib.metadata import distributions
from pathlib import Path

import psutil
import tiktoken
from mcp import ClientSession, StdioServerParameters, stdio_client


async def measure() -> None:
    with tempfile.TemporaryDirectory() as folder:
        command = Path(sys.executable).with_name(
            "geoproduct-mcp" + (".exe" if os.name == "nt" else "")
        )
        args = ["--workspace", folder]
        if len(sys.argv) > 1:
            args += ["--group", sys.argv[1]]
        start = time.perf_counter()
        async with (
            stdio_client(StdioServerParameters(command=str(command), args=args)) as (
                reader,
                writer,
            ),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            ready = time.perf_counter() - start
            tools = (await client.list_tools()).tools
            payload = json.dumps(
                [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            if any(t.name == "geocode" for t in tools):
                result = await client.call_tool(
                    "geocode", {"text": "Sample General Hospital", "provider": "fixture"}
                )
                if result.is_error or "Sample General Hospital" not in str(result.content):
                    raise RuntimeError(str(result.content)[:250])
            elif any(t.name == "create_project_draft" for t in tools):
                result = await client.call_tool(
                    "create_project_draft",
                    {"name": "Example", "description": "Research facilities offline"},
                )
                if (
                    result.is_error
                    or not result.structured_content
                    or not result.structured_content["questions"]
                ):
                    raise RuntimeError("Draft unavailable")
            elapsed = time.perf_counter() - start
            rss = sum(p.memory_info().rss for p in psutil.Process().children(recursive=True))
            print(
                json.dumps(
                    dict(
                        init=ready,
                        first=elapsed,
                        rss=rss,
                        tools=len(tools),
                        schema_tokens=len(tiktoken.get_encoding("o200k_base").encode(payload)),
                        schema_bytes=len(payload.encode()),
                        skill_bytes=Path("skills/geoproduct-engineer/SKILL.md").stat().st_size,
                        packages=len(
                            list(
                                distributions(
                                    path=[str(next(Path(".venv").rglob("site-packages")))]
                                )
                            )
                        ),
                        env_bytes=sum(
                            p.stat().st_size for p in Path(".venv").rglob("*") if p.is_file()
                        ),
                    )
                )
            )


if __name__ == "__main__":
    asyncio.run(measure())
