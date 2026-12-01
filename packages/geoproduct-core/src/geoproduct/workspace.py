"""The workspace: the only folder the engine writes to, plus folders a user allows for reading
and exporting.

Every path from outside (a tool argument, a pipeline parameter) goes through
:meth:`Workspace.path` or :meth:`Workspace.user_path`, which refuse anything that resolves
outside the permitted folders, including through ``..`` or links.
"""

import contextlib
import json
import os
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Any, BinaryIO, Final
from uuid import uuid4

from pydantic import BaseModel

from geoproduct.errors import GeoProductError
from geoproduct.schemas.errors import ErrorCode

ENV_WORKSPACE: Final = "GEOPRODUCT_WORKSPACE"
ENV_ALLOWED_DIRS: Final = "GEOPRODUCT_ALLOWED_DIRS"
DEFAULT_WORKSPACE: Final = ".geoproduct"
SUBDIRS: Final = ("sources", "datasets", "runs", "cache")


SHARING_WAIT_S: Final = 2.0
"""How long to wait out another thread holding a workspace file (Windows only)."""

PUBLISH_PREFIX: Final = ".geoproduct-publish-"
"""Prefix for publish journals and transaction-owned temporary files."""

_PUBLISH_LOCK = threading.RLock()
"""Serializes publish transactions in this process.

The filesystem does not provide a portable lock for independent processes, so callers in
another process are still outside this guarantee.
"""


def _shared[T](action: Callable[[], T]) -> T:
    """Run a file action, waiting out a brief sharing conflict on Windows.

    Windows refuses to replace a file that another thread has open, and to open one while it
    is being replaced. Both last only as long as the other read or write, so retry for up to
    :data:`SHARING_WAIT_S`. Elsewhere, and after that, the error is raised.
    """
    delay, waited = 0.001, 0.0
    while True:
        try:
            return action()
        except PermissionError:
            if os.name != "nt" or waited >= SHARING_WAIT_S:
                raise
        time.sleep(delay)
        waited += delay
        delay = min(delay * 2, 0.05)


def _transaction_replace(source: Path, target: Path) -> None:
    """The replace primitive used by a multi-file publish transaction.

    Kept separate from :meth:`Workspace.write_bytes_atomic` so tests can inject a failure at
    one publication or rollback step without making journal writes fail as well.
    """
    _shared(lambda: os.replace(source, target))


def _write_staged(path: Path, data: bytes) -> None:
    """Write one fully prepared replacement before publication starts."""
    with path.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


@dataclass
class _PublishEntry:
    target: Path
    staged: Path
    backup: Path
    had_target: bool
    state: str = "staged"

    def as_json(self) -> dict[str, str | bool]:
        return {
            "target": str(self.target),
            "staged": str(self.staged),
            "backup": str(self.backup),
            "had_target": self.had_target,
            "state": self.state,
        }

    @classmethod
    def from_json(cls, value: Mapping[str, object]) -> "_PublishEntry":
        return cls(
            target=Path(str(value["target"])),
            staged=Path(str(value["staged"])),
            backup=Path(str(value["backup"])),
            had_target=bool(value["had_target"]),
            state=str(value["state"]),
        )


def _not_allowed(path: str | os.PathLike[str], why: str) -> GeoProductError:
    return GeoProductError(
        ErrorCode.path_not_allowed,
        f"Path not allowed: {why}.",
        details={"path": str(path)},
        hint=f"Use a path inside the workspace, or add its folder to {ENV_ALLOWED_DIRS}.",
    )


class Workspace:
    def __init__(
        self, root: str | os.PathLike[str], allowed_dirs: Sequence[str | os.PathLike[str]] = ()
    ):
        self.root = Path(root).resolve()
        self.allowed_dirs = tuple(Path(d).resolve() for d in allowed_dirs)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Workspace":
        env = os.environ if env is None else env
        allowed = [d for d in env.get(ENV_ALLOWED_DIRS, "").split(os.pathsep) if d.strip()]
        return cls(env.get(ENV_WORKSPACE) or DEFAULT_WORKSPACE, allowed)

    def ensure(self) -> "Workspace":
        for name in SUBDIRS:
            (self.root / name).mkdir(parents=True, exist_ok=True)
        return self

    def path(self, *parts: str) -> Path:
        """A path inside the workspace built from relative parts.

        Parts with a drive, a root, ``..``, ``:`` or ``\\`` are refused on every platform, so
        a name that is safe on one operating system is safe on all of them.
        """
        for part in parts:
            pure = PurePath(part)
            if not part or pure.anchor or "\\" in part or ":" in part or ".." in pure.parts:
                raise _not_allowed(part, "workspace paths must be relative, without '..'")
        candidate = self.root.joinpath(*parts).resolve()
        if not candidate.is_relative_to(self.root):
            raise _not_allowed(candidate, "it resolves outside the workspace")
        return candidate

    def user_path(self, path: str | os.PathLike[str], *, must_exist: bool = True) -> Path:
        """A user-supplied file path, accepted only inside the workspace or an allowed folder."""
        resolved = Path(path).expanduser().resolve()
        if not any(resolved.is_relative_to(d) for d in (self.root, *self.allowed_dirs)):
            raise _not_allowed(path, "it is outside the workspace and the allowed folders")
        if must_exist and not resolved.is_file():
            raise GeoProductError(
                ErrorCode.not_found, "File not found.", details={"path": str(path)}
            )
        return resolved

    @staticmethod
    def write_bytes_atomic(target: Path, data: bytes) -> None:
        """Write via a temporary file and a rename, so readers never see a half-written file."""
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            _shared(lambda: os.replace(tmp, target))
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    @staticmethod
    def publish_files(journal_dir: Path, files: Mapping[Path, bytes]) -> None:
        """Publish a related set of files with rollback for handled failures.

        Every replacement is prepared in its destination directory before a destination is
        changed. Existing files are moved to transaction-owned backups before replacement.
        A journal can allow a later publish attempt to restore an interrupted transaction.
        Abrupt termination and cross-process writers have not been verified. This is not a
        filesystem-wide atomic
        operation: readers outside this process can observe an intermediate set, and a hard
        crash after the commit journal is written preserves the new set.
        """
        if not files:
            return
        journal_dir = journal_dir.resolve()
        targets = {Path(target).resolve(): data for target, data in files.items()}
        if len(targets) != len(files):
            raise ValueError("a publish transaction cannot contain the same target twice")
        with _PUBLISH_LOCK:
            Workspace.recover_publish_transactions(journal_dir)
            for target in targets:
                if target.exists() and not target.is_file():
                    raise IsADirectoryError(f"publish target is not a file: {target}")
            journal_dir.mkdir(parents=True, exist_ok=True)
            token = uuid4().hex
            journal = journal_dir / f"{PUBLISH_PREFIX}{token}.json"
            created_parents: list[Path] = []
            entries: list[_PublishEntry] = []
            try:
                for target, data in sorted(targets.items(), key=lambda item: str(item[0])):
                    if not target.parent.exists():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        created_parents.append(target.parent)
                    fd, staged_name = tempfile.mkstemp(
                        dir=target.parent,
                        prefix=f".{target.name}.{token}.",
                        suffix=".new",
                    )
                    os.close(fd)
                    staged = Path(staged_name)
                    entry = _PublishEntry(
                        target=target,
                        staged=staged,
                        backup=target.parent / f".{target.name}.{token}.backup",
                        had_target=target.exists(),
                    )
                    entries.append(entry)
                    _write_staged(staged, data)
                Workspace._write_publish_journal(journal, "prepared", entries)
            except BaseException:
                Workspace._remove_publish_artifacts(entries, journal)
                Workspace._remove_empty_parents(created_parents)
                raise

            try:
                Workspace._write_publish_journal(journal, "publishing", entries)
                for entry in entries:
                    if entry.had_target:
                        entry.state = "backing_up"
                        Workspace._write_publish_journal(journal, "publishing", entries)
                        _transaction_replace(entry.target, entry.backup)
                        entry.state = "backed_up"
                        Workspace._write_publish_journal(journal, "publishing", entries)
                    entry.state = "installing"
                    Workspace._write_publish_journal(journal, "publishing", entries)
                    _transaction_replace(entry.staged, entry.target)
                    entry.state = "installed"
                    Workspace._write_publish_journal(journal, "publishing", entries)
                Workspace._write_publish_journal(journal, "committed", entries)
            except BaseException:
                # Keep the journal if rollback itself fails. A later call can safely retry it.
                with contextlib.suppress(BaseException):
                    Workspace._recover_publish_journal(journal)
                Workspace._remove_empty_parents(created_parents)
                raise
            else:
                Workspace._remove_publish_artifacts(entries, journal)

    @staticmethod
    def recover_publish_transactions(journal_dir: Path) -> None:
        """Finish cleanup or restore any incomplete transaction journals in ``journal_dir``."""
        journal_dir = journal_dir.resolve()
        if not journal_dir.is_dir():
            return
        with _PUBLISH_LOCK:
            for journal in sorted(journal_dir.glob(f"{PUBLISH_PREFIX}*.json")):
                Workspace._recover_publish_journal(journal)

    @staticmethod
    def _write_publish_journal(journal: Path, state: str, entries: Sequence[_PublishEntry]) -> None:
        value = {"version": 1, "state": state, "entries": [entry.as_json() for entry in entries]}
        Workspace.write_bytes_atomic(journal, json.dumps(value, sort_keys=True).encode("utf-8"))

    @staticmethod
    def _recover_publish_journal(journal: Path) -> None:
        value = json.loads(Workspace.read_text(journal))
        if value.get("version") != 1 or not isinstance(value.get("entries"), list):
            raise ValueError(f"unrecognised publish journal: {journal}")
        entries = [_PublishEntry.from_json(entry) for entry in value["entries"]]
        if value.get("state") != "committed":
            for entry in reversed(entries):
                if entry.had_target and entry.backup.exists():
                    if entry.target.exists():
                        _transaction_replace(entry.target, entry.staged)
                    _transaction_replace(entry.backup, entry.target)
                elif not entry.had_target and not entry.staged.exists() and entry.target.exists():
                    # The staged replacement was moved into a previously absent target.
                    _transaction_replace(entry.target, entry.staged)
        Workspace._remove_publish_artifacts(entries, journal)

    @staticmethod
    def _remove_publish_artifacts(entries: Sequence[_PublishEntry], journal: Path) -> None:
        for entry in entries:
            entry.staged.unlink(missing_ok=True)
            entry.backup.unlink(missing_ok=True)
        journal.unlink(missing_ok=True)

    @staticmethod
    def _remove_empty_parents(parents: Sequence[Path]) -> None:
        for parent in reversed(parents):
            with contextlib.suppress(OSError):
                parent.rmdir()

    def write_json(self, target: Path, value: BaseModel | Any) -> None:
        if isinstance(value, BaseModel):
            text = value.model_dump_json(indent=2, by_alias=True)
        else:
            text = json.dumps(value, indent=2, ensure_ascii=False)
        self.write_bytes_atomic(target, (text + "\n").encode("utf-8"))

    @staticmethod
    def read_text(target: Path) -> str:
        """Read a file this workspace writes, which another thread may be replacing."""
        return _shared(lambda: target.read_text(encoding="utf-8"))

    @staticmethod
    def read_bytes(target: Path) -> bytes:
        """Read a file this workspace writes, which another thread may be replacing."""
        return _shared(target.read_bytes)

    @staticmethod
    def open_binary(target: Path) -> BinaryIO:
        """Open a file this workspace writes for reading in parts, as :meth:`read_bytes`."""
        return _shared(lambda: target.open("rb"))

    @staticmethod
    def read_json(target: Path) -> Any:
        return json.loads(Workspace.read_text(target))
