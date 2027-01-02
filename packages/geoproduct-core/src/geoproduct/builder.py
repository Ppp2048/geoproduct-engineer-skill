"""Offline project plans, explicit approval and content-checked portable replay."""

import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, StrictBool, field_validator

from geoproduct.acquisition import acquire_offline, read_artifact
from geoproduct.acquisition_lifecycle import journal_dir
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.geo.coordinates import validate_position
from geoproduct.geo.metric import haversine_m
from geoproduct.local_geojson import parse_geojson
from geoproduct.project import AreaOfInterest, ProjectSpec, create_project
from geoproduct.project_paths import project_path
from geoproduct.schemas._base import Contract, Sha256, ShortText
from geoproduct.source_registry import (
    LicenceTerms,
    SourceRecord,
    SourceRegistry,
    UsageRequest,
    check_usage,
    write_new,
)
from geoproduct.source_snapshots import snapshot_source
from geoproduct.workspace import Workspace


class Brief(Contract):
    goal: str = Field(min_length=1, max_length=1000)
    area: AreaOfInterest | None = None
    layer: ShortText | None = None
    audience: ShortText = "Project reviewers"
    publisher: ShortText | None = None
    terms: LicenceTerms | None = None
    commercial: StrictBool | None = None
    crs: Literal["EPSG:4326"] | None = None
    geojson: dict[str, Any] | None = None

    center: tuple[float, float] | None = None
    radius_m: float | None = Field(default=None, strict=True, gt=0, le=1_000_000)

    @field_validator("center", mode="before")
    @classmethod
    def check_center(cls, value: Any) -> Any:
        if value is not None:
            validate_position(value)
        return value


class Plan(Contract):
    radius_m: float | None = None
    schema_version: Literal["project-plan/v1"] = "project-plan/v1"
    goal: str
    layer: str | None
    area: AreaOfInterest | None
    publisher: str | None
    credit: str | None
    questions: list[str]
    input_sha256: str | None
    approval: Sha256 | None = None
    steps: tuple[str, ...] = (
        "Pin supplied GeoJSON",
        "Validate all features",
        "Export and verify offline",
    )
    network: list[str] = Field(default_factory=list)
    service_cost: int = 0
    exclusions: tuple[str, ...] = (
        "No discovery, routing or rendering",
        "No completeness guarantee",
    )
    proposals: dict[str, Any]


class Receipt(Contract):
    project_id: str
    artifact_id: str
    checksum: Sha256
    features: int
    package_sha256: Sha256
    replay: str


def encode(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _usage(brief: Brief) -> UsageRequest:
    return UsageRequest(
        commercial=brief.commercial is True,
        redistribution=True,
        derivatives=True,
        attribution_provided=True,
    )


def _source(b: Brief, layer: str, area: AreaOfInterest, sha: str) -> SourceRecord:
    if b.publisher is None or b.terms is None:
        raise ValueError("Missing source declaration")
    return SourceRecord(
        source_id="supplied",
        name=layer,
        publisher=b.publisher,
        category=layer,
        location="project:inputs/data.geojson",
        connector="local-geojson",
        coverage_bbox=area,
        crs=b.crs,
        formats=["geojson"],
        licence=b.terms,
        metadata={"sha256": sha},
    )


def preview(b: Brief) -> Plan:
    raw = encode(b.model_dump(mode="json"))
    if len(raw) > 900_000 or not b.goal.strip():
        raise ValueError("Provide a goal and at most 900000 UTF-8 bytes")
    candidates = re.findall(
        r"\b(?:clinics?|hospitals?|schools?|roads?|buildings?|parks?|pharmacies|pharmacy)\b",
        b.goal,
        re.I,
    )
    layer = b.layer or (
        candidates[0].lower() if len(set(x.lower() for x in candidates)) == 1 else None
    )
    area = b.area
    bounds = re.findall(r"\bbbox\s*[:=]?\s*(\[[^\]]{1,150}\])", b.goal, re.I)
    questions = []
    if len(bounds) > 1:
        questions.append("Specify one bounding box in the goal.")
    elif bounds:
        parsed = AreaOfInterest.model_validate({"bbox": json.loads(bounds[0])})
        if area is not None and area != parsed:
            questions.append("Resolve different bounding boxes in the goal and brief.")
        else:
            area = parsed
    radius = b.radius_m
    distances = re.findall(
        r"\bwithin\s+([0-9]+(?:\.[0-9]+)?)\s*(km|m|kilomet(?:res|ers)|met(?:res|ers))\b",
        b.goal,
        re.I,
    )
    if len(distances) == 1:
        value, unit = distances[0]
        parsed_radius = float(value) * (1000 if unit.lower().startswith("k") else 1)
        if not 0 < parsed_radius <= 1_000_000 or (radius is not None and radius != parsed_radius):
            questions.append("Resolve the radius in metres (up to 1000000).")
        else:
            radius = parsed_radius
    elif len(distances) > 1:
        questions.append("Specify a single distance.")
    if (
        b.center is not None
        or radius is not None
        or re.search(r"\b(near|nearby|within|radius)\b", b.goal, re.I)
    ):
        if b.center is None:
            questions.append("Supply center as [longitude, latitude] for straight-line distance.")
        elif area and not area.contains_point(*b.center):
            questions.append("Choose a center inside the supplied area.")
        if radius is None:
            questions.append("What is the straight-line radius in metres?")
    if not (layer or "").strip():
        questions.append("Which single layer should the supplied file represent?")
    if not area:
        questions.append("What WGS84 bbox [west,south,east,north] does the source cover?")
    if not b.crs:
        questions.append("Can you confirm EPSG:4326 longitude/latitude input?")
    sha = None
    if b.geojson is None:
        questions.append("Supply the GeoJSON FeatureCollection to validate.")
    else:
        sha = digest(encode(b.geojson))
    if b.commercial is None:
        questions.append("Is the intended use commercial?")
    if b.terms and not any(
        (v or "").strip() for v in (b.terms.identifier, b.terms.name, b.terms.reference)
    ):
        questions.append("Provide an explicit licence.")
    if not (b.publisher or "").strip() or not b.terms:
        questions.append("Who published this source and what licence and credit apply?")
    elif layer and area and sha:
        decision = check_usage(_source(b, layer, area, sha), _usage(b))
        questions.extend(decision.reasons)
    plan = Plan(
        goal=b.goal,
        radius_m=radius,
        layer=layer,
        area=area,
        publisher=b.publisher,
        questions=questions,
        credit=b.terms.attribution_text if b.terms else None,
        input_sha256=sha,
        proposals=dict(
            audience=b.audience,
            crs=b.crs,
            center=b.center,
            distance="inclusive straight-line metres for supplied points" if radius else None,
            commercial=b.commercial,
            licence=b.terms.model_dump(mode="json") if b.terms else None,
            output="GeoJSON and portable replay containing the full supplied input and goal",
            privacy="local only; review before sharing",
            quality="structural QA and AOI containment",
        ),
    )
    if not questions:
        plan.approval = digest(raw + encode(plan.model_dump(mode="json")))
    return plan


def build(
    root: Path,
    brief: Brief,
    approval: str,
    *,
    cancelled: Callable[[], bool] = lambda: False,
    expected: dict[str, Any] | None = None,
) -> Receipt:
    b = Brief.model_validate_json(encode(brief.model_dump(mode="json")))
    plan = preview(b)
    if (
        not plan.approval
        or approval != plan.approval
        or not plan.layer
        or not plan.area
        or not plan.input_sha256
    ):
        raise ValueError("Resolve questions and approve the current preview digest")
    source = _source(b, plan.layer, plan.area, plan.input_sha256)

    def check() -> None:
        if cancelled():
            raise ValueError("Cancelled before publication")

    check()
    spec = ProjectSpec.model_validate(
        dict(
            name=plan.layer,
            description=b.goal,
            purpose=b.goal,
            audience=b.audience,
            area=plan.area.model_dump(),
            layers=[plan.layer],
            crs=b.crs,
            map_category="professional",
            style="data only",
            output={"formats": ["geojson"]},
            quality=plan.proposals["quality"],
            source_preferences=["local-geojson"],
            source_ids=["supplied"],
            licensing=source.licence.identifier or source.licence.name or source.licence.reference,
            attribution=plan.credit or source.publisher,
            budget="zero",
            external_services="prohibited",
            privacy=plan.proposals["privacy"],
            offline=True,
            provenance=[approval],
            confirmed=["purpose", "area", "layers", "crs", "offline", "output"],
        )
    )
    root.mkdir(parents=True, exist_ok=True)
    folder = create_project(project_path(root, "projects"), spec)
    registry = SourceRegistry(folder / "metadata" / "registry")
    registry.register(source)
    write_new(folder / "inputs" / "data.geojson", encode(b.geojson))
    snapshot = snapshot_source(folder, registry, "supplied")
    req = ExecutionRequest(
        project_id=spec.project_id,
        source_id="supplied",
        connector_id="local-geojson",
        snapshot_digest=snapshot.digest,
        deadline_seconds=30,
        max_bytes=1_000_000,
    )
    artifact = acquire_offline(folder, req, _usage(b), cancelled=cancelled)
    saved = read_artifact(folder, artifact.artifact_id)
    collection = saved.data
    if plan.radius_m is not None and b.center is not None:
        selected = []
        for feature in collection["features"]:
            check()
            geometry = feature["geometry"]
            if geometry["type"] != "Point":
                raise ValueError("Distance selection requires point features")
            x, y = geometry["coordinates"][:2]
            if haversine_m(*b.center, x, y) <= plan.radius_m:
                selected.append(feature)
        collection = {"type": "FeatureCollection", "features": selected}
    data = encode(collection)
    output = digest(data)

    payload = encode(
        dict(
            schema_version="project-replay/v1",
            brief=b.model_dump(mode="json"),
            approval=approval,
            output_sha256=output,
            output_count=len(collection["features"]),
            radius_m=plan.radius_m,
            snapshot=snapshot.digest,
            project_id=spec.project_id,
            artifact_id=saved.artifact_id,
            input_sha256=plan.input_sha256,
            specification_version=spec.schema_version,
            artifact_version=saved.schema_version,
            log=["pinned", "acquired", "reopened", "validated"],
            connector_version=saved.connector_version,
            qa=saved.qa.model_dump(mode="json"),
            steps=plan.steps,
            exclusions=plan.exclusions,
        )
    )
    check()
    if len(payload) > 1_000_000:
        raise ValueError("Replay package exceeds 1 MB")
    if expected is not None:
        regenerated = json.loads(payload)
        for identifier in ("artifact_id", "project_id"):
            regenerated[identifier] = expected.get(identifier)
        if encode(regenerated) != encode(expected):
            raise ValueError("Replay evidence differs from the supplied package")
    Workspace.publish_files(
        journal_dir(folder),
        {
            project_path(folder, "outputs", "data.geojson"): data,
            project_path(folder, "outputs", "replay.json"): payload,
        },
    )
    sha = digest(payload)
    return Receipt(
        project_id=spec.project_id,
        artifact_id=saved.artifact_id,
        checksum=output,
        features=len(collection["features"]),
        package_sha256=sha,
        replay=f"geoproduct project replay replay.json --sha256 {sha}",
    )


def load_json(path: Path, limit: int = 1_000_000) -> bytes:
    if not path.is_file() or path.is_symlink():
        raise ValueError("Expected a regular JSON file")
    with path.open("rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Input exceeds size limit")
    return raw


def replay(root: Path, raw: bytes, sha: str) -> Receipt:
    if len(raw) > 1_000_000 or digest(raw) != sha:
        raise ValueError("Package digest mismatch")
    payload = parse_geojson(raw)
    if payload.get("schema_version") != "project-replay/v1":
        raise ValueError("Unsupported replay version")
    for field, prefix in [("project_id", "project"), ("artifact_id", "artifact")]:
        value = payload.get(field)
        if not isinstance(value, str) or not re.fullmatch(prefix + r"_[0-9a-f]{32}", value):
            raise ValueError("Invalid replay identity")
    expected = payload.get("output_sha256")
    if not isinstance(expected, str) or not re.fullmatch("[a-f0-9]{64}", expected):
        raise ValueError("Missing replay checksum")
    return build(
        root,
        Brief.model_validate(payload.get("brief")),
        payload.get("approval", ""),
        expected=payload,
    )
