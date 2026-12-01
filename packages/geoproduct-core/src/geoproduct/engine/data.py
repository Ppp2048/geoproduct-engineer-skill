"""What flows between stages, and how it is stored in a stage folder.

Records and buildings are written as GeoJSON so any GIS tool can open an intermediate
result; their sources and evidence go next to them in ``provenance.json``.
"""

import codecs
import json
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import Field

from geoproduct.engine.fingerprint import sha256_bytes, sha256_file
from geoproduct.errors import GeoProductError
from geoproduct.geo.coordinates import validate_geometry
from geoproduct.providers.base import BuildingFootprint
from geoproduct.schemas import (
    Contract,
    ErrorCode,
    Evidence,
    FileRef,
    QualityReport,
    Record,
    Source,
)
from geoproduct.workspace import Workspace


class DataKind(StrEnum):
    records = "records"
    buildings = "buildings"
    report = "report"
    files = "files"


class RecordSet(Contract):
    """Records together with the sources and evidence they cite."""

    records: list[Record] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)

    def merged_with(self, sources: list[Source], evidence: list[Evidence]) -> "RecordSet":
        """A copy with extra sources and evidence added, without duplicates."""
        known_sources = {s.id for s in self.sources}
        known_evidence = {e.id for e in self.evidence}
        return self.model_copy(
            update={
                "sources": self.sources + [s for s in sources if s.id not in known_sources],
                "evidence": self.evidence + [e for e in evidence if e.id not in known_evidence],
            }
        )


class BuildingSet(Contract):
    buildings: list[BuildingFootprint] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)


class FileSet(Contract):
    """Files a stage wrote, such as an export, relative to the stage folder."""

    files: list[FileRef] = Field(default_factory=list)
    copies: list[str] = Field(default_factory=list)
    """Where copies were written outside the run folder, if anywhere."""


StageData = RecordSet | BuildingSet | QualityReport | FileSet


@dataclass(frozen=True)
class PreparedFile:
    """One fully serialized stage file, ready for a shared publish transaction."""

    name: str
    content: bytes
    format: str
    record_count: int | None = None


@dataclass(frozen=True)
class StagePreview:
    """A bounded sample, never evidence that the whole stored output is valid."""

    data: StageData
    inspected: int
    validation: Literal["partial"] = field(default="partial", init=False)


KIND_OF: dict[type[Contract], DataKind] = {
    RecordSet: DataKind.records,
    BuildingSet: DataKind.buildings,
    QualityReport: DataKind.report,
    FileSet: DataKind.files,
}


def kind_of(data: object) -> DataKind | None:
    return KIND_OF.get(type(data))  # type: ignore[arg-type]


def item_count(data: StageData | None) -> int:
    match data:
        case RecordSet():
            return len(data.records)
        case BuildingSet():
            return len(data.buildings)
        case QualityReport():
            return len(data.findings)
        case FileSet():
            return len(data.files)
        case _:
            return 0


def file_ref(folder: Path, name: str, fmt: str, record_count: int | None = None) -> FileRef:
    path = folder / name
    return FileRef(
        path=name,
        sha256=sha256_file(path),
        format=fmt,
        size_bytes=path.stat().st_size,
        record_count=record_count,
    )


def _json_bytes(value: Any, *, compact: bool) -> bytes:
    if compact:
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(value, ensure_ascii=False, indent=2)
    return (text + "\n").encode("utf-8")


def building_feature(building: BuildingFootprint) -> dict[str, Any]:
    """A checked WGS84 GeoJSON Feature for a building footprint."""
    feature_id = f"{building.ref.provider}:{building.ref.id}"
    try:
        validate_geometry(building.geometry)
    except ValueError as exc:
        raise ValueError(f"Building {feature_id} has invalid geometry: {exc}") from None
    properties = building.model_dump(mode="json", exclude_none=True)
    geometry = properties.pop("geometry")
    return {"type": "Feature", "id": feature_id, "geometry": geometry, "properties": properties}


def _validate_stored_geometry(feature: dict[str, Any], index: int | None = None) -> None:
    try:
        if (
            not isinstance(feature, dict)
            or feature.get("type") != "Feature"
            or "geometry" not in feature
        ):
            raise ValueError("expected a GeoJSON Feature with a geometry member")
        validate_geometry(feature.get("geometry"))
    except ValueError as exc:
        identity = str(
            (feature.get("id") if isinstance(feature, dict) else None) or f"feature {index}"
        )[:200]
        raise GeoProductError(
            ErrorCode.invalid_input, f"Stored stage output {identity} has invalid geometry: {exc}"
        ) from exc


def prepared_files(data: StageData) -> list[PreparedFile]:
    """Validate and serialize a complete stage output without changing a destination."""
    if not isinstance(data, (RecordSet, BuildingSet, QualityReport, FileSet)):
        raise TypeError(f"not stage data: {type(data).__name__}")
    record_features: list[dict[str, Any]] | None = None
    building_features: list[dict[str, Any]] | None = None
    try:
        if isinstance(data, RecordSet):
            record_features = [record.to_feature() for record in data.records]
        elif isinstance(data, BuildingSet):
            building_features = [building_feature(building) for building in data.buildings]
    except ValueError as exc:
        raise GeoProductError(ErrorCode.invalid_input, str(exc)) from None
    match data:
        case RecordSet():
            assert record_features is not None
            provenance = data.model_dump(mode="json", exclude={"records"}, exclude_none=True)
            return [
                PreparedFile(
                    "records.geojson",
                    _json_bytes(_collection(record_features), compact=True),
                    "geojson",
                    len(data.records),
                ),
                PreparedFile("provenance.json", _json_bytes(provenance, compact=True), "json"),
            ]
        case BuildingSet():
            assert building_features is not None
            provenance = data.model_dump(mode="json", exclude={"buildings"}, exclude_none=True)
            return [
                PreparedFile(
                    "buildings.geojson",
                    _json_bytes(_collection(building_features), compact=True),
                    "geojson",
                    len(data.buildings),
                ),
                PreparedFile("provenance.json", _json_bytes(provenance, compact=True), "json"),
            ]
        case QualityReport():
            return [
                PreparedFile(
                    "report.json", _json_bytes(data.model_dump(mode="json"), compact=False), "json"
                )
            ]
        case FileSet():
            return [
                PreparedFile(
                    "files.json", _json_bytes(data.model_dump(mode="json"), compact=False), "json"
                )
            ]
    raise TypeError(f"not stage data: {type(data).__name__}")


def refs_for(files: list[PreparedFile], inherited: list[FileRef] | None = None) -> list[FileRef]:
    """File references for prepared data, before the bytes are published."""
    return [
        *(inherited or []),
        *[
            FileRef(
                path=file.name,
                sha256=sha256_bytes(file.content),
                format=file.format,
                size_bytes=len(file.content),
                record_count=file.record_count,
            )
            for file in files
        ],
    ]


def publish_prepared(folder: Path, files: list[PreparedFile]) -> None:
    """Publish all prepared files as one recoverable transaction."""
    Workspace.publish_files(folder.parent, {folder / file.name: file.content for file in files})


def save(data: StageData, folder: Path) -> list[FileRef]:
    """Write a complete stage output through one recoverable publish transaction."""
    files = prepared_files(data)
    publish_prepared(folder, files)
    inherited = data.files if isinstance(data, FileSet) else []
    return refs_for(files, inherited)


def load(kind: DataKind, folder: Path) -> StageData:
    try:
        match kind:
            case DataKind.records:
                features = _read(folder / "records.geojson")["features"]
                for index, feature in enumerate(features):
                    _validate_stored_geometry(feature, index)
                provenance = _read(folder / "provenance.json")
                records = [Record.from_feature(f) for f in features]
                return RecordSet.model_validate({**provenance, "records": records})
            case DataKind.buildings:
                features = _read(folder / "buildings.geojson")["features"]
                for index, feature in enumerate(features):
                    _validate_stored_geometry(feature, index)
                provenance = _read(folder / "provenance.json")
                buildings = [{**f["properties"], "geometry": f["geometry"]} for f in features]
                return BuildingSet.model_validate({**provenance, "buildings": buildings})
            case DataKind.report:
                return QualityReport.model_validate(_read(folder / "report.json"))
            case DataKind.files:
                return FileSet.model_validate(_read(folder / "files.json"))
    except (OSError, ValueError, KeyError) as exc:
        raise _unreadable(folder, exc) from exc
    raise TypeError(f"unknown data kind: {kind}")


def head(kind: DataKind, folder: Path, limit: int) -> StagePreview:
    """The first ``limit`` records or buildings of a stored output, without its sources and
    evidence. The GeoJSON is read as a stream, only as far as those items go, so a preview
    of a large output does not load all of it (audit GP-09). A report or a file list is
    small and is loaded whole, and so is a GeoJSON file laid out otherwise than
    :func:`save` writes it."""
    if limit < 0:
        raise ValueError("preview limit must not be negative")
    try:
        match kind:
            case DataKind.records:
                features = _head_features(folder / "records.geojson", limit)
                if features is not None:
                    for index, feature in enumerate(features):
                        _validate_stored_geometry(feature, index)
                    return StagePreview(
                        RecordSet(records=[Record.from_feature(f) for f in features]), len(features)
                    )
            case DataKind.buildings:
                features = _head_features(folder / "buildings.geojson", limit)
                if features is not None:
                    for index, feature in enumerate(features):
                        _validate_stored_geometry(feature, index)
                    buildings = [{**f["properties"], "geometry": f["geometry"]} for f in features]
                    return StagePreview(
                        BuildingSet.model_validate({"buildings": buildings}), len(features)
                    )
    except (OSError, ValueError, KeyError) as exc:
        raise _unreadable(folder, exc) from exc
    full = load(kind, folder)
    sample: StageData
    if isinstance(full, RecordSet):
        sample = full.model_copy(update={"records": full.records[:limit]})
    elif isinstance(full, BuildingSet):
        sample = full.model_copy(update={"buildings": full.buildings[:limit]})
    else:
        sample = full
    return StagePreview(sample, item_count(full))


COLLECTION_START: Final = '{"type":"FeatureCollection","features":['
"""How every GeoJSON file :func:`save` writes begins (compact, ``type`` first)."""
READ_CHUNK: Final = 64 * 1024


def _head_features(path: Path, limit: int) -> list[dict[str, Any]] | None:
    """The first ``limit`` features of a collection written by :func:`save`, or None when
    the file does not begin as :func:`save` writes it."""
    features: list[dict[str, Any]] = []
    decoder = json.JSONDecoder()
    utf8 = codecs.getincrementaldecoder("utf-8")()
    text, pos, started = "", 0, False
    with Workspace.open_binary(path) as handle:
        while len(features) < limit:
            chunk = handle.read(READ_CHUNK)
            text += utf8.decode(chunk, final=not chunk)
            if not started:
                if len(text) < len(COLLECTION_START) and chunk:
                    continue
                if not text.startswith(COLLECTION_START):
                    return None
                started, pos = True, len(COLLECTION_START)
            while len(features) < limit:
                while pos < len(text) and text[pos] in ", \t\r\n":
                    pos += 1
                if pos < len(text) and text[pos] == "]":
                    return features
                try:
                    feature, pos = decoder.raw_decode(text, pos)
                except json.JSONDecodeError:
                    if not chunk:
                        raise
                    break  # the feature continues in the next chunk
                if not isinstance(feature, dict):
                    raise ValueError("a feature is not an object")
                features.append(feature)
            if not chunk:
                break
            text, pos = text[pos:], 0  # keep only what is not decoded yet
    return features


def _unreadable(folder: Path, exc: Exception) -> GeoProductError:
    return GeoProductError(
        ErrorCode.internal,
        f"A stored stage output could not be read ({type(exc).__name__}).",
        details={"folder": folder.name},
        hint="Resume the run; the stage will be run again.",
    )


def _collection(features: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": features}


def _read(path: Path) -> Any:
    return Workspace.read_json(path)
