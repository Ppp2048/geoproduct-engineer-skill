"""One killable process per public Overture scan. No network access in parent."""

import subprocess
import sys
import time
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


def remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise GeoProductError(ErrorCode.timeout, "Overture scan deadline expired.", retryable=False)
    return seconds


def execute(scan: Scan, deadline: float) -> bytes:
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
                code = process.wait(timeout=remaining(deadline))
            except subprocess.TimeoutExpired:
                raise GeoProductError(
                    ErrorCode.timeout, "Overture scan deadline expired.", retryable=False
                ) from None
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
        body = collect_bytes(scan)
    except GeoProductError as exc:
        (root / "error").write_text(f"{exc.code.value}\n{exc}", encoding="utf8")
    else:
        (root / "result").write_bytes(body)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
