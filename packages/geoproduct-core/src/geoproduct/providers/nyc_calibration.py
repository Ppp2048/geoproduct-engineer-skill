"""Evaluate an operator-reviewed NYC or Chicago traffic snapshot against local Valhalla."""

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
    return _evaluate_link(
        provider,
        split,
        path,
        candidates,
        seen,
        excluded,
        {
            "schema": "nyc-link-calibration/v1",
            "source": SOURCE,
            "link_id": first["link_id"],
            "link_name": first["link_name"],
            "units_assumed": ["mph", "seconds"],
        },
    )


def _evaluate_link(
    provider: RoutingProvider,
    split: date,
    path: list[tuple[float, float]],
    candidates: list[tuple[datetime, float, float]],
    seen: set[datetime],
    excluded: dict[str, int],
    metadata: dict[str, Any],
    *,
    minimum: int = 6,
) -> dict[str, Any]:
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
        if len(values) >= minimum:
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
        **metadata,
        "start": min(seen).isoformat(),
        "end": max(seen).isoformat(),
        "split": split.isoformat(),
        "input_rows": len(seen),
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


def chicago(rows: list[dict[str, str]], provider: RoutingProvider, split: date) -> dict[str, Any]:
    """Compare Chicago arterial speed estimates, never presented as timed trips."""
    if not 1 <= len(rows) <= MAX_ROWS:
        raise ValueError("Invalid row count.")
    first = rows[0]
    keys = (
        "segment_id",
        "street",
        "direction",
        "from_street",
        "to_street",
        "length",
        "start_latitude",
        "start_longitude",
        "end_latitude",
        "end_longitude",
    )
    if (
        not first["segment_id"].isascii()
        or not first["segment_id"].isdigit()
        or not all(first[k].strip() for k in keys)
    ):
        raise ValueError("Invalid segment.")
    path = []
    for end in ("start", "end"):
        point = (float(first[end + "_longitude"]), float(first[end + "_latitude"]))
        validate_position(point)
        if not (-88 < point[0] < -87.5 and 41.6 < point[1] < 42.1):
            raise ValueError("Expected Chicago endpoints.")
        path.append(point)
    dx, dy = path[1][0] - path[0][0], path[1][1] - path[0][1]
    if {"NB": dy, "SB": -dy, "EB": dx, "WB": -dx}.get(first["direction"], 0) <= 0:
        raise ValueError("Direction mismatch.")
    miles = float(first["length"])
    if not 0 < miles <= 10:
        raise ValueError("Invalid segment length.")
    seen: set[datetime] = set()
    excluded = {"missing_speed": 0, "zero_speed": 0, "distance_mismatch": 0}
    candidates = []
    for row in rows:
        if any(row[k] != first[k] for k in keys):
            raise ValueError("Multiple segment identities or geometries.")
        stamp = datetime.strptime(row["time"], "%Y-%m-%dT%H:%M:%S.%f")
        if stamp in seen:
            raise ValueError("Duplicate observation timestamp.")
        seen.add(stamp)
        mph = float(row["speed"])
        if mph == -1:
            excluded["missing_speed"] += 1
            continue
        if mph == 0:
            excluded["zero_speed"] += 1
            continue
        if not 0 < mph <= 150 or miles * 3600 / mph > 86400:
            raise ValueError("Invalid segment speed.")
        candidates.append((stamp, mph, miles * 3600 / mph))
    return _evaluate_link(
        provider,
        split,
        path,
        candidates,
        seen,
        excluded,
        {
            "schema": "chicago-link-calibration/v1",
            "source": "Chicago Traffic Tracker 4g9f-3jbs",
            "link_id": first["segment_id"],
            "link_name": " ".join(first[k] for k in keys[1:5]),
            "length_miles": miles,
            "target": "seconds derived from estimated mph",
            "path_reference": "straight segment between reported endpoints",
            "minimum_readings_per_hour": 3,
        },
        minimum=3,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--split", type=date.fromisoformat, required=True)
    parser.add_argument("--city", choices=("nyc", "chicago"), default="nyc")
    parser.add_argument("--assume-mph-seconds", action="store_true")
    args = parser.parse_args()
    if (args.city == "nyc") != args.assume_mph_seconds:
        parser.error("--assume-mph-seconds is required for NYC only.")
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
            raise ValueError("Expected text fields from the selected source.")
        report = (chicago if args.city == "chicago" else calibrate)(rows, provider, args.split)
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
