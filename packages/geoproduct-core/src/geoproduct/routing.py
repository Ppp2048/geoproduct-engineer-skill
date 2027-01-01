"""Dependency-free planning shared by the checkout and MCP."""

import importlib.util
import os
import re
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
    "asset": "Which collection, item, asset and band are approved?",
    "profile": "Which travel mode and configured routing profile?",
    "destination": "Which confirmed destination longitude and latitude?",
    "minutes": "Which travel-time threshold in whole minutes (1 to 60)?",
    "distance": "What distance and units?",
    "purpose": "What result should be delivered?",
    "release": "Which pinned Overture release (YYYY-MM-DD.N or synthetic sample-town-v1)?",
    "theme": "Which theme: places, buildings, transportation or divisions?",
    "access": "Will you use an approved local mirror or an approved network catalogue?",
}
INTENTS = (
    "advice",
    "overture",
    "pdf",
    "validate",
    "geocode",
    "buffer",
    "travel",
    "raster",
    "diff",
    "formats",
    "preview",
    "recurring",
    "research",
    "project",
    "clarify",
)


def overture_extra() -> dict[str, Any]:
    """Probe the current interpreter only. Never load a native module during planning."""
    modules = ("fsspec", "duckdb", "duckdb_extension_spatial", "duckdb_extension_httpfs")
    missing = [mod for mod in modules if importlib.util.find_spec(mod) is None]
    return {
        "provider": "overture",
        "available": not missing,
        "missing": missing,
        "setup": "uv sync --locked --all-packages --extra overture",
        "scope": "Module discovery only. No native loading, rights or network check.",
    }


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
        ("pdf", r"\b(?:compare|extract|verify|check|read|fetch|quote)\b.*\bpdfs?\b"),
        (
            "diff",
            r"\b(?:diff|compare|changes? between)\b.*\b(?:runs?|snapshots?|datasets?|"
            r"(?:last|previous|prior|earlier) (?:month|week|year|version))\b|"
            r"\b(?:what changed|changes?) since\b",
        ),
        (
            "raster",
            r"\b(?:raster|stac|cog|zonal stat(?:s|istics)|elevation|dem|ndvi|"
            r"satellite (?:data|imagery|images?)|(?:from|sample|using|analyze) "
            r"(?:the )?imagery)\b|\b(?:average|mean|sum)\b.*\b(?:rainfall|"
            r"temperature|ndvi|precipitation)\b.*\b(?:by|per|for each) "
            r"(?:district|polygon)s?\b",
        ),
        (
            "formats",
            r"\b(?:export|save|write|deliver|convert|create|make|produce|generate|"
            r"build|output|give me|turn)\b.*\b(?:geopackage|gpkg|geoparquet|parquet|pmtiles)\b|"
            r"\b(?:geopackage|gpkg|geoparquet|parquet|pmtiles)\s+(?:export|output)\b|^pmtiles$",
        ),
        (
            "preview",
            r"\b(?:map preview|preview (?:a |the )?map|interactive map|show (?:it|them|"
            r"these|the results) on (?:a |the )?map|map of (?:the )?results)\b",
        ),
        ("overture", r"\boverture\b"),
        ("research", r"\b(research|nationwide|national inventory|cross-check)\b"),
        ("recurring", r"\b(repeat|recurring|daily|weekly|monthly|pipeline|scheduled)\b"),
        ("buffer", r"\bbuffers?\b"),
        (
            "travel",
            r"\b(isochrones?|travel[ -]times?|(?:network|driving|walking) distance|"
            r"routes?|routing)\b",
        ),
        ("geocode", r"\b(geocod\w*|addresses)\b"),
        ("validate", r"\b(validat\w*|audit|check)\b"),
    )
    task = " ".join(text.lower().split())
    task = re.sub(r"\bgeo[- ]+(parquet|package)\b", r"geo\1", task)
    task = re.sub(r"\b(?:pm[- ]+tiles|vector tiles)\b", "pmtiles", task)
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
    elif kind == "pdf":
        needed = ["input"]
        components = ["mcp:register_source", "mcp:fetch_source_data", "mcp:create_dataset"]
        reason = "Check evidence on one PDF page at a time. Review table candidates manually."
        if importlib.util.find_spec("pypdf") is None:
            missing.append("Review server setup: uv sync --locked --all-packages --extra pdf.")
        if str(known.get("input", "")).lower().startswith(("https://", "http://")):
            if offline:
                missing.append("Offline PDF checks require an approved local copy.")
            elif known.get("external_services") != "allowed":
                needed.append("external_services")
                missing.append("External lookup needs explicit permission.")
    elif kind == "overture":
        providers = ["overture"]
        components = ["pipeline"]
        needed = ["area", "release", "theme"]
        reason = "Use collect.features or collect.buildings with a WGS84 bbox and pinned release."
        extra = overture_extra()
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
    elif kind == "raster":
        needed = [
            "input",
            "area",
            "crs",
            "asset",
            "freshness",
            "licensing",
            "compute",
            "external_services",
        ]
        providers = ["stac"]
        components = ["pipeline"]
        reason = "Use enrich.zonal_stats for polygons or enrich.raster_sample for points."
        if offline:
            missing.append("STAC requires approved catalogue and asset connections.")
        if importlib.util.find_spec("rasterio") is None:
            missing.append("Review setup: uv sync --locked --all-packages --extra raster")
        if not all(
            os.environ.get("GEOPRODUCT_STAC_" + k, "").strip()
            for k in ("URL", "ASSET_ROOT", "COLLECTION", "LICENCE", "ATTRIBUTION")
        ):
            missing.append("Confirm approved STAC settings on the execution host.")
    elif kind == "diff":
        needed = ["input"]
        components = ["pipeline"]
        reason = "Use geoproduct diff for runs or report.diff for stages. Confirm stable IDs."
    elif kind == "formats":
        needed = ["input", "crs"]
        components = ["pipeline"]
        reason = "Keep the export manifest and provenance alongside the dataset."
        target = re.split(
            r"\b(?:to|into|as)\s+(?:an?\s+)?(?=(?:geoparquet|parquet|geopackage|gpkg|pmtiles)\b)",
            task,
        )[-1]
        if "pmtiles" in target:
            reason += (
                " Use export.pmtiles for a 2D vector preview paired with the original records."
            )
            if any(importlib.util.find_spec(m) is None for m in ("pmtiles", "mapbox_vector_tile")):
                missing.append("Review setup: uv sync --locked --all-packages --extra tiles")
        if re.search(r"\bparquet\b", target):
            reason += " Confirm GeoParquet is acceptable for the requested Parquet output."
        if "parquet" in target:
            reason += " Use export.geoparquet."
            if importlib.util.find_spec("duckdb") is None:
                missing.append("Review setup: uv sync --locked --all-packages --extra parquet")
        if "gpkg" in target or "geopackage" in target:
            reason += " Use export.geopackage."
    elif kind == "preview":
        needed = ["input", "crs"]
        components = ["pipeline"]
        reason = "Use export.map_preview for a local HTML review. Keep external tiles off."
    elif kind == "travel":
        contour = "isochrone" in task
        needed = [
            "input",
            "crs",
            "profile",
            "minutes" if contour else "destination",
            "external_services",
        ]
        components = ["pipeline"]
        providers = ["routing"]
        reason = (
            "Use spatial.isochrone with Valhalla."
            if contour
            else "Use enrich.route with OSRM or Valhalla."
        ) + " Confirm graph version and rights. No straight-line fallback."
        if offline:
            missing.append("Routing requires a permitted connection to a self-hosted engine.")
        if not all(
            os.environ.get("GEOPRODUCT_ROUTING_" + key, "").strip()
            for key in ("URL", "ENGINE", "PROFILE", "DATA_VERSION", "LICENCE", "ATTRIBUTION")
        ):
            missing.append("Check the routing provider settings on the execution host.")
        elif contour and os.environ.get("GEOPRODUCT_ROUTING_ENGINE") != "valhalla":
            missing.append("Isochrones require Valhalla.")
    elif kind == "buffer":
        needed = ["input", "crs", "distance"]
        components = ["pipeline"]
        reason = "Use spatial.buffer with explicit EPSG:4326 and distance_m in a local projection."
        if "crs" in known and known["crs"] != "EPSG:4326":
            missing.append("Confirm EPSG:4326 longitude/latitude before buffering.")
        if "distance" not in known:
            distances = re.findall(r"(?<![\w.+-])(\d+(?:\.\d+)?)\s*(?:metres?|meters?|m)\b", task)
            if (
                len(distances) == 1
                and len(re.findall(r"\d+(?:\.\d+)?", task)) == 1
                and 0 < float(distances[0]) <= 10000
            ):
                known = {**known, "distance": distances[0] + " m"}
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
