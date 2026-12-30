"""Compare two record snapshots without guessing entity identity."""

import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from geoproduct.engine.data import DataKind, RecordSet
from geoproduct.engine.fingerprint import canonical_json
from geoproduct.engine.stage import StageContext, StageRef, StageResult, stage
from geoproduct.errors import GeoProductError
from geoproduct.geo.metric import haversine_m
from geoproduct.schemas import ErrorCode, Record
from geoproduct.schemas.runs import RunStatus, StageStatus
from geoproduct.stages._common import provenance_index
from geoproduct.stages.output import (
    OutputParams,
    _json_bytes,
    _publish,
    _stem,
    _validate_export_geometries,
)

if TYPE_CHECKING:
    from geoproduct.engine.runner import Runner


class DiffParams(OutputParams):
    baseline: StageRef
    """Earlier records stage. The main input is the newer snapshot."""


def _index(data: RecordSet, check: Callable[[], None]) -> dict[str, Record]:
    provenance_index(data)
    _validate_export_geometries(data)
    records = {}
    for record in data.records:
        check()
        if record.id in records:
            raise GeoProductError(ErrorCode.invalid_input, f"Duplicate record id: {record.id}")
        records[record.id] = record
    return records


def _geometry(before: Record, after: Record) -> dict[str, Any]:
    old, new = before.geometry, after.geometry
    if old == new:
        return {}
    pair = {
        "before": old.model_dump(mode="json") if old else None,
        "after": new.model_dump(mode="json") if new else None,
    }
    if old and new and old.type == new.type == "Point":
        x, y = old.coordinates[:2]
        u, v = new.coordinates[:2]
        if y != v or (abs(y) != 90 and x != u and abs(x - u) != 360):
            return {"moved": {**pair, "distance_m": haversine_m(x, y, u, v)}}
    # A change of footprint, Z, or data availability is not a measured move.
    return {"geometry_changed": pair}


def _fields(before: Record, after: Record) -> dict[str, Any]:
    edits = _geometry(before, after)
    a, b = (r.model_dump(mode="json", exclude={"id", "geometry"}) for r in (before, after))
    old, new = a.pop("attributes"), b.pop("attributes")
    attrs = {
        key: {"before": old.get(key), "after": new.get(key)}
        for key in sorted(old.keys() | new.keys())
        if canonical_json(old.get(key)) != canonical_json(new.get(key))
    }
    if attrs:
        edits["attributes"] = attrs
    statuses = [(row["building_match"] or {}).get("status") for row in (a, b)]
    if statuses[0] != statuses[1]:
        edits["match_status"] = {"before": statuses[0], "after": statuses[1]}
    other = {
        key: {"before": a[key], "after": b[key]}
        for key in sorted(a)
        if canonical_json(a[key]) != canonical_json(b[key])
    }
    if other:
        edits["fields"] = other
    return edits


def compare(
    before: RecordSet,
    after: RecordSet,
    *,
    baseline: str,
    current: str,
    check: Callable[[], None] = lambda: None,
) -> dict[str, Any]:
    old, new = _index(before, check), _index(after, check)
    added = sorted(new.keys() - old.keys())
    removed = sorted(old.keys() - new.keys())
    changed = []
    counts = dict.fromkeys(("moved", "geometry_changed", "attributes", "match_status", "fields"), 0)
    for rid in sorted(old.keys() & new.keys()):
        check()
        edits = _fields(old[rid], new[rid])
        if edits:
            changed.append({"id": rid, **edits})
            for category in edits:
                counts[category] += 1
    return {
        "credits": {
            label: [
                s.model_dump(
                    mode="json",
                    include={"id", "licence", "attribution", "data_as_of", "content_sha256"},
                )
                for s in sorted(snapshot.sources, key=lambda item: item.id)
            ]
            for label, snapshot in (("before", before), ("after", after))
        },
        "version": 1,
        "baseline": baseline,
        "current": current,
        "counts": {
            "before": len(old),
            "after": len(new),
            "added": len(added),
            "removed": len(removed),
            "unchanged": len(old) - len(removed) - len(changed),
            "changed": len(changed),
            **counts,
        },
        "added": added,
        "removed": removed,
        "changed": changed,
        "sources": {
            "before": sorted(s.id for s in before.sources),
            "after": sorted(s.id for s in after.sources),
        },
        "limitations": "Exact record IDs only. Absence does not prove closure. Movement is "
        "horizontal WGS84 point displacement (spherical metres), not proof of relocation. "
        "Change categories may overlap. Check evidence against the original snapshots.",
    }


def markdown(report: dict[str, Any]) -> str:
    lines = ["# Dataset changes", "", report["limitations"], ""]
    if report.get("run_id"):
        lines.append(f"- Run: {report['run_id']}")
        lines.append(f"- Report stage: {report['report_stage']}")
    for label in ("baseline", "current"):
        lines.append(f"- {label.title()}: {report[label]}")
    lines += ["", "## Counts", ""]
    for key, count in report["counts"].items():
        lines.append(f"- {key}: {count}")
    if report["changed"]:
        lines += [
            "",
            "## Changed records",
            "",
            "| ID | Changes | Distance (m) | Match status |",
            "| --- | --- | ---: | --- |",
        ]
        for row in report["changed"]:
            distance = str(row["moved"]["distance_m"]) if "moved" in row else "-"
            match = row.get("match_status")
            status = (
                f"{match['before'] or 'unassessed'} to {match['after'] or 'unassessed'}"
                if match
                else "-"
            )
            edits = ", ".join(key for key in row if key != "id")
            lines.append(f"| {row['id']} | {edits} | {distance} | {status} |")
    lines += ["", "## Source credits", ""]
    lines.extend("    " + line for line in json.dumps(report["credits"], indent=2).splitlines())
    for category in ("added", "removed", "changed"):
        lines += ["", f"## {category.title()}", ""]
        if not report[category]:
            lines.append("None")
        for item in report[category]:
            # Indented code keeps arbitrary values inert, including HTML and fences.
            lines.extend(
                "    " + line for line in json.dumps(item, indent=2, sort_keys=True).splitlines()
            )
    return "\n".join(lines) + "\n"


def saved_snapshot(runner: "Runner", run_id: str, stage_id: str) -> RecordSet:
    record = runner.store.load(run_id)
    state = next((s for s in record.stages if s.stage_id == stage_id), None)
    if (
        record.run_id != run_id
        or record.status != RunStatus.succeeded
        or state is None
        or state.status not in {StageStatus.succeeded, StageStatus.skipped}
    ):
        raise GeoProductError(
            ErrorCode.invalid_input, "Choose a completed stage in a successful run."
        )
    manifest = runner.store.read_manifest(run_id, stage_id)
    if (
        not manifest
        or (manifest.run_id, manifest.stage_id, manifest.fingerprint)
        != (run_id, stage_id, state.fingerprint)
        or manifest.uses != state.uses
        or manifest.counts != state.counts
        or len(manifest.outputs) != 2
        or {ref.path for ref in manifest.outputs} != {"records.geojson", "provenance.json"}
        or not runner.store.outputs_intact(manifest)
    ):
        raise GeoProductError(ErrorCode.invalid_input, "Expected an intact records checkpoint.")
    data = runner.output(run_id, stage_id)
    if not isinstance(data, RecordSet) or len(data.records) != manifest.counts.output:
        raise GeoProductError(ErrorCode.invalid_input, "Records do not match the checkpoint.")
    return data


@stage(
    version="2",
    name="report.diff",
    params=DiffParams,
    input=DataKind.records,
    output=DataKind.files,
    ref_kinds=frozenset({DataKind.records}),
    retry_safe=False,
    summary="Compare records by stable ID against a baseline and write Markdown and JSON.",
)
def report_diff(ctx: StageContext, data: RecordSet, params: DiffParams) -> StageResult:
    ctx.check()
    previous = ctx.load(params.baseline)
    if not isinstance(previous, RecordSet):
        raise GeoProductError(ErrorCode.invalid_input, "Baseline must produce records.")
    report = compare(
        previous,
        data,
        baseline=params.baseline.stage,
        current=getattr(ctx, "input_stage_id", None) or "stage input",
        check=ctx.check,
    )
    report["run_id"] = ctx.run_id
    report["report_stage"] = ctx.stage_id
    stem = _stem(ctx, params, ".md", ".json")
    files = [
        (stem + ".md", markdown(report).encode(), "markdown", None),
        (stem + ".json", _json_bytes(report, indent=2), "json", None),
    ]
    ctx.check()
    return StageResult(_publish(ctx, params, files), input_count=len(data.records))
