"""Reproducible per-check QA evidence for the offline acquisition boundary."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field, model_validator
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry, BaseMultipartGeometry

from geoproduct.geo.coordinates import validate_geometry
from geoproduct.project import AreaOfInterest
from geoproduct.schemas._base import Contract


class QACheck(Contract):
    check_id: str
    category: Literal["structural", "geometric", "semantic", "provenance"]
    outcome: Literal["pass", "fail", "warning"]
    severity: Literal["error", "warning"]
    description: str
    timestamp: datetime
    feature_ids: list[str] = Field(default_factory=list)
    measured: Any = None
    expected: Any = None


class DetailedQA(Contract):
    version: Literal["geoproduct-acquisition-qa/v2"] = "geoproduct-acquisition-qa/v2"
    timestamp: datetime
    checks: list[QACheck]

    @model_validator(mode="after")
    def validate_checks(self) -> "DetailedQA":
        if self.timestamp.tzinfo is None or any(c.timestamp != self.timestamp for c in self.checks):
            raise ValueError("QA timestamps must agree and include a timezone")
        ids = [c.check_id for c in self.checks]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate QA check identifier")
        return self

    @property
    def passed(self) -> bool:
        return not any(c.outcome == "fail" and c.severity == "error" for c in self.checks)


def _geometry_within_area(area: AreaOfInterest, geometry: BaseGeometry) -> bool:
    """Check each explicit multipart component without reinterpreting its coordinates."""
    if isinstance(geometry, BaseMultipartGeometry):
        return all(_geometry_within_area(area, part) for part in geometry.geoms)
    return area.contains_bounds(geometry.bounds)


def assess(
    data: Any,
    crs: str,
    area: AreaOfInterest,
    coverage: AreaOfInterest,
    timestamp: datetime,
    *,
    temporal_supported: bool,
    source_consistent: bool,
    update_window: tuple[date, date] | None = None,
) -> DetailedQA:
    """Assess the checks we can establish; this does not establish semantic truth."""
    checks: list[QACheck] = []

    def add(
        check_id: str,
        category: Literal["structural", "geometric", "semantic", "provenance"],
        ok: bool,
        description: str,
        *,
        affected: list[str] | None = None,
        measured: Any = None,
        expected: Any = None,
        warning: bool = False,
    ) -> None:
        checks.append(
            QACheck(
                check_id=check_id,
                category=category,
                outcome="pass" if ok else "warning" if warning else "fail",
                severity="warning" if warning else "error",
                description=description,
                timestamp=timestamp,
                feature_ids=affected or [],
                measured=measured,
                expected=expected,
            )
        )

    features = data.get("features") if isinstance(data, dict) else None
    valid_collection = (
        isinstance(data, dict)
        and data.get("type") == "FeatureCollection"
        and isinstance(features, list)
    )
    add(
        "geojson.collection",
        "structural",
        valid_collection,
        "FeatureCollection structure",
        expected="FeatureCollection with features array",
    )
    items = features if isinstance(features, list) else []
    add(
        "geojson.nonempty",
        "structural",
        bool(items),
        "Dataset contains features",
        measured=len(items),
        expected="at least one",
    )
    add(
        "crs.supported",
        "geometric",
        crs == "EPSG:4326",
        "Output coordinates use supported WGS84 CRS",
        measured=crs,
        expected="EPSG:4326",
    )
    bad_structure: list[str] = []
    bad_ids: list[str] = []
    bad_geometry: list[str] = []
    duplicates: list[str] = []
    outside: list[str] = []
    seen_ids: set[str] = set()
    seen_geometry: set[bytes] = set()
    for i, feature in enumerate(items):
        label = str(feature.get("id", f"index:{i}")) if isinstance(feature, dict) else f"index:{i}"
        if (
            not isinstance(feature, dict)
            or feature.get("type") != "Feature"
            or not isinstance(feature.get("properties"), dict)
        ):
            bad_structure.append(label)
            continue
        identifier = feature.get("id")
        if not isinstance(identifier, str) or not identifier or identifier in seen_ids:
            bad_ids.append(label)
        elif isinstance(identifier, str):
            seen_ids.add(identifier)
        try:
            geom = feature.get("geometry")
            if not isinstance(geom, dict):
                raise ValueError("geometry must be an object")
            validate_geometry(geom, require_geographic_range=True)
            geometry = shape(geom)
            if geometry.is_empty or not geometry.is_valid:
                raise ValueError("empty or invalid geometry")
            key = geometry.wkb
            if key in seen_geometry:
                duplicates.append(label)
            seen_geometry.add(key)
            if not _geometry_within_area(area, geometry):
                outside.append(label)
        except (TypeError, ValueError, KeyError):
            bad_geometry.append(label)
    add(
        "geojson.features",
        "structural",
        not bad_structure,
        "Feature and attribute structure",
        affected=bad_structure,
    )
    add(
        "feature.ids",
        "structural",
        not bad_ids,
        "Nonempty unique string feature IDs",
        affected=bad_ids,
    )
    add(
        "geometry.valid",
        "geometric",
        not bad_geometry,
        "Nonempty valid geometry and WGS84 coordinates",
        affected=bad_geometry,
    )
    add(
        "geometry.duplicate",
        "geometric",
        not duplicates,
        "Duplicate geometry detection",
        affected=duplicates,
        warning=True,
    )
    add(
        "area.bounds",
        "semantic",
        not outside,
        "Geometry bounds contained in requested AOI",
        affected=outside,
        expected=list(area.bbox),
    )
    add(
        "source.coverage",
        "semantic",
        coverage.contains_area(area),
        "Declared source bounding box contains requested AOI",
        measured=list(coverage.bbox),
        expected=list(area.bbox),
    )
    if update_window:
        from geoproduct.overture_acquisition import matches

        temporal_supported = temporal_supported and all(
            matches(f["properties"].get("overture_sources"), update_window) for f in items
        )
    add(
        "temporal.constraints",
        "semantic",
        temporal_supported,
        "Each selected feature has a source updated in the inclusive UTC window"
        if update_window
        else "No unsupported temporal conditions were requested or declared",
        expected=[day.isoformat() for day in update_window]
        if update_window
        else "no temporal conditions",
    )
    add(
        "source.provenance",
        "provenance",
        source_consistent,
        "Source identity, connector and policy evidence agree",
        expected="consistent source and allowed usage",
    )
    return DetailedQA(timestamp=timestamp, checks=checks)
