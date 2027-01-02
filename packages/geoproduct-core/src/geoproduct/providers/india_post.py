"""Inspect PIN candidates from an operator-approved India Post OGD CSV snapshot."""

import argparse
import csv
import hashlib
import io
import json
import re
from pathlib import Path
from typing import Any

from geoproduct.geo.coordinates import validate_position

RESOURCE = "5c2f62fe-5afa-4119-a499-fec9d604d5bd"
MAX_BYTES = 64 * 1024**2


def inspect_pin(path: Path, pin: str) -> dict[str, Any]:
    if not re.fullmatch(r"[1-9][0-9]{5}", pin):
        raise ValueError("Expected a six-digit Indian PIN")
    if not path.is_file() or path.is_symlink():
        raise ValueError("Expected a regular CSV")
    with path.open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Directory exceeds 64 MiB")
    rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    columns = [k.strip().lower() for k in next(rows, [])]
    if len(columns) != len(set(columns)) or not {
        "pincode",
        "officename",
        "district",
        "statename",
        "latitude",
        "longitude",
    } <= set(columns):
        raise ValueError("Expected unique OGD PIN directory headers")
    matches: list[dict[str, Any]] = []
    for index, row in enumerate(rows, 2):
        if len(row) != len(columns) or index > 300001 or any(len(s) > 512 for s in row):
            raise ValueError(f"Invalid or oversized directory at row {index}")
        item = dict(zip(columns, row, strict=True))
        if item["pincode"].strip() != pin:
            continue
        if len(matches) >= 250:
            raise ValueError("Too many offices to review")
        point = None
        try:
            x, y = float(item["longitude"]), float(item["latitude"])
            validate_position([x, y])
            if 68 <= x <= 98 and 6 <= y <= 38:
                point = [x, y]
        except ValueError:
            pass
        matches.append(
            dict(
                row=index,
                office=item["officename"],
                district=item["district"],
                state=item["statename"],
                office_lon_lat=point,
                coordinate_check="review" if point is None else "within_screening_bounds",
            )
        )
    return {
        "schema": "india-pin-review/v1",
        "expected_resource": RESOURCE,
        "pin": pin,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "offices": matches,
        "requires_review": True,
        "warning": "Directory candidates only. No household geocoding or delivery guarantee.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("pin")
    args = parser.parse_args()
    try:
        print(json.dumps(inspect_pin(args.csv, args.pin), allow_nan=False))
    except (csv.Error, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
