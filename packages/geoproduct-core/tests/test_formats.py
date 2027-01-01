"""Reload both native formats and verify the evidence bundle."""

import hashlib
import json
import sqlite3
from contextlib import closing
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
import shapely

from geoproduct.engine import RecordSet, StandaloneContext
from geoproduct.errors import GeoProductError
from geoproduct.geo.shapes import from_shape
from geoproduct.routing import route
from geoproduct.schemas import DatasetManifest, ErrorCode, Evidence, Record, Source
from geoproduct.stages import builtin_registry, formats
from geoproduct.workspace import Workspace


def sample() -> RecordSet:
    return RecordSet.model_validate(
        {
            "records": [
                {
                    "id": "p",
                    "name": "O'Brien \u03bb",
                    "geometry": {"type": "Point", "coordinates": [-73, 41, 2]},
                    "evidence_ids": ["e"],
                    "attributes": {"size": {"value": 4, "evidence_ids": ["e"]}},
                },
                {"id": "l", "geometry": {"type": "LineString", "coordinates": [[1, 2], [3, 4]]}},
                {
                    "id": "a",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 0]]],
                    },
                },
                {"id": "unknown"},
            ],
            "sources": [
                {
                    "id": "src",
                    "title": "List",
                    "type": "user_file",
                    "url_or_ref": "file:x",
                    "licence": "CC0",
                }
            ],
            "evidence": [{"id": "e", "source_id": "src", "supports": ["name", "size"]}],
        }
    )


def run(root: Path, fmt: str, data: RecordSet, **options: Any) -> Path:
    ws = Workspace(root / "workspace").ensure()
    out = root / "out"
    out.mkdir(exist_ok=True)
    ctx = StandaloneContext(ws, out, stage_id="delivery")
    stage = next(s for s in builtin_registry() if s.name == "export." + fmt)
    stage(
        ctx,
        data,
        stage.params.model_validate(
            {"copy_to": str(root / "workspace" / "share"), "name": "sample", **options}
        ),
    )
    return (
        root
        / "workspace"
        / "share"
        / {
            "geopackage": "sample.gpkg",
            "geoparquet": "sample.parquet",
            "pmtiles": "sample.pmtiles",
        }[fmt]
    )


def read(path: Path) -> list[Any]:
    query = "SELECT record_id,name,status,record_json,geometry FROM "
    if path.suffix == ".gpkg":
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert db.execute("PRAGMA application_id").fetchone() == (1196444487,)
            assert db.execute("SELECT srs_id,z,m FROM gpkg_geometry_columns").fetchone() == (
                4326,
                2,
                0,
            )
            return db.execute(query + "records ORDER BY fid").fetchall()
    with closing(import_module("duckdb").connect()) as reader:
        reader.execute("LOAD parquet")
        reader.execute("SET enable_geoparquet_conversion=false")
        meta = dict(
            reader.execute("SELECT key,value FROM parquet_kv_metadata(?)", [str(path)]).fetchall()
        )
        geo = json.loads(meta[b"geo"])
        assert geo["version"] == "1.1.0"
        assert geo["primary_column"] == "geometry"
        assert geo["columns"]["geometry"] == {
            "encoding": "WKB",
            "geometry_types": ["LineString", "Point Z", "Polygon"],
        }
        return list(reader.execute(query + "read_parquet(?)", [str(path)]).fetchall())


@pytest.mark.parametrize("fmt", ["geopackage", "geoparquet"])
def test_bundle(tmp_path: Path, fmt: str) -> None:
    if fmt == "geoparquet":
        pytest.importorskip("duckdb")
    data = sample()
    path = run(tmp_path, fmt, data)
    manifest = DatasetManifest.model_validate_json(Path(str(path) + ".manifest.json").read_bytes())
    assert manifest.record_count == 4
    assert manifest.evidence_count == 1
    assert manifest.source_ids == ["src"]
    assert manifest.licences[0].licence == "CC0"
    assert manifest.bbox == (-73, 0, 3, 41)
    assert {ref.path for ref in manifest.files} == {path.name, path.name + ".provenance.json"}
    for ref in manifest.files:
        blob = (path.parent / ref.path).read_bytes()
        assert len(blob) == ref.size_bytes
        assert hashlib.sha256(blob).hexdigest() == ref.sha256
        assert blob == (tmp_path / "out" / ref.path).read_bytes()
    provenance = json.loads(Path(str(path) + ".provenance.json").read_bytes())
    assert [Source.model_validate(s) for s in provenance["sources"]] == data.sources
    assert [Evidence.model_validate(e) for e in provenance["evidence"]] == data.evidence
    records = []
    for rid, name, status, raw, wkb in read(path):
        if wkb and fmt == "geopackage":
            assert wkb[:8] == b"GP\x00\x01\xe6\x10\x00\x00"
            wkb = wkb[8:]
        rec = Record.model_validate(
            {**json.loads(raw), "geometry": from_shape(shapely.from_wkb(wkb)) if wkb else None}
        )
        assert (rid, name, status) == (rec.id, rec.name, rec.status.value)
        records.append(rec)
    assert records == data.records
    before = {f.name: f.read_bytes() for f in path.parent.iterdir() if f.is_file()}
    with pytest.raises(GeoProductError) as err:
        run(tmp_path, fmt, RecordSet())
    assert err.value.code == ErrorCode.confirmation_required
    assert before == {f.name: f.read_bytes() for f in path.parent.iterdir() if f.is_file()}


@pytest.mark.parametrize("fmt", ["geopackage", "geoparquet"])
def test_reject_invalid(tmp_path: Path, fmt: str) -> None:
    data = sample()
    data.records[0] = Record.model_validate(
        {"id": "bad", "geometry": {"type": "Point", "coordinates": [181, 0]}}
    )
    with pytest.raises(GeoProductError, match="bad"):
        run(tmp_path, fmt, data)
    assert not list((tmp_path / "out").iterdir())


def test_no_silent_closure(tmp_path: Path) -> None:
    record = Record.model_validate(
        {
            "id": "ring",
            "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 1]]]},
        }
    )
    with pytest.raises(GeoProductError, match="ring"):
        run(tmp_path, "geopackage", RecordSet(records=[record]))


def test_missing_extra(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(module: str) -> None:
        raise ImportError(module)

    monkeypatch.setattr(formats, "import_module", missing)
    with pytest.raises(GeoProductError, match="parquet extra"):
        run(tmp_path, "geoparquet", sample())
    assert not list((tmp_path / "out").iterdir())


@pytest.mark.parametrize("fmt", ["geopackage", "geoparquet"])
def test_route(fmt: str) -> None:
    result = route("Export to " + fmt, {}, set(), cli=True, server=False)
    assert "export." + fmt in result["reason"]


def test_batch_boundary(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    data = RecordSet(records=[Record(id=f"site_{i}") for i in range(1024)] + [sample().records[0]])
    path = run(tmp_path, "geoparquet", data)
    with closing(duckdb.connect()) as reader:
        reader.execute("LOAD parquet")
        reader.execute("SET enable_geoparquet_conversion=false")
        rows = reader.execute(
            "SELECT record_id,geometry FROM read_parquet(?)", [str(path)]
        ).fetchall()
        assert [r[0] for r in rows] == [r.id for r in data.records]
        assert sum(wkb is not None for _, wkb in rows) == 1


@pytest.mark.parametrize("fmt", ["geopackage", "geoparquet"])
def test_duplicate_record_id(tmp_path: Path, fmt: str) -> None:
    data = sample()
    data.records.append(data.records[0])
    with pytest.raises(GeoProductError, match="Duplicate record id"):
        run(tmp_path, fmt, data)
    assert not list((tmp_path / "out").iterdir())
