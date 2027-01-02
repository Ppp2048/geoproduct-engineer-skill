"""Opt-in Austin traffic incident observations. No inferred closures or delay."""

import argparse
import hashlib
import json
from datetime import datetime, timedelta
from typing import Any

from geoproduct.errors import GeoProductError
from geoproduct.fetch import Fetcher
from geoproduct.geo.coordinates import validate_position

URL = "https://datahub.austintexas.gov/resource/dx9v-zd7x.json?$order=published_date%20DESC&$limit=500"
MAX_BYTES = 1_048_576


def _text(row: dict[str, Any], field: str) -> str:
    value = row.get(field)
    if not isinstance(value, str) or not value.strip() or len(value) > 256:
        raise ValueError(f"Invalid incident {field}")
    return value


def _box(bbox: list[float]) -> list[float]:
    west, south, east, north = bbox
    validate_position([west, south])
    validate_position([east, north])
    if west >= east or south >= north:
        raise ValueError("Invalid bounding box")
    return bbox


def observations(body: bytes, retrieved: datetime, bbox: list[float]) -> dict[str, Any]:
    """Filter a bounded newest-first slice by publication age and inclusive WGS84 box."""
    west, south, east, north = _box(bbox)
    if retrieved.utcoffset() is None or len(body) > MAX_BYTES:
        raise ValueError("Invalid incident query, retrieval time or size")
    rows = json.loads(body)
    if not isinstance(rows, list) or len(rows) > 500:
        raise ValueError("Invalid incident feed")
    seen = set()
    features = []
    expired = 0
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid incident record")
        status = _text(row, "traffic_report_status")
        key = _text(row, "traffic_report_id")
        if key in seen or status not in {"ACTIVE", "ARCHIVED"}:
            raise ValueError("Duplicate incident or unknown status")
        seen.add(key)
        if status == "ARCHIVED":
            continue
        stamp = datetime.fromisoformat(_text(row, "published_date"))
        if stamp.utcoffset() is None or stamp > retrieved:
            raise ValueError("Unzoned or future incident timestamp")
        if retrieved - stamp > timedelta(hours=1):
            expired += 1
            continue
        loc = row.get("location")
        if not isinstance(loc, dict) or loc.get("type") != "Point":
            raise ValueError("Expected incident point")
        xy = loc.get("coordinates")
        if not isinstance(xy, list) or len(xy) != 2:
            raise ValueError("Expected two coordinates")
        validate_position(xy)
        x, y = xy
        if west <= x <= east and south <= y <= north:
            features.append(
                {
                    "type": "Feature",
                    "id": key,
                    "geometry": {"type": "Point", "coordinates": xy},
                    "properties": {
                        "issue": _text(row, "issue_reported"),
                        "published": stamp.isoformat(),
                        "reported_status": status,
                    },
                }
            )
    return {
        "type": "FeatureCollection",
        "features": features,
        "source": URL,
        "sha256": hashlib.sha256(body).hexdigest(),
        "retrieved_at": retrieved.isoformat(),
        "query_bbox": bbox,
        "rows": len(rows),
        "older_active": expired,
        "window_seconds": 3600,
        "coverage": "Latest 500 reports only. Absence does not establish clear roads.",
    }


def live(bbox: list[float]) -> dict[str, Any]:
    _box(bbox)
    response = Fetcher("GeoProductEngineer/1.0", timeout_s=25, max_bytes=MAX_BYTES).fetch(URL)
    if response.url != URL or response.kind != "json":
        raise ValueError("Unexpected incident response")
    return observations(response.body, response.retrieved_at, bbox)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--bbox", nargs=4, required=True, type=float, metavar=("W", "S", "E", "N"))
    args = parser.parse_args()
    try:
        print(json.dumps(live(args.bbox), allow_nan=False))
    except (GeoProductError, ValueError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
