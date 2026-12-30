"""Offline release, geometry, policy, and cross-provider regression tests."""

import importlib.util
import json
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError
from shapely.geometry import Point

from geoproduct.engine import Runner, load_spec_file
from geoproduct.errors import GeoProductError
from geoproduct.geo.shapes import to_shape
from geoproduct.providers import osm, overture
from geoproduct.providers.base import BuildingQuery, Capability, FeatureQuery
from geoproduct.providers.registry import builtin_providers
from geoproduct.resolve.dedupe import DedupeSettings, resolve
from geoproduct.schemas import Area, ErrorCode, RunStatus, Source, SourceType
from geoproduct.stages._common import licence_notices
from geoproduct.stages.collect import BuildingsParams, FeaturesParams
from geoproduct.workspace import Workspace

RELEASE = "2026-01-01.0"
AREA = Area(bbox=(0.003, 0.003, 0.005, 0.005))
EXAMPLE = Path(__file__).parents[3] / "examples/pipelines/overture-osm-crosscheck.yaml"
SAMPLES = Path(overture.__file__).with_name("sample_town")
optional = pytest.mark.skipif(
    not all(
        importlib.util.find_spec(x)
        for x in ("duckdb", "duckdb_extension_spatial", "duckdb_extension_httpfs")
    ),
    reason="install [overture]",
)


def query(theme="places", **kwargs):
    return FeatureQuery.model_validate(
        {"area": AREA, "theme": theme, "release": overture.SAMPLE, "tags": {"type": None}, **kwargs}
    )


def catalog(**options):
    return {
        "GEOPRODUCT_OVERTURE_CATALOG": json.dumps(
            {
                "release": RELEASE,
                "network": True,
                "themes": {
                    "places": {"licence": "CDLA-Permissive-2.0", "attribution": "Sample supplier"}
                },
                **options,
            }
        )
    }


def provider(tmp_path, env=None):
    return builtin_providers(Workspace(tmp_path), env or {}).get("overture")


@pytest.mark.parametrize("release", [None, "latest", "../../x", "2026-01-01.0/*", "' ; SELECT 1"])
def test_requires_pinned_release(release):
    with pytest.raises(ValidationError):
        FeaturesParams(provider="overture", release=release, area=AREA, tags={"type": None})
    with pytest.raises(ValidationError):
        BuildingsParams(provider="overture", release=release, area=AREA)


def test_foreign_options_and_non_bbox_rejected():
    with pytest.raises(ValidationError, match="only to Overture"):
        BuildingsParams(provider="fixture", area=AREA, release=RELEASE)
    with pytest.raises(ValidationError, match="buildings theme"):
        BuildingsParams(provider="overture", area=AREA, theme="places", release=RELEASE)
    with pytest.raises(ValidationError, match="bbox"):
        BuildingsParams(provider="overture", area=Area(point=(0, 0), radius_m=10), release=RELEASE)


def test_missing_extra(tmp_path, monkeypatch):
    registry = builtin_providers(Workspace(tmp_path), {})
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    with pytest.raises(GeoProductError, match=r"geoproduct-core\[overture\]") as error:
        registry.require("overture", Capability.features)
    assert error.value.code == ErrorCode.auth_missing
    assert registry.require("fixture", Capability.buildings)


@pytest.mark.parametrize(
    "env",
    [
        {},
        catalog(release="2025-01-01.0"),
        catalog(themes={}),
        catalog(network=False),
        catalog(network="true"),
        catalog(themes={"places": {"licence": "unknown", "attribution": "a"}}),
    ],
)
def test_fail_closed_before_query(tmp_path, env):
    with pytest.raises(GeoProductError) as exc:
        provider(tmp_path, env).features(query(release=RELEASE))
    assert exc.value.code == ErrorCode.policy_refused


def test_missing_agent_and_outside_workspace(tmp_path):
    with pytest.raises(GeoProductError) as exc:
        provider(tmp_path, catalog()).features(query(release=RELEASE))
    assert exc.value.code == ErrorCode.auth_missing
    with pytest.raises(GeoProductError) as exc:
        provider(tmp_path, catalog(network=False, directory=str(tmp_path.parent))).features(
            query(release=RELEASE)
        )
    assert exc.value.code == ErrorCode.path_not_allowed


def test_only_reviewed_remote_path_and_cache(tmp_path, monkeypatch):
    calls = []

    monkeypatch.setattr(overture, "execute", lambda scan, deadline: overture.collect_bytes(scan))

    def scan(paths, bbox, agent, *_):
        calls.append((paths, bbox, agent))
        yield {"id": "test", "geometry": Point(0.004, 0.004).wkb, "confidence": 0.7}

    monkeypatch.setattr(overture, "_scan", scan)
    source = provider(tmp_path, {**catalog(), "GEOPRODUCT_USER_AGENT": "sample-tests/1"})
    for attempt in range(2):
        result = source.features(query(release=RELEASE))
        assert result.from_cache == bool(attempt)
        assert result.items[0].external_ids["gers"] == "test"
    assert len(calls) == 1
    paths, bbox, agent = calls[0]
    assert paths == [
        f"s3://overturemaps-us-west-2/release/{RELEASE}/theme=places/type=place/*.parquet"
    ]
    assert bbox == AREA.bbox
    assert agent.startswith("sample-tests/1")


@optional
@pytest.mark.parametrize(
    ("theme", "identifier"),
    [
        ("places", "site"),
        ("transportation", "road"),
        ("divisions", "centre"),
        ("buildings", "block"),
    ],
)
def test_true_intersection_and_full_shapes(tmp_path, theme, identifier):
    result = provider(tmp_path).features(query(theme))
    (row,) = result.items
    assert row.id == f"overture:{identifier}"
    assert row.external_ids["gers"] == identifier
    assert row.attributes["overture_sources"].value == [
        {"dataset": "synthetic", "record_id": identifier}
    ]
    assert result.licence == "CC0-1.0"
    if theme == "transportation":
        assert to_shape(row.geometry).bounds == (0.001, 0.004, 0.009, 0.004)
    if theme == "places":
        assert row.attributes["overture_confidence"].value == 0.91
        assert row.confidence is None


@optional
def test_seam_tags_and_limit(tmp_path):
    source = provider(tmp_path)
    wrapped = Area(bbox=(179, 0, -179, 0.01))
    assert {r.id for r in source.features(query(area=wrapped)).items} == {
        "overture:east",
        "overture:west",
    }
    limited = source.features(query(area=wrapped, limit=1))
    assert limited.truncated
    assert len(limited.items) == 1
    assert not source.features(query(tags={"category": ["clinic"]})).items
    assert not source.features(query(tags={"name": "' OR 1=1 --"})).items
    with pytest.raises(GeoProductError, match="filters"):
        source.features(query(tags={"amenity": None}))


@optional
@pytest.mark.parametrize(
    ("tags", "merges"),
    [
        ({"ref:gers": "site"}, 1),
        ({"addr:street": "Sample Street", "addr:housenumber": "1"}, 1),
        ({}, 0),
        ({"ref:gers": "different", "addr:street": "Sample Street", "addr:housenumber": "1"}, 0),
    ],
)
def test_osm_resolution(tmp_path, tags, merges):
    (row,) = provider(tmp_path).features(query()).items
    osm_row = osm.to_record(
        {"type": "node", "id": 5, "tags": {"name": row.name, "amenity": "hospital", **tags}},
        Point(0.00401, 0.004),
    )
    result = resolve([row, osm_row], DedupeSettings(same_category=False))
    assert result.merges == merges
    assert len(result.records) == 2 - merges
    if not tags:
        assert result.possible == 1
        assert all(any("Possible duplicate" in s for s in r.limitations) for r in result.records)


@optional
def test_example_export_and_local_theme_terms(tmp_path):
    workspace = Workspace(tmp_path)
    terms = {}
    for theme, kind in [("places", "place"), ("buildings", "building")]:
        folder = tmp_path / RELEASE / f"theme={theme}" / f"type={kind}"
        folder.mkdir(parents=True)
        shutil.copyfile(SAMPLES / f"{theme}.parquet", folder / "test.parquet")
        terms[theme] = {
            "licence": "ODbL-1.0" if theme == "buildings" else "CDLA-Permissive-2.0",
            "attribution": f"Synthetic {theme} credit",
        }
    env = catalog(directory=str(tmp_path), network=False, themes=terms)
    runner = Runner(workspace, providers=builtin_providers(workspace, env))
    spec = load_spec_file(EXAMPLE)
    spec.params["release"] = RELEASE
    run = runner.run(spec)
    assert run.status == RunStatus.succeeded, run.error
    directory = tmp_path / "runs" / run.run_id / "stages"
    for stage, theme in [("places", "places"), ("buildings", "buildings")]:
        manifest = json.loads((directory / stage / "manifest.json").read_text())
        (usage,) = manifest["providers"]
        assert usage["licence"] == terms[theme]["licence"]
        assert usage["attribution"] == terms[theme]["attribution"]
        assert usage["data_timestamp"] == manifest["params"]["release"] == RELEASE
    export = json.loads((directory / "export" / "crosscheck.manifest.json").read_text())
    assert {x["attribution"] for x in export["licences"]} >= {
        v["attribution"] for v in terms.values()
    }
    (place,) = runner.output(run.run_id, "places").records
    assert place.attributes["overture_sources"].evidence_ids
    (building,) = runner.output(run.run_id, "buildings").buildings
    assert building.height_m == 12
    assert building.levels == 3
    assert building.properties["sources"][0]["record_id"] == "block"
    assert any(
        r.building_match.building_ref == building.ref
        for r in runner.output(run.run_id, "matched").records
    )


@optional
def test_native_extensions_and_fixture_footprints(tmp_path):
    with overture._connection("test-suite/1.0") as db:
        assert db.execute(
            "select count(*) from duckdb_extensions() "
            "where loaded and extension_name in ('spatial','httpfs')"
        ).fetchone() == (2,)
    result = provider(tmp_path).buildings(BuildingQuery(area=AREA, release=overture.SAMPLE))
    assert result.items[0].ref.provider == "overture"


def test_long_theme_credits_are_kept_in_full():
    sources = [
        Source(
            id=theme,
            title=theme,
            type=SourceType.open_data_portal,
            url_or_ref=f"overture:sample-town-v1:{theme}",
            licence="ODbL-1.0",
            attribution=theme + " credit" * 180,
        )
        for theme in ("buildings", "divisions")
    ]
    notices = licence_notices(sources)
    assert all(n.share_alike for n in notices)
    assert [(n.source_ids, n.attribution) for n in notices] == [
        ([s.id], s.attribution) for s in sources
    ]


def test_current_places_taxonomy_filter(tmp_path, monkeypatch):
    row = {
        "id": "hospital",
        "geometry": Point(0.004, 0.004).wkb,
        "taxonomy": {"primary": "hospital"},
        "basic_category": "healthcare",
    }
    monkeypatch.setattr(overture, "_scan", lambda *_: (x for x in [row]))
    result = provider(tmp_path).features(query(tags={"category": "hospital"}))
    (place,) = result.items
    assert place.category == "hospital"
    assert place.attributes["overture_basic_category"].value == "healthcare"
    assert place.attributes["overture_taxonomy"].value == row["taxonomy"]


def test_bad_crs_and_invalid_geometry(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="CRS84"):
        overture._check_metadata(
            json.dumps(
                {
                    "version": "1.1.0",
                    "primary_column": "geometry",
                    "columns": {"geometry": {"encoding": "WKB", "crs": None}},
                }
            ).encode()
        )
    monkeypatch.setattr(
        overture, "_scan", lambda *_: (x for x in [{"id": "bad", "geometry": Point(210, 0).wkb}])
    )
    with pytest.raises(GeoProductError) as exc:
        provider(tmp_path).features(query())
    assert exc.value.code == ErrorCode.provider_error


@pytest.mark.parametrize(
    "key",
    [
        "../other.parquet",
        "a/b.parquet",
        "part-*.parquet",
        "part-?.parquet",
        "part-[1].parquet",
        "https://example.org/a.parquet",
        "a.parquet?x",
    ],
)
def test_reject_unexpected_partition_key(key):
    prefix = "s3://overturemaps-us-west-2/release/2026-01-01.0/theme=places/type=place/"

    with pytest.raises(ValueError, match="unexpected Overture partition"):
        overture._remote_files([prefix + key], prefix + "*.parquet")


@pytest.mark.parametrize("failure", [None, "missing", "duplicate", "substitution", "ambiguous"])
def test_scan_binds_metadata_and_rows_to_one_listing(monkeypatch, failure):
    from contextlib import nullcontext

    prefix = "s3://overturemaps-us-west-2/release/2026-01-01.0/theme=places/type=place/"
    files = [prefix + "part-0000.zstd.parquet", prefix + "part-0001.zstd.parquet"]
    geo = json.dumps(
        {
            "version": "1.1.0",
            "primary_column": "geometry",
            "columns": {"geometry": {"encoding": "WKB"}},
        }
    ).encode()
    calls = []

    class Scan:
        def execute(self, sql, args):
            self.sql = sql
            calls.append(args[0])
            return self

        def fetchall(self):
            assert "parquet_kv_metadata" in self.sql
            second = prefix + "other.parquet" if failure == "substitution" else files[1]
            return [(files[0], [geo]), (second, [geo, geo] if failure == "ambiguous" else [geo])]

        def fetchmany(self, size):
            assert "read_parquet" in self.sql
            return []

    monkeypatch.setattr(overture, "_connection", lambda _: nullcontext(Scan()))
    pattern = prefix + "*.parquet"
    from geoproduct.providers import overture_io

    class Names(dict):
        def __iter__(self):
            if failure == "duplicate":
                return iter([files[0]] * 2)
            return super().__iter__()

    def listed(db, agent, key, budget):
        calls.append(key)
        return nullcontext(
            Names() if failure == "missing" else Names({file: file for file in files})
        )

    monkeypatch.setattr(overture_io, "partitions", listed)
    scan = overture._scan([pattern], AREA.bbox, "test/1", False, overture.Budget(100))
    if failure:
        with pytest.raises(ValueError, match=r"partition|metadata"):
            list(scan)
        assert len(calls) < 3
    else:
        assert list(scan) == []
        assert calls == [pattern, files, files]
