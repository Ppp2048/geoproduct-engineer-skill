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


def test_cross_page_dispatch_and_mismatch(tmp_path: Path):
    pytest.importorskip("pdfplumber")
    pdf = pytest.importorskip("pypdf")
    path = tmp_path / "multi.pdf"

    def save(second):
        writer = pdf.PdfWriter()
        for data in [grid(), second]:
            writer.add_page(pdf.PdfReader(io.BytesIO(data)).pages[0])
        with path.open("wb") as stream:
            writer.write(stream)

    save(grid())
    report = review(path, 1, through=2)
    assert report["schema"] == "pdf-tables/v1"
    assert report["pdf_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert report["blocks"][1]["repeated_header"]
    assert report["tables"][0]["row_sources"] == [
        {"page": 1, "row": 1, "block": 0},
        {"page": 2, "row": 1, "block": 1},
    ]
    assert report["tables"][0]["repeat_candidates"] == [1]
    save(grid().replace(b"(Beds)", b"(Size)"))
    with pytest.raises(ValueError, match="review failed"):
        review(path, 1, through=2)


def test_headerless_requires_explicit_boundary_and_schema():
    from geoproduct.pdf_tables import _join

    first = dict(
        rows=[["Site", "Beds"], ["North", "12"]],
        x_edges=[0, 50, 100],
        y_edges=[20, 60, 99],
        page=1,
        block=0,
        height=100,
    )
    last = dict(first, rows=[["East", "11"], ["West", "15"]], page=2, block=1, y_edges=[3, 50, 99])
    assert len(_join([first, last], True)) == 3
    for block, allowed in [
        (last, False),
        (dict(last, y_edges=[30, 60, 99]), True),
        (dict(last, rows=[["A", "B"], ["C", "D"]]), True),
    ]:
        with pytest.raises(ValueError, match="continuation"):
            _join([first, block], allowed)
    with pytest.raises(ValueError, match="Column"):
        _join([first, dict(last, x_edges=[0, 70, 100])], True)


@pytest.mark.skipif(
    not os.getenv("GEOPRODUCT_TESSDATA"), reason="requires reviewed English OCR model"
)
def test_two_page_scanned_grids(tmp_path: Path):
    from PIL import Image, ImageDraw, ImageFont

    pages = []
    for label in ("North", "South"):
        page = Image.new("RGB", (1150, 650), "white")
        draw = ImageDraw.Draw(page)
        for x in [50, 575, 1100]:
            draw.line((x, 50, x, 600), fill="black", width=5)
        for y in [50, 325, 600]:
            draw.line((50, y, 1100, y), fill="black", width=5)
        for x, y, text in [
            (120, 130, "Site"),
            (640, 130, "Region"),
            (120, 400, label),
            (640, 400, "Central"),
        ]:
            draw.text((x, y), text, font=ImageFont.load_default(size=74), fill="black")
        pages.append(page)
    path = tmp_path / "scans.pdf"
    pages[0].save(path, resolution=216, save_all=True, append_images=pages[1:])
    report = review(path, 1, Path(os.environ["GEOPRODUCT_TESSDATA"]), scan_grid=True, through=2)
    assert report["tables"][0]["header"] == ["Site", "Region"]
    assert [b["rows"][1] for b in report["blocks"]] == [["North", "Central"], ["South", "Central"]]
    assert len(report["tables"][0]["row_sources"]) == 2
    assert report["status"] == "needs_review"
    assert len(report["blocks"][0]["confidence"]) == 2


def test_reject_broken_scan_and_flag_digit_mismatch():
    import numpy as np

    from geoproduct.pdf_tables import _rules, _scan, _suspect_cells

    assert _suspect_cells([["Count"], ["4"], ["v"], ["2"], ["5"]]) == [{"row": 2, "column": 0}]
    with pytest.raises(ValueError, match="grid"):
        _rules(np.zeros((100, 100), dtype=bool))
    image = pytest.importorskip("PIL.Image")
    pixels = np.full((160, 160), 255, dtype=np.uint8)
    pixels[[10, 80, 150], :] = 0
    pixels[:, [10, 80, 150]] = 0
    pixels[12:75, 80] = 255
    with pytest.raises(ValueError, match="Broken"):
        _scan(image.fromarray(pixels), None)


def test_page_range_limits(tmp_path: Path):
    from geoproduct.pdf_tables import reconstruct

    for first, last in [(0, 2), (2, 1), (1, 21), (499, 501)]:
        with pytest.raises(ValueError, match="20 consecutive"):
            reconstruct(b"%PDF-", first, last, None, False)
    with pytest.raises(ValueError, match="tessdata"):
        review(tmp_path / "doc.pdf", 1, scan_grid=True)
    with pytest.raises(ValueError, match="manual"):
        review(tmp_path / "doc.pdf", 1, through=3, columns=[90])


def test_restore_requires_explicit_scan(tmp_path: Path):
    with pytest.raises(ValueError, match="scan-grid"):
        review(tmp_path / "scan.pdf", 1, restore_scan=True)
    with pytest.raises(ValueError, match="digital"):
        review(tmp_path / "scan.pdf", 1, verify_warn=True)


def test_low_contrast_and_excess_rotation_refused():
    image = pytest.importorskip("PIL.Image")
    draw = pytest.importorskip("PIL.ImageDraw")
    from geoproduct.pdf_tables import _restore

    page = image.new("L", (640, 360), 240)
    with pytest.raises(ValueError, match="contrast"):
        _restore(page)
    pen = draw.Draw(page)
    for y in (50, 150, 250):
        pen.line((30, y, 610, y), fill=20, width=4)
    with pytest.raises(ValueError, match="Skew"):
        _restore(page.rotate(6, expand=True, fillcolor=255))


@pytest.mark.skipif(
    not os.getenv("GEOPRODUCT_TESSDATA"), reason="requires reviewed English OCR model"
)
@pytest.mark.parametrize("angle", [-2.4, 3.0])
def test_faded_rotated_grid(tmp_path: Path, angle: float):
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    image = Image.new("L", (1150, 650), 235)
    draw = ImageDraw.Draw(image)
    for x in (50, 575, 1100):
        draw.line((x, 50, x, 600), fill=150, width=5)
    for y in (50, 325, 600):
        draw.line((50, y, 1100, y), fill=150, width=5)
    for x, y, text in [
        (120, 130, "Site"),
        (640, 130, "Region"),
        (120, 400, "North"),
        (640, 400, "Central"),
    ]:
        draw.text((x, y), text, font=ImageFont.load_default(size=74), fill=150)
    path = tmp_path / "degraded.pdf"
    image.rotate(angle, expand=True, fillcolor=235, resample=Image.Resampling.BICUBIC).filter(
        ImageFilter.GaussianBlur(0.75)
    ).save(path, resolution=216)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    result = review(
        path, 1, Path(os.environ["GEOPRODUCT_TESSDATA"]), scan_grid=True, restore_scan=True
    )
    block = result["blocks"][0]
    assert block["transform"]["ccw_degrees"] == pytest.approx(-angle, abs=0.12)
    assert block["rows"] == [["Site", "Region"], ["North", "Central"]]
    assert result["pdf_sha256"] == digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert result["status"] == "needs_review"
