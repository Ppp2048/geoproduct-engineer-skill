"""Dependency-free planning shared by the checkout and MCP."""

import re
from pathlib import Path
from typing import Any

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
}
INTENTS = ("advice", "validate", "geocode", "buffer", "recurring", "research", "project", "clarify")


def route(
    text: str,
    known: dict[str, Any],
    tools: set[str],
    intent: str | None = None,
    *,
    cli: bool,
    server: bool,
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
        ("project", r"\b(?:create|start|plan|set up) (?:an? |my )?(?:\w+ ){0,3}project\b"),
        ("research", r"\b(research|nationwide|national inventory|cross-check)\b"),
        ("recurring", r"\b(repeat|recurring|daily|weekly|monthly|pipeline|scheduled)\b"),
        ("buffer", r"\bbuffers?\b"),
        ("geocode", r"\b(geocod\w*|addresses)\b"),
        ("validate", r"\b(validat\w*|audit|check)\b"),
    )
    task = text.strip().lower()
    kind = intent or next((k for k, p in patterns if re.search(p, task)), "clarify")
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
    elif kind == "project":
        needed = ["purpose", "area", "layers", "output"]
        components = (
            ["mcp:create_project_draft"] if "create_project_draft" in tools else ["cli:plan"]
        )
        reason = "Confirm inferred answers before creating a persistent project."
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
        stage = Path(__file__).parent / "stages/geoprocess.py"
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
            components.append("mcp:geocode" if "geocode" in tools or server else "pipeline")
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
    elif ("pipeline" in components or "cli:check" in components) and not cli:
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
