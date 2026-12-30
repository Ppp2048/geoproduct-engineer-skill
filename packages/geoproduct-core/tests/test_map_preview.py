"""Review outputs use real packaged assets and the ordinary publisher."""

import base64
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from threading import Event
from typing import Any

import pytest
from pydantic import ValidationError

from geoproduct.engine import RecordSet, StandaloneContext
from geoproduct.engine.data import FileSet
from geoproduct.errors import GeoProductError
from geoproduct.routing import route
from geoproduct.schemas import ErrorCode, Evidence, Record, Source, SourceType
from geoproduct.stages import builtin_registry
from geoproduct.stages.preview import Preview
from geoproduct.workspace import Workspace

STAGE = next(s for s in builtin_registry() if s.name == "export.map_preview")
ATTACK = '</script><script>alert("unsafe")</script><img src=x onerror=alert(1)>'


def records() -> RecordSet:
    return RecordSet(
        records=[
            Record.model_validate(
                dict(
                    id="one",
                    name=ATTACK,
                    geometry={"type": "Point", "coordinates": [1, 2]},
                    location={"basis": "estimate", "evidence_ids": ["ev"]},
                    confidence={"level": "medium", "reasons": ["test"]},
                    building_match={
                        "status": "none",
                        "method": "fixture",
                        "reasons": ["not known"],
                    },
                )
            ),
            Record(id="two", name="No location"),
        ],
        sources=[
            Source(
                id="s",
                title="Credit",
                type=SourceType.other,
                licence="ODbL-1.0",
                url_or_ref="fixture",
                attribution=ATTACK,
            )
        ],
        evidence=[
            Evidence(id="ev", source_id="s", supports=["geometry"], excerpt=ATTACK),
            Evidence(id="unused", source_id="s", supports=["name"], excerpt="NOT-IN-PREVIEW"),
        ],
    )


def render(tmp: Path, layer: RecordSet | None = None, **options: Any) -> str:
    ctx = StandaloneContext(Workspace(tmp), tmp / "output", stage_id="review")
    result = STAGE(ctx, layer or records(), Preview.model_validate(options))
    assert isinstance(result.data, FileSet)
    [ref] = result.data.files
    assert ref.format == "html"
    content = (ctx.output_dir / ref.path).read_bytes()
    assert hashlib.sha256(content).hexdigest() == ref.sha256
    return content.decode()


def payload(page: str) -> Any:
    return json.loads(
        page.split('<script id="dataset" type="application/json">')[1].split("</script>")[0]
    )


def test_inert_credits_styles_and_hashes(tmp_path: Path) -> None:
    page = render(tmp_path, title=ATTACK, color_by="match")
    assert page == render(tmp_path, title=ATTACK, color_by="match")
    assert ATTACK not in page
    assert "NOT-IN-PREVIEW" not in page
    assert "connect-src 'none'" in page
    assert "<script src" not in page
    assert "MapLibre GL JS" in page
    assert "MapLibre contributors" in page
    scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
    assert len(scripts) == 2
    for code in scripts:
        assert "sha256-" + base64.b64encode(hashlib.sha256(code.encode()).digest()).decode() in page
    data = payload(page)
    one, two = data["rows"]
    assert data["color"] == "match"
    assert one["confidence"] == "medium"
    assert one["match"] == "none"
    assert one["basis"] == "estimate"
    assert one["refs"] == ["ev"]
    assert two["geometry"] is None
    assert two["match"] == "unchecked"
    assert data["sources"][0]["attribution"] == ATTACK
    assert data["sources"][0]["licence"] == "ODbL-1.0"
    assert data["evidence"][0]["excerpt"] == ATTACK
    assert data["tiles"] is None


def test_tiles_require_both_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    url = "https://tiles.invalid/set/{z}/{x}/{y}.png"
    monkeypatch.setenv("GEOPRODUCT_PREVIEW_TILES", url)
    monkeypatch.delenv("GEOPRODUCT_PREVIEW_ATTRIBUTION", raising=False)
    with pytest.raises(GeoProductError):
        render(tmp_path, basemap=True)
    monkeypatch.setenv("GEOPRODUCT_PREVIEW_ATTRIBUTION", ATTACK)
    assert url not in render(tmp_path)
    page = render(tmp_path, basemap=True)
    assert payload(page)["tiles"] == {"url": url, "credit": ATTACK}
    assert "connect-src https://tiles.invalid;" in page
    assert ATTACK not in page
    for unsafe in [
        url + "?key=x",
        url.replace("set", ".."),
        "file:///tmp",
        url.replace("https://", "https://user@"),
    ]:
        monkeypatch.setenv("GEOPRODUCT_PREVIEW_TILES", unsafe)
        with pytest.raises(GeoProductError):
            render(tmp_path, basemap=True)
    with pytest.raises(ValidationError):
        Preview.model_validate({"url": url})


@pytest.mark.parametrize(
    "geometry",
    [
        {"type": "Point", "coordinates": [181, 0]},
        {"type": "Point", "coordinates": [0, 86]},
        {"type": "LineString", "coordinates": [[179, 0], [-179, 0]]},
        {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]},
    ],
)
def test_refuse_invalid_or_lossy_geometry(tmp_path: Path, geometry: dict[str, Any]) -> None:
    layer = RecordSet(records=[Record.model_validate({"id": "bad", "geometry": geometry})])
    with pytest.raises(GeoProductError) as err:
        render(tmp_path, layer)
    assert err.value.code == ErrorCode.invalid_input
    assert not list(tmp_path.rglob("*.html"))


def test_copy_nonoverwrite_and_cancel(tmp_path: Path) -> None:
    folder = tmp_path / "copy"
    folder.mkdir()
    path = folder / "review.html"
    path.write_bytes(b"original")
    with pytest.raises(GeoProductError) as err:
        render(tmp_path, copy_to=str(folder))
    assert err.value.code == ErrorCode.confirmation_required
    assert path.read_bytes() == b"original"
    stop = Event()
    stop.set()
    ctx = StandaloneContext(Workspace(tmp_path), tmp_path / "output", cancel=stop)
    with pytest.raises(GeoProductError, match="cancel"):
        STAGE(ctx, records(), Preview())
    assert path.read_bytes() == b"original"


def test_demo_and_plan(tmp_path: Path) -> None:
    plan = route("Create an interactive map", {}, set(), cli=True, server=False)
    assert plan["intent"] == "preview"
    assert plan["providers"] == []
    root = Path(__file__).resolve().parents[3]
    file = tmp_path / "sample.html"
    cmd = [sys.executable, str(root / "tools/start.py"), "demo", "--map-preview", str(file)]
    proc = subprocess.run(cmd, cwd=root, text=True, capture_output=True, timeout=90)
    assert proc.returncode == 0, proc.stderr
    assert (
        len(payload(file.read_text(encoding="utf8"))["rows"]) == json.loads(proc.stdout)["features"]
    )
    file.write_bytes(b"user")
    assert subprocess.run(cmd, cwd=root, timeout=90).returncode != 0
    assert file.read_bytes() == b"user"
