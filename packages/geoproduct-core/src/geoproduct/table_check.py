"""Reconcile operator-selected detail and summary columns in extracted PDF tables."""

import argparse
import json
import re
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any

from geoproduct.pdf_review import review


def number(text: str) -> Decimal:
    value = text.strip()
    if len(value) > 30 or not re.fullmatch(
        r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", value
    ):
        raise ValueError("Expected decimal with optional comma thousands separators")
    return Decimal(value.replace(",", ""))


def reconcile(
    report: dict[str, Any],
    *,
    detail: int,
    summary: int,
    value: int,
    label: int,
    total: int,
    key: int | None = None,
    count: int | None = None,
    grand: str | None = None,
) -> dict[str, Any]:
    """All indices zero-based. Single-block grids must have an initial header."""
    if (
        detail == summary
        or (key is None and not grand)
        or key == value
        or label == total
        or count in {label, total}
    ):
        raise ValueError("Select distinct tables and columns, and a key or grand label")

    def rows(index: int) -> list[dict[str, int]]:
        if not 0 <= index < len(report["tables"]):
            raise ValueError("Missing table")
        table = report["tables"][index]
        refs: list[dict[str, int]] = table["row_sources"]
        if table["header"] is None:
            refs = refs[1:]
        if not refs:
            raise ValueError("No rows after header")
        return refs

    def cell(ref: dict[str, int], column: int) -> str:
        row = report["blocks"][ref["block"]]["rows"][ref["row"]]
        if not 0 <= column < len(row) or not row[column].strip():
            raise ValueError(f"Missing column {column} at {ref}")
        return str(row[column]).strip()

    groups: dict[str, list[dict[str, int]]] = {}
    actual: dict[str, Decimal] = {}
    printed: dict[str, dict[str, int]] = {}
    with localcontext() as ctx:
        ctx.prec = 80
        for ref in rows(detail):
            amount = number(cell(ref, value))
            names = []
            if key is not None:
                name = cell(ref, key)
                if name == grand:
                    raise ValueError("Grand label collides with detail key")
                names.append(name)
            if grand:
                names.append(grand)
            for name in names:
                groups.setdefault(name, []).append(ref)
                actual[name] = actual.get(name, Decimal(0)) + amount
        for ref in rows(summary):
            name = cell(ref, label)
            if key is None and name != grand:
                continue
            if name in printed:
                raise ValueError("Duplicate summary label")
            printed[name] = ref
        checks = []
        for name in sorted(groups.keys() | printed.keys()):
            sources = groups.get(name, [])
            summary_ref = printed.get(name)
            check: dict[str, Any] = {"label": name, "details": sources, "summary": summary_ref}
            if summary_ref is None:
                check["result"] = "missing_summary"
            elif not sources:
                check["result"] = "missing_detail"
            else:
                expected = number(cell(summary_ref, total))
                delta = actual[name] - expected
                check.update(observed=str(actual[name]), printed=str(expected), delta=str(delta))
                mismatch = delta != 0
                if count is not None:
                    expected_count = number(cell(summary_ref, count))
                    if expected_count < 0 or expected_count != int(expected_count):
                        raise ValueError("Invalid printed count")
                    check.update(observed_count=len(sources), printed_count=int(expected_count))
                    mismatch |= len(sources) != expected_count
                check["result"] = "difference" if mismatch else "agrees"
            checks.append(check)
    return {
        "schema": "table-reconciliation/v1",
        "pdf_sha256": report["pdf_sha256"],
        "selection": dict(
            detail=detail,
            summary=summary,
            value=value,
            label=label,
            total=total,
            key=key,
            count=count,
            grand=grand,
        ),
        "checks": checks,
        "discrepancies": sum(item["result"] != "agrees" for item in checks),
        "requires_review": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--page", required=True, type=int)
    parser.add_argument("--through", required=True, type=int)
    parser.add_argument("--allow-headerless", action="store_true")
    parser.add_argument("--tessdata", type=Path)
    parser.add_argument("--restore-scan", action="store_true")
    for field in ("detail", "summary", "value", "label", "total", "key", "count"):
        parser.add_argument("--" + field, type=int, required=field not in {"key", "count"})
    parser.add_argument("--grand")
    args = parser.parse_args()
    try:
        report = review(
            args.pdf,
            args.page,
            args.tessdata,
            through=args.through,
            scan_grid=args.tessdata is not None,
            restore_scan=args.restore_scan,
            allow_headerless=args.allow_headerless,
        )
        print(
            json.dumps(
                reconcile(
                    report,
                    detail=args.detail,
                    summary=args.summary,
                    value=args.value,
                    label=args.label,
                    total=args.total,
                    key=args.key,
                    count=args.count,
                    grand=args.grand,
                )
            )
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
