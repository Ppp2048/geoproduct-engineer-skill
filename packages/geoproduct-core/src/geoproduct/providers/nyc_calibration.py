"""Evaluate an operator-reviewed NYC DOT link snapshot against local Valhalla."""

import argparse
import hashlib
import json
import math
import os
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import fmean, median
from typing import Any
from urllib.parse import urlsplit

from geoproduct.geo.coordinates import validate_position
from geoproduct.providers.routing import RoutingProvider
from geoproduct.providers.routing_settings import from_env
from geoproduct.providers.seattle_timing import _match
from geoproduct.providers.settings import HttpSettings

MAX_ROWS = 10000
SOURCE = "NYC DOT i4gi-tjb9"


def _points(raw: str) -> list[tuple[float, float]]:
    points = []
    for pair in raw.split():
        lat, lon = map(float, pair.split(","))
        validate_position((lon, lat))
        if not (-75 < lon < -73 and 40 < lat < 42):
            raise ValueError("Expected NYC-area link geometry.")
        points.append((lon, lat))
    if not 2 <= len(points) <= 200 or points[0] == points[-1]:
        raise ValueError("Invalid directed link.")
    return points


def calibrate(rows: list[dict[str, str]], provider: RoutingProvider, split: date) -> dict[str, Any]:
    """Learn daily-median time ratios by hour and day class, then score later days."""
    if not 1 <= len(rows) <= MAX_ROWS:
        raise ValueError("Invalid row count.")
    first = rows[0]
    key = ("link_id", "link_name", "link_points")
    if (
        not first["link_id"].isascii()
        or not first["link_id"].isdigit()
        or not first["link_name"].strip()
    ):
        raise ValueError("Invalid link ID or name.")
    path = _points(first["link_points"])
    seen: set[datetime] = set()
    candidates = []
    excluded = {"nonzero_status": 0, "nonpositive": 0, "distance_mismatch": 0}
    for row in rows:
        if any(row[k] != first[k] for k in key):
            raise ValueError("Multiple link identities or geometries.")
        stamp = datetime.strptime(row["data_as_of"], "%Y-%m-%dT%H:%M:%S.%f")
        if stamp in seen:
            raise ValueError("Duplicate observation timestamp.")
        seen.add(stamp)
        if row["status"] not in {"0", "-101"}:
            raise ValueError("Unrecognized status.")
        if row["status"] != "0":
            excluded["nonzero_status"] += 1
            continue
        speed, seconds = float(row["speed"]), float(row["travel_time"])
        if not math.isfinite(speed) or not math.isfinite(seconds):
            raise ValueError("Nonfinite reading.")
        if speed <= 0 or seconds <= 0:
            excluded["nonpositive"] += 1
            continue
        if seconds > 86400 or speed > 150:
            raise ValueError("Out-of-scope traffic measurement.")
        candidates.append((stamp, speed, seconds))
    if not candidates:
        raise ValueError("No usable measurements.")
    response, route = provider.route_with_path(path[0], path[-1])
    estimate = response.items[0]
    baseline = estimate.duration_s
    length = estimate.distance_m
    separation = _match(path, route)
    if not baseline or not length or response.from_cache or separation > 50:
        raise ValueError("Require a fresh, matching Valhalla path.")
    daily: dict[tuple[date, int], list[float]] = defaultdict(list)
    later = []
    for stamp, speed, seconds in sorted(candidates):
        if abs(speed * 0.44704 * seconds / length - 1) > 0.15:
            excluded["distance_mismatch"] += 1
        elif stamp.date() < split:
            daily[stamp.date(), stamp.hour].append(seconds)
        else:
            later.append((stamp, seconds))
    grouped: dict[tuple[bool, int], list[float]] = defaultdict(list)
    for (day, hour), values in daily.items():
        if len(values) >= 6:
            grouped[day.weekday() >= 5, hour].append(median(values))
    factors = {k: median(v) / baseline for k, v in grouped.items() if len(v) >= 2}
    if not factors or not later:
        raise ValueError("Insufficient training or held-out samples.")
    before = []
    after = []
    fallback = 0
    for stamp, value in later:
        bucket = (stamp.weekday() >= 5, stamp.hour)
        fallback += bucket not in factors
        before.append(baseline - value)
        after.append(baseline * factors.get(bucket, 1.0) - value)
    if fallback == len(later):
        raise ValueError("No matched time buckets.")
    return {
        "schema": "nyc-link-calibration/v1",
        "source": SOURCE,
        "link_id": first["link_id"],
        "link_name": first["link_name"],
        "units_assumed": ["mph", "seconds"],
        "start": min(seen).isoformat(),
        "end": max(seen).isoformat(),
        "split": split.isoformat(),
        "input_rows": len(rows),
        "excluded": excluded,
        "training_rows": sum(map(len, daily.values())),
        "holdout_rows": len(later),
        "fallback_rows": fallback,
        "baseline_s": baseline,
        "distance_m": length,
        "frechet_m": separation,
        "retrieved_at": str(response.retrieved_at),
        "buckets": [
            {
                "weekend": weekend,
                "hour": hour,
                "factor": factor,
                "days": len(grouped[weekend, hour]),
            }
            for (weekend, hour), factor in sorted(factors.items())
        ],
        "baseline_mae_s": fmean(map(abs, before)),
        "calibrated_mae_s": fmean(map(abs, after)),
        "baseline_bias_s": fmean(before),
        "calibrated_bias_s": fmean(after),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--split", type=date.fromisoformat, required=True)
    parser.add_argument("--assume-mph-seconds", action="store_true", required=True)
    args = parser.parse_args()
    config = from_env(os.environ)
    if (
        urlsplit(config["url"]).hostname not in {"127.0.0.1", "::1"}
        or config["engine"] != "valhalla"
        or config["profile"] != "auto"
    ):
        parser.error("Requires a loopback Valhalla auto graph.")
    path = args.snapshot
    if not path.is_file() or path.is_symlink():
        parser.error("Expected a regular local JSON file.")
    with path.open("rb") as stream:
        raw = stream.read(8000001)
    if len(raw) > 8000000:
        parser.error("Snapshot exceeds 8 MB.")
    provider = RoutingProvider(config, HttpSettings.from_env(os.environ, None), None)
    try:
        rows = json.loads(raw)
        if not isinstance(rows, list) or not all(
            isinstance(row, dict) and all(isinstance(v, str) for v in row.values()) for row in rows
        ):
            raise ValueError("Expected NYC DOT text fields.")
        report = calibrate(rows, provider, args.split)
    except (ValueError, KeyError, RecursionError) as exc:
        parser.error(f"Check snapshot and calibration settings ({type(exc).__name__}).")
    finally:
        provider._client.close()
    report.update(
        snapshot_sha256=hashlib.sha256(raw).hexdigest(),
        graph={k: v for k, v in config.items() if k != "url"},
    )
    print(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    main()
