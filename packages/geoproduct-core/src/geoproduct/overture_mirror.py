"""Project-local Overture data. Only private verified copies reach DuckDB."""

import hashlib
import os
import re
import stat
from contextlib import nullcontext
from pathlib import Path

from pydantic import TypeAdapter

from geoproduct.errors import GeoProductError
from geoproduct.project_paths import project_path
from geoproduct.providers.base import Release, Theme
from geoproduct.schemas import ErrorCode

ROOT = "project:inputs/overture"
MAX_BYTES = 512 * 1024**2


def _regular(path: Path, *, directory: bool = False) -> os.stat_result:
    info = path.lstat()
    if (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
        or (not directory and info.st_nlink != 1)
    ):
        raise ValueError("unsafe mirror entry")
    return info


def mirror_digest(
    project: Path, release: str, theme: Theme, *, destination: Path | None = None
) -> tuple[str, list[str]]:
    """Hash the ordered filename, size and SHA-256 inventory while optionally staging."""
    from geoproduct.providers.overture import _TYPES, SAMPLE

    TypeAdapter(Release).validate_python(release)
    TypeAdapter(Theme).validate_python(theme)
    _regular(project, directory=True)
    if release == SAMPLE:
        raise ValueError("expected a pinned Overture release")
    directory = project
    for component in ("inputs", "overture", release, f"theme={theme}", f"type={_TYPES[theme]}"):
        directory = project_path(directory, component)
        _regular(directory, directory=True)
    entries = []
    for path in directory.iterdir():
        if not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]*\.parquet", path.name):
            raise ValueError("unexpected mirror entry")
        entries.append(path)
        if len(entries) > 32:
            raise GeoProductError(ErrorCode.too_large, "Mirror exceeds 32 files.")
    if not entries:
        raise ValueError("empty mirror")
    remaining = MAX_BYTES
    manifest = hashlib.sha256()
    paths = []
    for i, path in enumerate(sorted(entries, key=lambda p: p.name)):
        info = _regular(path)
        if not 0 < info.st_size <= remaining:
            raise GeoProductError(ErrorCode.too_large, "Expected nonempty mirror under 512 MiB.")
        checksum = hashlib.sha256()
        with open(path, "rb", opener=_open_safe) as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise ValueError("changed mirror file")
            target = destination / f"{i}.parquet" if destination else None
            with target.open("xb") if target else nullcontext() as output:
                left = info.st_size
                while left:
                    chunk = stream.read(min(left, 1024**2))
                    if not chunk:
                        raise ValueError("short mirror file")
                    checksum.update(chunk)
                    if output:
                        output.write(chunk)
                    left -= len(chunk)
                if stream.read(1):
                    raise ValueError("changed mirror size")
            if target:
                paths.append(str(target))
        remaining -= info.st_size
        manifest.update(f"{path.name}\t{info.st_size}\t{checksum.hexdigest()}\n".encode())
    return manifest.hexdigest(), paths


def _open_safe(path: str, flags: int) -> int:
    return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
