"""Optional PDF text evidence. Parse only in the fetch worker or trusted offline tests."""

import hashlib
import importlib
import io
import re
from typing import Literal

from pydantic import Field

from geoproduct.errors import GeoProductError
from geoproduct.schemas import Contract, ErrorCode
from geoproduct.schemas._base import Sha256, ShortText

MAX_PAGES = 500
MAX_TEXT = 2_000_000
MAX_ROWS = 5000


class TableCandidate(Contract):
    """Consecutive rows with matching column counts. Never treat as verified records."""

    page: int = Field(ge=1, le=MAX_PAGES)
    rows: list[list[str]] = Field(min_length=2, max_length=MAX_ROWS)


class PdfInfo(Contract):
    extractor: Literal["pypdf"] = "pypdf"
    version: ShortText
    pages: int = Field(ge=1, le=MAX_PAGES)
    text_sha256: Sha256
    reason: Literal["no_extractable_text"] | None = None
    tables: list[TableCandidate] = Field(max_length=MAX_ROWS // 2)

    def check(self, text: str | None) -> None:
        if hashlib.sha256((text or "").encode()).hexdigest() != self.text_sha256:
            raise ValueError("PDF text digest mismatch")
        if (text is None) != (self.reason is not None):
            raise ValueError("inconsistent PDF extraction status")
        if text is not None and (
            not text.strip() or len(text) > MAX_TEXT or text.count("\f") + 1 != self.pages
        ):
            raise ValueError("inconsistent PDF pages")
        if any(t.page > self.pages or text is None for t in self.tables):
            raise ValueError("inconsistent PDF table")


def _tables(text: str, page: int) -> list[TableCandidate]:
    tables = []
    rows: list[list[str]] = []
    for line in [*text.splitlines(), ""]:
        cells = re.split(r" {2,}|\t+|\s*\|\s*", line.strip())
        if rows and len(cells) != len(rows[0]):
            if len(rows) > 1:
                tables.append(TableCandidate(page=page, rows=rows))
            rows = []
        if 2 <= len(cells) <= 32:
            rows.append(cells)
            if len(rows) > MAX_ROWS:
                raise GeoProductError(ErrorCode.too_large, "PDF table exceeds the row limit.")
    return tables


def extract_pdf(body: bytes) -> tuple[str | None, PdfInfo]:
    try:
        library = importlib.import_module("pypdf")
    except ImportError:
        raise GeoProductError(
            ErrorCode.provider_unavailable,
            "PDF extraction requires the pdf extra.",
            hint="Run uv sync --locked --all-packages --extra pdf and restart.",
        ) from None
    try:
        reader = library.PdfReader(io.BytesIO(body), strict=True)
        if reader.is_encrypted:
            raise GeoProductError(ErrorCode.invalid_input, "Encrypted PDFs are unsupported.")
        count = len(reader.pages)
        if count > MAX_PAGES:
            raise GeoProductError(ErrorCode.too_large, "PDF exceeds 500 pages.")
        if not count:
            raise ValueError("empty PDF")
        pages = []
        tables = []
        size = count - 1
        for number, page in enumerate(reader.pages, 1):
            # Embedded form feeds cannot introduce a spurious page boundary.
            value = page.extract_text().replace("\f", " ").strip()
            size += len(value)
            if size > MAX_TEXT:
                raise GeoProductError(ErrorCode.too_large, "PDF extracted text exceeds the limit.")
            pages.append(value)
            tables.extend(_tables(value, number))
            if sum(len(table.rows) for table in tables) > MAX_ROWS:
                raise GeoProductError(ErrorCode.too_large, "PDF tables exceed the row limit.")
        text = "\f".join(pages) if any(pages) else None
        return text, PdfInfo(
            version=library.__version__,
            pages=count,
            tables=tables,
            reason=None if text else "no_extractable_text",
            text_sha256=hashlib.sha256((text or "").encode()).hexdigest(),
        )
    except GeoProductError:
        raise
    except Exception:
        raise GeoProductError(ErrorCode.invalid_input, "Malformed or unsupported PDF.") from None
