"""Bounded ingestion of a snapshot-pinned project-local GeoJSON file."""

import hashlib
import json
import os
import re
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

from geoproduct.connector_contract import Connector, ConnectorInfo, ConnectorQuery, ConnectorResult
from geoproduct.project_paths import project_path
from geoproduct.source_registry import SourceRecord


class LocalConnectorError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def expected_digest(source: SourceRecord) -> str:
    digest = source.metadata.get("sha256", "")
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise LocalConnectorError("source_digest_missing", "source must declare its SHA-256 digest")
    return digest


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON object member")
        value[key] = item
    return value


def _reject_nonfinite(value: str) -> None:
    raise ValueError(f"nonfinite JSON number: {value}")


def parse_geojson(raw: bytes) -> dict[str, Any]:
    try:
        data = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_reject_nonfinite
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise LocalConnectorError(
            "invalid_source_data", "source is not valid finite UTF-8 GeoJSON"
        ) from exc
    if not isinstance(data, dict) or "crs" in data:
        raise LocalConnectorError(
            "invalid_source_data", "source must be a GeoJSON object without a CRS member"
        )
    return data


class LocalGeoJSONConnector(Connector):
    """Read only a regular file inside the project; never fetch remote URLs."""

    @property
    def info(self) -> ConnectorInfo:
        return ConnectorInfo(
            connector_id="local-geojson",
            version="1",
            categories=["*"],
            formats=["geojson"],
            configuration=["project-relative location", "sha256"],
            filesystem=True,
            output_metadata=["crs", "sha256"],
            propagates_licence=True,
            propagates_attribution=True,
            bounded_execution=False,
            cancellation=True,
        )

    def describe_offline(self, query: ConnectorQuery) -> ConnectorResult:
        return ConnectorResult(
            source=query.source,
            metadata={"crs": query.source.crs or "unknown", "availability": "not_checked"},
        )

    def execute(
        self, project: Path, source: SourceRecord, max_bytes: int, check: Callable[[], None]
    ) -> tuple[dict[str, Any], str]:
        data, digest, _ = self.execute_with_capture(project, source, max_bytes, check)
        return data, digest

    def execute_with_capture(
        self, project: Path, source: SourceRecord, max_bytes: int, check: Callable[[], None]
    ) -> tuple[dict[str, Any], str, bytes]:
        expected = expected_digest(source)
        if not source.location.startswith("project:"):
            raise LocalConnectorError(
                "invalid_source_location", "local source location must begin with project:"
            )
        parts = source.location.removeprefix("project:").split("/")
        try:
            path = project_path(project, *parts)
        except ValueError as exc:
            raise LocalConnectorError(
                "invalid_source_location", "invalid local source path"
            ) from exc
        try:
            for parent in (path, *path.parents):
                if parent.is_symlink() or parent.is_junction():
                    raise LocalConnectorError("unsafe_source_path", "source path contains a link")
            check()
            before = path.lstat()
            if not stat.S_ISREG(before.st_mode):
                raise LocalConnectorError("unsafe_source_path", "source must be a regular file")
            fd = os.open(
                path,
                os.O_RDONLY
                | getattr(os, "O_NOFOLLOW", 0)
                | getattr(os, "O_NONBLOCK", 0)
                | getattr(os, "O_BINARY", 0),
            )
            with os.fdopen(fd, "rb") as handle:
                opened = os.fstat(handle.fileno())
                if not stat.S_ISREG(opened.st_mode) or (before.st_dev, before.st_ino) != (
                    opened.st_dev,
                    opened.st_ino,
                ):
                    raise LocalConnectorError("unsafe_source_path", "source must be a regular file")
                if opened.st_size > max_bytes:
                    raise LocalConnectorError("input_too_large", "source exceeds the input limit")
                chunks: list[bytes] = []
                remaining = max_bytes + 1
                while remaining:
                    check()
                    chunk = handle.read(min(65536, remaining))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    remaining -= len(chunk)
                raw = b"".join(chunks)
                if len(raw) > max_bytes:
                    raise LocalConnectorError("input_too_large", "source exceeds the input limit")
                check()
        except FileNotFoundError as exc:
            raise LocalConnectorError(
                "source_unavailable", "local source file is unavailable"
            ) from exc
        except OSError as exc:
            raise LocalConnectorError(
                "source_unavailable", "local source file could not be read"
            ) from exc
        except LocalConnectorError:
            raise
        digest = hashlib.sha256(raw).hexdigest()
        if digest != expected:
            raise LocalConnectorError(
                "source_digest_mismatch", "local source does not match its snapshot digest"
            )
        data = parse_geojson(raw)
        check()
        return data, digest, raw
