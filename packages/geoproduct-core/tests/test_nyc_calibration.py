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
