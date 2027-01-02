import json
from pathlib import Path

import pytest

from geoproduct.builder import Brief, build, digest, preview, replay
from geoproduct.cli import main
from geoproduct.project import open_project

EXAMPLE = Path(__file__).resolve().parents[3] / "examples" / "builder-brief.json"
GOAL = "Validate clinics bbox [72,18,73,20]"


def request():
    return Brief.model_validate(dict(json.loads(EXAMPLE.read_bytes()), goal=GOAL))


def test_preview():
    p = preview(Brief(goal="I need clinics and schools"))
    assert p.approval is None
    assert any("layer" in q for q in p.questions)
    assert not p.network
    assert p.service_cost == 0
    b = request()
    p = preview(b)
    assert not p.questions
    assert p.layer == "clinics"
    assert p.approval == preview(b).approval


def test_permissions_and_approval(tmp_path):
    b = request()
    approved = preview(b).approval
    b.goal += " today"
    with pytest.raises(ValueError, match="approve"):
        build(tmp_path, b, approved)
    b.terms.redistribution = "unknown"
    assert preview(b).approval is None
    assert not list(tmp_path.iterdir())


def test_replay(tmp_path):
    b = request()
    result = build(tmp_path, b, preview(b).approval)
    folder = tmp_path / "projects" / result.project_id
    assert open_project(folder).offline
    assert digest((folder / "outputs/data.geojson").read_bytes()) == result.checksum
    raw = (folder / "outputs/replay.json").read_bytes()
    with pytest.raises(ValueError, match="digest"):
        replay(tmp_path, raw + b" ", result.package_sha256)
    other = replay(tmp_path / "other", raw, result.package_sha256)
    assert other.checksum == result.checksum
    assert other.project_id != result.project_id
    data = json.loads(raw)
    data["snapshot"] = "a" * 64
    bad = json.dumps(data).encode()
    with pytest.raises(ValueError, match="evidence"):
        replay(tmp_path, bad, digest(bad))


def test_cancel_invalid(tmp_path):
    b = request()
    with pytest.raises(ValueError, match="Cancelled"):
        build(tmp_path, b, preview(b).approval, cancelled=lambda: True)
    b.geojson["features"][0]["geometry"]["coordinates"] = [181, 44]
    with pytest.raises(ValueError, match=r".+"):
        build(tmp_path, b, preview(b).approval)
    assert not list(tmp_path.rglob("replay.json"))


def test_cli(tmp_path, capsys):
    args = ["--workspace", str(tmp_path), "project", "build", GOAL, "--brief", str(EXAMPLE)]
    assert main(args) == 0
    plan = json.loads(capsys.readouterr().out)
    assert main([*args, "--approve", plan["approval"]]) == 0
    receipt = json.loads(capsys.readouterr().out)
    package = tmp_path / "projects" / receipt["project_id"] / "outputs/replay.json"
    assert (
        main(
            [
                "--workspace",
                str(tmp_path),
                "project",
                "replay",
                str(package),
                "--sha256",
                receipt["package_sha256"],
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["checksum"] == receipt["checksum"]


def test_conflicting_extent():
    b = request()
    b.goal += " bbox [0,0,1,1]"
    assert preview(b).approval is None


def test_publication_failure(tmp_path, monkeypatch):
    from geoproduct.workspace import Workspace

    original = Workspace.publish_files

    def fail(journal, files, **kwargs):
        if any(p.name == "replay.json" for p in files):
            raise OSError("output unavailable")
        original(journal, files, **kwargs)

    monkeypatch.setattr(Workspace, "publish_files", staticmethod(fail))
    b = request()
    with pytest.raises(OSError, match="output unavailable"):
        build(tmp_path, b, preview(b).approval)
    assert not list(tmp_path.rglob("outputs/data.geojson"))


def test_nearby(tmp_path):
    b = request()
    b.goal = "Find clinics within 2 km bbox [72,18,73,20]"
    assert preview(b).approval is None
    b.center = (72.83, 18.95)
    features = b.geojson["features"]
    features.append(
        dict(features[0], id="far", geometry={"type": "Point", "coordinates": [72.9, 19]})
    )
    plan = preview(b)
    assert plan.radius_m == 2000
    result = build(tmp_path, b, plan.approval)
    out = tmp_path / "projects" / result.project_id / "outputs"
    assert [row["id"] for row in json.loads((out / "data.geojson").read_bytes())["features"]] == [
        "example-1"
    ]
    package = (out / "replay.json").read_bytes()
    assert replay(tmp_path, package, result.package_sha256).checksum == result.checksum
    b.radius_m = 3
    assert preview(b).approval is None
