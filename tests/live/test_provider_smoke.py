"""Single public queries with fixed example coordinates. No user data or cache."""

import os
from contextlib import closing
from pathlib import Path

import pytest

from geoproduct.providers.http import HttpClient, Throttle
from geoproduct.providers.registry import builtin_providers
from geoproduct.providers.routing import _parse
from geoproduct.providers.settings import HttpSettings
from geoproduct.workspace import Workspace

pytestmark = pytest.mark.live


@pytest.mark.skipif(
    os.getenv("GEOPRODUCT_LIVE_OSRM") != "1", reason="opt in to public OSRM response check"
)
def test_demo_route() -> None:
    # The public demo does not supply a pinned self-hosted graph. Exercise the
    # transport and response contract without registering a production graph.
    agent = HttpSettings.from_env(
        {"GEOPRODUCT_USER_AGENT": os.environ["GEOPRODUCT_USER_AGENT"]}, None
    )
    settings = HttpSettings(user_agent=agent.user_agent, max_retries=0)
    with closing(HttpClient("routing", settings, Throttle(1))) as http:
        result = http.get_json(
            "https://router.project-osrm.org/route/v1/driving/13.38886,52.51704;13.39763,52.52941",
            {"overview": "false", "steps": "false", "alternatives": "false"},
        )
        estimate = _parse(result.data, "osrm", None)
    assert estimate.distance_m is not None
    assert estimate.duration_s is not None
    assert 1000 < estimate.distance_m < 20000
    assert 0 < estimate.duration_s < 7200
    print(estimate.distance_m, estimate.duration_s)


@pytest.mark.skipif(
    os.getenv("GEOPRODUCT_LIVE_EARTH_SEARCH") != "1",
    reason="opt in to Earth Search and Sentinel COG",
)
def test_earth_search(tmp_path: Path) -> None:
    from geoproduct.engine import RecordSet, StandaloneContext
    from geoproduct.schemas import Record
    from geoproduct.schemas.geometry import Point
    from geoproduct.stages import builtin_registry

    env = {
        "GEOPRODUCT_STAC_" + k: v
        for k, v in {
            "URL": "https://earth-search.aws.element84.com/v1",
            "ASSET_ROOT": "https://e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com/sentinel-2-c1-l2a",
            "COLLECTION": "sentinel-2-c1-l2a",
            "LICENCE": "Copernicus Sentinel Data Legal Notice",
            "ATTRIBUTION": "Contains modified Copernicus Sentinel data 2025, via Earth Search",
        }.items()
    }
    env["GEOPRODUCT_USER_AGENT"] = os.environ["GEOPRODUCT_USER_AGENT"]
    ws = Workspace(tmp_path)
    stage = next(s for s in builtin_registry() if s.name == "enrich.raster_sample")
    ctx = StandaloneContext(ws, tmp_path, providers=builtin_providers(ws, env))
    params = stage.params.model_validate(
        dict(
            lookup="item",
            point_utm_epsg=32632,
            crs="EPSG:4326",
            bbox=[7.421, 43.731, 7.422, 43.732],
            collection="sentinel-2-c1-l2a",
            item="S2C_T32TLP_20250604T102042_L2A",
            asset="red",
            start="2025-06-04T00:00:00Z",
            end="2025-06-05T00:00:00Z",
        )
    )
    data = RecordSet(records=[Record(id="sample", geometry=Point(coordinates=[7.4215, 43.7315]))])
    result = stage(ctx, data, params)
    assert isinstance(result.data, RecordSet)
    assert result.data.records[0].attributes
    assert result.data.evidence
    value = result.data.records[0].attributes["raster_sample"].value
    assert isinstance(value, dict)
    assert value["status"] == "ok"
    assert value["raster_crs"] == "EPSG:32632"
    print(value["sample"], result.providers[0].requests)


@pytest.mark.skipif(
    not os.getenv("GEOPRODUCT_ROUTING_URL") or os.getenv("GEOPRODUCT_LIVE_GRAPH") != "1",
    reason="requires an approved self-hosted routing graph",
)
def test_self_hosted_route(tmp_path: Path) -> None:
    import json

    from geoproduct.engine import RecordSet, Runner, parse_spec
    from geoproduct.providers.routing_settings import KEYS, from_env
    from geoproduct.schemas import Basis, RunStatus

    cases = {
        "berlin": ([13.38886, 52.51704], [13.39763, 52.529407]),
        "monaco": ([7.4259881, 43.7389156], [7.4180114, 43.7326244]),
    }
    origin, destination = cases[os.getenv("GEOPRODUCT_GRAPH_CASE", "berlin")]
    config = from_env(os.environ)
    env = {k: os.environ[k] for k in [*KEYS, "GEOPRODUCT_USER_AGENT"]}
    env["GEOPRODUCT_CACHE_TTL_HOURS"] = "0"
    spec = parse_spec(
        json.dumps(
            {
                "apiVersion": "geoproduct/v1",
                "kind": "Pipeline",
                "name": "graph-check",
                "stages": [
                    {
                        "id": "start",
                        "uses": "collect.records",
                        "with": {
                            "records": [
                                {
                                    "id": "origin",
                                    "geometry": {"type": "Point", "coordinates": origin},
                                }
                            ]
                        },
                    },
                    {
                        "id": "travel",
                        "uses": "enrich.route",
                        "input": "start",
                        "with": {
                            "crs": "EPSG:4326",
                            "engine": config["engine"],
                            "profile": config["profile"],
                            "data_version": config["data_version"],
                            "destination": destination,
                        },
                    },
                ],
            }
        )
    )
    ws = Workspace(tmp_path)
    run = Runner(ws, providers=builtin_providers(ws, env)).run(spec)
    assert run.status == RunStatus.succeeded, run.error
    stage = tmp_path / "runs" / run.run_id / "stages/travel"
    (usage,) = json.loads((stage / "manifest.json").read_bytes())["providers"]
    assert usage["requests"] == 1
    assert usage["cache_hits"] == 0
    output = Runner(ws).output(run.run_id, "travel")
    assert isinstance(output, RecordSet)
    (record,) = output.records
    attr = record.attributes["route"]
    assert attr.basis == Basis.estimate
    result = attr.value
    assert isinstance(result, dict)
    for metric in ("distance_m", "duration_s"):
        value = result[metric]
        assert isinstance(value, (float, int))
        assert not isinstance(value, bool)
        assert value > 0
    (source,) = output.sources
    (evidence,) = output.evidence
    assert source.licence == config["licence"]
    assert source.attribution == config["attribution"]
    assert evidence.source_id == source.id
    assert attr.evidence_ids == [evidence.id]
    assert evidence.note is not None
    request = json.loads(evidence.note)["request"]
    assert request["origin"] == origin
    assert request["destination"] == destination
    for field in ("engine", "profile", "data_version"):
        assert request[field] == config[field]
    duration = result["duration_s"]
    assert isinstance(duration, (float, int))
    if os.getenv("GEOPRODUCT_GRAPH_REFERENCE") == "monaco-valhalla-3.9.3":
        assert os.environ["GEOPRODUCT_GRAPH_CASE"] == "monaco"
        assert config["engine"] == "valhalla"
        assert config["profile"] == "auto"
        assert config["data_version"] == (
            "osm-c2b6fde8432e6bfbee34e2012a47ef0f4bfd7ca2b239f5e17ed88ebb41dba9ce"
        )
        assert result["distance_m"] == pytest.approx(1250.0, abs=0.5)
        assert duration == pytest.approx(107.254, abs=0.001)
    else:
        assert not os.getenv("GEOPRODUCT_GRAPH_REFERENCE")
    if observations := os.getenv("GEOPRODUCT_OBSERVED_TRIPS"):
        from geoproduct.providers.travel_validation import timing_errors

        samples = json.loads(observations)
        assert isinstance(samples, list)
        metrics = timing_errors(duration, samples)
        print(json.dumps(metrics))
        tolerance = float(os.environ["GEOPRODUCT_MAX_MAE_S"])
        assert 0 <= tolerance <= 604800
        assert metrics["mae_s"] <= tolerance
    print(config["engine"], result["distance_m"], "m", result["duration_s"], "s")


@pytest.mark.skipif(
    not os.getenv("GEOPRODUCT_LIVE_PDF_DIR"), reason="requires a reviewed local PDF"
)
def test_local_report(tmp_path: Path) -> None:
    import subprocess
    import sys
    from hashlib import sha256

    from geoproduct.engine import RecordSet
    from geoproduct.schemas import Evidence, ExcerptCheck, SourceType
    from geoproduct_mcp.tools import records, sources
    from geoproduct_mcp.tools.common import Job, ServerState

    folder = Path(os.environ["GEOPRODUCT_LIVE_PDF_DIR"]).resolve(strict=True)
    report = folder / "report.pdf"
    assert report.is_file()
    assert not report.is_symlink()
    assert report.resolve(strict=True).parent == folder
    with report.open("rb") as stream:
        raw = stream.read(8 * 1024**2 + 1)
    assert len(raw) <= 8 * 1024**2
    assert raw.startswith(b"%PDF-")
    case = os.environ.get("GEOPRODUCT_PDF_CASE", "report")
    assert case in {"report", "usgs-landsat"}
    digest = sha256(raw).hexdigest()
    if case == "usgs-landsat":
        assert digest == "22773c1a6dac1b631778be1a0f863e22e6d3e8b597e15f24ac4e0101de5e10f3"
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from geoproduct.pdf_evidence import extract_pdf; "
            "text,info=extract_pdf(sys.stdin.buffer.read()); info.check(text); "
            "assert text and text.strip()",
        ],
        input=raw,
        check=True,
        timeout=30,
        capture_output=True,
    )

    state = ServerState(Workspace(tmp_path), env={})
    job = Job()
    path = state.workspace.path("report.pdf")
    path.write_bytes(raw)
    registered = sources.register_source(
        state, title="Reviewed report", type=SourceType.document, url_or_ref=str(path)
    )
    sid = registered.output.model_dump()["source"]["id"]
    fetched = sources.fetch_source_data(state, job, source_id=sid).output.model_dump()
    assert fetched["sha256"] == digest
    assert fetched["page_count"] > 0
    if case == "report":
        return
    assert fetched["page_count"] == 4
    if model_dir := os.getenv("GEOPRODUCT_TESSDATA"):
        from geoproduct.pdf_review import review

        candidate = review(path, 1, Path(model_dir))
        assert candidate["pdf_sha256"] == digest
        assert candidate["status"] == "needs_review"
        assert "Since 1972" in candidate["ocr"]["text"]
        selected = review(path, 3, table_box=[48, 115, 564, 309])
        assert selected["pdf_sha256"] == digest
        grid = selected["ruled_tables"][0]
        assert len(grid["rows"]) == 12
        assert all(len(row) == 7 for row in grid["rows"])
        assert grid["rows"][0][0] == "Coastal/Aerosol"
        assert grid["rows"][4][0] == "Near-Infrared (NIR)"
        assert grid["rows"][11] == [None, "Band 11", None, None, "--", "--", None]
        assert [(s["row"], s["column"], s["rowspan"], s["colspan"]) for s in grid["spans"]] == [
            (4, 0, 2, 1),
            (4, 6, 2, 1),
            (10, 0, 2, 1),
            (10, 2, 2, 1),
            (10, 3, 2, 1),
            (10, 6, 2, 1),
        ]
    quote = Evidence(
        id="ev",
        source_id=sid,
        supports=["name"],
        excerpt="Since 1972, Landsat satellites have continuously",
    )
    wrong = quote.model_copy(
        update={"id": "wrong", "excerpt": "Since 1872, Landsat satellites have continuously"}
    )
    found, missing = sources.check_excerpts(state, [quote, wrong])
    assert found.excerpt_check == ExcerptCheck.verified
    assert found.excerpt_page == 1
    assert missing.excerpt_check == ExcerptCheck.not_found
    assert missing.excerpt_page is None
    created = records.create_dataset(
        state,
        job,
        records=[{"id": "mission", "name": "Landsat", "evidence_ids": ["ev"]}],
        evidence=[quote],
    )
    reopened = ServerState(Workspace(tmp_path), env={})
    saved = reopened.datasets.load(created.output.model_dump()["dataset"]["dataset_id"])
    # Dataset creation verifies again, recording a new verification time.
    assert isinstance(saved, RecordSet)
    (persisted,) = saved.evidence
    assert persisted.last_verified is not None
    assert persisted.model_copy(update={"last_verified": found.last_verified}) == found
    assert sha256((reopened.sources.folder(sid) / "content.pdf").read_bytes()).hexdigest() == digest
