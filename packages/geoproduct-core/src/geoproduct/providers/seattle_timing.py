"""Opt-in historical benchmark on the public Newson & Krumm Seattle drive."""

import argparse
import hashlib
import json
import math
import os
from datetime import datetime
from pathlib import Path
from statistics import fmean
from typing import Any
from urllib.parse import urlsplit

import shapely
from shapely.geometry import LineString

from geoproduct.geo.coordinates import validate_position
from geoproduct.geo.metric import EARTH_RADIUS_M
from geoproduct.providers.routing import RoutingProvider
from geoproduct.providers.routing_settings import from_env
from geoproduct.providers.settings import HttpSettings
from geoproduct.providers.travel_validation import timing_errors

DIGEST = "d68a05a15564d961c0a0a4f2e905362e9dd86772ece98cc0b6835cf41d705bf6"
Point = tuple[float, float]
WINDOW = 300
MAX_ERROR_M = 50


def _load(path: Path) -> list[tuple[int, Point]]:
    if not path.is_file() or path.is_symlink():
        raise ValueError("Expected a reviewed local GPS file.")
    with path.open("rb") as stream:
        raw = stream.read(1_000_001)
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Unexpected Seattle GPS file digest.")
    samples = []
    for row in raw.decode("ascii").splitlines()[1:]:
        date, time, lat, lon = row.split()
        if date != "17-Jan-2009":
            raise ValueError("Unexpected UTC date.")
        utc = datetime.strptime(time, "%H:%M:%S")
        point = (float(lon), float(lat))
        validate_position(point)
        samples.append((utc.hour * 3600 + utc.minute * 60 + utc.second, point))
    return samples


def _match(track: list[Point], route: list[Point]) -> float:
    """Order-sensitive discrete Frechet check in local metres."""
    x, y = track[0]
    scale = EARTH_RADIUS_M * math.pi / 180

    def line(points: list[Point]) -> LineString:
        if len(points) > 5000 or any(abs(a - x) > 0.4 or abs(b - y) > 0.25 for a, b in points):
            raise ValueError("Route exceeds the local comparison area.")
        result = LineString(
            [((a - x) * scale * math.cos(math.radians(y)), (b - y) * scale) for a, b in points]
        )
        if result.length > 25000:
            raise ValueError("Excessive path length.")
        return result.segmentize(20)

    distance = float(shapely.frechet_distance(line(track), line(route)))
    if not math.isfinite(distance):
        raise ValueError("Invalid path distance.")
    return distance


def evaluate(samples: list[tuple[int, Point]], provider: RoutingProvider) -> dict[str, Any]:
    windows: list[dict[str, Any]] = []
    errors = []
    for start in range(0, len(samples) - WINDOW, WINDOW):
        segment = samples[start : start + WINDOW + 1]
        initial = segment[0][0]
        record: dict[str, Any] = {"start_index": start, "utc_seconds": initial}
        windows.append(record)
        if any(timestamp != initial + i for i, (timestamp, _) in enumerate(segment)):
            record["status"] = "sampling_gap"
            continue
        points = [p for _, p in segment]
        response, route = provider.route_with_path(points[0], points[-1])
        distance = _match(points, route)
        duration = response.items[0].duration_s
        if duration is None or response.from_cache:
            raise ValueError("Expected uncached elapsed time.")
        actual = segment[-1][0] - initial
        stats = timing_errors(duration, [actual])
        record.update(
            observed_s=actual,
            estimate_s=duration,
            frechet_m=distance,
            retrieved_at=str(response.retrieved_at),
        )
        if distance > MAX_ERROR_M:
            record["status"] = "different_path"
            continue
        record.update(status="matched", error_s=stats["bias_s"])
        errors.append(stats["bias_s"])
    return {
        "windows": windows,
        "matched": len(errors),
        "unscored_tail_intervals": (len(samples) - 1) % WINDOW,
        "mae_s": fmean(abs(e) for e in errors) if errors else None,
        "bias_s": fmean(errors) if errors else None,
        "worst_s": max(map(abs, errors), default=None),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("track", type=Path)
    args = parser.parse_args()
    config = from_env(os.environ)
    url = urlsplit(config["url"])
    if (
        url.hostname not in {"127.0.0.1", "::1"}
        or config["engine"] != "valhalla"
        or config["profile"] != "auto"
    ):
        parser.error("Requires an approved loopback Valhalla auto graph.")
    samples = _load(args.track)
    settings = HttpSettings.from_env(os.environ, None)
    provider = RoutingProvider(config, settings, None)
    try:
        report = evaluate(samples, provider)
    finally:
        provider._client.close()
    report.update(
        schema="seattle-timing/v1",
        source_sha256=DIGEST,
        window_s=WINDOW,
        max_frechet_m=MAX_ERROR_M,
        graph={k: v for k, v in config.items() if k != "url"},
    )
    print(json.dumps(report, allow_nan=False))
    if not report["matched"]:
        raise SystemExit("No matched path. Timing accuracy is undefined.")


if __name__ == "__main__":
    main()
