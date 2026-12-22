"""Snapshot-pinned USGS earthquake GeoJSON summary feeds."""

import hashlib
import re
from collections.abc import Callable
from typing import Any

from geoproduct.connector_contract import Connector, ConnectorInfo, ConnectorQuery, ConnectorResult
from geoproduct.errors import GeoProductError
from geoproduct.fetch import Fetcher
from geoproduct.local_geojson import LocalConnectorError, expected_digest, parse_geojson
from geoproduct.source_registry import SourceRecord

_FEED = re.compile(
    r"https://earthquake\.usgs\.gov/earthquakes/feed/v1\.0/summary/"
    r"(?:significant|4\.5|2\.5|1\.0|all)_(?:hour|day|week|month)\.geojson"
)


def validate_feed_url(url: str) -> None:
    if not _FEED.fullmatch(url):
        raise LocalConnectorError("invalid_source_location", "unsupported USGS summary feed URL")


def snapshot_mode(source: SourceRecord) -> str:
    """Require an explicit capture mode or an existing pre-pinned digest."""
    mode = source.metadata.get("snapshot_mode", "pinned")
    if mode == "capture":
        if "sha256" in source.metadata:
            raise LocalConnectorError("invalid_snapshot_mode", "capture cannot specify a digest")
    elif mode == "pinned":
        expected_digest(source)
    else:
        raise LocalConnectorError("invalid_snapshot_mode", "unknown USGS snapshot mode")
    return mode


def aoi_selection_mode(source: SourceRecord) -> str:
    """Selection is explicit and requires the exact captured input for replay."""
    selection = source.metadata.get("aoi_selection", "none")
    if selection not in {"none", "within"}:
        raise LocalConnectorError("invalid_aoi_selection", "unsupported AOI selection")
    if selection == "within" and snapshot_mode(source) != "capture":
        raise LocalConnectorError("invalid_aoi_selection", "AOI selection requires capture mode")
    return selection


class USGSEarthquakeConnector(Connector):
    @property
    def info(self) -> ConnectorInfo:
        return ConnectorInfo(
            connector_id="usgs-earthquake-feed",
            version="1",
            categories=["earthquakes"],
            formats=["geojson"],
            configuration=["USGS summary feed URL", "sha256 or snapshot_mode=capture"],
            network=True,
            output_metadata=["crs", "sha256"],
            propagates_licence=True,
            propagates_attribution=True,
            bounded_execution=False,
            cancellation=True,
        )

    def describe_offline(self, query: ConnectorQuery) -> ConnectorResult:
        return ConnectorResult(source=query.source, metadata={"availability": "not_checked"})

    def execute(
        self,
        source: SourceRecord,
        max_bytes: int,
        timeout: float,
        cancelled: Callable[[], bool],
    ) -> tuple[dict[str, Any], str, dict[str, str]]:
        data, digest, retrieval, _ = self.execute_with_capture(
            source, max_bytes, timeout, cancelled
        )
        return data, digest, retrieval

    def execute_with_capture(
        self,
        source: SourceRecord,
        max_bytes: int,
        timeout: float,
        cancelled: Callable[[], bool],
    ) -> tuple[dict[str, Any], str, dict[str, str], bytes | None]:
        validate_feed_url(source.location)
        mode = snapshot_mode(source)
        expected = expected_digest(source) if mode == "pinned" else None
        try:
            result = Fetcher(
                "GeoProductEngineer/1.0", max_bytes=max_bytes, timeout_s=timeout
            ).fetch(source.location, cancelled=cancelled)
        except GeoProductError as exc:
            raise LocalConnectorError(str(exc.code), "USGS feed retrieval failed") from exc
        validate_feed_url(result.url)
        if result.kind not in {"json", "geojson"}:
            raise LocalConnectorError("invalid_source_data", "USGS feed is not GeoJSON")
        if len(result.body) > max_bytes:
            raise LocalConnectorError("too_large", "USGS feed exceeds the input limit")
        digest = hashlib.sha256(result.body).hexdigest()
        if expected is not None and digest != expected:
            raise LocalConnectorError("source_digest_mismatch", "USGS feed differs from snapshot")
        return (
            parse_geojson(result.body),
            digest,
            {
                "url": result.url,
                "retrieved_at": result.retrieved_at.isoformat(),
            },
            result.body if mode == "capture" else None,
        )
