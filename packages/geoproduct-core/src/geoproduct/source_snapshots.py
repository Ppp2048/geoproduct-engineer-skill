"""Content-addressed project source snapshots resolved from the local registry."""

import hashlib
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import Field

from geoproduct.project import open_project
from geoproduct.project_paths import project_path
from geoproduct.schemas._base import Contract
from geoproduct.source_registry import SourceRecord, SourceRegistry, encode_source, write_new


class SourceSnapshot(Contract):
    schema_version: Literal["geoproduct-source-snapshot/v1"] = Field(
        default="geoproduct-source-snapshot/v1", frozen=True
    )
    source_id: str
    digest: str
    source: SourceRecord


def snapshot_source(project: Path, registry: SourceRegistry, source_id: str) -> SourceSnapshot:
    """Resolve the registry record and explicitly add a new content-addressed version."""
    open_project(project)
    source = registry.get(source_id)
    digest = hashlib.sha256(encode_source(source)).hexdigest()
    snapshot = SourceSnapshot(source_id=source_id, digest=digest, source=source)
    target = project_path(project, "metadata", "source-snapshots", source_id, f"{digest}.json")
    raw = (json.dumps(snapshot.model_dump(mode="json"), sort_keys=True, indent=2) + "\n").encode()
    try:
        write_new(target, raw)
    except FileExistsError:
        if read_snapshot(project, source_id, digest) != snapshot:
            raise ValueError("conflicting source snapshot") from None
    return snapshot


def read_snapshot(project: Path, source_id: str, digest: str) -> SourceSnapshot:
    open_project(project)
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", source_id) or not re.fullmatch(
        r"[0-9a-f]{64}", digest
    ):
        raise ValueError("invalid source snapshot identity")
    path = project_path(project, "metadata", "source-snapshots", source_id, f"{digest}.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != "geoproduct-source-snapshot/v1":
        raise ValueError("unsupported or missing source snapshot schema version")
    if (
        not isinstance(data.get("source"), dict)
        or data["source"].get("schema_version") != "geoproduct-source/v1"
    ):
        raise ValueError("unsupported or missing source schema version")
    snapshot = SourceSnapshot.model_validate(data)
    if (
        snapshot.schema_version != "geoproduct-source-snapshot/v1"
        or snapshot.source_id != source_id
        or snapshot.source.source_id != source_id
        or snapshot.digest != digest
        or hashlib.sha256(encode_source(snapshot.source)).hexdigest() != digest
    ):
        raise ValueError("source snapshot identity or digest mismatch")
    return snapshot
