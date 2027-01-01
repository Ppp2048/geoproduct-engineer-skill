"""Page-level review of trusted local PDFs. No automatic evidence promotion."""

import argparse
import hashlib
import importlib
import io
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

MAX_BYTES = 8 * 1024**2
MAX_PIXELS = 12_000_000
MAX_TEXT = 100_000


def _review(raw: bytes, page: int, tessdata: Path | None) -> dict[str, Any]:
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
        for grid in sheet.find_tables(
            {"vertical_strategy": "lines_strict", "horizontal_strategy": "lines_strict"}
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
        model = tessdata / "eng.traineddata"
        if not model.is_file() or model.is_symlink() or model.stat().st_size > 64 * 1024**2:
            raise ValueError("Expected trusted eng.traineddata.")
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
            with ocr.PyTessBaseAPI(path=str(tessdata), lang="eng") as reader:
                reader.SetImage(bitmap.to_pil())
                text = reader.GetUTF8Text().strip()
                if not text or len(text) > MAX_TEXT:
                    raise ValueError("No usable OCR text within limits.")
                result["ocr"] = {
                    "text": text,
                    "mean_confidence": reader.MeanTextConf(),
                    "engine": ocr.tesseract_version().splitlines()[0],
                    "model_sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
                    "dpi": 216,
                }
    if len(json.dumps(result)) > 1_000_000:
        raise ValueError("Review exceeds output budget.")
    return result


def review(path: Path, page: int, tessdata: Path | None = None) -> dict[str, Any]:
    """Use a disposable parser process. Only pass trusted local inputs."""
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
        or data.get("schema") != "pdf-review/v1"
        or data.get("page") != page
        or data.get("pdf_sha256") != hashlib.sha256(raw).hexdigest()
        or data.get("status") != "needs_review"
    ):
        raise ValueError("Inconsistent PDF review.")
    return data


def _worker() -> None:
    try:
        report = _review(
            sys.stdin.buffer.read(MAX_BYTES + 1),
            int(sys.argv[1]),
            Path(sys.argv[2]) if sys.argv[2] else None,
        )
    except ImportError:
        sys.exit("Install the pdf-review extra.")
    except Exception:
        sys.exit("Unsupported, ambiguous or oversized input, or missing OCR model.")
    print(json.dumps(report))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--page", type=int, required=True)
    parser.add_argument(
        "--tessdata", type=Path, help="Trusted English model directory to enable OCR"
    )
    args = parser.parse_args()
    try:
        print(json.dumps(review(args.pdf, args.page, args.tessdata), allow_nan=False))
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
