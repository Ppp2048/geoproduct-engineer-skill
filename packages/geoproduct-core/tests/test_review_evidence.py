import hashlib
import io
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from geoproduct import handwriting as hw
from geoproduct.providers import incidents
from geoproduct.table_check import number, reconcile

NOW = datetime(2026, 5, 2, 12, tzinfo=UTC)
BOX = [-98, 30, -97, 31]
ROW = {
    "traffic_report_status": "ACTIVE",
    "traffic_report_id": "a",
    "issue_reported": "Crash",
    "published_date": "2026-05-02T11:00:00Z",
    "location": {"type": "Point", "coordinates": [-98, 30]},
}


def test_incident_window(monkeypatch):
    data = json.dumps(
        [
            ROW,
            dict(ROW, traffic_report_id="b", traffic_report_status="ARCHIVED"),
            dict(ROW, traffic_report_id="c", published_date="2026-05-02T10:59:59Z"),
            dict(ROW, traffic_report_id="d", location={"type": "Point", "coordinates": [1, 2]}),
        ]
    ).encode()

    def fetch(self, url):
        assert url == incidents.URL
        assert self.max_bytes == 1048576
        return SimpleNamespace(url=url, kind="json", body=data, retrieved_at=NOW)

    monkeypatch.setattr(incidents.Fetcher, "fetch", fetch)
    report = incidents.live(BOX)
    assert [f["id"] for f in report["features"]] == ["a"]
    assert report["older_active"] == 1
    assert report["rows"] == 4
    assert report["sha256"] == hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize(
    "rows",
    [
        [ROW, ROW],
        [dict(ROW, traffic_report_status="MAYBE")],
        [dict(ROW, published_date="2026-05-02T12:01:00Z")],
        [dict(ROW, published_date="2026-05-02")],
        [dict(ROW, location={"type": "Point", "coordinates": [True, 30]})],
        [ROW] * 501,
        {},
    ],
)
def test_bad_feed(rows):
    with pytest.raises(ValueError, match=r"incident|geometry|status"):
        incidents.observations(json.dumps(rows).encode(), NOW, BOX)


def test_incident_guard(monkeypatch):
    def redirect(self, url):
        return SimpleNamespace(url="different")

    monkeypatch.setattr(incidents.Fetcher, "fetch", redirect)
    with pytest.raises(ValueError, match="Unexpected"):
        incidents.live(BOX)
    with pytest.raises(ValueError, match="box"):
        incidents.live([0, 1, 0, 2])


def test_handwriting():
    assert hw.decode([34, 34, 0, 34, 1, 63, 94]) == "AA _\u00a3"
    with pytest.raises(ValueError, match="class"):
        hw.decode([95])
    with pytest.raises(ValueError, match="No handwriting"):
        hw.decode([0, 1])


def test_checksum_first(tmp_path):
    (tmp_path / (hw.MODEL + ".xml")).write_bytes(b"untrusted")
    with pytest.raises(ValueError, match="checksum"):
        hw.recognize(b"", tmp_path, False)


def test_restoration():
    image = pytest.importorskip("PIL.Image")
    sheet = image.new("L", (200, 96), 180)

    def restore():
        f = io.BytesIO()
        sheet.save(f, format="PNG")
        return hw.prepare(f.getvalue(), True)

    with pytest.raises(ValueError, match="ink"):
        restore()
    sheet.paste(80, (15, 10, 23, 80))
    sheet.putpixel((80, 40), 0)
    arr = restore()
    assert arr.shape == (1, 1, 96, 2000)
    assert arr[0, 0, 40, 18] == 0
    assert arr[0, 0, 40, 80] == 255


def tables():
    blocks = [
        {"rows": [["region", "price"], ["A", "1,000.25"], ["A", "-0.1"], ["B", "4"]]},
        {
            "rows": [
                ["region", "sum", "n"],
                ["A", "1000.15", "2"],
                ["C", "4", "1"],
                ["Total", "1004", "2"],
            ]
        },
    ]
    return {
        "blocks": blocks,
        "pdf_sha256": "abc",
        "tables": [
            {
                "header": None,
                "row_sources": [{"page": i + 1, "block": i, "row": j} for j in range(4)],
            }
            for i in range(2)
        ],
    }


def compare(data, key=0):
    return reconcile(
        data, detail=0, summary=1, value=1, label=0, total=1, count=2, key=key, grand="Total"
    )


def test_discrepancies():
    report = compare(tables())
    assert report["discrepancies"] == 3
    a, b, c, total = report["checks"]
    assert [item["result"] for item in [a, b, c, total]] == [
        "agrees",
        "missing_summary",
        "missing_detail",
        "difference",
    ]
    assert total["observed_count"] == 3
    assert total["delta"] == "0.15"
    assert total["summary"] == {"page": 2, "block": 1, "row": 3}
    assert len(compare(tables(), None)["checks"]) == 1


def test_ambiguous():
    data = tables()
    data["blocks"][1]["rows"][2][0] = "A"
    with pytest.raises(ValueError, match="Duplicate"):
        compare(data)
    with pytest.raises(ValueError, match="Missing column"):
        compare(tables(), -1)


@pytest.mark.parametrize("text", ["1,22", "NaN", "12O", "1e4", "1" * 31])
def test_uncertain_number(text):
    with pytest.raises(ValueError, match="decimal"):
        number(text)
