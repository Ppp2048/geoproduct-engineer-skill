"""Synthetic page geometry and reviewed local OCR. No network access."""

import hashlib
import io
import os
import subprocess
from pathlib import Path

import pytest

from geoproduct.pdf_review import MAX_BYTES, _review, review


def grid(*, incomplete: bool = False, layout: str = "closed") -> bytes:
    pdf = pytest.importorskip("pypdf")
    g = pdf.generic
    writer = pdf.PdfWriter()
    sheet = writer.add_blank_page(width=300, height=200)
    font = g.DictionaryObject(
        {
            g.NameObject("/Type"): g.NameObject("/Font"),
            g.NameObject("/Subtype"): g.NameObject("/Type1"),
            g.NameObject("/BaseFont"): g.NameObject("/Helvetica"),
        }
    )
    sheet[g.NameObject("/Resources")] = g.DictionaryObject(
        {g.NameObject("/Font"): g.DictionaryObject({g.NameObject("/F1"): font})}
    )
    stream = g.DecodedStreamObject()
    lines = [f"{x} 30 m {x} 150 l S" for x in (30, 150, 270)]
    lines.extend(f"30 {y} m 270 {y} l S" for y in (30, 90, 150))
    if layout == "merged":
        lines[1] = "150 30 m 150 90 l S"
    if layout == "borderless":
        lines = []
    for x, y, text in [(40, 115, "Site"), (160, 115, "Beds"), (40, 55, "North"), (160, 55, "12")]:
        if not (incomplete and text == "12"):
            lines.append(f"BT /F1 14 Tf {x} {y} Td ({text}) Tj ET")
    stream.set_data("\n".join(lines).encode())
    sheet[g.NameObject("/Contents")] = writer._add_object(stream)
    raw = io.BytesIO()
    writer.write(raw)
    return raw.getvalue()


def test_real_grid_worker(tmp_path: Path) -> None:
    pytest.importorskip("pdfplumber")
    path = tmp_path / "grid.pdf"
    path.write_bytes(grid())
    result = review(path, 1)
    assert result["status"] == "needs_review"
    assert result["pdf_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert result["page"] == 1
    assert result["ruled_tables"] == [
        {"bbox_points": [30, 50, 270, 170], "rows": [["Site", "Beds"], ["North", "12"]]}
    ]
    assert "ocr" not in result
    with pytest.raises(ValueError, match="ambiguous"):
        _review(grid(incomplete=True), 1, None)
    with pytest.raises(ValueError, match="missing page"):
        _review(grid(), 2, None)
    with pytest.raises(ValueError, match=r"eng\.traineddata"):
        _review(grid(), 1, tmp_path)


def test_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "doc.pdf"
    path.write_bytes(b"x" * (MAX_BYTES + 1))
    with pytest.raises(ValueError, match="8 MiB"):
        review(path, 1)
    path.write_bytes(b"%PDF-")

    def timeout(*args: object, **kwargs: object) -> None:
        assert kwargs["timeout"] == 45
        raise subprocess.TimeoutExpired("review", 45)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(ValueError, match="45 seconds"):
        review(path, 1)


@pytest.mark.skipif(
    not os.getenv("GEOPRODUCT_TESSDATA"), reason="requires reviewed English OCR model"
)
def test_image_only_ocr(tmp_path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1200, 480), "white")
    draw = ImageDraw.Draw(image)
    draw.text((80, 120), "North Clinic 1972", fill="black", font=ImageFont.load_default(size=84))
    path = tmp_path / "scan.pdf"
    image.save(path, resolution=216)
    result = review(path, 1, Path(os.environ["GEOPRODUCT_TESSDATA"]))
    assert result["ocr"]["text"] == "North Clinic 1972"
    assert len(result["ocr"]["model_sha256"]) == 64
    assert result["table_status"] == "no_ruled_grid_detected"
    assert result["ruled_tables"] == []
    assert result["status"] == "needs_review"


def test_selected_merged_and_borderless_grids(tmp_path: Path) -> None:
    pytest.importorskip("pdfplumber")
    box = [30, 50, 270, 170]
    path = tmp_path / "merged.pdf"
    path.write_bytes(grid(layout="merged"))
    result = review(path, 1, table_box=box)
    table = result["ruled_tables"][0]
    assert table["rows"] == [["Site Beds", None], ["North", "12"]]
    assert table["spans"] == [{"row": 0, "column": 0, "rowspan": 1, "colspan": 2}]
    assert result["status"] == "needs_review"
    path.write_bytes(grid(layout="borderless"))
    assert review(path, 1)["ruled_tables"] == []
    guided = review(path, 1, table_box=box, columns=[150], rows_at=[110])
    table = guided["ruled_tables"][0]
    assert table["rows"] == [["Site", "Beds"], ["North", "12"]]
    assert table["spans"] == []
    assert table["selection"] == {"box": box, "columns": [150], "rows": [110]}
    with pytest.raises(ValueError, match="ambiguous"):
        _review(grid(incomplete=True), 1, None, box)
    with pytest.raises(ValueError, match="increase"):
        _review(grid(), 1, None, box, [150, 140])
    with pytest.raises(ValueError, match="bounds"):
        _review(grid(), 1, None, [30, 50, float("nan"), 170])
    with pytest.raises(ValueError, match="require"):
        _review(grid(), 1, None, None, [150])

    with pytest.raises(ValueError, match="crosses text"):
        _review(grid(), 1, None, box, [44])
    with pytest.raises(ValueError, match="boundary"):
        _review(grid(), 1, None, [44, 50, 270, 170])
