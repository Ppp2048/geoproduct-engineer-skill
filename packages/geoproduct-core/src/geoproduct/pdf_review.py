"""Page-level review of trusted local PDFs. No automatic evidence promotion."""

import argparse
import hashlib
import importlib
import io
import itertools
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

MAX_BYTES = 8 * 1024**2
MAX_PIXELS = 12_000_000
MAX_TEXT = 100_000
OCR_LANGUAGES = (
    "eng",
    "hin",
    "hin+eng",
    "eng+hin",
    "mar",
    "ben",
    "tam",
    "tel",
    "kan",
    "mal",
    "guj",
    "pan",
    "ori",
    "urd",
    "asm",
)


def _selected_grid(
    sheet: Any, box: list[float], columns: list[float], rows: list[float]
) -> dict[str, Any]:
    """Only explicit review mode can represent spanning cells."""
    if (
        len(box) != 4
        or len(columns) > 31
        or len(rows) > 499
        or any(type(n) not in (int, float) or not math.isfinite(n) for n in [*box, *columns, *rows])
    ):
        raise ValueError("Invalid grid bounds.")
    left, top, right, bottom = box
    settings: dict[str, Any] = {}
    for axis, edges in (
        ("vertical", [left, *columns, right]),
        ("horizontal", [top, *rows, bottom]),
    ):
        if any(b - a <= 3 for a, b in itertools.pairwise(edges)):
            raise ValueError("Guides must increase by more than three points.")
        settings[axis + "_strategy"] = "explicit" if len(edges) > 2 else "lines"
        settings["explicit_" + axis + "_lines"] = edges
    area = sheet.crop(tuple(box))
    for char in sheet.chars:
        if (
            char["x1"] <= left
            or char["x0"] >= right
            or char["bottom"] <= top
            or char["top"] >= bottom
            or not char["text"].strip()
        ):
            continue
        if char["x0"] < left or char["x1"] > right or char["top"] < top or char["bottom"] > bottom:
            raise ValueError("Table boundary crosses text.")
        if any(char["x0"] < x < char["x1"] for x in columns) or any(
            char["top"] < y < char["bottom"] for y in rows
        ):
            raise ValueError("Guide crosses text.")
    grids = area.find_tables(settings)
    if len(grids) != 1 or any(abs(a - b) > 2 for a, b in zip(grids[0].bbox, box, strict=True)):
        raise ValueError("Select exactly one complete grid.")
    grid = grids[0]
    xs = sorted({x for cell in grid.cells for x in (cell[0], cell[2])})
    ys = sorted({y for cell in grid.cells for y in (cell[1], cell[3])})
    if not (3 <= len(xs) <= 33 and 3 <= len(ys) <= 501):
        raise ValueError("Unsupported table dimensions.")
    values = grid.extract()
    if any("\ufffd" in (value or "") for row in values for value in row):
        raise ValueError("Undecodable table text.")
    if len(values) != len(ys) - 1 or any(len(row) != len(xs) - 1 for row in values):
        raise ValueError("Inconsistent table axes.")
    covered: set[tuple[int, int]] = set()
    spans = []
    for r, row in enumerate(grid.rows):
        for col, cell in enumerate(row.cells):
            if cell is None:
                if values[r][col] is not None:
                    raise ValueError("Unexpected text outside cell.")
                continue
            x0, y0, x1, y1 = cell
            if (x0, y0) != (xs[col], ys[r]) or not (values[r][col] or "").strip():
                raise ValueError("Empty or ambiguous cell.")
            height = ys.index(y1) - r
            width = xs.index(x1) - col
            for i in range(r, r + height):
                for j in range(col, col + width):
                    if (i, j) in covered:
                        raise ValueError("Overlapping cells.")
                    covered.add((i, j))
            if height > 1 or width > 1:
                spans.append({"row": r, "column": col, "rowspan": height, "colspan": width})
    if len(covered) != (len(xs) - 1) * (len(ys) - 1):
        raise ValueError("Table has a gap.")
    return {
        "bbox_points": list(grid.bbox),
        "rows": values,
        "spans": spans,
        "x_edges": xs,
        "y_edges": ys,
        "selection": {"box": box, "columns": columns, "rows": rows},
    }


def _review(
    raw: bytes,
    page: int,
    tessdata: Path | None,
    table_box: list[float] | None = None,
    columns: list[float] | None = None,
    rows_at: list[float] | None = None,
    language: str = "eng",
) -> dict[str, Any]:
    if not raw.startswith(b"%PDF-") or len(raw) > MAX_BYTES or not 1 <= page <= 500:
        raise ValueError("Expected a PDF up to 8 MiB and page 1 through 500.")
    plumber = importlib.import_module("pdfplumber")
    tables: list[dict[str, Any]] = []
    with plumber.open(io.BytesIO(raw), pages=[page]) as pdf:
        if pdf.doc.encryption or len(pdf.pages) != 1:
            raise ValueError("Encrypted PDF or missing page.")
        sheet = pdf.pages[0]
        if len(sheet.edges) > 2000 or len(sheet.chars) > MAX_TEXT:
            raise ValueError("Page exceeds review limits.")
        if table_box is None and (columns or rows_at):
            raise ValueError("Guides require a table box.")
        if table_box is not None:
            tables.append(_selected_grid(sheet, table_box, columns or [], rows_at or []))
        for grid in (
            []
            if table_box is not None
            else sheet.find_tables(
                {"vertical_strategy": "lines_strict", "horizontal_strategy": "lines_strict"}
            )
        ):
            rows = grid.extract()
            if len(tables) >= 20 or len(rows) > 500 or any(len(row) > 32 for row in rows):
                raise ValueError("Table exceeds review limits.")
            if (
                len(rows) < 2
                or len(rows[0]) < 2
                or any(
                    len(row) != len(rows[0]) or any(not cell or not cell.strip() for cell in row)
                    for row in rows
                )
            ):
                raise ValueError("Incomplete or ambiguous table. Review manually.")
            tables.append({"bbox_points": list(grid.bbox), "rows": rows})
    result: dict[str, Any] = {
        "schema": "pdf-review/v1",
        "status": "needs_review",
        "pdf_sha256": hashlib.sha256(raw).hexdigest(),
        "page": page,
        "pdfplumber": plumber.__version__,
        "ruled_tables": tables,
        "table_status": "candidates" if tables else "no_ruled_grid_detected",
    }
    if tessdata is not None:
        if language not in OCR_LANGUAGES:
            raise ValueError("Unsupported OCR language")
        hashes = {}
        for code in language.split("+"):
            model = tessdata / f"{code}.traineddata"
            if not model.is_file() or model.is_symlink() or model.stat().st_size > 64 * 1024**2:
                raise ValueError(f"Expected trusted {code}.traineddata.")
            hashes[code] = hashlib.sha256(model.read_bytes()).hexdigest()
        renderer = importlib.import_module("pypdfium2")
        ocr = importlib.import_module("tesserocr")
        with renderer.PdfDocument(raw) as doc:
            target = doc[page - 1]
            width, height = target.get_size()
            if (
                any(not math.isfinite(v) or v <= 0 or v > 4000 for v in (width, height))
                or math.ceil(width * 3) * math.ceil(height * 3) > MAX_PIXELS
            ):
                raise ValueError("Page exceeds OCR pixel budget.")
            bitmap = target.render(scale=3)
            with ocr.PyTessBaseAPI(path=str(tessdata), lang=language) as reader:
                reader.SetImage(bitmap.to_pil())
                text = reader.GetUTF8Text().strip()
                if not text or len(text) > MAX_TEXT:
                    raise ValueError("No usable OCR text within limits.")
                result["ocr"] = {
                    "text": text,
                    "language": language,
                    "mean_confidence": reader.MeanTextConf(),
                    "engine": ocr.tesseract_version().splitlines()[0],
                    "model_sha256": hashes[language.split("+")[0]],
                    "models": hashes,
                    "dpi": 216,
                }
    if len(json.dumps(result)) > 1_000_000:
        raise ValueError("Review exceeds output budget.")
    return result


def review(
    path: Path,
    page: int,
    tessdata: Path | None = None,
    *,
    table_box: list[float] | None = None,
    columns: list[float] | None = None,
    rows_at: list[float] | None = None,
    through: int | None = None,
    scan_grid: bool = False,
    allow_headerless: bool = False,
    restore_scan: bool = False,
    verify_warn: bool = False,
    language: str = "eng",
) -> dict[str, Any]:
    """Use a disposable parser process. Only pass trusted local inputs."""
    if (
        (table_box is not None and len(table_box) != 4)
        or len(columns or []) > 31
        or len(rows_at or []) > 499
    ):
        raise ValueError("Invalid grid bounds.")
    multi = through is not None or scan_grid
    if language not in OCR_LANGUAGES or (language != "eng" and (multi or tessdata is None)):
        raise ValueError("Regional OCR requires --tessdata and single page review")
    if restore_scan and not scan_grid:
        raise ValueError("--restore-scan requires --scan-grid.")
    if verify_warn and (through is None or scan_grid):
        raise ValueError("--verify-warn requires a digital page range.")
    if scan_grid and tessdata is None:
        raise ValueError("Scanned grids require --tessdata.")
    if allow_headerless and through is None:
        raise ValueError("Headerless continuation requires --through.")
    if multi and (table_box is not None or columns or rows_at or (tessdata and not scan_grid)):
        raise ValueError("Use automatic grids without manual guides and --scan-grid for OCR.")
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular PDF file.")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("PDF exceeds 8 MiB.")
    try:
        child = subprocess.run(
            [
                sys.executable,
                "-c",
                "from geoproduct.pdf_review import _worker; _worker()",
                str(page),
                str(tessdata.resolve(strict=True)) if tessdata else "",
                json.dumps([table_box, columns, rows_at, language], allow_nan=False),
                json.dumps([through, scan_grid, allow_headerless, restore_scan, verify_warn]),
            ],
            input=raw,
            stdout=subprocess.PIPE,
            timeout=45,
            check=True,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError("PDF review exceeded 45 seconds.") from error
    except subprocess.CalledProcessError as error:
        raise ValueError("PDF review failed. Check input, page and pdf-review extra.") from error
    data = json.loads(child.stdout)
    if (
        not isinstance(data, dict)
        or data.get("schema") != ("pdf-tables/v1" if multi else "pdf-review/v1")
        or (multi and data.get("through") != (page if through is None else through))
        or data.get("page") != page
        or data.get("pdf_sha256") != hashlib.sha256(raw).hexdigest()
        or data.get("status") != "needs_review"
    ):
        raise ValueError("Inconsistent PDF review.")
    return data


def _worker() -> None:
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        page = int(sys.argv[1])
        model = Path(sys.argv[2]) if sys.argv[2] else None
        through, scan, headerless, restore, verify_warn = json.loads(sys.argv[4])
        if through is not None or scan:
            from geoproduct.pdf_tables import reconstruct

            report = reconstruct(
                raw,
                page,
                page if through is None else through,
                model,
                headerless,
                restore,
                verify_warn,
            )
        else:
            report = _review(raw, page, model, *json.loads(sys.argv[3]))
    except ImportError:
        sys.exit("Install the pdf-review extra.")
    except Exception:
        sys.exit("Unsupported, ambiguous or oversized input, or missing OCR model.")
    print(json.dumps(report))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--language", choices=OCR_LANGUAGES, default="eng")
    parser.add_argument("--page", type=int, required=True)
    parser.add_argument(
        "--tessdata", type=Path, help="Trusted local language model directory to enable OCR"
    )
    parser.add_argument(
        "--table-box", nargs=4, type=float, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM")
    )
    parser.add_argument("--columns", nargs="+", type=float, help="Interior x boundaries in points")
    parser.add_argument("--rows", nargs="+", type=float, help="Interior y boundaries in points")
    parser.add_argument(
        "--through", type=int, help="Join aligned tables through this page (inclusive)"
    )
    parser.add_argument(
        "--scan-grid", action="store_true", help="Reconstruct a ruled scan using English OCR"
    )
    parser.add_argument(
        "--allow-headerless",
        action="store_true",
        help="Consider page-edge continuations without headers",
    )
    parser.add_argument(
        "--restore-scan", action="store_true", help="Normalize contrast and correct small rotations"
    )
    parser.add_argument(
        "--verify-warn",
        action="store_true",
        help="Compare California WARN notice and employee counts",
    )
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                review(
                    args.pdf,
                    args.page,
                    args.tessdata,
                    table_box=args.table_box,
                    columns=args.columns,
                    rows_at=args.rows,
                    through=args.through,
                    scan_grid=args.scan_grid,
                    allow_headerless=args.allow_headerless,
                    restore_scan=args.restore_scan,
                    verify_warn=args.verify_warn,
                    language=args.language,
                ),
                allow_nan=False,
            )
        )
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
