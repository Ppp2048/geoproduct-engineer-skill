"""Review time-stamped local incident snapshots on an operator-owned graph."""

import argparse
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from geoproduct.errors import GeoProductError
from geoproduct.geo.coordinates import validate_position
from geoproduct.geo.metric import haversine_m
from geoproduct.local_geojson import parse_geojson
from geoproduct.providers.detour import Point, detour
from geoproduct.providers.routing import RoutingProvider
from geoproduct.providers.routing_settings import from_env
from geoproduct.providers.settings import HttpSettings


def review(
    provider: RoutingProvider, raw: bytes, start: Point, end: Point, when: datetime, width: float
) -> dict[str, Any]:
    if when.utcoffset() is None or len(raw) > 1_000_000:
        raise ValueError("Expected an aware time and at most 1 MB")
    data = parse_geojson(raw)
    rows = data.get("features")
    if data.get("type") != "FeatureCollection" or not isinstance(rows, list) or len(rows) > 500:
        raise ValueError("Expected at most 500 incident points")
    area = data.get("bbox")
    if not isinstance(area, list) or len(area) != 4:
        raise ValueError("Missing study bbox")
    w, s, e, n = area
    validate_position([w, s])
    validate_position([e, n])
    if not 0 < e - w <= 5 or not 0 < n - s <= 5:
        raise ValueError("Expected a non-wrapping local study area")
    source = data.get("source")
    if not isinstance(source, str) or not source.strip() or len(source) > 200:
        raise ValueError("Missing incident source")
    captured = datetime.fromisoformat(str(data.get("captured_at")))
    if captured.utcoffset() is None or not timedelta(0) <= when - captured <= timedelta(hours=1):
        raise ValueError("Future or stale capture at analysis time")

    def inside(point: Point) -> bool:
        x, y = point
        return bool(w + width < x < e - width and s + width < y < n - width)

    if not inside(start) or not inside(end):
        raise ValueError("Endpoints outside the study area")
    ids = []
    points = []
    for row in rows:
        if not isinstance(row, dict) or row.get("type") != "Feature":
            raise ValueError("Invalid incident")
        key = row.get("id")
        props = row.get("properties")
        geo = row.get("geometry")
        if (
            not isinstance(key, str)
            or not key.strip()
            or len(key) > 128
            or key in ids
            or not isinstance(props, dict)
            or props.get("status") != "active"
            or not isinstance(geo, dict)
            or geo.get("type") != "Point"
            or "crs" in geo
            or "crs" in row
        ):
            raise ValueError("Expected unique active incident points")
        stamp = datetime.fromisoformat(str(props.get("reported_at")))
        if stamp.utcoffset() is None or stamp > captured or when - stamp > timedelta(hours=1):
            raise ValueError("Invalid or stale incident time")
        xy = geo.get("coordinates")
        validate_position(xy)
        if not isinstance(xy, list) or len(xy) != 2 or not w <= xy[0] <= e or not s <= xy[1] <= n:
            raise ValueError("Incident outside study area")
        points.append((xy[0], xy[1]))
        ids.append(key)
    result = detour(provider, start, end, points, width)
    direct = haversine_m(*start, *end)
    for key in ("baseline", "candidate"):
        if key in result:
            leg = result[key]
            if not all(inside(p) for p in leg["path"]):
                raise ValueError("Route leaves observed area")
            leg["long_detour_review"] = leg["estimate"]["distance_m"] > max(1000, 4 * direct)
    return dict(
        result,
        schema="traffic-snapshot/v1",
        source=source,
        incident_ids=ids,
        snapshot_sha256=hashlib.sha256(raw).hexdigest(),
        captured_at=captured.isoformat(),
        as_of=when.isoformat(),
        direct_m=direct,
        delay_measured=False,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--start", nargs=2, type=float, required=True)
    parser.add_argument("--end", nargs=2, type=float, required=True)
    parser.add_argument("--as-of", type=datetime.fromisoformat)
    parser.add_argument("--half-degrees", type=float, default=0.0005)
    args = parser.parse_args()
    try:
        cfg = from_env(os.environ)
        if (
            urlsplit(cfg["url"]).hostname not in {"127.0.0.1", "::1"}
            or cfg["engine"] != "valhalla"
            or cfg["profile"] != "auto"
        ):
            parser.error("Requires an approved local Valhalla auto graph")
        if args.snapshot.is_symlink() or not args.snapshot.is_file():
            parser.error("Expected a regular incident file")
        with args.snapshot.open("rb") as handle:
            raw = handle.read(1_000_001)
        provider = RoutingProvider(cfg, HttpSettings.from_env(os.environ, None), None)
        try:
            result = review(
                provider,
                raw,
                tuple(args.start),
                tuple(args.end),
                args.as_of or datetime.now(UTC),
                args.half_degrees,
            )
        finally:
            provider._client.close()
        result["graph"] = {k: v for k, v in cfg.items() if k != "url"}
        print(json.dumps(result, allow_nan=False))
    except (ValueError, OSError, GeoProductError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
