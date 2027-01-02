"""Request and verify a candidate detour around recent Austin reports."""

import argparse
import json
import os
from typing import Any
from urllib.parse import urlsplit

import shapely

from geoproduct.errors import GeoProductError
from geoproduct.providers.incidents import live
from geoproduct.providers.routing import RoutingProvider
from geoproduct.providers.routing_settings import from_env
from geoproduct.providers.settings import HttpSettings

Point = tuple[float, float]
AUSTIN = [-98.3, 29.8, -97.1, 30.9]


def detour(
    provider: RoutingProvider, start: Point, end: Point, points: list[Point], width: float
) -> dict[str, Any]:
    """Use all supplied incident boxes for verification, including off-route reports."""
    from geoproduct.geo.coordinates import validate_position

    if len(points) > 500 or not 0.0001 <= width <= 0.002:
        raise ValueError("Invalid incident budget or box half-width")
    for x, y in [start, end, *points]:
        validate_position([x, y])
        if abs(x) + width >= 180 or abs(y) + width >= 90:
            raise ValueError("Unsupported seam or polar box")
    boxes = [shapely.box(x - width, y - width, x + width, y + width) for x, y in points]

    def request(exclusions: list[int]) -> tuple[dict[str, Any], list[int]]:
        result, path = provider.route_with_path(
            start, end, exclude=[points[i] for i in exclusions], half_width=width
        )
        if any(
            abs(x - a) > 0.001 or abs(y - b) > 0.001
            for (x, y), (a, b) in [(path[0], start), (path[-1], end)]
        ):
            raise ValueError("Snapped endpoints too far from request")
        if result.retrieved_at is None:
            raise ValueError("Missing routing observation timestamp")
        line = shapely.LineString(path)
        hits = [i for i, box in enumerate(boxes) if line.intersects(box)]
        return {
            "path": path,
            "estimate": result.items[0].model_dump(mode="json"),
            "retrieved_at": result.retrieved_at.isoformat(),
            "from_cache": result.from_cache,
        }, hits

    baseline, hits = request([])
    report: dict[str, Any] = {
        "baseline": baseline,
        "incident_indexes": hits,
        "box_half_degrees": width,
        "requested": [start, end],
        "requires_review": True,
    }
    if not hits:
        return dict(report, status="no_report_intersection")
    if len(hits) > 8 or any(
        box.intersects(shapely.Point(p)) for box in boxes for p in (start, end)
    ):
        return dict(report, status="unsupported_exclusions")
    candidate, remaining = request(hits)
    # One additional attempt if the alternative meets previously off-route reports.
    if remaining and not set(remaining).intersection(hits) and len(hits) + len(remaining) <= 8:
        report["additional_indexes"] = remaining
        candidate, remaining = request(hits + remaining)
    if remaining:
        return dict(report, status="unresolved", remaining_indexes=remaining)
    return dict(report, status="detour_candidate", candidate=candidate)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", required=True, action="store_true")
    parser.add_argument("--start", nargs=2, required=True, type=float)
    parser.add_argument("--end", nargs=2, required=True, type=float)
    parser.add_argument("--half-degrees", type=float, default=0.0005)
    args = parser.parse_args()
    try:
        config = from_env(os.environ)
        if (
            urlsplit(config["url"]).hostname not in {"127.0.0.1", "::1"}
            or config["engine"] != "valhalla"
            or config["profile"] != "auto"
        ):
            parser.error("Requires an approved local Valhalla auto graph")
        for x, y in [args.start, args.end]:
            if not AUSTIN[0] < x < AUSTIN[2] or not AUSTIN[1] < y < AUSTIN[3]:
                parser.error("Select endpoints inside the Austin study area")
        provider = RoutingProvider(config, HttpSettings.from_env(os.environ, None), None)
        try:
            feed = live(AUSTIN)
            report = detour(
                provider,
                tuple(args.start),
                tuple(args.end),
                [tuple(f["geometry"]["coordinates"]) for f in feed["features"]],
                args.half_degrees,
            )
        finally:
            provider._client.close()
        for entry in ("baseline", "candidate"):
            for x, y in report.get(entry, {}).get("path", []):
                if not (
                    AUSTIN[0] + 0.002 < x < AUSTIN[2] - 0.002
                    and AUSTIN[1] + 0.002 < y < AUSTIN[3] - 0.002
                ):
                    raise ValueError("Path outside incident study area")
        report.update(
            schema="incident-detour/v1",
            feed=feed,
            graph={k: v for k, v in config.items() if k != "url"},
        )
        print(json.dumps(report, allow_nan=False))
    except (GeoProductError, ValueError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
