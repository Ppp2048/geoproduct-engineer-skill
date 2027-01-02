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


def infer(report: dict[str, Any]) -> dict[str, Any]:
    """Infer a unique detail/summary pairing from headers, never from matching totals."""
    if len(report["tables"]) != 2:
        raise ValueError("Automatic comparison needs two tables")
    roles = {
        "amount": {"amount", "price", "cost", "quantity", "units", "no of", "value", "employees"},
        "total": {
            "total",
            "total amount",
            "total cost",
            "sum",
            "employees affected",
            "total units",
        },
        "count": {"count", "notices", "records", "n", "number of records"},
    }
    headers = []
    for table in report["tables"]:
        row = table["header"]
        if row is None:
            row = report["blocks"][table["row_sources"][0]["block"]]["rows"][0]
        headers.append([" ".join(re.findall(r"[a-z0-9]+", s.casefold())) for s in row])

    def column(index: int, role: str) -> int | None:
        hits = [i for i, name in enumerate(headers[index]) if name in roles[role]]
        if len(hits) > 1:
            raise ValueError("Ambiguous numeric headers")
        return hits[0] if hits else None

    pairs = [
        (i, 1 - i)
        for i in range(2)
        if column(i, "amount") is not None and column(1 - i, "total") is not None
    ]
    if len(pairs) != 1:
        raise ValueError("Cannot infer distinct detail and summary tables")
    d, s = pairs[0]
    value = column(d, "amount")
    total = column(s, "total")
    count = column(s, "count")
    labels = [i for i in range(len(headers[s])) if i not in {total, count}]
    if len(labels) > 1:
        labels = [i for i in labels if headers[s][i].startswith("summary by ")]
    if len(labels) != 1:
        raise ValueError("Ambiguous summary label")
    label = labels[0]
    keys = [i for i, h in enumerate(headers[d]) if h and h == headers[s][label] and i != value]
    if len(keys) > 1:
        raise ValueError("Ambiguous group key")
    refs = report["tables"][s]["row_sources"]
    if report["tables"][s]["header"] is None:
        refs = refs[1:]
    totals = []
    for ref in refs:
        cell = report["blocks"][ref["block"]]["rows"][ref["row"]][label].strip()
        if cell.casefold() in {"grand total", "total"}:
            totals.append(cell)
    if len(totals) > 1 or (not totals and not keys):
        raise ValueError("Cannot infer a unique group or grand total")
    return dict(
        detail=d,
        summary=s,
        value=value,
        total=total,
        count=count,
        label=label,
        key=keys[0] if keys else None,
        grand=totals[0] if totals else None,
    )


def infer_structure(report: dict[str, Any]) -> dict[str, Any]:
    """Find one repeated-key detail and unique-key summary, independent of wording."""

    def numeric(text: str) -> bool:
        try:
            number(text)
        except ValueError:
            return False
        return True

    profiles = []
    for index, table in enumerate(report["tables"]):
        refs = table["row_sources"]
        if table["header"] is None:
            refs = refs[1:]
        rows = [report["blocks"][r["block"]]["rows"][r["row"]] for r in refs]
        if len(rows) < 2 or len(rows[0]) < 2 or any(len(r) != len(rows[0]) for r in rows):
            continue
        measures = []
        labels = []
        for col, values in enumerate(zip(*rows, strict=True)):
            cells = [v.strip() for v in values]
            is_number = [numeric(v) for v in cells]
            if all(is_number):
                measures.append(col)
            elif not any(is_number) and all(cells):
                labels.append((col, cells))
        if len(measures) == 1:
            for label, keys in labels:
                profiles.append((index, label, keys, measures[0]))
                if len(profiles) > 128:
                    raise ValueError("Too many possible keys")
    candidates = []
    for d, key, detail, value in profiles:
        groups = set(detail)
        if len(groups) < 2 or len(groups) == len(detail):
            continue
        for s, label, summary, total in profiles:
            if d == s or len(summary) != len(set(summary)):
                continue
            grand = [k for k in summary if k.casefold() in {"total", "grand total"}]
            if len(grand) > 1:
                continue
            shared = groups.intersection(summary)
            if len(shared) >= 2 and len(shared) * 2 >= max(len(groups), len(summary) - len(grand)):
                candidates.append(
                    dict(
                        detail=d,
                        summary=s,
                        key=key,
                        label=label,
                        value=value,
                        total=total,
                        grand=grand[0] if grand else None,
                        count=None,
                    )
                )
    if len(candidates) != 1:
        raise ValueError("Expected one unambiguous repeated-key and unique-key pair")
    return candidates[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--page", required=True, type=int)
    parser.add_argument("--through", required=True, type=int)
    parser.add_argument("--allow-headerless", action="store_true")
    parser.add_argument("--tessdata", type=Path)
    parser.add_argument("--restore-scan", action="store_true")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--structure", action="store_true", help="Infer roles from repeated keys and column types"
    )
    modes.add_argument("--auto", action="store_true", help="Infer column roles from table headers")
    for field in ("detail", "summary", "value", "label", "total", "key", "count"):
        parser.add_argument("--" + field, type=int)
    parser.add_argument("--grand")
    args = parser.parse_args()
    fields = ("detail", "summary", "value", "label", "total", "key", "count", "grand")
    selection = {field: getattr(args, field) for field in fields}
    automatic = args.auto or args.structure
    if automatic and any(x is not None for x in selection.values()):
        parser.error("Use automatic inference without manual selectors")
    if not automatic and any(selection[k] is None for k in fields[:5]):
        parser.error("Specify detail, summary, value, label and total or use --auto")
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
        if args.auto:
            selection = infer(report)
        elif args.structure:
            selection = infer_structure(report)
        result = reconcile(report, **selection)
        result["inferred"] = automatic
        if args.structure:
            result["inference"] = "key-cardinality/v1"
        print(json.dumps(result))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
