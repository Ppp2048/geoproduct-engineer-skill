"""Release-pinned Overture GeoParquet. Specs cannot set URLs, SQL or licence terms."""

import importlib
import json
import re
import time
from collections.abc import Generator, Mapping
from contextlib import ExitStack, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter
from shapely import from_wkb

from geoproduct.engine.fingerprint import canonical_json, sha256_json
from geoproduct.errors import GeoProductError
from geoproduct.geo.coordinates import validate_shapely_geometry
from geoproduct.geo.shapes import from_shape
from geoproduct.providers.base import (
    BuildingFootprint,
    BuildingQuery,
    FeatureQuery,
    Provider,
    ProviderInfo,
    ProviderResult,
    Theme,
)
from geoproduct.providers.catalog import overture_info
from geoproduct.providers.http import HttpSettings, ResponseCache, Throttle
from geoproduct.providers.overture_index import MAX_FILES, MAX_SCAN, Budget, select_files
from geoproduct.providers.overture_settings import EXTRA, Catalog, Terms, from_env
from geoproduct.providers.overture_worker import Scan, execute, remaining
from geoproduct.schemas import (
    Address,
    AttributeValue,
    ErrorCode,
    Location,
    Record,
)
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
_THROTTLE = Throttle(1)
_FIELDS = {"id", "type", "name", "category", "class", "subtype", "subclass"}
type Query = FeatureQuery | BuildingQuery
type Row = dict[str, Any]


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
        raise GeoProductError(ErrorCode.auth_missing, EXTRA) from None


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


def _remote_files(files: list[str], pattern: str) -> list[str]:
    # Never pass a second glob (including one embedded in a listed key) to the reader.
    prefix = pattern.removesuffix("*.parquet")
    if len(files) > MAX_FILES:
        raise GeoProductError(ErrorCode.too_large, "Overture listing exceeds 1024 files.")
    if not files or len(set(files)) != len(files):
        raise ValueError("missing or duplicate Overture partitions")
    for path in files:
        if not path.startswith(prefix) or not re.fullmatch(
            r"[a-zA-Z0-9_-][a-zA-Z0-9._-]*\.parquet", path[len(prefix) :]
        ):
            raise ValueError("unexpected Overture partition")
    return files


def _scan(
    paths: list[str],
    bbox: tuple[float, float, float, float],
    agent: str | None,
    indexed: bool,
    budget: Budget,
) -> Generator[Row]:
    # Overture bbox is a coarse index. Test the actual geometry against both halves
    # of a wrapping box so holes, non-intersecting envelopes and contacts work.
    west, south, east, north = bbox
    intervals = [(west, east)] if west < east else [(west, 180.0), (-180.0, east)]
    windows = []
    args: list[Any] = []
    for lo, hi in intervals:
        windows.append("""(bbox.xmin <= ? AND bbox.xmax >= ? AND bbox.ymin <= ?
            AND bbox.ymax >= ? AND ST_Intersects(ST_GeomFromWKB(geometry),
                ST_MakeEnvelope(?,?,?,?)))""")
        args.extend([hi, lo, north, south, lo, south, hi, north])
    from geoproduct.providers.overture_io import partitions

    with _connection(None) as db, ExitStack() as stack:
        if agent:
            names = stack.enter_context(partitions(db, agent, paths[0], budget))
            (pattern,) = paths
            paths = _remote_files(list(names), pattern)
            if indexed:
                paths = select_files(paths, bbox, agent, budget)
                if not paths:
                    return
            elif len(paths) > MAX_SCAN:
                raise GeoProductError(
                    ErrorCode.too_large,
                    "Overture scan exceeds 32 files. Approve spatial_index or use a mirror.",
                )
            paths = [names[path] for path in paths]
        meta = db.execute(
            """
            SELECT file_name, list(value) FILTER (WHERE key='geo'::BLOB)
            FROM parquet_kv_metadata(?) GROUP BY file_name
        """,
            [paths],
        ).fetchall()
        if not meta or {name for name, _ in meta} != set(paths):
            raise ValueError("missing GeoParquet metadata")
        for _, entries in meta:
            if not entries or len(entries) != 1:
                raise ValueError("expected one GeoParquet metadata entry per partition")
            (raw,) = entries
            _check_metadata(raw)
        sql = """SELECT geometry, to_json(t) FROM
            read_parquet(?,hive_partitioning=false) t WHERE """ + " OR ".join(windows)
        cursor = db.execute(sql, [paths, *args])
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

    # Blank source strings are absent in the typed view. Keep the original
    # addresses array verbatim in properties for evidence and review.
    def field(name: str) -> str | None:
        value = entry.get(name)
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("expected text in Overture address")
        return value if value.strip() else None

    address = Address(
        full=field("freeform"),
        locality=field("locality"),
        region=field("region"),
        postcode=field("postcode"),
        country_code=field("country"),
    )
    return address if address.model_dump(exclude_none=True) else None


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


def _collect[T: (Record, BuildingFootprint)](scan: Scan, model: type[T]) -> list[T]:
    items: list[T] = []
    seen = set()
    bbox = scan.query.area.bbox
    if not bbox:
        raise _invalid("Missing Overture bbox.")
    rows = _scan(scan.paths, bbox, scan.agent, scan.indexed, Budget(scan.max_download_bytes))
    result_bytes = 2
    try:
        for row in rows:
            item = _convert(row, scan.theme, scan.query)
            if item is None:
                continue
            if row["id"] in seen or not isinstance(item, model):
                raise ValueError("duplicate ID or unexpected row")
            seen.add(row["id"])
            if scan.agent or scan.mirror_project:
                result_bytes += len(item.model_dump_json().encode()) + 1
                if result_bytes > scan.max_result_bytes:
                    raise GeoProductError(
                        ErrorCode.too_large, "Overture result exceeds byte limit."
                    )
            items.append(item)
            if len(items) > scan.query.limit:
                break
    finally:
        rows.close()
    return items


def collect_bytes(scan: Scan) -> bytes:
    try:
        items: list[BuildingFootprint] | list[Record]
        if isinstance(scan.query, BuildingQuery):
            items = _collect(scan, BuildingFootprint)
        else:
            items = _collect(scan, Record)
        return canonical_json([r.model_dump(mode="json") for r in items])
    except GeoProductError:
        raise
    except TimeoutError:
        raise GeoProductError(
            ErrorCode.timeout, "Overture index deadline expired.", retryable=False
        ) from None
    except Exception:
        raise GeoProductError(
            ErrorCode.provider_error,
            "Overture scan failed. Check release, index, CRS84 WKB and geometry.",
        ) from None


class OvertureProvider(Provider):
    def __init__(
        self,
        settings: HttpSettings,
        env: Mapping[str, str] | Catalog | None,
        workspace: Workspace | None,
    ):
        self.settings = settings
        self.workspace = workspace
        self.catalog = from_env(env) if isinstance(env, Mapping) else env
        self.cache = (
            ResponseCache(settings.cache_dir, settings.cache_ttl_s) if settings.cache_dir else None
        )

    @property
    def info(self) -> ProviderInfo:
        return overture_info(self.catalog)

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
        deadline = time.monotonic() + (self.catalog.timeout_seconds if self.catalog else 600)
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
        indexed = bool(remote and self.catalog and self.catalog.spatial_index)
        key = sha256_json(
            ["overture-v4", indexed, paths, query.model_dump(mode="json"), terms.model_dump()]
        )
        timestamp: datetime | None
        with _THROTTLE.slot(deadline=deadline) if remote else nullcontext():
            if remote and self.cache and (hit := self.cache.get(key)):
                if len(hit.body) > self.settings.max_bytes:
                    raise GeoProductError(ErrorCode.too_large, "Overture cache exceeds byte limit.")
                cached = TypeAdapter(list[dict[str, Any]]).validate_json(hit.body)
                items = [model.model_validate(item) for item in cached]
                timestamp = hit.retrieved_at
                from_cache = True
            else:
                timestamp = datetime.now(UTC) if remote else None
                from_cache = False
                scan = Scan(
                    query=query,
                    theme=theme,
                    paths=paths,
                    agent=agent,
                    indexed=indexed,
                    max_download_bytes=self.catalog.max_download_bytes if self.catalog else 0,
                    max_result_bytes=self.settings.max_bytes,
                )
                try:
                    if remote:
                        body = execute(scan, deadline)
                        rows = TypeAdapter(list[dict[str, Any]]).validate_json(body)
                        items = [model.model_validate(row) for row in rows]
                        remaining(deadline)
                    else:
                        items = _collect(scan, model)
                except GeoProductError:
                    raise
                except TimeoutError:
                    raise GeoProductError(
                        ErrorCode.provider_error, "Overture index time budget expired."
                    ) from None
                except Exception:
                    raise GeoProductError(
                        ErrorCode.provider_error,
                        "Overture scan failed. Check release, index, CRS84 WKB and geometry.",
                    ) from None
                if remote and timestamp and self.cache and len(body) <= self.settings.max_bytes:
                    self.cache.put(key, paths[0], body, timestamp)
        if remote:
            remaining(deadline)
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
