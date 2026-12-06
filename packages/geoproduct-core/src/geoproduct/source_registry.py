"""Local source metadata and conservative, declarative usage checks.

Records describe supplied terms; they do not interpret licences or acquire data.
"""

import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, StrictBool, model_validator

from geoproduct.project import AreaOfInterest
from geoproduct.schemas._base import Contract, ShortText, Text

Permission = Literal["unknown", "not_applicable", "unrestricted", "restricted"]
SourceId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
VERSION: Literal["geoproduct-source/v1"] = "geoproduct-source/v1"


class LicenceTerms(Contract):
    identifier: ShortText | None = None
    name: ShortText | None = None
    reference: Text | None = None
    original_terms: Text | None = None
    attribution: Permission = "unknown"
    attribution_text: Text | None = None
    commercial: Permission = "unknown"
    redistribution: Permission = "unknown"
    derivatives: Permission = "unknown"
    access: Permission = "unknown"
    credentials: Permission = "unknown"
    geographic_limits: Text | None = None
    product_limits: Text | None = None
    compatibility: list[ShortText] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_attribution(self) -> "LicenceTerms":
        if self.attribution == "restricted" and not self.attribution_text:
            raise ValueError("restricted attribution requires the credit text")
        return self


class SourceRecord(Contract):
    schema_version: Literal["geoproduct-source/v1"] = VERSION
    source_id: SourceId
    name: ShortText
    publisher: ShortText
    category: ShortText
    location: Text
    coverage: Text | None = None
    spatial_coverage: Text | None = None
    temporal_coverage: Text | None = None
    coverage_bbox: AreaOfInterest | None = None
    coverage_start: date | None = None
    coverage_end: date | None = None
    formats: list[ShortText] = Field(default_factory=list)
    crs: ShortText | None = None
    freshness: Text | None = None
    licence: LicenceTerms = Field(default_factory=LicenceTerms)
    connector: ShortText | None = None
    provenance: list[Text] = Field(default_factory=list)
    metadata: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_temporal_coverage(self) -> "SourceRecord":
        if self.coverage_start and self.coverage_end and self.coverage_start > self.coverage_end:
            raise ValueError("coverage start must precede end")
        return self


class UsageRequest(Contract):
    commercial: StrictBool = False
    redistribution: StrictBool = False
    derivatives: StrictBool = False
    attribution_provided: StrictBool = False
    credentials_provided: StrictBool = False


class UsageDecision(Contract):
    allowed: bool
    reasons: list[str]
    outcome: Literal["allowed", "review_required", "denied"] = "review_required"
    reason_codes: list[str] = Field(default_factory=list)


def check_usage(source: SourceRecord, request: UsageRequest) -> UsageDecision:
    """Fail closed when a necessary permission or condition is unverified."""
    terms = source.licence
    reasons: list[str] = []
    codes: list[str] = []
    if not terms.identifier and not terms.name and not terms.reference:
        reasons.append("licence is unidentified")
        codes.append("licence_unknown")
    if terms.access != "unrestricted":
        reasons.append(f"access requires review: {terms.access}")
        codes.append("access_unresolved")
    if terms.credentials == "unknown":
        reasons.append("credential requirements are unknown")
        codes.append("credentials_unknown")
    if terms.credentials == "restricted" and not request.credentials_provided:
        reasons.append("credentials are required")
        codes.append("credentials_required")
    if terms.attribution == "unknown":
        reasons.append("attribution requirements are unknown")
        codes.append("attribution_unknown")
    if terms.attribution == "restricted" and not request.attribution_provided:
        reasons.append("required attribution has not been provided")
        codes.append("attribution_required")
    for name in ("commercial", "redistribution", "derivatives"):
        if getattr(request, name) and getattr(terms, name) != "unrestricted":
            reasons.append(f"{name} requires review: {getattr(terms, name)}")
            codes.append(f"{name}_unresolved")
    if terms.geographic_limits or terms.product_limits:
        reasons.append("geographic or product limits require review")
        codes.append("territorial_or_product_restriction")
    return UsageDecision(
        allowed=not reasons,
        reasons=reasons,
        outcome="allowed" if not reasons else "review_required",
        reason_codes=codes,
    )


def encode_source(source: SourceRecord) -> bytes:
    return (
        json.dumps(source.model_dump(mode="json"), sort_keys=True, indent=2, ensure_ascii=False)
        + "\n"
    ).encode("utf-8")


def parse_source(data: Any) -> SourceRecord:
    if not isinstance(data, dict) or data.get("schema_version") != VERSION:
        raise ValueError("unsupported or missing source schema_version")
    return SourceRecord.model_validate(data)


def write_new(path: Path, data: bytes) -> None:
    """Install a complete file exclusively; an existing destination is never replaced."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".source-", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class SourceRegistry:
    def __init__(self, root: Path):
        self.root = root

    def _path(self, source_id: str) -> Path:
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", source_id):
            raise ValueError("invalid source identifier")
        return self.root / f"{source_id}.json"

    def register(self, source: SourceRecord) -> Path:
        validated = SourceRecord.model_validate(source.model_dump())
        path = self._path(validated.source_id)
        write_new(path, encode_source(validated))
        return path

    def get(self, source_id: str) -> SourceRecord:
        path = self._path(source_id)
        source = parse_source(json.loads(path.read_text(encoding="utf-8")))
        if source.source_id != source_id:
            raise ValueError("source identifier does not match registry filename")
        return source

    def list(self) -> list[SourceRecord]:
        if not self.root.exists():
            return []
        return [self.get(path.stem) for path in sorted(self.root.glob("*.json"))]


def associate_source(project_folder: Path, source: SourceRecord) -> Path:
    """Save an immutable source snapshot next to validated project metadata."""
    from geoproduct.project import open_project

    open_project(project_folder)
    source = SourceRecord.model_validate(source.model_dump())
    target = project_folder / "metadata" / "sources" / f"{source.source_id}.json"
    write_new(target, encode_source(source))
    return target
