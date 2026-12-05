"""Recoverable publication for cooperating writers on a local filesystem.

The private per-user registry is the authority; workspace receipts grant no path access.
One persistent coordinator lock serializes publication and recovery (including disjoint
sets). All participants MUST share this registry and OS locking domain. Directory trees
and registry ACLs must be controlled by the caller, not hostile concurrent writers.
This is not a sandbox against code running as the same user, multi-file reader atomicity,
or a power-loss guarantee. See the release-readiness contract for supported filesystems.
"""

import contextlib
import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from geoproduct.publish_lock import destination_locks

PREFIX = ".geoproduct-publish-"
LOCK_TIMEOUT = 10.0
MAX_JOURNAL_BYTES = 8 * 1024 * 1024


class Identity(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    device: int
    inode: int


class FileIdentity(Identity):
    size: int
    digest: str


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    target: str
    staged: str
    backup: str
    original: FileIdentity | None
    replacement: Identity | None = None
    digest: str


class Journal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[2] = 2
    token: str
    receipt: str
    directories: dict[str, Identity]
    entries: list[Entry] = Field(min_length=1)
    state: Literal["preparing", "publishing", "rolling_back", "rolled_back", "committed"]
    problem: str | None = None


def _boundary(phase: str) -> None:
    """No-op seam for deterministic process termination tests; no environment hooks."""


def _safe_path(path: Path) -> Path:
    if not path.is_absolute() or ".." in path.parts or path != path.resolve():
        raise ValueError(f"invalid publish journal paths: {path}")
    for part in (path, *path.parents):
        if part.is_symlink() or part.is_junction():
            raise ValueError(f"invalid publish journal paths (link): {part}")
    return path


def _identity(path: Path) -> Identity:
    info = path.stat(follow_symlinks=False)
    return Identity(device=info.st_dev, inode=info.st_ino)


def _file(path: Path) -> FileIdentity | None:
    _safe_path(path)
    try:
        info = path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"invalid publish journal paths (not a single-link file): {path}")
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        if (info.st_dev, info.st_ino) != (opened.st_dev, opened.st_ino):
            raise ValueError(f"publication path replaced: {path}")
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    return FileIdentity(device=info.st_dev, inode=info.st_ino, size=info.st_size, digest=digest)


def _same_identity(left: Identity, right: Identity) -> bool:
    return (left.device, left.inode) == (right.device, right.inode)


def _sync_directory(path: Path) -> None:
    if sys.platform != "win32":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _registry() -> Path:
    root = Path(
        os.environ.get("GEOPRODUCT_PUBLISH_STATE", str(Path.home() / ".geoproduct-publication-v2"))
    ).absolute()
    _safe_path(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = root.stat()
    if sys.platform != "win32" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise ValueError("publication registry must be owned by this user with mode 0700")
    return root


def _receipt(journal: Journal) -> bytes:
    return json.dumps({"version": 2, "token": journal.token}, sort_keys=True).encode()


def _save(root: Path, journal: Journal) -> None:
    # The one deterministic scratch path is private registry metadata, never an
    # external artifact. If killed while writing it, the last .json remains authority.
    raw = journal.model_dump_json().encode()
    if len(raw) > MAX_JOURNAL_BYTES:
        raise ValueError("publication journal exceeds the 8 MiB metadata limit")
    pending = root / f"{journal.token}.pending"
    _safe_path(pending)
    if pending.exists():
        _file(pending)
    with pending.open("wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(pending, root / f"{journal.token}.json")
    _sync_directory(root)


def _load(root: Path) -> list[Journal]:
    journals = []
    for path in sorted(root.glob("*.json")):
        _file(path)
        with path.open("rb") as handle:
            raw = handle.read(MAX_JOURNAL_BYTES + 1)
        if len(raw) > MAX_JOURNAL_BYTES:
            raise ValueError(f"oversized publish journal: {path}")
        journal = Journal.model_validate_json(raw)
        if not re.fullmatch(r"[0-9a-f]{32}", journal.token) or path.stem != journal.token:
            raise ValueError(f"invalid publish journal token: {path}")
        journals.append(journal)
    return journals


def _validate(journal: Journal) -> None:
    """Validate the complete transaction before any recovery mutation."""
    if journal.problem is not None:
        raise ValueError(f"ambiguous publication requires diagnosis: {journal.problem}")
    receipt = _safe_path(Path(journal.receipt))
    if (
        receipt.name != f"{PREFIX}{journal.token}.json"
        or str(receipt.parent) not in journal.directories
    ):
        raise ValueError("invalid publish journal receipt")
    if receipt.exists():
        _file(receipt)
        if receipt.read_bytes() != _receipt(journal):
            raise ValueError(f"invalid publish journal receipt: {receipt}")
    receipt_pending = Path(str(receipt) + ".pending")
    if _file(receipt_pending) is not None and not _receipt(journal).startswith(
        receipt_pending.read_bytes()
    ):
        raise ValueError(f"invalid publish journal pending receipt: {receipt_pending}")
    for directory, identity in journal.directories.items():
        path = _safe_path(Path(directory))
        if not path.is_dir() or not _same_identity(_identity(path), identity):
            raise ValueError(f"publication directory replaced: {path}")
    seen: set[Path] = set()
    for index, entry in enumerate(journal.entries):
        target, staged, backup = map(Path, (entry.target, entry.staged, entry.backup))
        for path in (target, staged, backup):
            _safe_path(path)
        if (
            target in seen
            or target.name.startswith(".geoproduct-")
            or str(target.parent) not in journal.directories
            or staged != target.parent / f".geoproduct-tx-{journal.token}-{index}.new"
            or backup != target.parent / f".geoproduct-tx-{journal.token}-{index}.backup"
            or not re.fullmatch(r"[0-9a-f]{64}", entry.digest)
        ):
            raise ValueError("invalid publish journal paths or ownership")
        seen.add(target)
        current, stage_file, backup_file = _file(target), _file(staged), _file(backup)
        new_target = (
            current is not None
            and entry.replacement is not None
            and _same_identity(current, entry.replacement)
            and current.digest == entry.digest
        )
        if current is not None and current != entry.original and not new_target:
            raise ValueError(f"publication target modified outside transaction: {target}")
        if backup_file is not None and backup_file != entry.original:
            raise ValueError(f"publication backup ownership mismatch: {backup}")
        if stage_file is not None:
            if entry.replacement is None:
                # Exclusive empty-file allocation may have completed before its inode
                # was recorded. Only this exact reserved name and empty file qualify.
                if journal.state != "preparing" or stage_file.size != 0:
                    raise ValueError(f"ambiguous staged artifact: {staged}")
            elif not _same_identity(stage_file, entry.replacement):
                raise ValueError(f"publication staged ownership mismatch: {staged}")
            elif journal.state != "preparing" and stage_file.digest != entry.digest:
                raise ValueError(f"publication staged content mismatch: {staged}")
        if journal.state == "committed":
            if not new_target:
                raise ValueError(f"committed publication target missing or changed: {target}")
        elif journal.state == "rolled_back" and current != entry.original:
            raise ValueError(f"rolled-back publication target changed: {target}")
        elif entry.original is not None and current != entry.original and backup_file is None:
            raise ValueError(f"original publication data missing: {target}")


def _validate_receipts(directory: Path, journals: list[Journal]) -> None:
    registered = {j.receipt: _receipt(j) for j in journals}
    for path in directory.glob(f"{PREFIX}*.json"):
        _safe_path(path)
        if str(path) not in registered or path.read_bytes() != registered[str(path)]:
            # Legacy v1 journals have no trusted ownership record. Preserve, never guess.
            raise ValueError(f"invalid publish journal paths or unregistered receipt: {path}")


def _cleanup(root: Path, journal: Journal) -> None:
    _validate(journal)
    for entry in journal.entries:
        for path in (Path(entry.staged), Path(entry.backup)):
            path.unlink(missing_ok=True)
            _sync_directory(path.parent)
            _boundary("cleanup_artifact")
    receipt = Path(journal.receipt)
    Path(str(receipt) + ".pending").unlink(missing_ok=True)
    receipt.unlink(missing_ok=True)
    _sync_directory(receipt.parent)
    _boundary("cleanup_receipt")
    (root / f"{journal.token}.pending").unlink(missing_ok=True)
    (root / f"{journal.token}.json").unlink()
    _sync_directory(root)
    _boundary("cleanup_registry")


def _recover(root: Path, journal: Journal, replace: Callable[[Path, Path], None]) -> None:
    _validate(journal)
    if journal.state not in ("committed", "rolled_back"):
        # During preparing, partial stage bytes are valid. Remove them while that
        # state still authorizes them; rollback never needs replacement bytes.
        if journal.state == "preparing":
            for entry in journal.entries:
                Path(entry.staged).unlink(missing_ok=True)
                _sync_directory(Path(entry.staged).parent)
        journal.state = "rolling_back"
        _save(root, journal)
        _boundary("rollback_begin")
        for entry in reversed(journal.entries):
            target, backup = Path(entry.target), Path(entry.backup)
            if backup.exists():
                replace(backup, target)
                _sync_directory(target.parent)
            elif entry.original is None:
                target.unlink(missing_ok=True)
                _sync_directory(target.parent)
            _boundary("rollback_target")
        journal.state = "rolled_back"
        _save(root, journal)
        _boundary("rolled_back")
    _cleanup(root, journal)


def _recover_all(root: Path, directory: Path, replace: Callable[[Path, Path], None]) -> None:
    journals = _load(root)
    _validate_receipts(directory, journals)
    # Do not mutate earlier transactions before detecting a corrupt later one.
    for journal in journals:
        _validate(journal)
    for journal in journals:
        _recover(root, journal, replace)


def recover(directory: Path, replace: Callable[[Path, Path], None], timeout: float) -> None:
    directory = _safe_path(directory.absolute())
    root = _registry()
    with destination_locks([root / "coordinator"], timeout=timeout):
        _recover_all(root, directory, replace)


def publish(
    directory: Path,
    files: Mapping[Path, bytes],
    replace: Callable[[Path, Path], None],
    write_staged: Callable[[Path, bytes], None],
    timeout: float,
) -> None:
    directory = _safe_path(directory.absolute())
    targets = {_safe_path(Path(p).absolute()): data for p, data in files.items()}
    if len(targets) != len(files):
        raise ValueError("a publish transaction cannot contain the same target twice")
    root = _registry()
    if directory.is_relative_to(root) or any(p.is_relative_to(root) for p in targets):
        raise ValueError("publication cannot target its private registry")
    with destination_locks([root / "coordinator"], timeout=timeout):
        _boundary("locked")
        _recover_all(root, directory, replace)
        if not targets:
            return
        directory.mkdir(parents=True, exist_ok=True)
        created: list[Path] = []
        token = uuid4().hex
        entries = []
        directories: dict[str, Identity] = {}
        for index, target in enumerate(sorted(targets, key=lambda p: os.path.normcase(str(p)))):
            if target.name.startswith(".geoproduct-"):
                raise ValueError("reserved publication target name")
            if not target.parent.exists():
                target.parent.mkdir(parents=True)
                created.append(target.parent)
            entries.append(
                Entry(
                    target=str(target),
                    staged=str(target.parent / f".geoproduct-tx-{token}-{index}.new"),
                    backup=str(target.parent / f".geoproduct-tx-{token}-{index}.backup"),
                    original=_file(target),
                    digest=hashlib.sha256(targets[target]).hexdigest(),
                )
            )
        # Record directory identities all the way to the root to detect moved/replaced
        # ancestors before acting on external paths during a later recovery.
        for parent in [directory, *(p.parent for p in targets)]:
            for path in (parent, *parent.parents):
                _safe_path(path)
                directories[str(path)] = _identity(path)
        journal = Journal(
            token=token,
            receipt=str(directory / f"{PREFIX}{token}.json"),
            directories=directories,
            entries=entries,
            state="preparing",
        )
        _save(root, journal)
        _boundary("journal")
        try:
            receipt_pending = Path(journal.receipt + ".pending")
            with receipt_pending.open("xb") as handle:
                handle.write(_receipt(journal))
                handle.flush()
                os.fsync(handle.fileno())
            _boundary("receipt_pending")
            if Path(journal.receipt).exists():
                raise FileExistsError("publication receipt already exists")
            os.replace(receipt_pending, journal.receipt)
            _sync_directory(directory)
            _boundary("receipt")
            for entry in entries:
                staged = Path(entry.staged)
                with staged.open("xb"):
                    pass
                _boundary("stage_allocated")
                entry.replacement = _identity(staged)
                _save(root, journal)
                write_staged(staged, targets[Path(entry.target)])
                _sync_directory(staged.parent)
                _boundary("staged")
            _validate(journal)
            journal.state = "publishing"
            _validate(journal)
            _save(root, journal)
            _boundary("prepared")
            for entry in entries:
                target = Path(entry.target)
                if entry.original is not None:
                    replace(target, Path(entry.backup))
                    _sync_directory(target.parent)
                    _boundary("backup")
                replace(Path(entry.staged), target)
                _sync_directory(target.parent)
                _boundary("installed")
            journal.state = "committed"
            _save(root, journal)
            _boundary("committed")
        except FileExistsError:
            # Exclusive allocation collided with an unowned artifact. Do not infer
            # ownership from its reserved name and delete it during error cleanup.
            # Preserve the registry and evidence for explicit diagnosis, including
            # later recovery attempts. A name collision never grants ownership.
            journal.problem = "exclusive artifact allocation collided"
            _save(root, journal)
            raise
        except BaseException:
            # Read the last persisted state: a failed commit write must not turn a
            # rollback into cleanup merely because an in-memory state was changed.
            with contextlib.suppress(Exception):
                stored = next(j for j in _load(root) if j.token == token)
                _recover(root, stored, replace)
            for parent in reversed(created):
                with contextlib.suppress(OSError):
                    parent.rmdir()
            raise
        _cleanup(root, journal)
