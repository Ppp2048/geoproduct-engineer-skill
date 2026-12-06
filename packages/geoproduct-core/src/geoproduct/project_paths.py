"""Constrain project-managed paths against traversal and existing symbolic links."""

from pathlib import Path


def project_path(project: Path, *parts: str) -> Path:
    root = project.resolve(strict=True)
    path = root
    for part in parts:
        if not part or part in (".", "..") or "/" in part or "\\" in part or ":" in part:
            raise ValueError("invalid project path component")
        path = path / part
        if path.is_symlink():
            raise ValueError("project paths cannot traverse symbolic links")
    if not path.resolve().is_relative_to(root):
        raise ValueError("project path escapes project directory")
    return path
