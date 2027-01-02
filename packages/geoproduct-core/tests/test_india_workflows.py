"""Country-specific inputs and global boundary tests. No network requests."""

import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from geoproduct import pdf_review
from geoproduct.providers.india_post import inspect_pin
from geoproduct.providers.nominatim import candidate
from geoproduct.providers.traffic_snapshot import review

EXAMPLE = Path(__file__).resolve().parents[3] / "examples/mumbai-incident.geojson"
AT = datetime.fromisoformat("2026-12-30T12:05:00+05:30")
A = (72.827, 18.924)
B = (72.8272, 18.932)


def test_post(tmp_path):
    file = tmp_path / "postal.csv"
    file.write_text(
        "OfficeName,Pincode,District,StateName,Latitude,Longitude\n"
        "A,400001,Mumbai,Maharashtra,18.93,72.83\n"
        "B,400001,Mumbai,Maharashtra,72.83,18.93\n"
        "C,400001,Mumbai,Maharashtra,NA,NA\n",
        encoding="utf-8-sig",
    )
    data = inspect_pin(file, "400001")
    assert [x["office_lon_lat"] for x in data["offices"]] == [[72.83, 18.93], None, None]
    assert not inspect_pin(file, "560001")["offices"]
    for invalid in ("000001", "40001", "400001.0", " 400001"):
        with pytest.raises(ValueError, match="PIN"):
            inspect_pin(file, invalid)
    file.write_text("pincode,pincode\n")
    with pytest.raises(ValueError, match="headers"):
        inspect_pin(file, "400001")


@pytest.mark.parametrize(
    ("code", "place", "pin"),
    [
        ("in", "\u092e\u0941\u0902\u092c\u0908", "400001"),
        ("in", "\u0b2d\u0b41\u0b2c\u0b28\u0b47\u0b36\u0b4d\u0b71\u0b30", "751024"),
        ("gb", "London", "SW1A 1AA"),
    ],
)
def test_address(code, place, pin):
    item = candidate(
        {
            "lat": "20",
            "lon": "80",
            "address": {"country_code": code, "city": place, "postcode": pin},
        }
    )
    assert item.address.locality == place
    assert item.address.country_code == code.upper()
    assert item.address.postcode == pin


class Graph:
    def route_with_path(self, a, b, *, exclude, half_width):
        response = SimpleNamespace(
            items=[SimpleNamespace(model_dump=lambda **kw: {"distance_m": 12000})],
            retrieved_at=AT,
            from_cache=False,
        )
        return response, [a, b] if exclude else [a, (72.824071, 18.929351), b]


def test_snapshot():
    result = review(Graph(), EXAMPLE.read_bytes(), A, B, AT, 0.0005)
    assert result["status"] == "detour_candidate"
    assert result["incident_ids"] == ["sim-1"]
    assert result["baseline"]["long_detour_review"]
    assert result["delay_measured"] is False


@pytest.mark.parametrize("error", ["age", "date", "duplicate", "status", "point", "area"])
def test_bad_snapshot(error):
    data = json.loads(EXAMPLE.read_bytes())
    f = data["features"][0]
    if error == "age":
        data["captured_at"] = "2026-12-29T12:00:00+05:30"
    if error == "date":
        f["properties"]["reported_at"] = "2026-12-30T11:55:00"
    if error == "duplicate":
        data["features"].append(f)
    if error == "status":
        f["properties"]["status"] = "closed"
    if error == "point":
        f["geometry"]["coordinates"] = [True, 19]
    if error == "area":
        data["bbox"] = [0, 1, 2, 3]
    with pytest.raises(ValueError, match=r"incident|capture|study|geometry"):
        review(None, json.dumps(data).encode(), A, B, AT, 0.0005)


def test_ocr_language_boundary(tmp_path):
    for language in ("hin", "mar", "ori", "eng+hin"):
        with pytest.raises(ValueError, match="Regional OCR"):
            pdf_review.review(tmp_path / "missing.pdf", 1, language=language)
    with pytest.raises(ValueError, match="Regional OCR"):
        pdf_review.review(tmp_path / "missing.pdf", 1, tmp_path, language="../other")
