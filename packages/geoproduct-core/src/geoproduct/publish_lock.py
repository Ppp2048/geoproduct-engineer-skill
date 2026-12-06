"""Cross-process advisory locks for resolved publication destinations.

Lock files are persistent siblings of the target and must not be removed while processes
may be using them. All participants must use the same resolved path and filesystem.
"""

import contextlib
import hashlib
import math
import os
import stat
import sys
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import BinaryIO


def _try_lock(handle: BinaryIO) -> bool:
    if sys.platform == "win32":
        import msvcrt

        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError as exc:
            if getattr(exc, "winerror", None) in (33, 36) or exc.errno in (13,):
                return False
            raise
    if sys.platform != "win32":
        import fcntl

        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
    raise NotImplementedError(f"Cross-process publishing locks unsupported on {os.name}")


def _unlock(handle: BinaryIO) -> None:
    if sys.platform == "win32":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextlib.contextmanager
def destination_locks(paths: Sequence[Path], *, timeout: float = 10.0) -> Iterator[None]:
    """Lock target identities in sorted order, raising TimeoutError on contention."""
    if not math.isfinite(timeout) or timeout < 0:
        raise ValueError("lock timeout must be finite and nonnegative")
    identities = sorted({os.path.normcase(str(path.resolve())) for path in paths})
    deadline = time.monotonic() + timeout
    with contextlib.ExitStack() as stack:
        for identity in identities:
            target = Path(identity)
            target.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256(os.fsencode(identity)).hexdigest()
            lock_path = target.parent / f".geoproduct-lock-{digest}"
            if lock_path.is_symlink() or lock_path.is_junction():
                raise ValueError(f"unsafe publication lock: {lock_path}")
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
            handle = stack.enter_context(os.fdopen(fd, "r+b"))
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError(f"unsafe publication lock: {lock_path}")
            if (info.st_dev, info.st_ino) != (lock_path.stat().st_dev, lock_path.stat().st_ino):
                raise ValueError(f"replaced publication lock: {lock_path}")
            while not _try_lock(handle):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"Timed out acquiring publication lock for {target}")
                time.sleep(min(0.05, remaining))
            stack.callback(_unlock, handle)
            current = lock_path.stat()
            if (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino):
                raise ValueError(f"replaced publication lock: {lock_path}")
            # Windows byte-range locking permits a byte beyond EOF. Initialize it
            # only under the lock so simultaneous first-openers cannot race.
            if info.st_size == 0:
                handle.write(b"\0")
                handle.flush()
        yield
