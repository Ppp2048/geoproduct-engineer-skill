"""No remote access. Fixed link with separated fit and test days."""

from datetime import date
from types import SimpleNamespace

import pytest

from geoproduct.providers.nyc_calibration import calibrate


class Graph:
    def route_with_path(self, a, b):
        estimate = SimpleNamespace(duration_s=100, distance_m=1110)
        return SimpleNamespace(items=[estimate], from_cache=False, retrieved_at="fixture"), [a, b]


def rows():
    return [
        dict(
            link_id="23",
            link_name="Example",
            link_points="40.7,-74 40.71,-74",
            status="0",
            speed=str(1110 / 0.44704 / elapsed),
            travel_time=str(elapsed),
            data_as_of=f"2026-12-0{day}T08:{minute:02}:00.000",
        )
        for day, elapsed in [(1, 140), (2, 160), (3, 155)]
        for minute in range(0, 30, 5)
    ]


def test_held_out_calibration_and_fallback():
    source = rows()
    split = date(2026, 12, 3)
    result = calibrate(source, Graph(), split)
    assert result["training_rows"] == 12
    assert result["holdout_rows"] == 6
    assert result["baseline_mae_s"] == 55
    assert result["calibrated_mae_s"] == 5
    assert result["calibrated_bias_s"] == -5
    extra = dict(source[-1], data_as_of="2026-12-03T09:00:00.000")
    rejected = dict(extra, data_as_of="2026-12-03T09:05:00.000", status="-101")
    mismatch = dict(extra, data_as_of="2026-12-03T09:10:00.000", speed="2")
    updated = calibrate([*reversed(source), extra, rejected, mismatch], Graph(), split)
    assert updated["buckets"] == result["buckets"]
    assert updated["fallback_rows"] == 1
    assert updated["calibrated_mae_s"] == pytest.approx(85 / 7)
    assert updated["excluded"]["nonzero_status"] == 1
    assert updated["excluded"]["distance_mismatch"] == 1


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"link_id": "42"}, "Multiple"),
        ({"speed": "NaN"}, "Nonfinite"),
        ({"status": "1"}, "status"),
        ({"data_as_of": "2026-12-01T08:00:00.000"}, "Duplicate"),
    ],
)
def test_invalid_sensor_snapshot(change, reason):
    source = rows()
    source[-1].update(change)
    with pytest.raises(ValueError, match=reason):
        calibrate(source, Graph(), date(2026, 12, 3))


def test_no_training_and_wrong_graph():
    with pytest.raises(ValueError, match="Insufficient"):
        calibrate(rows(), Graph(), date(2026, 12, 2))

    class Wrong(Graph):
        def route_with_path(self, a, b):
            response, path = super().route_with_path(a, b)
            return response, list(reversed(path))

    with pytest.raises(ValueError, match="matching"):
        calibrate(rows(), Wrong(), date(2026, 12, 3))


def chicago_rows():
    return [
        dict(
            time=item["data_as_of"],
            segment_id="127",
            speed="20",
            street="Ashland",
            direction="NB",
            from_street="Addison",
            to_street="Irving Park",
            length="0.69",
            start_latitude="41.94",
            end_latitude="41.95",
            start_longitude="-87.67",
            end_longitude="-87.67",
        )
        for item in rows()
    ]


def test_chicago_separate_calibration_and_missing_readings():
    from geoproduct.providers.nyc_calibration import chicago

    data = chicago_rows()
    data[-1]["speed"] = "-1"
    data[-2]["speed"] = "0"
    result = chicago(data, Graph(), date(2026, 12, 3))
    assert result["schema"] == "chicago-link-calibration/v1"
    assert result["training_rows"] == 12
    assert result["holdout_rows"] == 4
    assert result["excluded"] == {"missing_speed": 1, "zero_speed": 1, "distance_mismatch": 0}
    assert result["baseline_mae_s"] == pytest.approx(24.2)
    assert result["calibrated_mae_s"] == pytest.approx(0)
    data[-3]["speed"] = "10"
    changed = chicago(data, Graph(), date(2026, 12, 3))
    assert changed["buckets"] == result["buckets"]
    assert changed["calibrated_mae_s"] > 0


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("direction", "SB", "Direction"),
        ("start_latitude", "40.7", "Chicago"),
        ("length", "nan", "length"),
        ("speed", "-2", "speed"),
        ("speed", "inf", "speed"),
        ("length", "5", "Insufficient"),
    ],
)
def test_chicago_rejects_bad_links(field, value, reason):
    from geoproduct.providers.nyc_calibration import chicago

    data = chicago_rows()
    for item in data:
        item[field] = value
    with pytest.raises(ValueError, match=reason):
        chicago(data, Graph(), date(2026, 12, 3))


def test_chicago_cannot_mix_segments_or_repeat_timestamps():
    from geoproduct.providers.nyc_calibration import chicago

    data = chicago_rows()
    with pytest.raises(ValueError, match="Duplicate"):
        chicago([*data, data[0]], Graph(), date(2026, 12, 3))
    data[-1]["segment_id"] = "137"
    with pytest.raises(ValueError, match="Multiple"):
        chicago(data, Graph(), date(2026, 12, 3))
