"""Bounded, review-only reconstruction for rectangular tables on adjacent pages."""

import hashlib
import importlib
import io
import itertools
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray


def _rules(mask: NDArray[np.bool_]) -> list[tuple[int, int]]:
    # Dense, right-aligned digits can have high ink coverage. Require a
    # continuous run across at least 30% of the image dimension.
    minimum = max(20, math.ceil(mask.shape[1] * 0.30))
    candidates = np.flatnonzero(mask.mean(axis=1) >= 0.30)
    indices = np.array([i for i in candidates if b"\x01" * minimum in mask[i].tobytes()])
    groups = np.split(indices, np.flatnonzero(np.diff(indices) > 1) + 1)
    if len(groups) < 3 or len(groups) > 101:
        raise ValueError("No unambiguous rectangular grid.")
    lines = [(int(g[0]), int(g[-1])) for g in groups]
    if any(end - start > 14 for start, end in lines) or any(
        b[0] - a[1] < 20 for a, b in itertools.pairwise(lines)
    ):
        raise ValueError("Grid lines are crowded or ambiguous.")
    return lines


def _suspect_cells(rows: list[list[str]]) -> list[dict[str, int]]:
    flags: list[dict[str, int]] = []
    for col, values in enumerate(zip(*rows, strict=True)):
        digits = [any(c.isdecimal() for c in text) for text in values]
        # A possible header in row zero is always retained verbatim.
        if sum(digits) >= 3 and sum(digits) >= 0.75 * (len(values) - 1):
            flags.extend({"row": r, "column": col} for r, ok in enumerate(digits) if r and not ok)
    return flags


def _restore(image: Any) -> tuple[Any, dict[str, Any]]:
    """Estimate small skew from ruling projections. Keep the source untouched."""
    pil = importlib.import_module("PIL.Image")
    gray = image.convert("L")
    counts = np.asarray(gray.histogram(), dtype=float)
    # Separate ink from paper by maximizing between-class variance (Otsu).
    weights = counts.cumsum()
    moments = (counts * np.arange(256)).cumsum()
    score = (moments[-1] * weights - moments * weights[-1]) ** 2 / np.maximum(
        weights * (weights[-1] - weights), 1
    )
    threshold = int(score.argmax())
    foreground = weights[threshold]
    if not 0.002 < foreground / weights[-1] < 0.55:
        raise ValueError("Insufficient scan contrast.")
    dark = moments[threshold] / foreground
    light = (moments[-1] - moments[threshold]) / (weights[-1] - foreground)
    if light - dark < 20:
        raise ValueError("Unusable scan contrast.")
    normalized = gray.point(
        [min(255, max(0, round(255 * (n - dark) / (light - dark)))) for n in range(256)]
    )
    preview = normalized.copy()
    preview.thumbnail((1200, 1200))

    def strength(angle: float) -> float:
        rotated = preview.rotate(angle, resample=pil.Resampling.BILINEAR, fillcolor=255)
        ink = 1 - np.asarray(rotated, dtype=float) / 255
        return float(np.mean(ink.mean(axis=0) ** 3) + np.mean(ink.mean(axis=1) ** 3))

    coarse = max((i / 4 for i in range(-24, 25)), key=strength)
    best: float = max((coarse + i / 50 for i in range(-12, 13)), key=strength)
    angle = round(best, 3)
    if abs(angle) > 5:
        raise ValueError("Skew exceeds five degrees.")
    if abs(angle) < 0.04:
        angle = 0.0
    # Expand rather than cropping page corners. Preserve the coordinate transform.
    radians = math.radians(abs(angle))
    w, h = normalized.size
    cos, sin = math.cos(radians), math.sin(radians)
    if (math.ceil(w * cos + h * sin) + 2) * (math.ceil(h * cos + w * sin) + 2) > 12000000:
        raise ValueError("Expanded scan exceeds pixel budget.")
    adjusted = normalized.rotate(angle, resample=pil.Resampling.BICUBIC, expand=True, fillcolor=255)
    return adjusted, {
        "ccw_degrees": angle,
        "input_pixels": [w, h],
        "output_pixels": list(adjusted.size),
        "ink_level": float(dark),
        "paper_level": float(light),
        "edges_in": "corrected_page_points",
    }


def _scan(image: Any, reader: Any) -> dict[str, Any]:
    mask = np.asarray(image.convert("L")) < 140
    horizontal, vertical = _rules(mask), _rules(mask.T)
    if len(vertical) > 33 or (len(horizontal) - 1) * (len(vertical) - 1) > 256:
        raise ValueError("Scanned table exceeds cell budget.")
    for pixels, lines, orthogonal in ((mask, horizontal, vertical), (mask.T, vertical, horizontal)):
        for start, end in lines:
            for (_, a), (b, _) in itertools.pairwise(orthogonal):
                if pixels[start : end + 1, a:b].any(axis=0).mean() < 0.98:
                    raise ValueError("Broken or merged grid.")
    xs = [(a + b) / 6 for a, b in vertical]
    ys = [(a + b) / 6 for a, b in horizontal]
    rows = []
    scores = []
    for (_, top), (bottom, _) in itertools.pairwise(horizontal):
        row = []
        confidence = []
        for (_, left), (right, _) in itertools.pairwise(vertical):
            region = image.crop((left + 2, top + 2, right - 1, bottom - 1))
            reader.SetImage(region)
            text = reader.GetUTF8Text().strip()
            if not text or len(text) > 2000:
                raise ValueError("Unresolved OCR cell.")
            row.append(text)
            confidence.append(reader.MeanTextConf())
        rows.append(row)
        scores.append(confidence)
    return {
        "rows": rows,
        "x_edges": xs,
        "y_edges": ys,
        "confidence": scores,
        "suspect_cells": _suspect_cells(rows),
    }


def _digital(grid: Any) -> dict[str, Any]:
    if len(grid.rows) > 500 or len(grid.columns) > 32:
        raise ValueError("Oversized grid.")
    return {
        "rows": grid.extract(),
        "x_edges": [col.bbox[0] for col in grid.columns] + [grid.bbox[2]],
        "y_edges": [row.bbox[1] for row in grid.rows] + [grid.bbox[3]],
    }


def _signature(row: list[str]) -> list[str]:
    return ["digit" if any(c.isdigit() for c in text) else "text" for text in row]


def _join(pages: list[dict[str, Any]], headerless: bool) -> list[dict[str, int]]:
    first = pages[0]
    sources: list[dict[str, int]] = []
    previous = None
    for page in pages:
        rows = page["rows"]
        xs = page["x_edges"]
        if (
            len(rows) < 2
            or len(xs) < 3
            or any(
                len(row) != len(xs) - 1
                or any(not cell or not cell.strip() or "\ufffd" in cell for cell in row)
                for row in rows
            )
        ):
            raise ValueError("Incomplete grid.")
        if len(xs) != len(first["x_edges"]) or any(
            abs(a - b) > 2 for a, b in zip(xs, first["x_edges"], strict=True)
        ):
            raise ValueError("Column geometry changed.")
        repeat = rows[0] == first["rows"][0]
        if not repeat and (
            not headerless
            or previous is None
            or page["y_edges"][0] > page["height"] * 0.12
            or previous["y_edges"][-1] < previous["height"] * 0.88
            or _signature(rows[0]) != _signature(previous["rows"][-1])
            or "digit" not in _signature(rows[0])
        ):
            raise ValueError("Unconfirmed page continuation.")
        page["repeated_header"] = repeat and previous is not None
        if len(pages) == 1:
            repeat = False
        sources.extend(
            {"page": page["page"], "block": page["block"], "row": r}
            for r in range(int(repeat), len(rows))
        )
        previous = page
    return sources


def _repeated_layout(pages: list[dict[str, Any]]) -> list[list[dict[str, Any]]] | None:
    """Track stacked grids only if each page repeats the same distinct headers."""
    sheets = [list(blocks) for _, blocks in itertools.groupby(pages, key=lambda b: b["page"])]
    if len(sheets) < 2 or len(sheets[0]) < 2 or any(len(s) != len(sheets[0]) for s in sheets):
        return None
    headers = [tuple(block["rows"][0]) for block in sheets[0]]
    if len(set(headers)) != len(headers):
        return None
    tracks: list[list[dict[str, Any]]] = [[] for _ in headers]
    for sheet in sheets:
        mapping = {tuple(block["rows"][0]): block for block in sheet}
        if set(mapping) != set(headers):
            return None
        for track, header in zip(tracks, headers, strict=True):
            track.append(mapping[header])
    return tracks


def reconstruct(
    raw: bytes,
    first: int,
    last: int,
    model: Path | None,
    headerless: bool,
    restore: bool = False,
    verify_warn: bool = False,
) -> dict[str, Any]:
    from geoproduct.pdf_review import MAX_BYTES, MAX_PIXELS

    if (
        not raw.startswith(b"%PDF-")
        or len(raw) > MAX_BYTES
        or not 1 <= first <= last <= 500
        or last - first >= 20
    ):
        raise ValueError("Select up to 20 consecutive pages.")
    if restore and model is None:
        raise ValueError("Restore requires a scan.")
    pages: list[dict[str, Any]] = []
    result: dict[str, Any] = {
        "schema": "pdf-tables/v1",
        "page": first,
        "through": last,
        "pdf_sha256": hashlib.sha256(raw).hexdigest(),
        "status": "needs_review",
        "allow_headerless": headerless,
        "blocks": pages,
    }
    if model is None:
        plumber = importlib.import_module("pdfplumber")
        result["engine"] = "pdfplumber " + plumber.__version__
        with plumber.open(io.BytesIO(raw), pages=list(range(first, last + 1))) as pdf:
            if pdf.doc.encryption or len(pdf.pages) != last - first + 1:
                raise ValueError("Encrypted or missing page.")
            for page in pdf.pages:
                if len(page.edges) > 2000 or len(page.chars) > 100000:
                    raise ValueError("Page exceeds table budget.")
                tables = sorted(page.find_tables(), key=lambda grid: grid.bbox[1])
                if not 1 <= len(tables) <= 20 or any(
                    a.bbox[3] >= b.bbox[1] for a, b in itertools.pairwise(tables)
                ):
                    raise ValueError("Expected non-overlapping stacked tables.")
                for grid in tables:
                    pages.append(dict(_digital(grid), page=page.page_number, height=page.height))
                page.close()
    else:
        file = model / "eng.traineddata"
        if not file.is_file() or file.is_symlink() or file.stat().st_size > 64 * 1024**2:
            raise ValueError("Expected trusted English model.")
        renderer = importlib.import_module("pypdfium2")
        ocr = importlib.import_module("tesserocr")
        result.update(
            engine=ocr.tesseract_version().splitlines()[0],
            dpi=216,
            model_sha256=hashlib.sha256(file.read_bytes()).hexdigest(),
        )
        with (
            renderer.PdfDocument(raw) as doc,
            ocr.PyTessBaseAPI(path=str(model), lang="eng", psm=ocr.PSM.SINGLE_BLOCK) as reader,
        ):
            for number in range(first, last + 1):
                page = doc[number - 1]
                width, height = page.get_size()
                if (
                    not (0 < width <= 4000 and 0 < height <= 4000)
                    or math.ceil(width * 3) * math.ceil(height * 3) > MAX_PIXELS
                ):
                    raise ValueError("OCR pixel limit exceeded.")
                bitmap = page.render(scale=3)
                try:
                    image = bitmap.to_pil()
                    if restore:
                        image, transform = _restore(image)
                        block = _scan(image, reader)
                        block["transform"] = transform
                        height = image.height / 3
                    else:
                        block = _scan(image, reader)
                    pages.append(dict(block, page=number, height=height))
                finally:
                    bitmap.close()
                    page.close()
    groups: list[list[dict[str, Any]]] = []
    for index, block in enumerate(pages):
        block["block"] = index
        if not groups or groups[-1][-1]["page"] == block["page"]:
            groups.append([])
        groups[-1].append(block)
    tracks = _repeated_layout(pages)
    if tracks is not None:
        groups = tracks
    if any(
        len(group) > 1 and any(a["page"] + 1 != b["page"] for a, b in itertools.pairwise(group))
        for group in groups
    ):
        raise ValueError("Nonconsecutive pages.")
    result["tables"] = [
        {
            "header": group[0]["rows"][0] if len(group) > 1 else None,
            "header_block": group[0]["block"],
            "row_sources": _join(group, headerless),
        }
        for group in groups
    ]
    for table in result["tables"]:
        seen: set[tuple[str, ...]] = set()
        repeats = []
        for index, ref in enumerate(table["row_sources"]):
            row = pages[ref["block"]]["rows"][ref["row"]]
            key = tuple(" ".join(value.split()) for value in row)
            if key in seen:
                repeats.append(index)
            seen.add(key)
        table["repeat_candidates"] = repeats
    if verify_warn:
        from geoproduct.warn_review import reconcile

        result["warn_check"] = reconcile(result)
    if len(json.dumps(result, allow_nan=False)) > 1000000:
        raise ValueError("Table report exceeds output limit.")
    return result
