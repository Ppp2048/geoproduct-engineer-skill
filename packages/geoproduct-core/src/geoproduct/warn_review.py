"""Reconcile counts in English California WARN tables without discarding evidence."""

import re
from datetime import date
from typing import Any

MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


def _count(text: str) -> int:
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", text.strip()):
        raise ValueError("Invalid WARN count.")
    return int(text.replace(",", ""))


def reconcile(report: dict[str, Any]) -> dict[str, Any]:
    detail, summary = report["tables"]
    if detail["header"] != [
        "Notice Date",
        "Effective",
        "Received",
        "Company",
        "City",
        "No. Of",
        "Layoff/Closure",
    ] or [" ".join(x.split()) for x in summary["header"][:3]] != [
        "Summary by Month",
        "Notices",
        "Employees Affected",
    ]:
        raise ValueError("Unexpected WARN headers.")
    observed: dict[str, list[int]] = {}
    active: dict[str, list[int]] = {}
    cancelled = []
    for ref in detail["row_sources"]:
        row = report["blocks"][ref["block"]]["rows"][ref["row"]]
        # The PDF can space out the digits in the Received column.
        stamp = "".join(row[2].split())
        if not re.fullmatch(r"[0-9]{2}/[0-9]{2}/[0-9]{4}", stamp):
            raise ValueError("Invalid received date.")
        month, day, year = map(int, stamp.split("/"))
        received = date(year, month, day)
        key = f"{MONTHS[received.month - 1]} {received.year}"
        employees = _count(row[5])
        counts = observed.setdefault(key, [0, 0])
        counts[0] += 1
        counts[1] += employees
        kept = active.setdefault(key, [0, 0])
        if row[3].strip().endswith("(CANCELLED)**"):
            cancelled.append({**ref, "employees": employees, "received": received.isoformat()})
        else:
            kept[0] += 1
            kept[1] += employees
    expected = {}
    for ref in summary["row_sources"]:
        row = report["blocks"][ref["block"]]["rows"][ref["row"]]
        label = " ".join(row[0].split())
        if label in expected:
            raise ValueError("Duplicate summary row.")
        expected[label] = [_count(row[1]), _count(row[2])]
    if "Total" not in expected:
        raise ValueError("Missing total.")

    def total(mapping: dict[str, list[int]]) -> list[int]:
        return [sum(row[i] for label, row in mapping.items() if label != "Total") for i in (0, 1)]

    observed["Total"] = total(observed)
    active["Total"] = total(active)
    labels = sorted(set(expected) | set(observed))
    return {
        "fields": ["notices", "employees"],
        "cancelled": cancelled,
        "reported": expected,
        "raw": observed,
        "excluding_marked": active,
        "summary_adds_up": expected["Total"] == total(expected),
        "raw_differences": [k for k in labels if observed.get(k) != expected.get(k)],
        "remaining_differences": [k for k in labels if active.get(k) != expected.get(k)],
    }
