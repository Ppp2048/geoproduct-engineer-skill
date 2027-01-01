"""Keep the paired evaluation protocol separate from the benchmark's outcomes."""

import hashlib
import json
import runpy
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
TRIALS = runpy.run_path(str(ROOT / "tools/skill_trials.py"))
CASES = ROOT / "skills/geoproduct-engineer/evals"


@pytest.fixture
def results() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(
        (ROOT / "docs/skill-evaluation-results.json").read_text(encoding="utf8")
    )
    return data


def test_paired_trials(results: dict[str, Any]) -> None:
    assert len(TRIALS["summary"](results)) == len(results) + 1
    for case in CASES.iterdir():
        if not case.is_dir():
            continue
        assert yaml.safe_load((case / "case.yaml").read_text(encoding="utf8"))["name"] == case.name
        graders = list((case / "graders").glob("*.md"))
        assert graders
        for grader in graders:
            assert (
                yaml.safe_load(grader.read_text(encoding="utf8").split("---", 2)[1])["weight"] == 1
            )
        if case.name == "sample-town-hospitals-to-buildings":
            with pytest.raises(ValueError, match="execution"):
                TRIALS["prepare"](case, "without_skill")
            continue
        control, treatment = [TRIALS["prepare"](case, arm) for arm in TRIALS["ARMS"]]
        assert "SKILL.md" not in control
        assert "SKILL.md" in treatment
        for prompt in (control, treatment):
            assert TRIALS["body"](case / "prompt.md") in prompt
            assert "do not retry it" in prompt
            for file in (case / "files").glob("*"):
                assert file.read_text(encoding="utf8") in prompt
            for grader in graders:
                assert TRIALS["body"](grader) not in prompt


def test_invalid_trials(results: dict[str, Any]) -> None:
    case = results["audit-facility-csv"]
    marks = case["with_skill"]
    grade = next(iter(marks.values()))
    grade["passed"] = "false"
    with pytest.raises(ValueError, match="boolean"):
        TRIALS["summary"](results)
    marks.clear()
    with pytest.raises(ValueError, match="grader"):
        TRIALS["summary"](results)
    case["blocked"] = "refusal"
    with pytest.raises(ValueError, match="Blocked"):
        TRIALS["summary"](results)
    case["sha256"] = "wrong"
    with pytest.raises(ValueError, match="Stale"):
        TRIALS["summary"](results)
    results.pop("audit-facility-csv")
    with pytest.raises(ValueError, match="one entry"):
        TRIALS["summary"](results)


def test_cli_pair(tmp_path: Path) -> None:
    root = tmp_path / "trial"
    TRIALS["terminal_pair"](root)
    with pytest.raises(FileExistsError):
        TRIALS["terminal_pair"](root)
    for arm in TRIALS["ARMS"]:
        folder = root / arm
        prompt = (folder / "run_prompt.md").read_text(encoding="utf8")
        assert (folder / "hospitals.yaml").read_bytes() == (
            ROOT / "examples/pipelines/hospitals.yaml"
        ).read_bytes()
        assert not list((folder / "outputs").iterdir())
        assert (folder / "skill/SKILL.md").exists() == (arm == "with_skill")
        assert not list(folder.rglob("graders"))
        assert "If a tool refuses" in prompt
        assert "Sample Town" in prompt
        assert ("Skill: none" in prompt) == (arm == "without_skill")


def test_archived_scores_cannot_be_used_for_current_skill(results: dict[str, Any]) -> None:
    for case in results.values():
        del case["protocol"]
    with pytest.raises(ValueError, match="Stale protocol"):
        TRIALS["summary"](results)


def test_grading_packet(tmp_path: Path) -> None:
    root = tmp_path / "trial"
    TRIALS["terminal_pair"](root)
    blind = TRIALS["blind_pair"]
    with pytest.raises(ValueError, match="exactly one"):
        blind(root)
    raw = b'{"type":"FeatureCollection","features":[]}'
    for i, arm in enumerate(TRIALS["ARMS"]):
        folder = root / arm / "outputs"
        assert "GEOPRODUCT_PUBLISH_STATE" in (folder.parent / "run_prompt.md").read_text()
        run = folder / "workspace/runs/run_test"
        stage = run / "stages/geojson"
        stage.mkdir(parents=True)
        (run / "run.json").write_text('{"status":"succeeded"}')
        (folder / "report.md").write_text(str(i))
        export = stage / "hospitals.geojson"
        export.write_bytes(raw)
        export.with_suffix(".manifest.json").write_text(
            json.dumps(
                {"files": [{"path": export.name, "sha256": hashlib.sha256(raw).hexdigest()}]}
            )
        )
    export.write_bytes(b"x")
    with pytest.raises(ValueError, match="checksum"):
        blind(root)
    export.write_bytes(raw)
    (folder / "report.md").write_text("with_skill")
    with pytest.raises(ValueError, match="exposed"):
        blind(root)
    (folder / "report.md").write_text("1")
    assert not (root / "grading").exists()
    blind(root)
    key = json.loads((root / "private-key.json").read_text())
    assert set(key.values()) == set(TRIALS["ARMS"])
    for label in ("A", "B"):
        packet = root / "grading" / label
        assert sorted(f.name for f in packet.iterdir()) == ["hospitals.geojson", "report.md"]
        assert (packet / "report.md").read_text() == str(TRIALS["ARMS"].index(key[label]))
        assert (packet / "hospitals.geojson").read_bytes() == raw
    with pytest.raises(FileExistsError):
        blind(root)
