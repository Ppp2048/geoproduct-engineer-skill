"""Importable worker targets for tests that exercise multiprocessing spawn."""

import hashlib
import json
import os
import socket
import threading
import time
from pathlib import Path
from typing import Any


def blocked_worker(*args: object) -> None:
    time.sleep(30)


def partial_worker(result_path: str, *args: object) -> None:
    Path(result_path + ".json").write_text('{"incomplete":', encoding="utf-8")
    time.sleep(30)


def blocked_dns_worker(*args: Any) -> None:
    from geoproduct.fetch import _fetch_worker

    def blocked(*args: Any, **kwargs: Any) -> Any:
        Path(os.environ["GEOPRODUCT_TEST_DNS_MARKER"]).touch()
        threading.Event().wait(60)
        raise OSError("unreleased test DNS")

    socket.getaddrinfo = blocked
    _fetch_worker(*args)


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
        '{"incomplete":' if mode == "partial" else json.dumps(payload), encoding="utf-8"
    )
