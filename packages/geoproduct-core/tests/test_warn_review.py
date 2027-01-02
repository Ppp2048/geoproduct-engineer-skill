"""Arithmetic checks retain the original detail, including cancellations."""

import copy

import pytest

from geoproduct.warn_review import reconcile


def report():
    detail = ["Notice Date", "Effective", "Received", "Company", "City", "No. Of", "Layoff/Closure"]
    summary = ["Summary by Month", "Notices", "Employees Affected"]
    row = ["01/01/2025", "02/01/2025", "0 1/02/2025", "Example", "Test", "1,200", "Closure"]
    cancelled = [*row[:3], "Test (CANCELLED)**", "Test", "61", "Closure"]
    return {
        "blocks": [
            {"rows": [detail, row, cancelled]},
            {"rows": [summary, ["January 2025", "1", "1,200"], ["Total", "1", "1,200"]]},
        ],
        "tables": [
            {
                "header": header,
                "row_sources": [{"page": i + 1, "block": i, "row": j} for j in (1, 2)],
            }
            for i, header in enumerate((detail, summary))
        ],
    }


def test_both_totals_and_source_preservation():
    data = report()
    before = copy.deepcopy(data)
    result = reconcile(data)
    assert data == before
    assert result["raw"]["Total"] == [2, 1261]
    assert result["excluding_marked"]["Total"] == [1, 1200]
    assert result["cancelled"][0]["row"] == 2
    assert result["raw_differences"] == ["January 2025", "Total"]
    assert result["remaining_differences"] == []
    assert result["summary_adds_up"]


def test_unexplained_deltas_are_preserved():
    data = report()
    data["blocks"][1]["rows"][2][2] = "999"
    actual = reconcile(data)
    assert not actual["summary_adds_up"]
    assert actual["remaining_differences"] == ["Total"]
    data["blocks"][0]["rows"][2][3] = "Cancellation Services"
    assert reconcile(data)["remaining_differences"] == ["January 2025", "Total"]


@pytest.mark.parametrize(
    ("block", "row", "col", "value"),
    [
        (0, 1, 5, "1O0"),
        (0, 1, 2, "13/01/2026"),
        (1, 2, 0, "January 2025"),
        (1, 2, 0, "Subtotal"),
        (1, 0, 1, "Other"),
    ],
)
def test_reject_ambiguous_inputs(block, row, col, value):
    data = report()
    data["blocks"][block]["rows"][row][col] = value
    with pytest.raises(ValueError, match=r"WARN|month|Duplicate|total"):
        reconcile(data)
