"""RR-03: the MCP cancellation boundary stops a guarded fetch before persistence."""

import multiprocessing
import os
import socket
import threading
import time
from pathlib import Path
from typing import Any

import anyio
import httpx2
import pytest

import geoproduct.fetch as fetch_module
from geoproduct.errors import GeoProductError
from geoproduct.fetch import Fetcher
from geoproduct.schemas import ErrorCode, SourceType
from geoproduct_mcp.calls import call
from geoproduct_mcp.tools import sources
from geoproduct_mcp.tools.common import Done, Job, ServerState


def blocked_dns_worker(*args: Any) -> None:
    # Runs in a spawned interpreter, so this imports the original worker.
    from geoproduct.fetch import _fetch_worker

    def blocked(*args: Any, **kwargs: Any) -> Any:
        Path(os.environ["GEOPRODUCT_TEST_DNS_MARKER"]).touch()
        threading.Event().wait(60)
        raise OSError("unreleased test DNS")

    socket.getaddrinfo = blocked
    _fetch_worker(*args)


def register(state: ServerState) -> str:
    result = sources.register_source(
        state,
        title="Test",
        type=SourceType.official_organisation,
        url_or_ref="https://fetch.test/document",
    )
    return str(result.output.model_dump()["source"]["id"])


def snapshot(state: ServerState) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for p in state.workspace.root.rglob("*") if p.is_file()}


def test_mcp_cancellation_stops_actual_guarded_dns_and_persists_nothing(
    state: ServerState,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marker = tmp_path / "dns-entered"
    monkeypatch.setenv("GEOPRODUCT_TEST_DNS_MARKER", str(marker))
    monkeypatch.setattr(fetch_module, "_fetch_worker", blocked_dns_worker)
    source_id = register(state)
    before = snapshot(state)
    finished = threading.Event()
    codes: list[ErrorCode] = []
    children = {p.pid for p in multiprocessing.active_children()}

    def work(job: Job) -> Done:
        try:
            return sources.fetch_source_data(state, job, source_id=source_id)
        except GeoProductError as exc:
            codes.append(exc.code)
            raise
        finally:
            finished.set()

    async def run() -> None:
        with anyio.fail_after(10):
            async with anyio.create_task_group() as group:
                group.start_soon(call, work)
                while not marker.exists():
                    await anyio.sleep(0.01)
                group.cancel_scope.cancel()

    anyio.run(run)
    assert finished.wait(2)
    assert codes == [ErrorCode.cancelled]
    deadline = time.monotonic() + 5
    while {
        p.pid for p in multiprocessing.active_children()
    } - children and time.monotonic() < deadline:
        time.sleep(0.01)
    assert {p.pid for p in multiprocessing.active_children()} <= children
    assert snapshot(state) == before


@pytest.mark.parametrize("mode", ["timeout", "failure", "cancelled", "handoff"])
def test_failed_or_cancelled_fetch_preserves_existing_source(
    state: ServerState,
    job: Job,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    source_id = register(state)
    folder = state.sources.folder(source_id)
    for name in ("content.txt", "text.txt", "fetch.json"):
        (folder / name).write_bytes(b"previous")
    before = snapshot(state)
    release = threading.Event()

    def handler(request: httpx2.Request) -> httpx2.Response:
        if mode == "timeout":
            assert release.wait(5)
        elif mode == "failure":
            raise httpx2.ConnectError("test failure")
        elif mode == "cancelled":
            job.cancel.set()
        return httpx2.Response(200, text="late data")

    state.fetch_transport = httpx2.MockTransport(handler)

    class ShortFetcher(Fetcher):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs, timeout_s=0.15)

        def fetch(self, *args: Any, **kwargs: Any) -> Any:
            result = super().fetch(*args, **kwargs)
            if mode == "handoff":
                job.cancel.set()
            return result

    monkeypatch.setattr(sources, "Fetcher", ShortFetcher)
    try:
        with pytest.raises(GeoProductError) as caught:
            sources.fetch_source_data(state, job, source_id=source_id)
        assert (
            caught.value.code
            == {
                "timeout": ErrorCode.timeout,
                "failure": ErrorCode.provider_unavailable,
                "cancelled": ErrorCode.cancelled,
                "handoff": ErrorCode.cancelled,
            }[mode]
        )
    finally:
        release.set()
    assert snapshot(state) == before
