"""Offline contracts for conservative review of routes and document interpretations."""

import io
import json

import httpx2
import numpy as np
import pytest

from geoproduct.handwriting import variants
from geoproduct.providers.detour import detour
from geoproduct.providers.routing import RoutingProvider
from geoproduct.providers.settings import HttpSettings
from geoproduct.table_check import infer, reconcile


def encode(points):
    out = ""
    previous = [0, 0]
    for x, y in points:
        for i, value in enumerate([y, x]):
            delta = round(value * 1e6) - previous[i]
            previous[i] += delta
            code = delta * 2 if delta >= 0 else -delta * 2 - 1
            while code >= 32:
                out += chr(63 + 32 + code % 32)
                code //= 32
            out += chr(63 + code)
    return out


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("clear", "no_report_intersection"),
        ("blocked", "unsupported_exclusions"),
        ("around", "detour_candidate"),
        ("ignored", "unresolved"),
        ("other", "unresolved"),
        ("second", "detour_candidate"),
    ],
)
def test_route(scenario, expected):
    a, b = (0, 0), (0.01, 0)
    points = [(0.005, 0)]
    if scenario == "clear":
        points = []
    if scenario == "blocked":
        points = [a]
    if scenario in {"other", "second"}:
        points.append((0.005, 0.004))
    calls = []

    def handler(request):
        payload = json.loads(request.url.params["json"])
        calls.append(payload)
        path = [a, b]
        if len(calls) > 1 and scenario != "ignored":
            path = [a, (0.005, 0.004), b]
        if len(calls) == 3 and scenario == "second":
            path = [a, (0.005, -0.004), b]
        return httpx2.Response(
            200,
            json={
                "trip": {
                    "status": 0,
                    "units": "kilometers",
                    "summary": {"time": 70, "length": 1.2},
                    "legs": [{"shape": encode(path)}],
                }
            },
        )

    config = dict(
        engine="valhalla",
        profile="auto",
        url="http://127.0.0.1:8002",
        licence="test",
        data_version="fixture",
        attribution="test",
    )
    provider = RoutingProvider(
        config,
        HttpSettings.from_env({"GEOPRODUCT_USER_AGENT": "test"}, None),
        httpx2.MockTransport(handler),
    )
    try:
        result = detour(provider, a, b, points, 0.0005)
        assert result["status"] == expected
        assert ("candidate" in result) == (scenario in {"around", "second"})
        assert "exclude_polygons" not in calls[0]
        if scenario not in {"clear", "blocked"}:
            assert len(calls) == (3 if scenario in {"other", "second"} else 2)
            if scenario in {"other", "second"}:
                assert len(calls[2]["exclude_polygons"]) == 2
            ring = calls[1]["exclude_polygons"][0]
            assert len(ring) == 5
            assert ring[0] == ring[-1]
        else:
            assert len(calls) == 1
        with pytest.raises(ValueError, match="budget"):
            detour(provider, a, b, points, float("nan"))
    finally:
        provider._client.close()


def test_interpret():
    blocks = [
        {"rows": [["Group", "Cost"], ["A", "1"], ["B", "5"]]},
        {
            "rows": [
                ["Sum", "Group", "Count"],
                ["1", "A", "1"],
                ["6", "B", "1"],
                ["7", "Total", "2"],
            ]
        },
    ]
    data = {
        "blocks": blocks,
        "tables": [
            {"header": None, "row_sources": [dict(block=i, row=j) for j in range(len(b["rows"]))]}
            for i, b in enumerate(blocks)
        ],
        "pdf_sha256": "fixture",
    }
    result = reconcile(data, **infer(data))
    assert result["discrepancies"] == 2
    assert result["selection"]["key"] == 0
    blocks[0]["rows"][0][0] = "Price"
    with pytest.raises(ValueError, match="Ambiguous"):
        infer(data)
    blocks[0]["rows"][0] = ["Region", "unknown"]
    with pytest.raises(ValueError, match="Cannot infer"):
        infer(data)


def test_compare_uncertainty():
    img = pytest.importorskip("PIL.Image")
    line = img.new("L", (240, 96), 190)
    line.paste(30, (40, 20, 50, 70))
    buf = io.BytesIO()
    line.save(buf, format="PNG")
    outputs = iter([34, 35, 35, 34, 34, 34, 0, 0, 0])

    def predict(data):
        assert data[0].shape == (1, 1, 96, 2000)
        scores = np.zeros((250, 1, 95))
        scores[0, 0, next(outputs)] = 1
        return {"output": scores}

    dispute = variants(buf.getvalue(), predict)
    assert dispute["candidate"] is None
    assert set(dispute["alternatives"].values()) == {"A", "B"}
    assert variants(buf.getvalue(), predict)["candidate"] == "A"
    assert not variants(buf.getvalue(), predict)["agreement"]


def test_unfamiliar_grids():
    from geoproduct.table_check import infer_structure

    blocks = [
        {"rows": [["X", "Y"], ["63", "West"], ["42", "East"], ["105", "Total"]]},
        {"rows": [["Memo", "Code"], ["red", "x"], ["blue", "y"]]},
        {"rows": [["Zone", "Quota"], ["East", "20"], ["East", "21"], ["West", "63"]]},
    ]
    data = {
        "blocks": blocks,
        "tables": [
            {"header": None, "row_sources": [dict(block=i, row=j) for j in range(len(b["rows"]))]}
            for i, b in enumerate(blocks)
        ],
        "pdf_sha256": "fixture",
    }
    selection = infer_structure(data)
    assert selection["detail"] == 2
    assert selection["summary"] == 0
    result = reconcile(data, **selection)
    assert result["discrepancies"] == 2
    data["tables"].append(data["tables"][0])
    with pytest.raises(ValueError, match="unambiguous"):
        infer_structure(data)
    data["tables"].pop()
    blocks[2]["rows"][2][1] = "2O"
    with pytest.raises(ValueError, match="unambiguous"):
        infer_structure(data)


def test_damage_rejects_conflicting_digits():
    from geoproduct.handwriting import LABELS, damaged

    img = pytest.importorskip("PIL.Image")
    line = img.new("L", (240, 96), 190)
    line.paste(30, (40, 20, 50, 70))
    buf = io.BytesIO()
    line.save(buf, format="PNG")
    outputs = iter(["07", "07", "07", "O7", "?", "7", "07", "07", "07", "07", "07", "08"])

    def predict(data):
        scores = np.zeros((250, 1, len(LABELS)))
        for i, s in enumerate(next(outputs)):
            scores[i, 0, LABELS.index(s)] = 1
        return {"output": scores}

    agreed = damaged(buf.getvalue(), predict, 2)
    assert agreed["candidate"] == "07"
    assert agreed["matching_reads"] == 3
    assert damaged(buf.getvalue(), predict, 2)["candidate"] is None
    with pytest.raises(ValueError, match="digits"):
        damaged(buf.getvalue(), predict, 0)


def test_repeated_layout():
    from geoproduct.pdf_tables import _join, _repeated_layout

    def grid(page, header, index):
        return {
            "rows": [[header, "Qty"], ["North", "7"]],
            "page": page,
            "block": index,
            "x_edges": [0, 10, 20],
        }

    pages = [
        grid(1, "Sector", 0),
        grid(1, "Division", 1),
        grid(2, "Division", 2),
        grid(2, "Sector", 3),
    ]
    tracks = _repeated_layout(pages)
    assert [r["block"] for r in _join(tracks[0], False)] == [0, 3]
    assert [r["block"] for r in _join(tracks[1], False)] == [1, 2]
    pages[-1]["x_edges"][-1] = 40
    with pytest.raises(ValueError, match="Column geometry"):
        _join(tracks[0], False)
    pages[-1]["rows"][0][0] = "Division"
    assert _repeated_layout(pages) is None
