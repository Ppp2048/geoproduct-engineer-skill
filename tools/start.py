"""Local harness adapter. Suggestions carry no authority to install, fetch or publish."""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / ".venv" / ("Scripts" if os.name == "nt" else "bin")
HOSTS = ("codex", "claude-code", "claude-desktop", "cursor", "antigravity", "generic")
ASK = {
    "area": "Which boundary or bounding box?",
    "layers": "Which entities qualify?",
    "input": "Which approved file or source?",
    "crs": "What CRS does the file explicitly use?",
    "quality": "What accuracy or verification is required?",
    "licensing": "Internal use or redistribution, and under what terms?",
    "freshness": "What observation date or maximum age?",
    "scale": "How many records or how large an area?",
    "compute": "What resource or cost limit applies?",
    "output": "Which deliverable?",
    "external_services": "May these inputs go to the named provider?",
    "distance": "What distance and units?",
    "purpose": "What result should be delivered?",
    "release": "Which pinned Overture release (YYYY-MM-DD.N or synthetic sample-town-v1)?",
    "theme": "Which theme: places, buildings, transportation or divisions?",
    "access": "Will you use an approved local mirror or an approved network catalogue?",
}
INTENTS = (
    "advice",
    "overture",
    "validate",
    "geocode",
    "buffer",
    "recurring",
    "research",
    "clarify",
)


def executable(name: str) -> Path:
    return BIN / (name + (".exe" if os.name == "nt" else ""))


def overture_extra() -> dict[str, Any]:
    """Probe the current interpreter only. Never load a native module during planning."""
    modules = ("duckdb", "duckdb_extension_spatial", "duckdb_extension_httpfs")
    missing = [mod for mod in modules if importlib.util.find_spec(mod) is None]
    return {
        "provider": "overture",
        "available": not missing,
        "missing": missing,
        "setup": "uv sync --locked --all-packages --extra overture",
        "scope": "Module discovery only. No native loading, rights or network check.",
    }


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
    if (
        not text.strip()
        or len(text) > 2000
        or not isinstance(known, dict)
        or known.keys() - ASK.keys()
    ):
        raise ValueError("Supply a short task and recognized requirement fields")
    if any(v is None or not str(v).strip() or v in ([], {}) for v in known.values()):
        raise ValueError("Omit unresolved fields")
    patterns = (
        ("advice", r"^(explain|describe|what is|how (?:can|do|would) i)\b"),
        ("overture", r"\boverture\b"),
        ("research", r"\b(research|nationwide|national inventory|cross-check)\b"),
        ("recurring", r"\b(repeat|recurring|daily|weekly|monthly|pipeline|scheduled)\b"),
        ("buffer", r"\bbuffers?\b"),
        ("geocode", r"\b(geocod\w*|addresses)\b"),
        ("validate", r"\b(validat\w*|audit|check)\b"),
    )
    task = text.strip().lower()
    kind = intent or next((k for k, p in patterns if re.search(p, task)), "clarify")
    env = doctor()
    offline = (
        bool(re.search(r"\b(offline|no network|without internet)\b", task))
        or known.get("external_services") == "prohibited"
    )
    if known.get("external_services") not in (None, "allowed", "prohibited", "approval_required"):
        raise ValueError("Unknown network permission")
    if offline and known.get("external_services") == "allowed":
        raise ValueError("Conflicting offline and network requirements")
    needed: list[str] = []
    components: list[str] = []
    missing: list[str] = []
    providers: list[str] = []
    reason = ""
    if kind == "advice":
        components = ["skill"]
        reason = "Method only. No installation or data access."
    elif kind == "overture":
        providers = ["overture"]
        components = ["pipeline"]
        needed = ["area", "release", "theme"]
        reason = "Use collect.features or collect.buildings with a WGS84 bbox and pinned release."
        extra = env["overture"]
        if not extra["available"]:
            missing.append("Missing local Overture extra. Review " + extra["setup"])
        release = known.get("release")
        theme = known.get("theme")
        access = known.get("access")
        if theme is not None and theme not in (
            "places",
            "buildings",
            "transportation",
            "divisions",
        ):
            raise ValueError("Unsupported Overture theme")
        if access not in (None, "mirror", "network"):
            raise ValueError("Choose mirror or network for Overture access")
        if release == "sample-town-v1":
            if access is not None:
                raise ValueError("The synthetic release uses only bundled files")
            offline = True
            reason += " Synthetic data only."
        else:
            if release is not None and (
                not isinstance(release, str)
                or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]{1,4}", release)
            ):
                raise ValueError("Pin a specific Overture release")
            needed.extend(["access", "licensing"])
            if access == "mirror":
                reason += " Use only the approved local directory."
            if access == "network":
                if offline:
                    raise ValueError("Network Overture access conflicts with offline requirements")
                needed.append("external_services")
                if not os.environ.get("GEOPRODUCT_USER_AGENT", "").strip():
                    missing.append("Network scans require GEOPRODUCT_USER_AGENT.")
            if not os.environ.get("GEOPRODUCT_OVERTURE_CATALOG", "").strip():
                missing.append("Review and configure GEOPRODUCT_OVERTURE_CATALOG for real data.")
            reason += " Verify release-specific rights and attribution before execution."
    elif kind == "validate":
        needed = ["input", "crs"]
        if "validate_dataset" in tools and str(known.get("input", "")).startswith("ds_"):
            needed = []
            components = ["mcp:validate_dataset"]
        else:
            components = ["cli:check"]
            reason = "One local FeatureCollection, no project or external service needed."
    elif kind == "buffer":
        needed = ["input", "crs", "distance"]
        stage = ROOT / "packages/geoproduct-core/src/geoproduct/stages/geoprocess.py"
        components = ["pipeline"]
        if not stage.exists():
            missing.append("Buffer stage unavailable in this checkout. Do not approximate.")
        reason = "Verify registered stage, metric units and projection before executing."
    elif kind == "geocode":
        needed = ["input"]
        components = ["skill"]
        if offline:
            missing.append(
                "Supply an approved offline gazetteer. Fixtures cannot verify real addresses."
            )
        else:
            needed.append("external_services")
            providers = ["nominatim"]
            components.append("mcp:geocode" if "geocode" in tools or env["server"] else "pipeline")
        reason = (
            "Candidate matches require review. Check privacy, provider policy and identification."
        )
    elif kind in ("recurring", "research"):
        needed = [
            "area",
            "layers",
            "input",
            "output",
            "quality",
            "freshness",
            "licensing",
            "scale",
            "compute",
        ]
        components = ["skill", "pipeline"]
        if not offline:
            needed.append("external_services")
        if kind == "research":
            if not offline and "register_source" in tools:
                components.append("mcp:register_source")
            reason = "Cross-check sources and preserve conflicts and gaps."
        else:
            reason = "Use a repeatable specification. Scheduling stays with the host."
    else:
        needed = ["purpose"]
        reason = "Ambiguous request. Clarify before choosing tools."
    if (
        (providers or known.get("external_services") == "approval_required")
        and "external_services" in needed
        and known.get("external_services") != "allowed"
    ):
        missing.append("External lookup needs explicit permission.")
    if any(c.startswith("mcp:") and c[4:] not in tools for c in components):
        missing.append("Connect the MCP server and verify tools/list first.")
    if "pipeline" in components and "run_geo_pipeline" in tools and "create_geo_pipeline" in tools:
        components.append("mcp:pipelines")
    elif ("pipeline" in components or "cli:check" in components) and not env["cli"]:
        missing.append("Local core missing. Review setup before installation.")
    return {
        "intent": kind,
        "components": components,
        "reason": reason or "Use the existing dataset tool.",
        "requirements": known,
        "questions": {k: ASK[k] for k in needed if k not in known},
        "providers": providers,
        "offline": offline,
        "blockers": missing,
        "executed": False,
    }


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
        choices=["sources", "geography", "quality", "records", "pipelines"],
        action="append",
        default=[],
    )
    validate = sub.add_parser("check")
    validate.add_argument("path", type=Path, nargs="?")
    validate.add_argument("--provider", choices=["overture"])
    validate.add_argument("--crs", choices=["EPSG:4326", "EPSG:3857"])
    sub.add_parser("demo")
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
            record = Runner(Workspace(Path(folder))).run(
                load_spec_file(ROOT / "examples/pipelines/hospitals.yaml")
            )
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
    print(json.dumps(result, ensure_ascii=False))
    return int(result.get("qa", {}).get("status") == "rejected")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, ImportError, subprocess.SubprocessError, RecursionError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(2)
