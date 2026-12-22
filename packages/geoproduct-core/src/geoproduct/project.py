"""Versioned project requirements, deterministic intake, and local project creation."""

import json
import math
import os
import re
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import Field, StrictBool, model_validator

from geoproduct.schemas._base import Contract, ShortText, Text

PROJECT_VERSION: Literal["geoproduct-project/v1"] = "geoproduct-project/v1"
ProjectId = Annotated[str, Field(pattern=r"^project_[0-9a-f]{32}$")]


class AreaOfInterest(Contract):
    """WGS84 bounds in longitude/latitude order."""

    bbox: tuple[float, float, float, float]

    @model_validator(mode="before")
    @classmethod
    def validate_bounds(cls, value: Any) -> Any:
        if not isinstance(value, dict) or not isinstance(value.get("bbox"), (list, tuple)):
            raise ValueError("area must contain a four-value WGS84 bbox")
        bbox = value["bbox"]
        if len(bbox) != 4 or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
            for v in bbox
        ):
            raise ValueError("bbox must contain four finite numbers")
        west, south, east, north = bbox
        if not (
            -180 <= west <= 180
            and -180 <= east <= 180
            and west != east
            and (west, east) != (180, -180)
            and -90 <= south < north <= 90
        ):
            raise ValueError("bbox must have nonempty WGS84 longitude and latitude bounds")
        return value

    def longitude_intervals(self) -> tuple[tuple[float, float], ...]:
        west, _, east, _ = self.bbox
        return ((west, east),) if west < east else ((west, 180.0), (-180.0, east))

    def contains_point(self, longitude: float, latitude: float) -> bool:
        _, south, _, north = self.bbox
        if not south <= latitude <= north:
            return False
        aliases = (longitude, -longitude) if abs(longitude) == 180 else (longitude,)
        return any(
            start <= value <= end for value in aliases for start, end in self.longitude_intervals()
        )

    def contains_bounds(self, bounds: tuple[float, float, float, float]) -> bool:
        minx, miny, maxx, maxy = bounds
        if minx == maxx:
            return self.contains_point(minx, miny) and self.contains_point(maxx, maxy)
        _, south, _, north = self.bbox
        return south <= miny <= maxy <= north and any(
            start <= minx <= maxx <= end for start, end in self.longitude_intervals()
        )

    def contains_area(self, other: "AreaOfInterest") -> bool:
        _, south, _, north = self.bbox
        _, other_south, _, other_north = other.bbox
        return (
            south <= other_south
            and other_north <= north
            and all(
                any(start <= low and high <= end for start, end in self.longitude_intervals())
                for low, high in other.longitude_intervals()
                if low != high
            )
        )


class OutputRequirements(Contract):
    formats: list[Literal["geojson", "csv", "png", "pdf", "svg"]]
    resolution_dpi: Annotated[int, Field(ge=36, le=2400)] | None = None

    @model_validator(mode="after")
    def nonempty(self) -> "OutputRequirements":
        if not self.formats or len(set(self.formats)) != len(self.formats):
            raise ValueError("formats must be nonempty and unique")
        return self


class ProjectSpec(Contract):
    schema_version: Literal["geoproduct-project/v1"] = PROJECT_VERSION
    project_id: ProjectId = Field(default_factory=lambda: f"project_{uuid4().hex}")
    name: ShortText
    description: Text
    purpose: Text | None = None
    audience: ShortText | None = None
    area: AreaOfInterest | None = None
    crs: Annotated[str, Field(pattern=r"^EPSG:[1-9][0-9]*$")] | None = None
    layers: list[ShortText] = Field(default_factory=list)
    map_category: Literal["professional", "artistic", "thematic"] | None = None
    style: ShortText | None = None
    output: OutputRequirements | None = None
    quality: Text | None = None
    source_preferences: list[ShortText] = Field(default_factory=list)
    source_ids: list[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]] = Field(
        default_factory=list
    )
    licensing: Text | None = None
    attribution: Text | None = None
    budget: Text | None = None
    external_services: Literal["allowed", "approval_required", "prohibited"] | None = None
    privacy: Text | None = None
    offline: StrictBool | None = None
    provenance: list[Text] = Field(default_factory=list)
    assumptions: dict[str, str] = Field(default_factory=dict)
    confirmed: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_state(self) -> "ProjectSpec":
        known = set(type(self).model_fields) - {"assumptions", "confirmed", "schema_version"}
        if not set(self.assumptions) <= known or not set(self.confirmed) <= known:
            raise ValueError("assumption and confirmed fields must name project requirements")
        if set(self.assumptions) & set(self.confirmed):
            raise ValueError("a requirement cannot be both assumed and confirmed")
        if self.offline is True and self.external_services == "allowed":
            raise ValueError("offline projects cannot allow external services")
        return self


QUESTIONS: dict[str, str] = {
    "purpose": "What is the project purpose?",
    "audience": "Who is the intended audience?",
    "area": "What is the WGS84 bounding box [west, south, east, north]?",
    "crs": "Which EPSG coordinate reference system should outputs use?",
    "layers": "Which geographic layers are required?",
    "map_category": "Is the map professional, artistic, or thematic?",
    "style": "What rendering style is desired?",
    "output": "Which output formats and resolution are needed?",
    "quality": "What accuracy and quality expectations apply?",
    "source_preferences": "Which data sources are available or preferred?",
    "licensing": "What licensing constraints apply?",
    "attribution": "What attribution requirements apply?",
    "budget": "What budget constraints apply?",
    "external_services": "Are external services allowed, approval_required, or prohibited?",
    "privacy": "What privacy requirements apply?",
    "offline": "Must the project work offline?",
}


class IntakeQuestion(Contract):
    field: str
    prompt: str
    assumption: str | None = None


def questions(spec: ProjectSpec) -> list[IntakeQuestion]:
    """Ask about unresolved requirements and assumptions awaiting confirmation."""
    return [
        IntakeQuestion(field=key, prompt=prompt, assumption=spec.assumptions.get(key))
        for key, prompt in QUESTIONS.items()
        if getattr(spec, key) is None or getattr(spec, key) == [] or key in spec.assumptions
    ]


def answer(spec: ProjectSpec, field: str, value: Any) -> ProjectSpec:
    if field not in QUESTIONS:
        raise ValueError(f"unknown intake question: {field}")
    data = spec.model_dump()
    data[field] = value
    data["assumptions"].pop(field, None)
    if field not in data["confirmed"]:
        data["confirmed"].append(field)
    return ProjectSpec.model_validate(data)


def ready(spec: ProjectSpec) -> bool:
    return not questions(spec)


def load_spec(path: Path) -> ProjectSpec:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != PROJECT_VERSION:
        raise ValueError(
            "unsupported or missing project schema_version; explicit migration required"
        )
    return ProjectSpec.model_validate(data)


def migrate_spec(data: dict[str, Any]) -> ProjectSpec:
    """Validate v1; future version migrations must be registered explicitly."""
    if data.get("schema_version") != PROJECT_VERSION:
        raise ValueError("no migration available for this project schema version")
    return ProjectSpec.model_validate(data)


def create_project(root: Path, spec: ProjectSpec) -> Path:
    """Create a new ID-named project without touching an existing destination."""
    if not ready(spec):
        raise ValueError("project requirements are unresolved; answer intake questions first")
    if not re.fullmatch(r"project_[0-9a-f]{32}", spec.project_id):
        raise ValueError("invalid project identifier")
    root.mkdir(parents=True, exist_ok=True)
    folder = root / spec.project_id
    folder.mkdir(exist_ok=False)
    # The directory is reserved exclusively; never delete existing data on errors.
    for name in ("metadata", "data", "outputs"):
        (folder / name).mkdir()
    encoded = json.dumps(spec.model_dump(mode="json"), sort_keys=True, indent=2, ensure_ascii=False)
    with (folder / "metadata" / "project.json").open("x", encoding="utf-8", newline="\n") as f:
        f.write(encoded + "\n")
        f.flush()
        os.fsync(f.fileno())
    return folder


def open_project(folder: Path) -> ProjectSpec:
    return load_spec(folder / "metadata" / "project.json")
