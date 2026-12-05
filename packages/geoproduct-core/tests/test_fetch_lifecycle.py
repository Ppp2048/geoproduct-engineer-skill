"""Caller latency, protocol validation, real subprocess transports and eventual cleanup."""

import contextlib
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx2
import pytest

import geoproduct.fetch as fetch_module
from geoproduct.errors import GeoProductError
from geoproduct.fetch import Fetcher
from geoproduct.schemas import ErrorCode

PROBE = Path(__file__).with_name("fetch_probe.py")


@pytest.mark.parametrize("scenario", ["dns", "connect", "tls", "stream", "robots", "redirect"])
@pytest.mark.parametrize("action", ["timeout", "cancel"])
def test_transport_phase_is_interrupted_and_reaped(
    tmp_path: Path,
    scenario: str,
    action: str,
) -> None:
    run = subprocess.run(
        [sys.executable, str(PROBE), scenario, action, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=40,
        check=True,
    )
    result = json.loads(run.stdout)
    assert result["code"] == ("cancelled" if action == "cancel" else "timeout"), run.stdout
    assert result["phase"], "Must actually reach the blocked transport phase"
    assert result["elapsed"] < result["budget"] + 0.7
    if action == "cancel":
        assert result["cancellation_latency"] < 0.3
    assert result["children"] == result["artifacts"] == 0
    if scenario == "robots":
        assert result["requests"] == ["/robots.txt"]
    if scenario == "redirect" and action == "timeout":
        assert len(result["requests"]) >= 2


@pytest.mark.parametrize(
    ("scenario", "code"),
    [
        ("success", "success"),
        ("private_redirect", "policy_refused"),
        ("retry", "provider_error"),
        ("connect_error", "provider_unavailable"),
    ],
)
def test_real_transport_success_ssrf_and_no_implicit_retries(
    tmp_path: Path,
    scenario: str,
    code: str,
) -> None:
    run = subprocess.run(
        [sys.executable, str(PROBE), scenario, "timeout", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=40,
        check=True,
    )
    result = json.loads(run.stdout)
    assert result["code"] == code, run.stdout
    assert result["children"] == result["artifacts"] == 0
    if scenario == "success":
        assert result["body"] == "hello"
    elif scenario == "connect_error":
        assert (tmp_path / "attempts").read_text().splitlines() == ["attempt"]
    else:
        assert result["requests"] == ["/document"]


@pytest.mark.parametrize("scenario", ["stream", "dns"])
def test_worker_exits_after_parent_is_killed(tmp_path: Path, scenario: str) -> None:
    parent = subprocess.Popen(
        [sys.executable, str(PROBE), scenario, "parent_death", str(tmp_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    child_pid = None
    try:
        marker = tmp_path / ("body" if scenario == "stream" else "dns")
        deadline = time.monotonic() + 20
        while not marker.exists() and time.monotonic() < deadline:
            assert parent.poll() is None
            time.sleep(0.01)
        assert marker.exists()
        child_pid = json.loads((tmp_path / "worker.json").read_text())["pid"]
        if os.name == "nt":
            import _winapi

            handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, child_pid)
        parent.kill()
        parent.communicate(timeout=5)
        if os.name == "nt":
            try:
                assert _winapi.WaitForSingleObject(handle, 5000) == _winapi.WAIT_OBJECT_0
            finally:
                _winapi.CloseHandle(handle)
        else:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    os.kill(child_pid, 0)
                except ProcessLookupError:
                    break
                stat = Path(f"/proc/{child_pid}/stat")
                if stat.exists() and stat.read_text().split()[2] == "Z":
                    break  # exited; reaping an orphan belongs to the OS/init
                time.sleep(0.01)
            else:
                pytest.fail("worker survived parent death")
    finally:
        if parent.poll() is None:
            parent.kill()
        parent.communicate(timeout=5)
        if child_pid is not None and os.name != "nt":
            with contextlib.suppress(ProcessLookupError):
                os.kill(child_pid, 9)


def test_concurrent_callers_spawn_at_most_four_workers(tmp_path: Path) -> None:
    run = subprocess.run(
        [sys.executable, str(PROBE), "dns", "concurrency", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=40,
        check=True,
    )
    result = json.loads(run.stdout)
    assert result["admitted"] == result["spawned"] == 4, run.stdout
    assert result["codes"] == ["cancelled"] * 6
    assert result["children"] == result["artifacts"] == 0


@pytest.mark.parametrize("phase", ["startup", "result", "reap", "cleanup"])
@pytest.mark.parametrize("cancel", [False, True])
def test_blocked_lifecycle_does_not_hold_caller_or_release_slot(
    monkeypatch: pytest.MonkeyPatch,
    phase: str,
    cancel: bool,
) -> None:
    entered, release = threading.Event(), threading.Event()
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(fetch_module, "_FETCH_SLOTS", slots)

    def block() -> None:
        entered.set()
        assert release.wait(5)

    class Process:
        pid: int | None = None
        exitcode = 0

        def start(self) -> None:
            if phase == "startup":
                block()
            self.pid = 123

        def is_alive(self) -> bool:
            return False

        def join(self, timeout: float | None = None) -> None:
            if phase == "reap":
                block()

        def close(self) -> None:
            if phase == "cleanup":
                block()

    class Context:
        def Process(self, **kwargs: Any) -> Process:
            return Process()

    def read(*args: Any) -> Any:
        if phase == "result":
            block()
        raise ValueError("injected result failure")

    monkeypatch.setattr(fetch_module.multiprocessing, "get_context", lambda _: Context())
    monkeypatch.setattr(fetch_module, "_read_result", read)
    started = time.monotonic()
    try:
        with pytest.raises(GeoProductError) as caught:
            Fetcher("tests", timeout_s=0.2).fetch(
                "https://example.org",
                cancelled=entered.is_set if cancel else None,
            )
        assert caught.value.code == (ErrorCode.cancelled if cancel else ErrorCode.timeout)
        assert entered.is_set()
        assert time.monotonic() - started < 0.7
        assert not slots.acquire(blocking=False)
        with pytest.raises(GeoProductError) as waiting:
            Fetcher("tests", timeout_s=0.05).fetch("https://example.org")
        assert waiting.value.code == ErrorCode.timeout
    finally:
        release.set()
    assert slots.acquire(timeout=3)
    slots.release()


@pytest.mark.parametrize("phase", ["startup_failure", "close_race", "cleanup_retry"])
def test_lifecycle_errors_do_not_leak_slots_or_artifacts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    phase: str,
) -> None:
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(fetch_module, "_FETCH_SLOTS", slots)
    monkeypatch.setattr(fetch_module.tempfile, "tempdir", str(tmp_path))
    retried = []

    class Process:
        pid = None

        def start(self) -> None:
            raise OSError("startup failed")

        def close(self) -> None:
            if phase == "close_race" and not retried:
                retried.append(1)
                raise ValueError("Cannot close a process while it is still running")

    class Context:
        def Process(self, **kwargs: Any) -> Process:
            return Process()

    cleanup = fetch_module.tempfile.TemporaryDirectory.cleanup

    def cleanup_with_retry(directory: Any) -> None:
        if phase == "cleanup_retry" and not retried:
            retried.append(1)
            raise PermissionError("temporary sharing conflict")
        cleanup(directory)

    monkeypatch.setattr(fetch_module.multiprocessing, "get_context", lambda _: Context())
    monkeypatch.setattr(fetch_module.tempfile.TemporaryDirectory, "cleanup", cleanup_with_retry)
    with pytest.raises(GeoProductError) as caught:
        Fetcher("tests", timeout_s=2).fetch("https://example.org")
    assert caught.value.code == ErrorCode.provider_unavailable
    assert not list(tmp_path.iterdir())
    assert slots.acquire(blocking=False)
    slots.release()
    assert bool(retried) == (phase != "startup_failure")


def test_forced_reap_can_outlive_caller_without_releasing_admission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered, release = threading.Event(), threading.Event()
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(fetch_module, "_FETCH_SLOTS", slots)

    class Process:
        pid = 123

        def start(self) -> None:
            pass

        def is_alive(self) -> bool:
            return not release.is_set()

        def join(self, timeout: float | None = None) -> None:
            if timeout is None:
                entered.set()
                assert release.wait(5)
            else:
                time.sleep(min(timeout, 0.01))

        def terminate(self) -> None:
            pass

        def kill(self) -> None:
            pass

        def close(self) -> None:
            pass

    class Context:
        def Process(self, **kwargs: Any) -> Process:
            return Process()

    monkeypatch.setattr(fetch_module.multiprocessing, "get_context", lambda _: Context())
    try:
        started = time.monotonic()
        with pytest.raises(GeoProductError) as caught:
            Fetcher("tests", timeout_s=0.15).fetch("https://example.org")
        assert caught.value.code == ErrorCode.timeout
        assert time.monotonic() - started < 0.7
        assert entered.wait(1)
        assert not slots.acquire(blocking=False)
    finally:
        release.set()
    assert slots.acquire(timeout=3)
    slots.release()


def test_only_offline_transports_may_be_injected() -> None:
    with pytest.raises(ValueError, match="offline MockTransport"):
        Fetcher("tests", transport=httpx2.HTTPTransport())


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_invalid_deadlines_are_rejected(timeout: float) -> None:
    with pytest.raises(ValueError, match="finite and positive"):
        Fetcher("tests", timeout_s=timeout)


def malformed_worker(result_path: str, mode: str, *args: object) -> None:
    body = b"hello"
    payload: dict[str, Any] = {
        "url": "https://example.org",
        "content_type": "text/plain",
        "kind": "text",
        "sha256": hashlib.sha256(body).hexdigest(),
        "retrieved_at": "2026-12-05T00:00:00+00:00",
        "text": "hello",
    }
    if mode == "digest":
        body = b"corrupt"
    elif mode == "missing":
        del payload["url"]
    elif mode == "type":
        payload["text"] = ["hello"]
    elif mode == "timestamp":
        payload["retrieved_at"] = "yesterday"
    elif mode == "kind":
        payload["kind"] = "pdf"
    elif mode == "oversized":
        body = b"x" * 1001
    elif mode == "error":
        payload = {"error": {"code": "invented", "message": "bad"}}
    Path(result_path).write_bytes(body)
    Path(result_path + ".json").write_text(
        '{"incomplete":' if mode == "partial" else json.dumps(payload),
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    "mode",
    ["partial", "digest", "missing", "type", "timestamp", "kind", "oversized", "error"],
)
def test_exited_worker_malformed_results_are_never_accepted(
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    monkeypatch.setattr(fetch_module, "_fetch_worker", malformed_worker)
    with pytest.raises(GeoProductError) as caught:
        Fetcher(mode, timeout_s=5, max_bytes=1000).fetch("https://example.org")
    assert caught.value.code == ErrorCode.provider_unavailable


def test_four_stuck_hooks_hold_all_slots_until_they_return(monkeypatch: pytest.MonkeyPatch) -> None:
    slots = threading.BoundedSemaphore(4)
    monkeypatch.setattr(fetch_module, "_FETCH_SLOTS", slots)
    release = threading.Event()
    entered: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        entered.append(1)
        assert release.wait(5)
        return httpx2.Response(200, text="late success")

    try:
        for _ in range(5):
            with pytest.raises(GeoProductError) as caught:
                Fetcher("tests", timeout_s=0.1, transport=httpx2.MockTransport(handler)).fetch(
                    "https://example.org",
                    respect_robots=False,
                )
            assert caught.value.code == ErrorCode.timeout
        assert len(entered) == 4
        assert not slots.acquire(blocking=False)
    finally:
        release.set()
    for _ in range(4):
        assert slots.acquire(timeout=3)
    for _ in range(4):
        slots.release()
