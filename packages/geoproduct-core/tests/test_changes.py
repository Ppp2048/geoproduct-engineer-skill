"""Offline change reports over stage references and separately persisted runs."""

import json
from pathlib import Path
from typing import Any

import pytest

from geoproduct.cli import main
from geoproduct.engine import RecordSet
from geoproduct.errors import GeoProductError
from geoproduct.routing import route
from geoproduct.schemas import Record
from geoproduct.stages.changes import compare, markdown


def point(rid: str, x: float, y: float = 0, **kwargs: Any) -> Record:
    return Record.model_validate(
        {"id": rid, "geometry": {"type": "Point", "coordinates": [x, y]}, **kwargs}
    )


def diff(old: list[Record], new: list[Record]) -> dict[str, Any]:
    return compare(RecordSet(records=old), RecordSet(records=new), baseline="old", current="new")


def test_exact_id_diff() -> None:
    match = {"status": "none", "method": "manual", "reasons": ["no footprint"]}
    a = point(
        "a", 179.9, attributes={"staff": {"value": 3, "evidence_ids": ["ev"]}}, building_match=match
    )
    b = point(
        "a",
        -179.9,
        attributes={"staff": {"value": True}, "extra": {"value": None}},
        building_match={**match, "status": "approximate_point"},
    )
    unchanged = Record(id="unchanged")
    old = [Record(id="z"), unchanged, a, Record(id="m")]
    new = [b, unchanged, Record(id="new")]
    report = diff(old, new)
    assert report == diff(old[::-1], new[::-1])
    assert report["added"] == ["new"]
    assert report["removed"] == ["m", "z"]
    assert report["counts"]["unchanged"] == 1
    assert report["counts"]["changed"] == 1
    (edit,) = report["changed"]
    assert edit["match_status"] == {"before": "none", "after": "approximate_point"}
    assert edit["moved"]["distance_m"] == pytest.approx(22239, abs=5)
    assert edit["attributes"]["staff"]["before"]["evidence_ids"] == ["ev"]
    assert edit["attributes"]["extra"]["before"] is None
    assert edit["attributes"]["extra"]["after"]["value"] is None
    assert diff([], [])["counts"]["changed"] == 0


def test_no_false_moves() -> None:
    line = Record.model_validate(
        {"id": "line", "geometry": {"type": "LineString", "coordinates": [[1, 2], [2, 3]]}}
    )
    old = [point("seam", 180), point("north", 180), point("missing", 12), line]
    new = [point("seam", -180), point("north", -180, 1), Record(id="missing"), point("line", 1)]
    report = diff(old, new)
    assert report["counts"]["geometry_changed"] == 3
    assert report["counts"]["moved"] == 1
    assert next(e for e in report["changed"] if "moved" in e)["id"] == "north"


def test_type_sensitive_and_markdown() -> None:
    a = point("a", 0, attributes={"flag": {"value": 1}})
    b = point("a", 0, attributes={"flag": {"value": True}}, name="x\n~~~\n<img src=x>")
    report = diff([a], [b])
    assert report["counts"]["attributes"] == 1
    assert "\n<img" not in markdown(report)
    assert "flag" in markdown(report)
    assert "Changed records" in markdown(report)


def test_bad_inputs() -> None:
    a = point("a", 0)
    with pytest.raises(GeoProductError, match="Duplicate"):
        diff([a, a], [])
    with pytest.raises(GeoProductError, match="geometry"):
        diff([], [point("a", 200)])


def test_pipeline_and_separate_runs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = ["--workspace", str(tmp_path)]

    def cli(*cmd: str) -> dict[str, Any]:
        code = main([*args, "--json", *cmd])
        out = capsys.readouterr()
        assert code == 0, out
        return json.loads(out.out)

    spec = tmp_path / "compare.yaml"
    spec.write_text(
        """apiVersion: geoproduct/v1
kind: Pipeline
name: comparison
stages:
  - id: previous
    uses: collect.records
    with: {records: [{id: x, name: Former}]}
  - id: latest
    uses: collect.records
    with: {records: [{id: x, name: Current}, {id: y}]}
  - id: changes
    uses: report.diff
    input: latest
    with: {baseline: {stage: previous}}
""",
        encoding="utf8",
    )
    first = cli("run", str(spec))["run_id"]
    second = cli("run", str(spec))["run_id"]
    folder = tmp_path / "runs" / first / "stages"
    report = json.loads((folder / "changes/changes.json").read_bytes())
    assert report["added"] == ["y"]
    assert report["run_id"] == first
    assert report["current"] == "latest"
    text = (folder / "changes/changes.md").read_text()
    assert first in text
    assert "Current: latest" in text
    assert "Former" in (folder / "changes/changes.md").read_text()
    cmd = ["diff", first, second, "--stage", "previous", "--after-stage", "latest"]
    saved = cli(*cmd)
    assert saved["changed"] == report["changed"]
    assert saved["current"] == second + "/latest"
    assert main([*args, *cmd]) == 0
    assert "# Dataset changes" in capsys.readouterr().out
    assert cli("diff", first, second, "--stage", "latest")["counts"]["unchanged"] == 2
    assert main([*args, "diff", first, second, "--stage", "../previous"]) != 0
    assert main([*args, "diff", first, second, "--stage", "changes"]) != 0
    capsys.readouterr()
    path = folder / "previous/manifest.json"
    original = path.read_bytes()
    for key, value in (("uses", "collect.file"), ("counts", {"input": 7, "output": 1})):
        path.write_text(json.dumps({**json.loads(original), key: value}), encoding="utf8")
        assert main([*args, *cmd]) != 0
        assert "intact" in capsys.readouterr().err
    path.write_bytes(original)
    (folder / "previous/records.geojson").write_bytes(b"{}")
    assert main([*args, *cmd]) != 0
    assert "intact" in capsys.readouterr().err


def test_plan() -> None:
    plan = route("Compare two runs", {}, set(), cli=True, server=False)
    assert "report.diff" in plan["reason"]
