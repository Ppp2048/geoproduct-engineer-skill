"""Compare equivalent point-coordinate summaries; invoke with the extension on PYTHONPATH."""

import json
import time
import tracemalloc
from collections.abc import Callable
from typing import Any

from geoproduct.geo.engine import inspect_geojson_rust


def python_summary(text: str) -> tuple[int, int, tuple[float, float, float, float]]:
    features = json.loads(text)["features"]
    points = [feature["geometry"]["coordinates"] for feature in features]
    if any(not (-180 <= x <= 180 and -90 <= y <= 90) for x, y in points):
        raise ValueError("coordinates outside longitude/latitude range")
    return (
        len(features),
        len(points),
        (
            min(p[0] for p in points),
            min(p[1] for p in points),
            max(p[0] for p in points),
            max(p[1] for p in points),
        ),
    )


def measure(function: Callable[[str], Any], text: str) -> tuple[Any, float, int]:
    tracemalloc.start()
    start = time.perf_counter()
    result = function(text)
    elapsed = time.perf_counter() - start
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return result, elapsed, peak


def main() -> None:
    for count in (100, 10000):
        data = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [(i % 360) - 180, (i % 180) - 90]},
                }
                for i in range(count)
            ],
        }
        text = json.dumps(data)
        python, python_time, python_memory = measure(python_summary, text)
        rust, rust_time, rust_memory = measure(inspect_geojson_rust, text)
        assert (rust.feature_count, rust.position_count, rust.bounds) == python
        print(
            json.dumps(
                {
                    "features": count,
                    "bytes": len(text.encode()),
                    "python_seconds": python_time,
                    "rust_seconds": rust_time,
                    "python_tracemalloc_bytes": python_memory,
                    "rust_tracemalloc_bytes": rust_memory,
                }
            )
        )


if __name__ == "__main__":
    main()
