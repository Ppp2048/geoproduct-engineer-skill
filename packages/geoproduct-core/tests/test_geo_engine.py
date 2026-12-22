"""Integration tests for the optional Rust structural inspector."""

import importlib.util
import json

import pytest

from geoproduct.geo.engine import inspect_geojson_rust


def test_engine_input_limit_precedes_optional_import() -> None:
    with pytest.raises(ValueError, match="input limit"):
        inspect_geojson_rust("large", max_bytes=1)


@pytest.mark.skipif(
    importlib.util.find_spec("geoproduct_engine") is None, reason="optional Rust engine not built"
)
def test_rust_engine_python_boundary() -> None:
    data = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "GeometryCollection",
                    "geometries": [
                        {"type": "Point", "coordinates": [7, 8]},
                        {"type": "LineString", "coordinates": [[0, 1], [2, 3]]},
                    ],
                },
            }
        ],
    }
    result = inspect_geojson_rust(json.dumps(data))
    assert result.feature_count == 1
    assert result.position_count == 3
    assert result.bounds == (0, 1, 7, 8)
    data["features"][0]["geometry"]["geometries"][0]["coordinates"] = [181, 0]
    with pytest.raises(ValueError, match="range"):
        inspect_geojson_rust(json.dumps(data))
