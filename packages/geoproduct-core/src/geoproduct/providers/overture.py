"""Release-pinned Overture GeoParquet. Specs cannot set URLs, SQL or licence terms."""

import importlib
import importlib.util
import json
import re
from collections.abc import Iterator, Mapping
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import StrictBool, TypeAdapter, ValidationError
from shapely import from_wkb

from geoproduct.engine.fingerprint import canonical_json, sha256_json
from geoproduct.errors import GeoProductError
from geoproduct.geo.coordinates import validate_shapely_geometry
from geoproduct.geo.shapes import from_shape
from geoproduct.providers.base import (
    BuildingFootprint,
    BuildingQuery,
    Capability,
    FeatureQuery,
    Provider,
    ProviderInfo,
    ProviderResult,
    Release,
    Theme,
    UsagePolicy,
)
from geoproduct.providers.http import HttpSettings, ResponseCache, Throttle
from geoproduct.schemas import (
    Address,
    AttributeValue,
    Contract,
    ErrorCode,
    Location,
    Record,
    SourceType,
)
from geoproduct.schemas._base import ShortText, Text
from geoproduct.workspace import Workspace

SAMPLE = "sample-town-v1"
_TYPES = {
    "places": "place",
    "buildings": "building",
    "transportation": "segment",
    "divisions": "division_area",
}
_GEOMETRIES = {
    "places": {"Point"},
    "buildings": {"Polygon", "MultiPolygon"},
    "transportation": {"LineString", "MultiLineString"},
    "divisions": {"Polygon", "MultiPolygon"},
}
_BUCKET = "s3://overturemaps-us-west-2/release"
_CATALOG = "GEOPRODUCT_OVERTURE_CATALOG"
_THROTTLE = Throttle(1)
_EXTRA = "Install geoproduct-core[overture] for DuckDB, spatial and httpfs."
_FIELDS = {"id", "type", "name", "category", "class", "subtype", "subclass"}
type Query = FeatureQuery | BuildingQuery
type Row = dict[str, Any]


class Terms(Contract):
    licence: ShortText
    attribution: Text


class Catalog(Contract):
    release: Release
    themes: dict[Theme, Terms]
    directory: str | None = None
    network: StrictBool = False


def _invalid(message: str) -> GeoProductError:
    return GeoProductError(ErrorCode.invalid_input, message)


def _connection(agent: str | None) -> Any:
    try:
        duckdb = importlib.import_module("duckdb")
        db = duckdb.connect(
            config={
                "threads": "1",
                "memory_limit": "512MB",
                "max_temp_directory_size": "0B",
                "autoinstall_known_extensions": "false",
                "autoload_known_extensions": "false",
                "allow_persistent_secrets": "false",
                "custom_user_agent": agent or "geoproduct-offline",
            }
        )
        try:
            for key in ("spatial", "httpfs") if agent else ("spatial",):
                module = importlib.import_module("duckdb_extension_" + key)
                if not module.__file__:
                    raise ImportError
                file = (
                    Path(module.__file__).parent
                    / "extensions"
                    / ("v" + duckdb.__version__)
                    / (key + ".duckdb_extension")
                )
                db.load_extension(str(file))
            db.execute("SET enable_geoparquet_conversion=false")
            if agent:
                db.execute("SET http_retries=1")
                db.execute("SET http_timeout=30")
                db.execute("""CREATE TEMPORARY SECRET overture_public (
                    TYPE s3, PROVIDER config, KEY_ID '', SECRET '', SESSION_TOKEN '',
                    REGION 'us-west-2', ENDPOINT 's3.us-west-2.amazonaws.com',
                    URL_STYLE 'vhost', USE_SSL true, SCOPE 's3://overturemaps-us-west-2/')""")
            return db
        except Exception:
            db.close()
            raise
    except Exception:
        raise GeoProductError(ErrorCode.auth_missing, _EXTRA) from None


def _check_metadata(raw: bytes) -> None:
    geo = json.loads(raw)
    geometry = geo["columns"]["geometry"]
    crs = geometry.get("crs", {"id": {"authority": "OGC", "code": "CRS84"}})
    if (
        geo["version"] not in {"1.0.0", "1.1.0"}
        or geo["primary_column"] != "geometry"
        or geometry["encoding"] != "WKB"
        or not isinstance(crs, dict)
        or crs.get("id") != {"authority": "OGC", "code": "CRS84"}
        or geometry.get("edges", "planar") != "planar"
    ):
        raise ValueError("expected planar CRS84 WKB")


def _scan(
    paths: list[str], bbox: tuple[float, float, float, float], agent: str | None
) -> Iterator[Row]:
    # Overture bbox is a coarse index. Test the actual geometry against both halves
    # of a wrapping box so holes, non-intersecting envelopes and contacts work.
    west, south, east, north = bbox
    intervals = [(west, east)] if west < east else [(west, 180.0), (-180.0, east)]
    windows = []
    args: list[Any] = [paths]
    for lo, hi in intervals:
        windows.append("""(bbox.xmin <= ? AND bbox.xmax >= ? AND bbox.ymin <= ?
            AND bbox.ymax >= ? AND ST_Intersects(ST_GeomFromWKB(geometry),
                ST_MakeEnvelope(?,?,?,?)))""")
        args.extend([hi, lo, north, south, lo, south, hi, north])
    with _connection(agent) as db:
        meta = db.execute(
            """
            SELECT file_name, first(value) FILTER (WHERE key='geo'::BLOB)
            FROM parquet_kv_metadata(?) GROUP BY file_name
        """,
            [paths],
        ).fetchall()
        if not meta or len(meta) != len(db.execute("SELECT * FROM glob(?)", [paths]).fetchall()):
            raise ValueError("missing GeoParquet metadata")
        for _, raw in meta:
            _check_metadata(raw)
        sql = """SELECT geometry, to_json(t) FROM
            read_parquet(?,hive_partitioning=false) t WHERE """ + " OR ".join(windows)
        cursor = db.execute(sql, args)
        while batch := cursor.fetchmany(128):
            for wkb, metadata in batch:
                row = json.loads(metadata)
                row["geometry"] = wkb
                yield row


def _address(row: Row) -> Address | None:
    addresses = row.get("addresses") or []
    if len(addresses) != 1:
        return None
    entry = addresses[0]
    return Address(
        full=entry.get("freeform"),
        locality=entry.get("locality"),
        region=entry.get("region"),
        postcode=entry.get("postcode"),
        country_code=entry.get("country"),
    )


def _convert(row: Row, theme: Theme, query: Query) -> Record | BuildingFootprint | None:
    key = row["id"]
    if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,175}", key):
        raise ValueError("invalid GERS ID")
    name = (row.get("names") or {}).get("primary")
    category = (
        (row.get("taxonomy") or {}).get("primary")
        or (row.get("categories") or {}).get("primary")
        or row.get("basic_category")
        or row.get("class")
        or row.get("subtype")
    )
    wkb: bytes = row["geometry"]
    shape = from_wkb(wkb)
    validate_shapely_geometry(shape)
    if shape.geom_type not in _GEOMETRIES[theme] or not shape.is_valid:
        raise ValueError("unexpected or invalid geometry")
    if isinstance(query, FeatureQuery):
        fields = {**row, "type": _TYPES[theme], "name": name, "category": category}
        for field, wanted in query.tags.items():
            actual = fields.get(field)
            if actual is None or (
                wanted is not None
                and actual not in (wanted if isinstance(wanted, list) else [wanted])
            ):
                return None
    props = {
        field: value
        for field, value in row.items()
        if field not in {"geometry", "bbox", "id"} and value is not None
    }
    confidence = props.get("confidence")
    if confidence is not None and (
        type(confidence) not in (int, float) or not 0 <= confidence <= 1
    ):
        raise ValueError("invalid confidence")
    if "sources" in props and not isinstance(props["sources"], list):
        raise ValueError("invalid sources")
    if isinstance(query, BuildingQuery):
        return BuildingFootprint.model_validate(
            {
                "ref": {"provider": "overture", "id": key},
                "geometry": from_shape(shape),
                "name": name,
                "address": _address(row),
                "levels": row.get("num_floors"),
                "height_m": row.get("height"),
                "tags": {"gers": key},
                "properties": props,
            }
        )
    return Record(
        id=f"overture:{key}",
        external_ids={"overture": key, "gers": key},
        name=name,
        category=category,
        address=_address(row),
        geometry=from_shape(shape),
        location=Location(method=f"overture:{theme}"),
        attributes={f"overture_{k}": AttributeValue(value=v) for k, v in props.items()},
    )


class OvertureProvider(Provider):
    def __init__(self, settings: HttpSettings, env: Mapping[str, str], workspace: Workspace | None):
        self.settings = settings
        self.workspace = workspace
        try:
            self.catalog: Catalog | None = Catalog.model_validate_json(env.get(_CATALOG, ""))
        except ValidationError:
            self.catalog = None
        self.cache = (
            ResponseCache(settings.cache_dir, settings.cache_ttl_s) if settings.cache_dir else None
        )

    @property
    def info(self) -> ProviderInfo:
        installed = all(
            importlib.util.find_spec(pkg) is not None
            for pkg in ("duckdb", "duckdb_extension_spatial", "duckdb_extension_httpfs")
        )
        return ProviderInfo(
            name="overture",
            title="Overture Maps",
            source_type=SourceType.open_data_portal,
            capabilities=[Capability.features, Capability.buildings],
            configured=installed,
            network=bool(self.catalog and self.catalog.network),
            settings=[_CATALOG, "GEOPRODUCT_USER_AGENT"],
            status_note="Pinned bbox queries. Terms are recorded per theme."
            if installed
            else _EXTRA,
            policy=UsagePolicy(
                terms_url="https://docs.overturemaps.org/attribution/",
                notes="Remote scans require approved theme terms and a User-Agent.",
            ),
        )

    def _source(self, release: str, theme: Theme) -> tuple[list[str], Terms, bool]:
        if release == SAMPLE:
            path = Path(__file__).with_name("sample_town") / (theme + ".parquet")
            return (
                [str(path)],
                Terms(licence="CC0-1.0", attribution="Synthetic Sample Town. Not a real place."),
                False,
            )
        catalog = self.catalog
        if catalog is None or theme not in catalog.themes:
            raise GeoProductError(
                ErrorCode.policy_refused, "Review and configure Overture theme terms first."
            )
        terms = catalog.themes[theme]
        if (
            catalog.release != release
            or terms.licence.strip().lower() in {"", "unknown", "unspecified", "none"}
            or terms.attribution.strip().lower() in {"", "unknown", "unspecified", "none"}
            or (theme != "places" and terms.licence != "ODbL-1.0")
            or catalog.network == bool(catalog.directory)
        ):
            raise GeoProductError(
                ErrorCode.policy_refused,
                "Overture release, licence or access mode is not approved.",
            )
        suffix = f"{release}/theme={theme}/type={_TYPES[theme]}"
        if catalog.directory:
            if not self.workspace:
                raise _invalid("A workspace is required for local Overture mirrors.")
            root = self.workspace.user_path(catalog.directory, must_exist=False)
            folder = self.workspace.user_path(root / suffix, must_exist=False)
            if not folder.is_relative_to(root):
                raise _invalid("Overture partition escapes the mirror.")
            paths = []
            for file in sorted(folder.glob("*.parquet")):
                path = self.workspace.user_path(file)
                if path.parent != folder or any(ch in str(path) for ch in "*?[]"):
                    raise _invalid("Unsafe Overture partition path.")
                paths.append(str(path))
            if not paths:
                raise _invalid("No matching GeoParquet files in the approved mirror.")
            return paths, terms, False
        if not self.settings.user_agent:
            raise GeoProductError(
                ErrorCode.auth_missing, "Configure GEOPRODUCT_USER_AGENT for remote Overture."
            )
        return [f"{_BUCKET}/{suffix}/*.parquet"], terms, True

    def _read[T: (Record, BuildingFootprint)](
        self, query: Query, model: type[T]
    ) -> ProviderResult[T]:
        bbox = query.area.bbox
        if (
            not query.release
            or not bbox
            or bbox[1] >= bbox[3]
            or bbox[0] == bbox[2]
            or bbox[::2] == (180, -180)
        ):
            raise _invalid("Provide a pinned Overture release and nonempty WGS84 bbox.")
        if isinstance(query, FeatureQuery) and query.tags.keys() - _FIELDS:
            raise _invalid("Overture filters: id, type, name, category, class, subtype, subclass.")
        theme: Theme = query.theme or (
            "buildings" if isinstance(query, BuildingQuery) else "places"
        )
        paths, terms, remote = self._source(query.release, theme)
        agent = self.settings.header() if remote else None
        key = sha256_json(["overture-v1", paths, query.model_dump(mode="json"), terms.model_dump()])
        timestamp: datetime | None
        with _THROTTLE.slot() if remote else nullcontext():
            if remote and self.cache and (hit := self.cache.get(key)):
                cached = TypeAdapter(list[dict[str, Any]]).validate_json(hit.body)
                items = [model.model_validate(item) for item in cached]
                timestamp = hit.retrieved_at
                from_cache = True
            else:
                items = []
                seen = set()
                timestamp = datetime.now(UTC) if remote else None
                from_cache = False
                try:
                    for row in _scan(paths, bbox, agent):
                        item = _convert(row, theme, query)
                        if item is None:
                            continue
                        if row["id"] in seen or not isinstance(item, model):
                            raise ValueError("duplicate ID or unexpected row")
                        seen.add(row["id"])
                        items.append(item)
                        if len(items) > query.limit:
                            break
                except GeoProductError:
                    raise
                except Exception:
                    raise GeoProductError(
                        ErrorCode.provider_error,
                        "Overture scan failed. Check release, CRS84 WKB, fields and geometry.",
                    ) from None
                if timestamp and self.cache:
                    body = canonical_json([r.model_dump(mode="json") for r in items])
                    if len(body) <= self.settings.max_bytes:
                        self.cache.put(key, paths[0], body, timestamp)
        return ProviderResult(
            items=items[: query.limit],
            provider="overture",
            data_timestamp=query.release,
            licence=terms.licence,
            attribution=terms.attribution,
            retrieved_at=timestamp,
            from_cache=from_cache,
            request_count=int(remote and not from_cache),
            truncated=len(items) > query.limit,
        )

    def features(self, query: FeatureQuery) -> ProviderResult[Record]:
        return self._read(query, Record)

    def buildings(self, query: BuildingQuery) -> ProviderResult[BuildingFootprint]:
        return self._read(query, BuildingFootprint)
