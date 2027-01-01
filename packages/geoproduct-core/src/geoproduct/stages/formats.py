"""Evidence-preserving vector exports. Only private scratch paths enter native writers."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from importlib import import_module
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import shapely
from pydantic import Field, StrictBool

from geoproduct.engine.data import DataKind, RecordSet
from geoproduct.engine.fingerprint import sha256_bytes, short_id
from geoproduct.engine.stage import StageContext, StageResult, stage
from geoproduct.errors import GeoProductError
from geoproduct.geo.shapes import from_shape, to_shape
from geoproduct.schemas import DatasetManifest, ErrorCode
from geoproduct.stages._common import licence_notices, provenance_index
from geoproduct.stages.output import (
    OutputParams,
    _bbox,
    _json_bytes,
    _publish,
    _stem,
    _validate_export_geometries,
)

_Row = tuple[str, str | None, str, str, bytes | None]
_HEADER = b"GP\x00\x01" + (4326).to_bytes(4, "little")


def _rows(ctx: StageContext, data: RecordSet, types: set[str]) -> Iterator[_Row]:
    for record in data.records:
        ctx.check()
        wkb = None
        if record.geometry is not None:
            try:
                geom = to_shape(record.geometry)
                if geom.is_empty or not geom.is_valid or from_shape(geom) != record.geometry:
                    raise ValueError("Invalid or changed geometry")
                wkb = bytes(shapely.to_wkb(geom, flavor="iso", byte_order=1))
                if from_shape(shapely.from_wkb(wkb)) != record.geometry:
                    raise ValueError("Lossy WKB conversion")
                types.add(geom.geom_type + (" Z" if geom.has_z else ""))
            except (ValueError, TypeError, IndexError, shapely.errors.GEOSException) as exc:
                raise GeoProductError(
                    ErrorCode.invalid_input, f"Cannot export geometry unchanged for {record.id}."
                ) from exc
        yield (
            record.id,
            record.name,
            record.status.value,
            record.model_dump_json(exclude={"geometry"}),
            wkb,
        )


_SCHEMA = """
PRAGMA application_id=1196444487;
PRAGMA user_version=10300;
CREATE TABLE gpkg_spatial_ref_sys(srs_name TEXT NOT NULL,srs_id INTEGER PRIMARY KEY,
 organization TEXT NOT NULL,organization_coordsys_id INTEGER NOT NULL,
 definition TEXT NOT NULL,description TEXT);
INSERT INTO gpkg_spatial_ref_sys VALUES
 ('Undefined Cartesian',-1,'NONE',-1,'undefined',NULL),
 ('Undefined geographic',0,'NONE',0,'undefined',NULL),
 ('WGS 84',4326,'EPSG',4326,'GEOGCS["WGS 84",
 DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],
 PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433],
 AUTHORITY["EPSG","4326"]]',NULL);
CREATE TABLE gpkg_contents(table_name TEXT PRIMARY KEY,data_type TEXT NOT NULL,
 identifier TEXT UNIQUE,description TEXT DEFAULT '',last_change DATETIME NOT NULL
 DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),min_x DOUBLE,min_y DOUBLE,max_x DOUBLE,max_y DOUBLE,
 srs_id INTEGER REFERENCES gpkg_spatial_ref_sys(srs_id));
CREATE TABLE gpkg_geometry_columns(table_name TEXT NOT NULL REFERENCES gpkg_contents(table_name),
 column_name TEXT NOT NULL,geometry_type_name TEXT NOT NULL,
 srs_id INTEGER NOT NULL REFERENCES gpkg_spatial_ref_sys(srs_id),
 z TINYINT NOT NULL,m TINYINT NOT NULL,
 PRIMARY KEY(table_name,column_name), UNIQUE(table_name));
CREATE TABLE records(fid INTEGER PRIMARY KEY,record_id TEXT NOT NULL,name TEXT,status TEXT NOT NULL,
 record_json TEXT NOT NULL,geometry GEOMETRY);
INSERT INTO gpkg_contents(table_name,data_type,identifier,srs_id)
 VALUES ('records','features','records',4326);
INSERT INTO gpkg_geometry_columns VALUES ('records','geometry','GEOMETRY',4326,2,0);
"""


def _package(path: Path, rows: Iterator[_Row]) -> None:
    with closing(sqlite3.connect(path)) as db:
        db.executescript(_SCHEMA)
        db.executemany(
            "INSERT INTO records(record_id,name,status,record_json,geometry) VALUES(?,?,?,?,?)",
            (
                (rid, name, status, raw, _HEADER + wkb if wkb else None)
                for rid, name, status, raw, wkb in rows
            ),
        )
        db.commit()


def _parquet(path: Path, rows: Iterator[_Row], types: set[str]) -> None:
    try:
        duckdb = import_module("duckdb")
    except (ImportError, OSError) as exc:
        raise GeoProductError(
            ErrorCode.capability_unsupported,
            "GeoParquet requires the optional parquet extra.",
            hint="Run uv sync --locked --all-packages --extra parquet.",
        ) from exc
    with closing(
        duckdb.connect(
            config={
                "threads": 1,
                "autoinstall_known_extensions": False,
                "autoload_known_extensions": False,
                "memory_limit": "512MB",
                "temp_directory": str(path.parent / "spill"),
            }
        )
    ) as db:
        db.execute("LOAD parquet")
        db.execute("SET allowed_directories = ?", [[str(path.parent)]])
        db.execute("SET enable_external_access=false")
        db.execute(
            "CREATE TABLE records(record_id VARCHAR,name VARCHAR,status VARCHAR,"
            "record_json VARCHAR,geometry BLOB)"
        )
        for batch in batched(rows, 1024):
            db.execute(
                "INSERT INTO records SELECT unnest(?),unnest(?),unnest(?),unnest(?),unnest(?)",
                [list(col) for col in zip(*batch, strict=True)],
            )
        # GeoParquet 1.1 defines omitted CRS as OGC:CRS84 (longitude, latitude).
        geo = (
            _json_bytes(
                {
                    "version": "1.1.0",
                    "primary_column": "geometry",
                    "columns": {"geometry": {"encoding": "WKB", "geometry_types": sorted(types)}},
                }
            )
            .decode()
            .strip()
        )
        db.execute("COPY records TO ? (FORMAT parquet, KV_METADATA {geo: ?})", [str(path), geo])


def _export(
    ctx: StageContext,
    data: RecordSet,
    params: OutputParams,
    fmt: Literal["geopackage", "geoparquet", "pmtiles"],
) -> StageResult:
    ctx.check()
    if len({r.id for r in data.records}) != len(data.records):
        raise GeoProductError(ErrorCode.invalid_input, "Duplicate record id in export.")
    provenance_index(data)
    _validate_export_geometries(data)
    suffix = {"geopackage": ".gpkg", "geoparquet": ".parquet", "pmtiles": ".pmtiles"}[fmt]
    name = _stem(ctx, params, suffix)
    count = len(data.records)
    types: set[str] = set()
    with TemporaryDirectory() as folder:
        path = Path(folder) / ("records" + suffix)
        rows = _rows(ctx, data, types)
        if fmt == "pmtiles":
            from geoproduct.stages.tiles import write_tiles

            if not isinstance(params, TileParams):
                raise ValueError("Missing PMTiles options")
            write_tiles(
                ctx,
                data,
                path,
                min_zoom=params.min_zoom,
                large=params.large,
                summarize=params.z_mode != "reject",
                embed=params.z_mode == "embed",
            )
        elif fmt == "geopackage":
            _package(path, rows)
        else:
            _parquet(path, rows, types)
        ctx.check()
        content = path.read_bytes()
    provenance = _json_bytes(
        {
            **(
                {"records": [r.model_dump(mode="json") for r in data.records]}
                if fmt == "pmtiles"
                else {}
            ),
            "sources": [s.model_dump(mode="json") for s in data.sources],
            "evidence": [e.model_dump(mode="json") for e in data.evidence],
        }
    )
    prefix = name + suffix
    files: list[tuple[str, bytes, str, int | None]] = [
        (prefix, content, fmt, count),
        (prefix + ".provenance.json", provenance, "json", None),
    ]
    description = None
    if isinstance(params, TileParams):
        description = (
            f"Display only. XYZ Web Mercator zooms {params.min_zoom}-10. "
            "4096-unit grid, clipped and rounded, only duplicate vertices removed. "
            f"Source Z mode {params.z_mode}. Original EPSG:4326 data in provenance sidecar."
        )
    manifest = DatasetManifest(
        id=short_id(
            "ds", ctx.run_id, ctx.stage_id, sha256_bytes(content), sha256_bytes(provenance)
        ),
        name=name,
        description=description,
        created_at=ctx.started_at,
        record_count=count,
        evidence_count=len(data.evidence),
        bbox=_bbox(data.records),
        source_ids=[s.id for s in data.sources],
        run_id=ctx.run_id,
        stage_id=ctx.stage_id,
        licences=licence_notices(data.sources),
        files=[
            {
                "path": filename,
                "sha256": sha256_bytes(blob),
                "format": kind,
                "size_bytes": len(blob),
                "record_count": n,
            }
            for filename, blob, kind, n in files
        ],
    )
    files.append(
        (
            prefix + ".manifest.json",
            _json_bytes(manifest.model_dump(mode="json"), indent=2),
            "json",
            None,
        )
    )
    ctx.check()
    return StageResult(_publish(ctx, params, files), input_count=count)


@stage(
    version="2",
    name="export.geopackage",
    params=OutputParams,
    input=DataKind.records,
    output=DataKind.files,
    retry_safe=False,
    summary="Write WGS84 GeoPackage records, provenance and a hashed manifest.",
)
def export_geopackage(ctx: StageContext, data: RecordSet, params: OutputParams) -> StageResult:
    return _export(ctx, data, params, "geopackage")


@stage(
    version="2",
    name="export.geoparquet",
    params=OutputParams,
    input=DataKind.records,
    output=DataKind.files,
    retry_safe=False,
    summary="Write GeoParquet WKB records, provenance and a hashed manifest with optional DuckDB.",
)
def export_geoparquet(ctx: StageContext, data: RecordSet, params: OutputParams) -> StageResult:
    return _export(ctx, data, params, "geoparquet")


class TileParams(OutputParams):
    min_zoom: int = Field(default=0, ge=0, le=10, strict=True)
    large: StrictBool = False
    z_mode: Literal["reject", "summary", "embed"] = "reject"


@stage(
    version="4",
    name="export.pmtiles",
    params=TileParams,
    input=DataKind.records,
    output=DataKind.files,
    retry_safe=False,
    summary="Write vector preview tiles and retain original records in the provenance sidecar.",
)
def export_pmtiles(ctx: StageContext, data: RecordSet, params: TileParams) -> StageResult:
    return _export(ctx, data, params, "pmtiles")
