"""Opt-in real host checks. Run from a combined onboarding + scoped server checkout."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from queue import Queue
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]


def config(host: str, work: Path, *groups: str) -> str:
    args = [sys.executable, str(ROOT / "tools/start.py"), "config", host, str(work)]
    for group in groups:
        args.extend(["--group", group])
    return subprocess.check_output(args, text=True, timeout=75)


def claude(binary: str, home: Path, work: Path) -> None:
    entry = json.loads(config("claude-code", work, "geography"))["mcpServers"]["geoproduct"]
    env = dict(
        os.environ, CLAUDE_CONFIG_DIR=str(home), CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1"
    )
    for command in (["add-json", "geoproduct", json.dumps(entry), "--scope", "local"], ["list"]):
        result = subprocess.run(
            [binary, "mcp", *command],
            cwd=work,
            env=env,
            timeout=90,
            check=True,
            capture_output=True,
            encoding="utf8",
        )
    if not any(
        line.startswith("geoproduct:") and line.rstrip().endswith("Connected")
        for line in result.stdout.splitlines()
    ):
        raise RuntimeError("Claude Code did not report a connected geoproduct server")
    print("Claude Code local registration and connection passed")


def codex(binary: str, home: Path, work: Path) -> None:
    settings = config("codex", work, "geography", "pipelines")
    (home / "config.toml").write_text(settings + "startup_timeout_sec = 60\n", encoding="utf8")
    with subprocess.Popen(
        [binary, "app-server"],
        cwd=work,
        env=dict(os.environ, CODEX_HOME=str(home)),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf8",
    ) as proc:
        try:
            exercise(proc, work)
        finally:
            if proc.stdin:
                proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)


def exercise(proc: subprocess.Popen[str], work: Path) -> None:
    replies: Queue[str] = Queue()

    def reader() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            replies.put(line)
        replies.put("")

    threading.Thread(target=reader, daemon=True).start()
    counter = 0

    def rpc(method: str, **params: Any) -> dict[str, Any]:
        nonlocal counter
        counter += 1
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
        if method != "initialized":
            msg["id"] = counter
        assert proc.stdin is not None
        print(json.dumps(msg), file=proc.stdin, flush=True)
        if "id" not in msg:
            return {}
        deadline = time.monotonic() + 90
        while line := replies.get(timeout=max(0.0, deadline - time.monotonic())):
            reply = json.loads(line)
            if reply.get("id") == counter and "method" not in reply:
                if "error" in reply:
                    raise RuntimeError(f"Codex refused {method}")
                return dict(reply["result"])
        raise RuntimeError("Codex closed the connection")

    rpc(
        "initialize",
        clientInfo={"name": "geo_check", "version": "1"},
        capabilities={"experimentalApi": True},
    )
    rpc("initialized")
    skills = rpc("skills/list", cwds=[str(work)])["data"]
    if not any(
        s["name"] == "geoproduct-engineer" and s["enabled"] for d in skills for s in d["skills"]
    ):
        raise RuntimeError("Skill discovery failed")
    tid = rpc("thread/start", cwd=str(work), ephemeral=True, sandbox="read-only")["thread"]["id"]
    servers = rpc("mcpServerStatus/list", threadId=tid, serverName="geoproduct")["data"]
    if len(servers) != 1 or len(servers[0]["tools"]) != 10:
        raise RuntimeError("Unexpected tool inventory")

    def call(tool: str, **args: Any) -> dict[str, Any]:
        result = rpc(
            "mcpServer/tool/call", threadId=tid, server="geoproduct", tool=tool, arguments=args
        )
        if result.get("isError"):
            raise RuntimeError(f"Tool failed: {tool}")
        return dict(result["structuredContent"])

    name = "Sample General Hospital"
    if name not in str(call("geocode", provider="fixture", text=name)):
        raise RuntimeError("Unexpected fixture result")
    spec = yaml.safe_load((ROOT / "examples/pipelines/hospitals.yaml").read_text(encoding="utf8"))
    if spec["params"]["provider"] != "fixture":
        raise RuntimeError("Expected the offline hospital example")
    run = call("run_geo_pipeline", spec=spec)["run_id"]
    deadline = time.monotonic() + 120
    while call("get_pipeline_status", run_id=run)["active"]:
        if time.monotonic() > deadline:
            call("cancel_geo_pipeline", run_id=run)
            raise TimeoutError("Fixture pipeline did not finish")
        time.sleep(0.5)
    if call("get_pipeline_results", run_id=run)["status"] != "succeeded":
        raise RuntimeError("Fixture pipeline failed")
    folder = work / "runs" / run / "stages" / "geojson"
    (export,) = folder.rglob("*.geojson")
    features = json.loads(export.read_bytes())["features"]
    if len(features) != 5 or not all(f["geometry"] for f in features):
        raise RuntimeError("Unexpected export")
    print("Codex skill, ten scoped tools, offline geocode and five exported geometries passed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=("codex", "claude-code"))
    parser.add_argument("--binary", type=Path, required=True)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    if os.name == "nt" and binary.suffix.lower() != ".exe":
        parser.error("Supply the native executable, not a shell wrapper")
    with tempfile.TemporaryDirectory() as tmp:
        home, work = Path(tmp) / "profile", Path(tmp) / "work"
        work.mkdir()
        shutil.copytree(ROOT / "skills/geoproduct-engineer", home / "skills/geoproduct-engineer")
        (codex if args.host == "codex" else claude)(str(binary), home, work)


if __name__ == "__main__":
    main()
