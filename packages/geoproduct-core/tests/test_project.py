"""Offline project intake and persistence tests."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from geoproduct.cli import main
from geoproduct.project import (
    ProjectSpec,
    answer,
    create_project,
    load_spec,
    migrate_spec,
    open_project,
)


def complete() -> ProjectSpec:
    spec = ProjectSpec(name="Example", description="Facilities map")
    for key, value in {
        "purpose": "Find facilities",
        "audience": "Residents",
        "area": {"bbox": [-1, 50, 1, 52]},
        "crs": "EPSG:4326",
        "layers": ["facilities"],
        "map_category": "professional",
        "style": "simple",
        "output": {"formats": ["png"], "resolution_dpi": 300},
        "quality": "review coverage",
        "source_preferences": ["local data"],
        "licensing": "open data",
        "attribution": "include source credits",
        "budget": "no paid services",
        "external_services": "prohibited",
        "privacy": "no personal data",
        "offline": True,
    }.items():
        spec = answer(spec, key, value)
    return spec


def test_intake_tracks_assumptions_and_confirmed() -> None:
    from geoproduct.project import questions, ready

    spec = ProjectSpec(
        name="Example", description="Map", purpose="Planning", assumptions={"purpose": "Planning"}
    )
    assert sum(q.field == "purpose" for q in questions(spec)) == 1
    spec = answer(spec, "purpose", "Planning")
    assert "purpose" in spec.confirmed
    assert "purpose" not in spec.assumptions
    assert all(q.field != "purpose" for q in questions(spec))
    assert not ready(spec)
    assert ready(complete())


@pytest.mark.parametrize(
    "bbox",
    [
        [0, 0, 181, 1],
        [False, 0, 1, 1],
        [0, 0, float("nan"), 1],
        [1, 0, 1, 1],
        [180, -1, -180, 1],
    ],
)
def test_invalid_bounds_rejected(bbox: list[object]) -> None:
    with pytest.raises(ValidationError):
        ProjectSpec(name="Example", description="Map", area={"bbox": bbox})


def test_cross_field_and_version_validation(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        ProjectSpec(name="Example", description="Map", offline=True, external_services="allowed")
    with pytest.raises(ValueError, match="no migration"):
        migrate_spec({"schema_version": "v999"})
    path = tmp_path / "spec.json"
    path.write_text('{"schema_version":"v999"}', encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported"):
        load_spec(path)


def test_create_reopen_and_no_overwrite(tmp_path: Path) -> None:
    spec = complete()
    folder = create_project(tmp_path, spec)
    stored = open_project(folder)
    assert stored == spec
    assert migrate_spec(stored.model_dump()) == spec
    assert stored.project_id == spec.project_id
    assert {p.name for p in folder.iterdir()} == {"metadata", "data", "outputs"}
    before = (folder / "metadata" / "project.json").read_bytes()
    with pytest.raises(FileExistsError):
        create_project(tmp_path, spec)
    assert (folder / "metadata" / "project.json").read_bytes() == before


def test_cli_creates_and_reopens_project(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    spec = complete()
    path = tmp_path / "draft.json"
    path.write_text(spec.model_dump_json(), encoding="utf-8")
    assert main(["--workspace", str(tmp_path), "project", "questions", str(path)]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert main(["--workspace", str(tmp_path), "project", "create", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["project_id"] == spec.project_id
    assert main(["--workspace", str(tmp_path), "project", "show", spec.project_id]) == 0
    assert json.loads(capsys.readouterr().out)["project_id"] == spec.project_id
    assert main(["--workspace", str(tmp_path), "project", "show", "../outside"]) == 1
