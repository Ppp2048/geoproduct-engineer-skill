"""RR-04 coordination, crash boundaries and ownership validation in independent processes."""

import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import geoproduct.publication as publication
from geoproduct.workspace import Workspace

PROBE = Path(__file__).with_name("publication_probe.py")


class Child:
    def __init__(self, root: Path, name: str, **config: Any) -> None:
        self.marker = root / f"{name}.marker"
        config["marker"] = str(self.marker)
        config["expected_registry"] = os.environ["GEOPRODUCT_PUBLISH_STATE"]
        path = root / f"{name}.config"
        path.write_text(json.dumps(config))
        self.process = subprocess.Popen(
            [sys.executable, str(PROBE), str(path)],
            env={**os.environ, "GEOPRODUCT_PUBLISH_STATE": os.environ["GEOPRODUCT_PUBLISH_STATE"]},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def wait(self, started: bool = False) -> None:
        marker = self.marker.with_suffix(".started") if started else self.marker
        deadline = time.monotonic() + 15
        while not marker.exists() and time.monotonic() < deadline:
            if self.process.poll() is not None:
                pytest.fail(str(self.process.communicate()))
            time.sleep(0.01)
        assert marker.exists(), f"did not reach {marker}: {self.process.poll()}"

    def release(self) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write("go\n")
        self.process.stdin.flush()

    def finish(self, code: int = 0) -> str:
        output, error = self.process.communicate(timeout=20)
        assert self.process.returncode == code, (output, error)
        return output

    def kill(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=10)
        self.process.communicate(timeout=10)


@pytest.fixture
def children() -> Iterator[list[Child]]:
    running: list[Child] = []
    yield running
    for child in running:
        child.kill()


@pytest.fixture
def corrupt_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Confine deliberately unrecoverable evidence to this test and its children."""
    registry = tmp_path / "corrupt-registry"
    monkeypatch.setenv("GEOPRODUCT_PUBLISH_STATE", str(registry))
    return registry


def spawn(children: list[Child], root: Path, name: str, **config: Any) -> Child:
    child = Child(root, name, **config)
    children.append(child)
    return child


def files(root: Path) -> tuple[Path, Path, Path]:
    inside, external = root / "workspace", root / "external"
    inside.mkdir()
    external.mkdir()
    a, b = inside / "a.txt", external / "b.txt"
    a.write_bytes(b"old-a")
    b.write_bytes(b"old-b")
    (external / "unrelated.txt").write_bytes(b"keep")
    return inside, a, b


def assert_clean(root: Path) -> None:
    assert not list(root.rglob(".geoproduct-tx-*"))
    assert not list(root.rglob(".geoproduct-publish-*"))
    registry = Path(os.environ["GEOPRODUCT_PUBLISH_STATE"])
    assert not list(registry.glob("*.json"))
    assert not list(registry.glob("*.pending"))


@pytest.mark.parametrize(
    "phase",
    [
        "journal",
        "receipt_pending",
        "receipt",
        "stage_allocated",
        "stage_partial",
        "staged",
        "prepared",
        "backup",
        "installed",
        "committed",
        "cleanup_artifact",
        "cleanup_receipt",
        "cleanup_registry",
    ],
)
def test_killed_publication_recovers_external_targets_and_is_idempotent(
    tmp_path: Path,
    children: list[Child],
    phase: str,
) -> None:
    directory, a, b = files(tmp_path)
    new = directory / "new.txt"
    child = spawn(
        children,
        tmp_path,
        "writer",
        journals=str(directory),
        phase=phase,
        files={str(a): "new-a", str(b): "new-b", str(new): "created"},
    )
    child.wait()
    child.kill()
    recover = spawn(children, tmp_path, "recover", journals=str(directory), recover=True)
    recover.finish()
    Workspace.recover_publish_transactions(directory)
    committed = phase.startswith("cleanup") or phase == "committed"
    assert a.read_bytes() == (b"new-a" if committed else b"old-a")
    assert b.read_bytes() == (b"new-b" if committed else b"old-b")
    assert new.exists() == committed
    if committed:
        assert new.read_bytes() == b"created"
    assert (b.parent / "unrelated.txt").read_bytes() == b"keep"
    assert_clean(tmp_path)


@pytest.mark.parametrize("phase", ["rollback_begin", "rollback_target", "rolled_back"])
def test_process_death_during_rollback_is_recoverable(
    tmp_path: Path,
    children: list[Child],
    phase: str,
) -> None:
    directory, a, b = files(tmp_path)
    child = spawn(
        children,
        tmp_path,
        "writer",
        journals=str(directory),
        phase=phase,
        rollback=True,
        files={str(a): "new-a", str(b): "new-b"},
    )
    child.wait()
    child.kill()
    Workspace.recover_publish_transactions(directory)
    Workspace.recover_publish_transactions(directory)
    assert (a.read_bytes(), b.read_bytes()) == (b"old-a", b"old-b")
    assert_clean(tmp_path)


@pytest.mark.parametrize("phase", ["rollback_target", "cleanup_artifact", "cleanup_receipt"])
def test_process_death_during_recovery_is_recoverable(
    tmp_path: Path,
    children: list[Child],
    phase: str,
) -> None:
    directory, a, b = files(tmp_path)
    writer = spawn(
        children,
        tmp_path,
        "writer",
        journals=str(directory),
        phase="installed",
        files={str(a): "new-a", str(b): "new-b"},
    )
    writer.wait()
    writer.kill()
    recovery = spawn(
        children, tmp_path, "recovery", journals=str(directory), recover=True, phase=phase
    )
    recovery.wait()
    recovery.kill()
    Workspace.recover_publish_transactions(directory)
    Workspace.recover_publish_transactions(directory)
    assert (a.read_bytes(), b.read_bytes()) == (b"old-a", b"old-b")
    assert_clean(tmp_path)


@pytest.mark.parametrize("relation", ["same", "overlap_reversed", "disjoint"])
def test_independent_publishers_coordinate_across_journal_directories(
    tmp_path: Path,
    children: list[Child],
    relation: str,
) -> None:
    directory, a, b = files(tmp_path)
    c = directory / "c.txt"
    first = spawn(
        children,
        tmp_path,
        "first",
        journals=str(directory),
        phase="prepared",
        files={str(a): "first-a", str(b): "first-b"},
    )
    first.wait()
    targets = {str(a): "second-a"}
    if relation == "overlap_reversed":
        targets = {str(b): "second-b", str(a): "second-a"}
    elif relation == "disjoint":
        targets = {str(c): "second-c"}
    second = spawn(
        children,
        tmp_path,
        "second",
        journals=str(tmp_path / "other-journals"),
        files=targets,
        phase="locked",
    )
    second.wait(started=True)
    # A separately launched contender deterministically proves the lock is held.
    blocked = spawn(
        children,
        tmp_path,
        "blocked",
        journals=str(directory),
        files={str(a): "forbidden"},
        timeout=0.1,
    )
    assert "TimeoutError" in blocked.finish(2)
    assert (a.read_bytes(), b.read_bytes()) == (b"old-a", b"old-b")
    assert not second.marker.exists()
    first.release()
    first.finish()
    second.wait()
    second.release()
    second.finish()
    assert a.read_bytes() == (b"first-a" if relation == "disjoint" else b"second-a")
    assert b.read_bytes() == (b"second-b" if relation == "overlap_reversed" else b"first-b")
    if relation == "disjoint":
        assert c.read_bytes() == b"second-c"
    assert_clean(tmp_path)


def test_killed_lock_holder_releases_lock_without_target_mutation(
    tmp_path: Path,
    children: list[Child],
) -> None:
    directory, a, b = files(tmp_path)
    first = spawn(
        children,
        tmp_path,
        "first",
        journals=str(directory),
        phase="locked",
        files={str(a): "unused"},
    )
    first.wait()
    with pytest.raises(TimeoutError):
        Workspace.publish_files(directory, {b: b"forbidden"}, lock_timeout=0.1)
    assert (a.read_bytes(), b.read_bytes()) == (b"old-a", b"old-b")
    first.kill()
    Workspace.publish_files(directory, {a: b"after"})
    assert a.read_bytes() == b"after"
    assert b.read_bytes() == b"old-b"
    assert_clean(tmp_path)


def test_later_different_request_recovers_all_old_targets(
    tmp_path: Path,
    children: list[Child],
) -> None:
    directory, a, b = files(tmp_path)
    child = spawn(
        children,
        tmp_path,
        "writer",
        journals=str(directory),
        phase="installed",
        files={str(a): "new-a", str(b): "new-b"},
    )
    child.wait()
    child.kill()
    other = tmp_path / "other" / "different.txt"
    Workspace.publish_files(tmp_path / "different-journals", {other: b"other"})
    assert (a.read_bytes(), b.read_bytes()) == (b"old-a", b"old-b")
    assert other.read_bytes() == b"other"
    assert_clean(tmp_path)


def test_simultaneous_recovery_uses_publisher_lock(tmp_path: Path, children: list[Child]) -> None:
    directory, a, b = files(tmp_path)
    child = spawn(
        children,
        tmp_path,
        "writer",
        journals=str(directory),
        phase="installed",
        files={str(a): "new-a", str(b): "new-b"},
    )
    child.wait()
    child.kill()
    first = spawn(
        children, tmp_path, "first", journals=str(directory), recover=True, phase="rollback_begin"
    )
    first.wait()
    blocked = spawn(
        children, tmp_path, "blocked", journals=str(directory), recover=True, timeout=0.1
    )
    assert "TimeoutError" in blocked.finish(2)
    first.release()
    first.finish()
    Workspace.recover_publish_transactions(directory)
    assert (a.read_bytes(), b.read_bytes()) == (b"old-a", b"old-b")
    assert_clean(tmp_path)


def snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(p): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and not p.name.startswith(".geoproduct-lock-")
    }


@pytest.mark.parametrize(
    "tamper",
    [
        "receipt",
        "json",
        "traversal",
        "external",
        "stage",
        "backup",
        "target",
        "directory",
        "symlink",
        "hardlink",
    ],
)
def test_recovery_rejects_tampering_without_any_file_mutation(
    tmp_path: Path,
    corrupt_registry: Path,
    children: list[Child],
    tamper: str,
) -> None:
    directory, a, b = files(tmp_path)
    child = spawn(
        children,
        tmp_path,
        "writer",
        journals=str(directory),
        phase="installed",
        files={str(a): "new-a", str(b): "new-b"},
    )
    child.wait()
    child.kill()
    record = next(corrupt_registry.glob("*.json"))
    data = json.loads(record.read_text())
    entry = data["entries"][0]
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"keep victim")
    if tamper == "receipt":
        Path(data["receipt"]).write_text('{"target":"victim"}')
    elif tamper == "json":
        record.write_text('{"partial":')
    elif tamper in ("traversal", "external"):
        data["entries"][-1]["target"] = (
            str(directory / "sub" / ".." / "a.txt") if tamper == "traversal" else str(victim)
        )
        record.write_text(json.dumps(data))
    elif tamper == "stage":
        staged = Path(data["entries"][-1]["staged"])
        staged.unlink()
        staged.write_bytes(b"unrelated")
    elif tamper == "backup":
        Path(entry["backup"]).write_bytes(b"unrelated")
    elif tamper == "target":
        Path(entry["target"]).write_bytes(b"unrelated")
    elif tamper == "directory":
        original = Path(entry["target"]).parent
        original.rename(original.with_name("moved"))
        original.mkdir()
        (original / Path(entry["target"]).name).write_bytes(b"unrelated")
    else:
        artifact = Path(entry["backup"])
        artifact.unlink()
        try:
            if tamper == "symlink":
                artifact.symlink_to(victim)
            else:
                artifact.hardlink_to(victim)
        except OSError:
            pytest.skip(f"{tamper} creation unavailable")
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match=r"publication|publish|validation"):
        Workspace.recover_publish_transactions(directory)
    assert snapshot(tmp_path) == before
    assert victim.read_bytes() == b"keep victim"
    assert record.exists()


def test_unknown_legacy_journal_never_authorizes_paths(tmp_path: Path) -> None:
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"keep")
    journal = tmp_path / (publication.PREFIX + "a" * 32 + ".json")
    journal.write_text(json.dumps({"version": 1, "target": str(victim)}))
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match="unregistered receipt"):
        Workspace.recover_publish_transactions(tmp_path, allowed_targets={victim: b""})
    assert snapshot(tmp_path) == before


def test_corrupt_registry_is_confined_and_shared_registry_recovers(
    tmp_path: Path, children: list[Child], monkeypatch: pytest.MonkeyPatch
) -> None:
    shared = tmp_path / "shared-registry"
    corrupt = tmp_path / "corrupt-registry"
    monkeypatch.setenv("GEOPRODUCT_PUBLISH_STATE", str(shared))
    directory, a, b = files(tmp_path)
    with monkeypatch.context() as isolated:
        isolated.setenv("GEOPRODUCT_PUBLISH_STATE", str(corrupt))
        child = spawn(
            children,
            tmp_path,
            "corrupt-writer",
            journals=str(directory),
            phase="installed",
            files={str(a): "new-a", str(b): "new-b"},
        )
        child.wait()
        child.kill()
        record = next(corrupt.glob("*.json"))
        receipt = Path(json.loads(record.read_text())["receipt"])
        receipt.write_text("tampered")
        before = snapshot(tmp_path)
        with pytest.raises(ValueError, match="invalid publish journal receipt"):
            Workspace.publish_files(tmp_path / "other-journals", {tmp_path / "other": b"new"})
        assert snapshot(tmp_path) == before
        assert record.exists()
    assert os.environ["GEOPRODUCT_PUBLISH_STATE"] == str(shared)
    clean = tmp_path / "clean" / "output"
    Workspace.publish_files(tmp_path / "clean-journals", {clean: b"ok"})
    assert clean.read_bytes() == b"ok"
    assert record.exists()
    assert receipt.read_text() == "tampered"
    assert not list(shared.glob("*.json"))


def test_colliding_artifact_is_preserved_and_blocks_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    corrupt_registry: Path,
) -> None:
    directory, a, b = files(tmp_path)
    collision: list[Path] = []

    def collide(phase: str) -> None:
        if phase == "journal":
            record = next(corrupt_registry.glob("*.json"))
            entry = json.loads(record.read_text())["entries"][0]
            path = Path(entry["staged"])
            path.write_bytes(b"")  # even an empty collision must not become owned
            collision.append(path)

    monkeypatch.setattr(publication, "_boundary", collide)
    with pytest.raises(FileExistsError):
        Workspace.publish_files(directory, {a: b"new-a", b: b"new-b"})
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match="ambiguous publication"):
        Workspace.recover_publish_transactions(directory)
    assert snapshot(tmp_path) == before
    assert collision[0].exists()
    assert (a.read_bytes(), b.read_bytes()) == (b"old-a", b"old-b")


def test_partial_receipt_write_is_recoverable(tmp_path: Path, children: list[Child]) -> None:
    directory, a, b = files(tmp_path)
    child = spawn(
        children,
        tmp_path,
        "writer",
        journals=str(directory),
        phase="receipt_pending",
        files={str(a): "new-a", str(b): "new-b"},
    )
    child.wait()
    child.kill()
    # Reproduce a crash during the preceding receipt write, before its atomic install.
    pending = next(directory.glob("*.pending"))
    pending.write_bytes(pending.read_bytes()[:5])
    Workspace.recover_publish_transactions(directory)
    assert (a.read_bytes(), b.read_bytes()) == (b"old-a", b"old-b")
    assert_clean(tmp_path)


@pytest.mark.parametrize("link_kind", ["symlink", "junction"] if os.name == "nt" else ["symlink"])
def test_directory_symlink_is_rejected_before_recovery_mutation(
    link_kind: str,
    tmp_path: Path,
    corrupt_registry: Path,
    children: list[Child],
) -> None:
    directory, a, b = files(tmp_path)
    child = spawn(
        children,
        tmp_path,
        "writer",
        journals=str(directory),
        phase="installed",
        files={str(a): "new-a", str(b): "new-b"},
    )
    child.wait()
    child.kill()
    moved = tmp_path / "moved"
    b.parent.rename(moved)
    if link_kind == "junction":
        # A Windows directory junction needs no symbolic-link privilege.
        import _winapi

        _winapi.CreateJunction(str(moved), str(b.parent))
        assert b.parent.is_junction()
    else:
        try:
            b.parent.symlink_to(moved, target_is_directory=True)
        except OSError:
            pytest.skip("directory symlink creation unavailable")
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match="invalid publish journal paths"):
        Workspace.recover_publish_transactions(directory)
    assert snapshot(tmp_path) == before
    assert (moved / "unrelated.txt").read_bytes() == b"keep"


@pytest.mark.parametrize("phase", ["staged", "backup", "installed", "cleanup_artifact"])
def test_crash_at_second_entry_boundary(tmp_path: Path, children: list[Child], phase: str) -> None:
    directory, a, b = files(tmp_path)
    child = spawn(
        children,
        tmp_path,
        "writer",
        journals=str(directory),
        phase=phase,
        occurrence=2,
        files={str(a): "new-a", str(b): "new-b"},
    )
    child.wait()
    child.kill()
    Workspace.recover_publish_transactions(directory)
    assert (a.read_bytes(), b.read_bytes()) == (
        (b"new-a", b"new-b") if phase == "cleanup_artifact" else (b"old-a", b"old-b")
    )
    assert_clean(tmp_path)
