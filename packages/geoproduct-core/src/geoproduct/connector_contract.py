"""Declarative connector boundary; it neither loads plugins nor grants capabilities."""

from abc import ABC, abstractmethod
from datetime import date
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field

from geoproduct.project import AreaOfInterest
from geoproduct.schemas._base import Contract, ShortText, Text
from geoproduct.source_registry import SourceRecord


class ConnectorInfo(Contract):
    """Connector capabilities; category ``*`` means any declared source category."""

    connector_id: ShortText
    version: ShortText
    categories: list[ShortText] = Field(min_length=1)
    formats: list[ShortText] = Field(min_length=1)
    configuration: list[ShortText] = Field(default_factory=list)
    credentials: list[ShortText] = Field(default_factory=list)
    network: bool = False
    filesystem: bool = False
    spatial_query: bool = False
    temporal_query: bool = False
    output_metadata: list[ShortText] = Field(min_length=1)
    propagates_licence: bool
    propagates_attribution: bool
    bounded_execution: bool
    cancellation: bool


class ConnectorQuery(Contract):
    source: SourceRecord
    deadline_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)]


class ConnectorResult(Contract):
    source: SourceRecord
    metadata: dict[str, str]


class ConnectorError(Contract):
    code: ShortText
    message: Text
    retryable: bool = False


NETWORK_CONNECTORS = frozenset({"usgs-earthquake-feed", "overture"})


class ExecutionRequest(Contract):
    request_id: Annotated[str, Field(pattern=r"^request_[0-9a-f]{32}$")] = Field(
        default_factory=lambda: f"request_{uuid4().hex}"
    )
    project_id: ShortText
    source_id: ShortText
    snapshot_digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    connector_id: Literal[
        "offline-fixture", "local-geojson", "usgs-earthquake-feed", "overture", "overture-mirror"
    ] = "offline-fixture"
    connector_version: Literal["1"] = "1"
    output_format: Literal["geojson"] = "geojson"
    deadline_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False, le=60)]
    max_bytes: Annotated[int, Field(ge=1, le=1_000_000)] = 100_000
    area: AreaOfInterest | None = None
    temporal_start: date | None = None
    temporal_end: date | None = None


class ExecutionResult(Contract):
    request_id: ShortText
    connector_id: ShortText
    connector_version: ShortText
    source_id: ShortText
    snapshot_digest: str
    status: Literal["succeeded", "failed"]
    error: ConnectorError | None = None
    artifact_id: ShortText | None = None
    checksum: str | None = None
    size_bytes: int | None = None
    format: str | None = None
    started_at: str
    completed_at: str
    warnings: list[Text] = Field(default_factory=list)


class Connector(ABC):
    @property
    @abstractmethod
    def info(self) -> ConnectorInfo: ...

    @abstractmethod
    def describe_offline(self, query: ConnectorQuery) -> ConnectorResult: ...
