"""Local harness adapter. Suggestions carry no authority to install, fetch or publish."""

import argparse
import hashlib
import importlib.util
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / ".venv" / ("Scripts" if os.name == "nt" else "bin")
HOSTS = ("codex", "claude-code", "claude-desktop", "cursor", "antigravity", "generic")
# The checkout planner must also run before the workspace is installed.

_planner = runpy.run_path(str(ROOT / "packages/geoproduct-core/src/geoproduct/routing.py"))
INTENTS = _planner["INTENTS"]


def executable(name: str) -> Path:
    return BIN / (name + (".exe" if os.name == "nt" else ""))


overture_extra = _planner["overture_extra"]


def doctor() -> dict[str, Any]:
    return {
        "python": sys.version.split()[0],
        "uv": shutil.which("uv"),
        "cli": executable("geoproduct").is_file(),
        "server": executable("geoproduct-mcp").is_file(),
        "host_commands": [
            name for name in ("codex", "claude", "cursor", "agy") if shutil.which(name)
        ],
        "optional_in_current_python": [
            name
            for name in ("duckdb", "pyarrow", "pypdf", "rasterio")
            if importlib.util.find_spec(name)
        ],
        "overture": overture_extra(),
        "skill": (ROOT / "skills/geoproduct-engineer/SKILL.md").is_file(),
        "network": "not probed",
        "mcp_connection": "requires client discovery",
    }


def route(
    text: str, known: dict[str, Any], tools: set[str], intent: str | None = None
) -> dict[str, Any]:
    env = doctor()
    plan: dict[str, Any] = _planner["route"](
        text, known, tools, intent, cli=env["cli"], server=env["server"]
    )
    return plan


def config(host: str, workspace: Path, groups: list[str]) -> str:
    command = executable("geoproduct-mcp")
    if not command.is_file() or not workspace.is_dir():
        raise ValueError("Install the local server and supply an existing dedicated workspace")
    args = ["--workspace", str(workspace.resolve())]
    if groups:
        help_text = subprocess.check_output([str(command), "--help"], text=True, timeout=45)
        if "--group" not in help_text:
            raise ValueError("Scoped discovery unavailable. Refusing to widen the requested scope.")
        for group in dict.fromkeys(groups):
            args.extend(["--group", group])
    entry = {"command": str(command), "args": args}
    if host == "codex":
        return "[mcp_servers.geoproduct]\n" + "\n".join(
            f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in entry.items()
        )
    if host == "claude-code":
        entry["type"] = "stdio"
    return json.dumps({"mcpServers": {"geoproduct": entry}}, indent=2)


def check(path: Path, crs: str) -> dict[str, Any]:
    from geoproduct.acquisition import validate_geojson
    from geoproduct.local_geojson import parse_geojson

    if not path.is_file() or path.is_symlink():
        raise ValueError("Choose a regular input file")
    with path.open("rb") as stream:
        raw = stream.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError("One-shot input exceeds 1 MB")
    report = validate_geojson(parse_geojson(raw), crs)
    return {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "qa": report.model_dump(mode="json"),
        "limits": "Checks declared structure and geometry only. No real-world verification.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("doctor")
    plan = sub.add_parser("plan")
    plan.add_argument("task")
    plan.add_argument("--intent", choices=INTENTS)
    plan.add_argument("--known", default="{}")
    plan.add_argument("--tool", action="append", default=[])
    plan.add_argument("--draft", metavar="NAME")
    setup = sub.add_parser("setup")
    setup.add_argument("package", choices=["core", "mcp"])
    setup.add_argument("--apply", action="store_true")
    conf = sub.add_parser("config")
    conf.add_argument("host", choices=HOSTS)
    conf.add_argument("workspace", type=Path)
    conf.add_argument(
        "--create", action="store_true", help="create a new project-local host file only"
    )
    conf.add_argument(
        "--group",
        choices=["sources", "geography", "quality", "records", "pipelines", "projects"],
        action="append",
        default=[],
    )
    validate = sub.add_parser("check")
    validate.add_argument("path", type=Path, nargs="?")
    validate.add_argument("--provider", choices=["overture"])
    validate.add_argument("--crs", choices=["EPSG:4326", "EPSG:3857"])
    sub.add_parser("demo").add_argument("--map-preview", type=Path, metavar="NEW.html")
    args = parser.parse_args()
    result: dict[str, Any]
    if args.action == "doctor":
        result = doctor()
    elif args.action == "plan":
        known = json.loads(args.known)
        result = route(args.task, known, set(args.tool), args.intent)
        if args.draft:
            from geoproduct.project import ProjectSpec, answer

            spec = ProjectSpec(name=args.draft, description=args.task)
            for key, value in known.items():
                if key in {
                    "purpose",
                    "area",
                    "layers",
                    "crs",
                    "quality",
                    "external_services",
                    "licensing",
                    "output",
                }:
                    spec = answer(spec, key, value)
            if result["offline"]:
                spec = answer(spec, "offline", True)
            result["draft"] = spec.model_dump(mode="json")
    elif args.action == "setup":
        cmd = [
            "uv",
            "sync",
            "--locked",
            "--inexact",
            "--no-dev",
            "--package",
            "geoproduct-" + args.package,
        ]
        if args.apply:
            if (ROOT / ".venv").is_symlink() or (ROOT / ".venv").is_junction():
                raise ValueError("Refusing redirected environment")
            subprocess.run(
                cmd,
                cwd=ROOT,
                env={**os.environ, "UV_PROJECT_ENVIRONMENT": str(ROOT / ".venv")},
                check=True,
            )
        result = {"command": cmd, "applied": args.apply}
    elif args.action == "config":
        snippet = config(args.host, args.workspace, args.group)
        if not args.create:
            print(snippet)
        else:
            paths = {
                "claude-code": ".mcp.json",
                "cursor": ".cursor/mcp.json",
                "antigravity": ".agents/mcp_config.json",
                "codex": ".codex/config.toml",
            }
            if args.host not in paths:
                raise ValueError("Use the host editor for this client")
            target = Path.cwd() / paths[args.host]
            if (
                target.parent.is_symlink()
                or target.parent.is_junction()
                or Path.cwd() == Path.home()
            ):
                raise ValueError("Choose a dedicated project folder")
            target.parent.mkdir(exist_ok=True)
            with target.open("x", encoding="utf-8") as handle:
                handle.write(snippet + "\n")
            print(json.dumps({"created": str(target)}))
        return 0
    elif args.action == "check":
        if args.provider:
            if args.path is not None or args.crs is not None:
                raise ValueError("Do not mix provider checks and local file checks")
            extra = overture_extra()
            print(json.dumps(extra))
            return int(not extra["available"])
        if args.path is None or args.crs is None:
            raise ValueError("File checks require a path and explicit --crs")
        result = check(args.path, args.crs)
    else:
        from geoproduct.engine import Runner, load_spec_file
        from geoproduct.schemas import RunStatus
        from geoproduct.workspace import Workspace

        with tempfile.TemporaryDirectory() as folder:
            from geoproduct.schemas import StageSpec

            spec = load_spec_file(ROOT / "examples/pipelines/hospitals.yaml")
            if args.map_preview:
                if args.map_preview.suffix.lower() != ".html":
                    raise ValueError("Choose a new .html file")
                spec.stages.append(
                    StageSpec(
                        id="preview",
                        uses="export.map_preview",
                        input="scored",
                        with_={"title": "Sample Town | Synthetic health facilities"},
                    )
                )
            record = Runner(Workspace(Path(folder))).run(spec)
            if record.status != RunStatus.succeeded:
                raise ValueError("Fixture pipeline failed")
            output = Path(folder) / "runs" / record.run_id / "stages" / "geojson"
            (exported,) = output.rglob("*.geojson")
            data = json.loads(exported.read_bytes())
            if not data["features"] or any(not f.get("geometry") for f in data["features"]):
                raise ValueError("Missing fixture geometry")
            result = {
                "features": len(data["features"]),
                "sha256": hashlib.sha256(exported.read_bytes()).hexdigest(),
                "run": record.run_id,
                "status": record.status,
                "synthetic": True,
                "retained": False,
            }
            if args.map_preview:
                preview = output.parent / "preview" / "preview.html"
                html = preview.read_bytes()
                with args.map_preview.open("xb") as target:
                    target.write(html)
                result.update(map_preview=str(args.map_preview), retained=True)
    print(json.dumps(result, ensure_ascii=False))
    return int(result.get("qa", {}).get("status") == "rejected")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, ImportError, subprocess.SubprocessError, RecursionError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(2)
