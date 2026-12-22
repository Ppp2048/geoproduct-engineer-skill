"""Optional Rust GeoJSON structural inspection; topology stays in the core validators."""

from dataclasses import dataclass
from importlib import import_module
from typing import Any


@dataclass(frozen=True)
class GeoJSONSummary:
    feature_count: int
    position_count: int
    bounds: tuple[float, float, float, float] | None


def summarize_validated_geojson(data: dict[str, Any]) -> GeoJSONSummary:
    """Summarize data already accepted by the authoritative geographic validator."""
    positions = 0
    bounds: tuple[float, float, float, float] | None = None

    def visit_coordinates(value: list[Any]) -> None:
        nonlocal positions, bounds
        if value and isinstance(value[0], (int, float)):
            x, y = float(value[0]), float(value[1])
            positions += 1
            bounds = (
                (x, y, x, y)
                if bounds is None
                else (min(bounds[0], x), min(bounds[1], y), max(bounds[2], x), max(bounds[3], y))
            )
        else:
            for child in value:
                visit_coordinates(child)

    def visit_geometry(geometry: dict[str, Any]) -> None:
        if geometry["type"] == "GeometryCollection":
            for child in geometry["geometries"]:
                visit_geometry(child)
        else:
            visit_coordinates(geometry["coordinates"])

    for feature in data["features"]:
        visit_geometry(feature["geometry"])
    return GeoJSONSummary(len(data["features"]), positions, bounds)


def inspect_geojson_rust(source: str, *, max_bytes: int = 1_000_000) -> GeoJSONSummary:
    """Inspect WGS84 coordinates using the optional native engine.

    This is a structural summary, not a substitute for topology, policy or QA checks.
    """
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")
    if len(source.encode("utf-8")) > max_bytes:
        raise ValueError("GeoJSON exceeds input limit")
    try:
        engine: Any = import_module("geoproduct_engine")
    except ImportError as exc:
        raise RuntimeError("optional Rust geoproduct engine is not installed") from exc
    count, positions, bounds = engine.inspect_geojson(source)
    return GeoJSONSummary(count, positions, tuple(bounds) if bounds is not None else None)
