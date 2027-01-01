"""Offline trace benchmark contracts with a real routing client and mock HTTP."""

from pathlib import Path

import httpx2
import pytest

from geoproduct.errors import GeoProductError
from geoproduct.providers.routing import RoutingProvider, _decode_path
from geoproduct.providers.seattle_timing import _load, _match, evaluate
from geoproduct.providers.settings import HttpSettings


def test_reference_windows_and_paths(tmp_path: Path) -> None:
    calls = []
    shape = "???o}@"

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        return httpx2.Response(
            200,
            json={
                "trip": {
                    "status": 0,
                    "units": "kilometers",
                    "summary": {"time": 270, "length": 0.111},
                    "legs": [{"shape": shape}],
                }
            },
        )

    config = {
        "engine": "valhalla",
        "profile": "auto",
        "url": "http://127.0.0.1:8002",
        "licence": "fixture",
        "data_version": "test",
        "attribution": "fixture",
    }
    provider = RoutingProvider(
        config,
        HttpSettings.from_env({"GEOPRODUCT_USER_AGENT": "geoproduct-test"}, None),
        httpx2.MockTransport(handler),
    )
    try:
        samples = [(i, (i / 300000, 0.0)) for i in range(301)]
        report = evaluate(samples, provider)
        assert report["matched"] == 1
        assert report["mae_s"] == 30
        assert report["bias_s"] == -30
        assert "polyline6" in str(calls[0].url)
        samples[150] = (152, (0.0005, 0.0))
        report = evaluate(samples, provider)
        assert report["windows"][0]["status"] == "sampling_gap"
        assert report["mae_s"] is None
        assert len(calls) == 1
        samples[150] = (150, (0.0005, 0.002))
        report = evaluate(samples, provider)
        assert report["windows"][0]["status"] == "different_path"
        assert report["matched"] == 0
        assert report["bias_s"] is None
        assert len(calls) == 2
        shape = "????"
        with pytest.raises(GeoProductError, match="invalid routing response"):
            evaluate(samples, provider)
    finally:
        provider._client.close()
    path = tmp_path / "track.txt"
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest"):
        _load(path)


def test_path_order_and_limits() -> None:
    assert _decode_path("???o}@") == [(0, 0), (0.001, 0)]
    track = [(0.0, 0.0), (0.001, 0.0)]
    assert _match(track, list(reversed(track))) > 100
    with pytest.raises(ValueError, match="area"):
        _match(track, [(0, 0), (1, 0)])
    for bad in ("???", "????", "???o}", "~~~~~~~", "???\x01"):
        with pytest.raises(ValueError, match="polyline6"):
            _decode_path(bad)
