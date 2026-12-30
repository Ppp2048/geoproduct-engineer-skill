"""One killable process per public Overture scan. No network access in parent."""

import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from geoproduct.errors import GeoProductError
from geoproduct.providers.base import BuildingQuery, FeatureQuery, Theme
from geoproduct.schemas import Contract, ErrorCode


class Scan(Contract):
    query: FeatureQuery | BuildingQuery
    theme: Theme
    paths: list[str]
    agent: str | None
    indexed: bool
    max_download_bytes: int
    max_result_bytes: int
    mirror_project: str | None = None
    mirror_sha256: str | None = None


def remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise GeoProductError(ErrorCode.timeout, "Overture scan deadline expired.", retryable=False)
    return seconds


def execute(scan: Scan, deadline: float, *, check: Callable[[], None] | None = None) -> bytes:
    with TemporaryDirectory(prefix="gpe-overture-") as folder:
        root = Path(folder)
        (root / "request").write_text(scan.model_dump_json(), encoding="utf8")
        remaining(deadline)
        with subprocess.Popen(
            [sys.executable, "-I", "-m", "geoproduct.providers.overture_worker", folder],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as process:
            try:
                while True:
                    if check is not None:
                        check()
                    wait = remaining(deadline)
                    try:
                        code = process.wait(timeout=min(wait, 0.1) if check else wait)
                        break
                    except subprocess.TimeoutExpired:
                        remaining(deadline)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        remaining(deadline)
        if code:
            raise GeoProductError(ErrorCode.provider_error, "Overture worker exited unexpectedly.")
        if (root / "error").exists():
            code_text, message = (root / "error").read_text(encoding="utf8").split("\n", 1)
            raise GeoProductError(ErrorCode(code_text), message, retryable=False)
        result = root / "result"
        if result.stat().st_size > scan.max_result_bytes:
            raise GeoProductError(ErrorCode.too_large, "Overture result exceeds byte limit.")
        body = result.read_bytes()
        remaining(deadline)
        return body


def main(root: Path) -> None:
    from geoproduct.providers.overture import collect_bytes

    scan = Scan.model_validate_json((root / "request").read_bytes())
    try:
        if scan.mirror_project is not None:
            from geoproduct.overture_mirror import mirror_digest

            if scan.agent is not None or scan.indexed or scan.paths or not scan.query.release:
                raise GeoProductError(ErrorCode.invalid_input, "Invalid offline scan.")
            try:
                digest, paths = mirror_digest(
                    Path(scan.mirror_project), scan.query.release, scan.theme, destination=root
                )
            except (OSError, ValueError) as exc:
                raise GeoProductError(ErrorCode.invalid_input, "Missing or unsafe mirror.") from exc
            if digest != scan.mirror_sha256 or any(ch in str(root) for ch in "*?[]"):
                raise GeoProductError(
                    ErrorCode.invalid_input, "Unverified mirror or unsafe staging path."
                )
            scan.paths = paths
        body = collect_bytes(scan)
    except GeoProductError as exc:
        (root / "error").write_text(f"{exc.code.value}\n{exc}", encoding="utf8")
    else:
        (root / "result").write_bytes(body)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
