"""Run registered network stages against local HTTP contracts only."""

import json
from pathlib import Path
from threading import Event
from typing import Any

import httpx2
import pytest
from pydantic import ValidationError

from geoproduct.engine import RecordSet, StandaloneContext
from geoproduct.errors import GeoProductError
from geoproduct.providers.registry import builtin_providers
from geoproduct.routing import INTENTS, route
from geoproduct.schemas import Basis, ErrorCode, Record
from geoproduct.schemas.geometry import Point
from geoproduct.stages import builtin_registry
from geoproduct.workspace import Workspace

STAGES = {s.name: s for s in builtin_registry()}
OSRM = {
    "code": "Ok",
    "data_version": "fixture-date",
    "routes": [{"distance": 4321, "duration": 350}],
}
VAL = {"trip": {"units": "kilometers", "status": 0, "summary": {"length": 4.321, "time": 350}}}
RING = [[0, 0], [0, 3], [3, 3], [3, 0], [0, 0]]


def contour(ring: Any = RING, minutes: int = 10) -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"metric": "time", "contour": minutes},
                "geometry": {"type": "Polygon", "coordinates": [ring]},
            }
        ],
    }


def run(
    tmp: Path,
    requests: list[httpx2.Request],
    answer: Any,
    engine: str = "osrm",
    iso: bool = False,
    *,
    data: RecordSet | None = None,
    version: str = "test1",
    cancel: Event | None = None,
    **options: Any,
) -> Any:
    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if cancel:
            cancel.set()
        return httpx2.Response(200, json=answer)

    profile = "driving" if engine == "osrm" else "pedestrian"
    env = {
        "GEOPRODUCT_ROUTING_" + k: v
        for k, v in {
            "URL": "https://graph.invalid",
            "PROFILE": profile,
            "ENGINE": engine,
            "DATA_VERSION": version,
            "LICENCE": "synthetic",
            "ATTRIBUTION": "fixture",
        }.items()
    }
    ws = Workspace(tmp)
    reg = builtin_providers(ws, env, transport=httpx2.MockTransport(handler))
    ctx = StandaloneContext(ws, tmp, providers=reg, cancel=cancel)
    stage = STAGES["spatial.isochrone" if iso else "enrich.route"]
    args: dict[str, Any] = dict(
        crs="EPSG:4326", engine=engine, profile=profile, data_version=version
    )
    args.update({"minutes": 10} if iso else {"destination": [3, 4]})
    args.update(options)
    return stage(
        ctx,
        data or RecordSet(records=[Record(id="origin", geometry=Point(coordinates=[1, 2]))]),
        stage.params.model_validate(args),
    )


@pytest.mark.parametrize(("engine", "answer"), [("osrm", OSRM), ("valhalla", VAL)])
def test_network_and_cache(tmp_path: Path, engine: str, answer: Any) -> None:
    calls: list[httpx2.Request] = []
    first = run(tmp_path, calls, answer, engine)
    result = first.data
    attr = result.records[0].attributes["route"]
    assert attr.basis == Basis.estimate
    assert attr.value["reported_data_version"] == ("fixture-date" if engine == "osrm" else None)
    assert attr.value["distance_m"] == 4321
    assert attr.value["duration_s"] == 350
    assert result.records[0].id == "origin"
    assert result.sources[0].licence == "synthetic"
    assert first.providers[0].requests == 1
    ev = result.evidence[0]
    assert ev.id in attr.evidence_ids
    assert ev.source_id == result.sources[0].id
    req = json.loads(ev.note)["request"]
    assert req["engine"] == engine
    assert req["data_version"] == "test1"
    assert req["origin"] == [1, 2]
    assert req["destination"] == [3, 4]
    assert calls[0].url.host == "graph.invalid"
    if engine == "osrm":
        assert calls[0].url.path.startswith("/route/v1/driving/1.")
        assert ";3." in calls[0].url.path
    else:
        query = json.loads(calls[0].url.params["json"])
        assert query["locations"] == [{"lon": 1, "lat": 2}, {"lon": 3, "lat": 4}]
        assert query["costing"] == "pedestrian"
        assert query["units"] == "kilometers"
    assert run(tmp_path, calls, answer, engine).providers[0].cache_hits == 1
    assert len(calls) == 1
    run(tmp_path, calls, answer, engine, version="test2")
    assert len(calls) == 2


def test_isochrone(tmp_path: Path) -> None:
    calls: list[httpx2.Request] = []
    result = run(tmp_path, calls, contour(), "valhalla", True).data
    assert calls[0].url.path == "/isochrone"
    req = json.loads(calls[0].url.params["json"])
    assert req["contours"] == [{"time": 10}]
    assert req["polygons"]
    record = result.records[0]
    assert record.id != "origin"
    assert record.geometry.coordinates == [[RING]]
    assert record.location.basis == Basis.estimate
    assert record.attributes["isochrone"].value["request"]["minutes"] == 10
    assert record.location.evidence_ids == [result.evidence[0].id]


@pytest.mark.parametrize(
    ("engine", "iso", "answer"),
    [
        ("osrm", False, {"code": "NoRoute"}),
        ("osrm", False, {"code": "Ok", "routes": [{"distance": True, "duration": 1}]}),
        ("valhalla", False, {"trip": {**VAL["trip"], "units": "miles"}}),
        ("valhalla", False, {"trip": {**VAL["trip"], "summary": {"time": -1, "length": 1}}}),
        ("valhalla", True, contour(minutes=20)),
        ("valhalla", True, contour([[0, 0], [3, 3], [3, 0], [0, 3], [0, 0]])),
        ("valhalla", True, contour([[True, 0], *RING[1:]])),
        ("valhalla", True, contour([[181, 0], *RING[1:]])),
        ("valhalla", True, contour(RING[:-1])),
    ],
)
def test_malformed_never_cached(tmp_path: Path, engine: str, iso: bool, answer: Any) -> None:
    calls: list[httpx2.Request] = []
    with pytest.raises(GeoProductError) as caught:
        run(tmp_path, calls, answer, engine, iso)
    assert caught.value.code == ErrorCode.provider_error
    run(tmp_path, calls, contour() if iso else VAL if engine == "valhalla" else OSRM, engine, iso)
    assert len(calls) == 2


def test_refuse_before_io(tmp_path: Path) -> None:
    calls: list[httpx2.Request] = []
    with pytest.raises(GeoProductError):
        run(tmp_path, calls, None, iso=True)
    with pytest.raises(GeoProductError):
        run(tmp_path, calls, None, data_version="other")
    with pytest.raises(GeoProductError):
        run(tmp_path, calls, None, profile="walking")
    for kwargs in [
        dict(destination=[True, 2]),
        dict(destination=[0, 91]),
        dict(crs="unknown"),
        dict(url="https://other.invalid"),
    ]:
        with pytest.raises(ValidationError):
            run(tmp_path, calls, None, **kwargs)
    rows = [Record(id=f"p{i}", geometry=Point(coordinates=[1, 2])) for i in range(101)]
    for layer in [rows, [rows[0], Record(id="missing")]]:
        with pytest.raises(GeoProductError):
            run(tmp_path, calls, None, data=RecordSet(records=layer))
    assert not calls


def test_cancel_after_response(tmp_path: Path) -> None:
    calls: list[httpx2.Request] = []
    with pytest.raises(GeoProductError, match=r"(?i)cancel"):
        run(tmp_path, calls, OSRM, cancel=Event())
    assert len(calls) == 1


def test_unconfigured_and_planning(monkeypatch: pytest.MonkeyPatch) -> None:
    assert not builtin_providers(env={}).describe("routing").configured
    with pytest.raises(GeoProductError):
        builtin_providers(env={"GEOPRODUCT_ROUTING_URL": "https://user:pass@graph.invalid"})
    with pytest.raises(GeoProductError):
        builtin_providers(env={"GEOPRODUCT_ROUTING_LICENCE": "unknown"})
    monkeypatch.delenv("GEOPRODUCT_ROUTING_URL", raising=False)
    assert "travel" in INTENTS
    plan = route("Compute travel times", {}, set(), cli=True, server=False)
    assert plan["providers"] == ["routing"]
    assert plan["blockers"]
    assert "destination" in plan["questions"]
    plan = route("Create isochrones offline", {}, set(), cli=True, server=False)
    assert "minutes" in plan["questions"]
    assert plan["blockers"]


@pytest.mark.parametrize("status", [302, 400, 200])
def test_response_limits_and_redaction(tmp_path: Path, status: int) -> None:
    from geoproduct.providers.base import Capability
    from geoproduct.providers.routing import RoutingProvider

    calls = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        return httpx2.Response(
            status,
            headers={"Location": "https://other.invalid/"},
            content=b"x" * 2100000 if status == 200 else b"private-message",
        )

    env = {
        "GEOPRODUCT_ROUTING_" + k: v
        for k, v in {
            "URL": "https://graph.invalid",
            "PROFILE": "auto",
            "ENGINE": "valhalla",
            "DATA_VERSION": "v1",
            "LICENCE": "synthetic",
            "ATTRIBUTION": "fixture",
        }.items()
    }
    provider = builtin_providers(
        Workspace(tmp_path), env, transport=httpx2.MockTransport(handler)
    ).require("routing", Capability.route)
    assert isinstance(provider, RoutingProvider)
    with pytest.raises(GeoProductError) as error:
        provider.query((1, 2), (3, 4), None)
    assert error.value.code == (ErrorCode.too_large if status == 200 else ErrorCode.provider_error)
    assert "private-message" not in str(error.value)
    assert len(calls) == 1


def test_failed_network_response_does_not_poison_retry(tmp_path: Path) -> None:
    calls: list[httpx2.Request] = []
    with pytest.raises(GeoProductError) as error:
        run(tmp_path, calls, {"code": "NoRoute", "routes": []})
    assert error.value.code == ErrorCode.provider_error
    assert len(calls) == 1
    recovered = run(tmp_path, calls, OSRM)
    assert recovered.providers[0].cache_hits == 0
    assert len(calls) == 2
    saved = run(tmp_path, calls, OSRM)
    assert len(calls) == 2
    assert saved.providers[0].cache_hits == 1
    assert (
        saved.data.records[0].attributes["route"] == recovered.data.records[0].attributes["route"]
    )


def test_timing_reference_errors() -> None:
    from geoproduct.providers.travel_validation import timing_errors

    assert timing_errors(100, [80, 110]) == {
        "trips": 2,
        "estimate_s": 100,
        "bias_s": 5,
        "mae_s": 15,
        "max_error_s": 20,
    }
    for bad in ([], [0], [-1], [True], [float("inf")], [float("nan")], [10] * 10001):
        with pytest.raises(ValueError, match="trip"):
            timing_errors(100, bad)
