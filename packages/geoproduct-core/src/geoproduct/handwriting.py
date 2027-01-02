"""Manual review of one local English handwriting line with a pinned Open Model Zoo model."""

import argparse
import hashlib
import importlib
import io
import itertools
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np

MODEL = "handwritten-english-recognition-0001"
HASHES = {
    "xml": "6512204e5ef9c1dc18283456cbefed3ead4ecc8aae61ef127af95e5c249826ca",
    "bin": "aee4d9b7853b6b7446bc32eb4ece8ff815c8629def77c2c2481a29368149201c",
}
# GNHK class order, including CTC blank at index zero.
LABELS = [""] + [chr(i) for i in range(32, 127) if i not in {92, 96}] + ["\u00a3"]


def decode(indices: list[int]) -> str:
    if any(i < 0 or i >= len(LABELS) for i in indices):
        raise ValueError("Invalid handwriting class")
    line = "".join(LABELS[i] for i, _ in itertools.groupby(indices))
    if not line.strip():
        raise ValueError("No handwriting recognized")
    return line


def prepare(raw: bytes, restore: bool) -> Any:
    image = importlib.import_module("PIL.Image")
    with image.open(io.BytesIO(raw), formats=["JPEG", "PNG"]) as source:
        width = round(source.width * 96 / source.height)
        if source.width * source.height > 12_000_000 or not 20 <= width <= 2000:
            raise ValueError("Select one smaller line without clipping")
        gray = source.convert("L").resize((width, 96))
    if restore:
        filters = importlib.import_module("PIL.ImageFilter")
        gray = gray.filter(filters.MedianFilter(3))
        # Estimate uneven paper brightness separately from dark strokes.
        bg = np.asarray(gray.filter(filters.GaussianBlur(12)), dtype=np.float32)
        ink = bg - np.asarray(gray) > 12
        if not 0.005 < ink.mean() < 0.60:
            raise ValueError("Insufficient separable ink")
        pixels = np.where(ink, 0, 255).astype(np.float32)
    else:
        pixels = np.asarray(gray, dtype=np.float32)
    if np.ptp(pixels) < 15:
        raise ValueError("Insufficient contrast")
    return np.pad(pixels, ((0, 0), (0, 2000 - width)), mode="edge")[None, None]


def variants(raw: bytes, model: Any) -> dict[str, Any]:
    """Compare grayscale, background suppression and short-gap closure without voting."""
    candidates: dict[str, str | None] = {}
    for mode in ("grayscale", "median-local", "gap-closure"):
        try:
            data = prepare(raw, mode != "grayscale")
            if mode == "gap-closure":
                # Close small white breaks in dark strokes without replacing the input.
                image = importlib.import_module("PIL.Image")
                filters = importlib.import_module("PIL.ImageFilter")
                gray = image.fromarray(data[0, 0].astype(np.uint8))
                repaired = gray.filter(filters.MinFilter(3)).filter(filters.MaxFilter(3))
                data = np.array(repaired, dtype=np.float32)[None, None]
        except ValueError as err:
            if str(err) not in {"Insufficient separable ink", "Insufficient contrast"}:
                raise
            candidates[mode] = None
            continue
        scores = model([data])["output"]
        if scores.shape != (250, 1, len(LABELS)) or not np.isfinite(scores).all():
            raise ValueError("Invalid recognition output")
        labels = scores[:, 0].argmax(1).tolist()
        candidates[mode] = decode(labels) if any(i > 1 for i in labels) else None
    agreed = len(set(candidates.values())) == 1 and None not in candidates.values()
    return {
        "alternatives": candidates,
        "agreement": agreed,
        "candidate": candidates["grayscale"] if agreed else None,
    }


def damaged(raw: bytes, model: Any, digits: int) -> dict[str, Any]:
    """Recover fixed-length numeric field candidates without character substitutions."""
    if not 1 <= digits <= 32:
        raise ValueError("Expected 1 to 32 digits")
    image = importlib.import_module("PIL.Image")
    filters = importlib.import_module("PIL.ImageFilter")
    gray = image.fromarray(prepare(raw, False)[0, 0].astype(np.uint8))
    smooth = gray.filter(filters.MedianFilter(3))
    ink = np.asarray(smooth.filter(filters.GaussianBlur(12)), dtype=np.float32) - np.asarray(smooth)
    readings: dict[str, str | None] = {}
    for threshold in (8, 16, 24):
        binary = image.fromarray(np.where(ink > threshold, 0, 255).astype(np.uint8))
        for close in (False, True):
            mode = f"local-{threshold}" + ("-close" if close else "")
            trial = (
                binary.filter(filters.MinFilter(3)).filter(filters.MaxFilter(3))
                if close
                else binary
            )
            batch = np.asarray(trial, dtype=np.float32)[None, None]
            scores = model([batch])["output"]
            if scores.shape != (250, 1, len(LABELS)) or not np.isfinite(scores).all():
                raise ValueError("Invalid recognition output")
            labels = scores[:, 0].argmax(1).tolist()
            readings[mode] = decode(labels) if any(i > 1 for i in labels) else None
    matches = [
        s for s in readings.values() if s and len(s) == digits and s.isascii() and s.isdigit()
    ]
    # Correlated variants are review aids. Never correct a disputed digit by voting.
    return {
        "alternatives": readings,
        "expected_digits": digits,
        "matching_reads": len(matches),
        "candidate": matches[0] if len(matches) >= 3 and len(set(matches)) == 1 else None,
    }


def recognize(
    raw: bytes, directory: Path, restore: bool, *, compare: bool = False, digits: int | None = None
) -> dict[str, Any]:
    blobs = {}
    for suffix, digest in HASHES.items():
        with (directory / f"{MODEL}.{suffix}").open("rb") as stream:
            blob = stream.read(12_000_001)
        if hashlib.sha256(blob).hexdigest() != digest:
            raise ValueError("Wrong Open Model Zoo FP16 model checksum")
        blobs[suffix] = blob
    if not compare and digits is None:
        data = prepare(raw, restore)
    ov = importlib.import_module("openvino")
    core = ov.Core()
    net = core.read_model(model=blobs["xml"], weights=blobs["bin"])
    model = core.compile_model(net, "CPU", {"INFERENCE_NUM_THREADS": 2})
    if digits is not None:
        return {
            "schema": "handwriting-digits/v1",
            "image_sha256": hashlib.sha256(raw).hexdigest(),
            "model": MODEL,
            "sha256": HASHES,
            "runtime": ov.__version__,
            "requires_review": True,
            **damaged(raw, model, digits),
        }
    if compare:
        return {
            "schema": "handwriting/v2",
            "image_sha256": hashlib.sha256(raw).hexdigest(),
            "model": MODEL,
            "sha256": HASHES,
            "runtime": ov.__version__,
            "requires_review": True,
            **variants(raw, model),
        }
    scores = model([data])["output"]
    if scores.shape != (250, 1, len(LABELS)) or not np.isfinite(scores).all():
        raise ValueError("Invalid recognition output")
    return {
        "schema": "handwriting/v1",
        "image_sha256": hashlib.sha256(raw).hexdigest(),
        "model": MODEL,
        "sha256": HASHES,
        "runtime": ov.__version__,
        "preprocessing": "median-local" if restore else "grayscale",
        "candidate": decode(scores[:, 0].argmax(1).tolist()),
        "requires_review": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("line", type=Path)
    parser.add_argument("--model-dir", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--damaged-digits",
        type=int,
        choices=range(1, 33),
        metavar="N",
        help="Review a damaged field known to contain N digits",
    )
    mode.add_argument("--restore", action="store_true")
    mode.add_argument("--compare", action="store_true", help="Withhold disputed readings")
    args = parser.parse_args()
    try:
        if not args.line.is_file() or args.line.is_symlink():
            raise ValueError("Expected regular local image")
        with args.line.open("rb") as handle:
            raw = handle.read(8 * 1024**2 + 1)
        if len(raw) > 8 * 1024**2:
            raise ValueError("Line exceeds 8 MiB")
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "geoproduct.handwriting",
                "--worker",
                str(args.model_dir),
                str(int(args.restore)),
                str(int(args.compare)),
                str(args.damaged_digits or 0),
            ],
            input=raw,
            capture_output=True,
            timeout=40,
        )
        if result.returncode:
            parser.error(result.stderr.decode(errors="replace")[-500:] or "OCR worker failed")
        print(result.stdout.decode("ascii").strip())
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        print(
            json.dumps(
                recognize(
                    sys.stdin.buffer.read(8 * 1024**2 + 1),
                    Path(sys.argv[2]),
                    bool(int(sys.argv[3])),
                    compare=bool(int(sys.argv[4])),
                    digits=int(sys.argv[5]) or None,
                )
            )
        )
    else:
        main()
