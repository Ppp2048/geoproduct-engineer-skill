"""Independent-process checks for publication destination locks."""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from geoproduct.publish_lock import destination_locks


def test_process_lock_timeout_and_release_after_termination(tmp_path: Path) -> None:
    target = tmp_path / "data.geojson"
    code = (
        "import sys; from pathlib import Path; "
        "from geoproduct.publish_lock import destination_locks; "
        "lock=destination_locks([Path(sys.argv[1])]); lock.__enter__(); "
        "print('locked', flush=True); sys.stdin.read()"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", code, str(target)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "locked"
        with (
            pytest.raises(TimeoutError, match="publication lock"),
            destination_locks([target], timeout=0.1),
        ):
            pass
        # A disjoint destination can be held concurrently by this process.
        with destination_locks([tmp_path / "other.geojson"], timeout=1):
            pass
    finally:
        child.kill()
        child.communicate(timeout=10)
    with destination_locks([target], timeout=2):
        pass


def test_exception_releases_destination_locks(tmp_path: Path) -> None:
    target = tmp_path / "data.geojson"
    with pytest.raises(ValueError, match="injected"), destination_locks([target]):
        raise ValueError("injected")
    with destination_locks([target], timeout=1):
        pass


def test_lock_inode_is_persistent_and_duplicate_targets_are_deduplicated(tmp_path: Path) -> None:
    target = tmp_path / "data"
    with destination_locks([target, target]):
        lock = next(tmp_path.glob(".geoproduct-lock-*"))
        identity = lock.stat().st_ino
        assert lock.stat().st_size == 1
    with destination_locks([target]):
        assert lock.stat().st_ino == identity
    assert lock.exists()


@pytest.mark.parametrize("timeout", [-1, float("nan"), float("inf")])
def test_invalid_lock_timeout_is_rejected(tmp_path: Path, timeout: float) -> None:
    with (
        pytest.raises(ValueError, match="finite and nonnegative"),
        destination_locks(
            [tmp_path / "target"],
            timeout=timeout,
        ),
    ):
        pass
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
def test_lock_file_link_is_rejected_without_modifying_victim(tmp_path: Path, kind: str) -> None:
    target = tmp_path / "target"
    identity = os.path.normcase(str(target.resolve()))
    lock = tmp_path / (".geoproduct-lock-" + hashlib.sha256(os.fsencode(identity)).hexdigest())
    victim = tmp_path / "victim"
    victim.write_bytes(b"keep")
    try:
        if kind == "symlink":
            lock.symlink_to(victim)
        else:
            lock.hardlink_to(victim)
    except OSError:
        pytest.skip(f"{kind} creation unavailable")
    with pytest.raises(ValueError, match="unsafe publication lock"), destination_locks([target]):
        pass
    assert victim.read_bytes() == b"keep"
