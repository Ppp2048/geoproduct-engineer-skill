"""Independent process used by RR-04 tests; fault injection is confined to tests."""

import json
import os
import sys
import threading
from pathlib import Path

import geoproduct.publication as publication
import geoproduct.workspace as workspace


def main() -> None:
    config = json.loads(Path(sys.argv[1]).read_text())
    if os.environ.get("GEOPRODUCT_PUBLISH_STATE") != config["expected_registry"]:
        raise RuntimeError("child publication registry differs from its parent")
    marker = Path(config["marker"])
    phase = config.get("phase")
    count = 0

    def boundary(current: str) -> None:
        nonlocal count
        if current == phase:
            count += 1
            if count == config.get("occurrence", 1):
                marker.write_text(current)
                print(current, flush=True)
                if sys.stdin.readline().strip() != "go":
                    # EOF is not permission to continue. In particular, communicate()
                    # can close stdin before Windows asynchronous termination finishes.
                    threading.Event().wait()

    publication._boundary = boundary
    original_stage = workspace._write_staged

    def stage(path: Path, content: bytes) -> None:
        if phase == "stage_partial":
            with path.open("wb") as handle:
                handle.write(content[: max(1, len(content) // 2)])
                handle.flush()
                boundary("stage_partial")
        original_stage(path, content)

    workspace._write_staged = stage
    if config.get("rollback"):
        original_replace = workspace._transaction_replace
        calls = 0

        def replace(source: Path, target: Path) -> None:
            nonlocal calls
            calls += 1
            if calls == 4:
                raise OSError("injected replacement failure")
            original_replace(source, target)

        workspace._transaction_replace = replace
    marker.with_suffix(".started").touch()
    try:
        if config.get("recover"):
            workspace.Workspace.recover_publish_transactions(
                Path(config["journals"]),
                lock_timeout=config.get("timeout", 10),
            )
        else:
            workspace.Workspace.publish_files(
                Path(config["journals"]),
                {Path(path): value.encode() for path, value in config["files"].items()},
                lock_timeout=config.get("timeout", 10),
            )
        print("done", flush=True)
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}), flush=True)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
