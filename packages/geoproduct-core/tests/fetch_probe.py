"""Subprocess transport probe. All routing/fault injection stays out of production.

The guarded backend still resolves and validates addresses. Only its verified public
connection is routed to the local test server. HTTP framing, TLS handshake, streaming,
robots and redirect handling use the real httpx2/httpcore2 stack in a spawned child.
DNS and TCP-connect stalls are injected at the blocking API boundary; TLS and body
stalls are real socket IO against an unresponsive/dripping local server.
"""

import contextlib
import json
import multiprocessing
import os
import socket
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from typing import Any

import httpcore2

import geoproduct.fetch as fetch_module
from geoproduct.errors import GeoProductError
from geoproduct.fetch import Fetcher

ORIGINAL_WORKER = fetch_module._fetch_worker
TRANSPORT_BUDGET = 10 if os.name == "nt" else 5


def transport_worker(
    result_path: str,
    user_agent: str,
    max_bytes: int,
    timeout_s: float,
    url: str,
    respect_robots: bool,
) -> None:
    config = json.loads(user_agent)
    root = Path(config["root"])
    scenario = config["scenario"]
    (root / "worker.json").write_text(json.dumps({"pid": os.getpid(), "result": result_path}))
    workers = root / "workers"
    workers.mkdir(exist_ok=True)
    (workers / f"{os.getpid()}.json").write_text(json.dumps({"result": result_path}))
    original_dns = socket.getaddrinfo
    original_connect = httpcore2.SyncBackend.connect_tcp

    def resolve(host: str, port: int, *args: Any, **kwargs: Any) -> Any:
        if host == "fetch.test":
            (root / "dns").touch()
            (workers / f"{os.getpid()}.dns").touch()
            if scenario == "dns":
                threading.Event().wait(60)
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", port))]
        if host == "private.test":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
        return original_dns(host, port, *args, **kwargs)

    def connect(backend: Any, host: str, port: int, *args: Any, **kwargs: Any) -> Any:
        assert host == "93.184.215.14", host
        (root / "connect").touch()
        if scenario == "connect":
            threading.Event().wait(60)
        if scenario == "connect_error":
            with (root / "attempts").open("a") as handle:
                handle.write("attempt\n")
            raise httpcore2.ConnectError("injected connection refusal")
        return original_connect(backend, "127.0.0.1", config["port"], *args, **kwargs)

    socket.getaddrinfo = resolve
    httpcore2.SyncBackend.connect_tcp = connect
    ORIGINAL_WORKER(result_path, user_agent, max_bytes, timeout_s, url, respect_robots)


def concurrency_probe(root: Path, temp: Path) -> None:
    """Six concurrent callers must create only four actual spawned DNS workers."""
    fetch_module._fetch_worker = transport_worker
    config = json.dumps({"scenario": "dns", "root": str(root), "port": 0})
    cancel = threading.Event()
    start = threading.Barrier(7)
    codes: list[str] = []

    def fetch() -> None:
        start.wait()
        try:
            Fetcher(config, timeout_s=25).fetch(
                "http://fetch.test/document",
                respect_robots=False,
                cancelled=cancel.is_set,
            )
            codes.append("success")
        except GeoProductError as exc:
            codes.append(exc.code.value)

    callers = [threading.Thread(target=fetch) for _ in range(6)]
    for caller in callers:
        caller.start()
    start.wait()
    until = time.monotonic() + 20
    while len(list((root / "workers").glob("*.dns"))) < 4 and time.monotonic() < until:
        time.sleep(0.01)
    admitted = len(list((root / "workers").glob("*.dns")))
    cancel.set()
    for caller in callers:
        caller.join(timeout=3)
    until = time.monotonic() + 5
    while (multiprocessing.active_children() or list(temp.iterdir())) and time.monotonic() < until:
        time.sleep(0.01)
    print(
        json.dumps(
            {
                "admitted": admitted,
                "spawned": len(list((root / "workers").glob("*.json"))),
                "codes": codes,
                "children": len(multiprocessing.active_children()),
                "artifacts": len(list(temp.iterdir())),
            }
        ),
        flush=True,
    )


def main() -> None:
    scenario, action, root_arg = sys.argv[1:]
    root = Path(root_arg)
    temp = root / "temp"
    temp.mkdir()
    tempfile.tempdir = str(temp)
    if action == "concurrency":
        concurrency_probe(root, temp)
        return
    requests: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def handle(self) -> None:
            if scenario == "tls":
                (root / "tls").touch()
                self.connection.settimeout(10)
                with contextlib.suppress(OSError):
                    while self.connection.recv(4096):
                        pass
                return
            with contextlib.suppress(OSError):
                super().handle()

        def do_GET(self) -> None:
            requests.append(self.path)
            (root / "request").touch()
            if self.path == "/robots.txt" and scenario != "robots":
                self.send_response(404)
                self.end_headers()
                return
            if scenario == "redirect":
                time.sleep(TRANSPORT_BUDGET / 4)
                self.send_response(302)
                self.send_header("Location", f"/hop{len(requests)}")
                self.end_headers()
                return
            if scenario == "private_redirect":
                self.send_response(302)
                self.send_header("Location", "http://private.test/document")
                self.end_headers()
                return
            if scenario == "retry":
                self.send_response(503)
                self.send_header("Retry-After", "60")
                self.end_headers()
                return
            if scenario in {"stream", "robots"}:
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", "1000")
                self.end_headers()
                for _ in range(1000):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    (root / "body").touch()
                    time.sleep(0.05)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "5")
            self.end_headers()
            self.wfile.write(b"hello")

    class LocalServer(ThreadingHTTPServer):
        def server_bind(self) -> None:
            # HTTPServer.server_bind performs reverse DNS via getfqdn; avoid external
            # resolver stalls before the probe can even begin on some macOS runners.
            TCPServer.server_bind(self)
            self.server_name = "localhost"
            self.server_port = self.server_address[1]

    server = LocalServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    fetch_module._fetch_worker = transport_worker
    config = json.dumps({"scenario": scenario, "root": str(root), "port": server.server_port})
    phase = {
        "dns": "dns",
        "connect": "connect",
        "tls": "tls",
        "stream": "body",
        "robots": "body",
        "redirect": "request",
    }.get(scenario, "request")
    # Contract cases assert response semantics and cleanup, not deadline latency.
    budget = (
        30
        if action in {"contract", "parent_death"}
        else 20
        if action == "cancel"
        else TRANSPORT_BUDGET
    )
    started = time.monotonic()
    cancelled_at = None

    def cancel() -> bool:
        nonlocal cancelled_at
        if (root / phase).exists():
            cancelled_at = cancelled_at or time.monotonic()
            return True
        return False

    try:
        result = Fetcher(config, timeout_s=budget).fetch(
            f"{'https' if scenario == 'tls' else 'http'}://fetch.test/document",
            respect_robots=scenario == "robots",
            cancelled=cancel if action == "cancel" else None,
        )
        outcome = {"code": "success", "body": result.body.decode()}
    except GeoProductError as exc:
        outcome = {"code": exc.code.value, "message": exc.error.message}
    returned = time.monotonic()
    elapsed = returned - started
    until = time.monotonic() + 5
    while (multiprocessing.active_children() or list(temp.iterdir())) and time.monotonic() < until:
        time.sleep(0.01)
    outcome.update(
        {
            "elapsed": elapsed,
            "budget": budget,
            "cancellation_latency": None if cancelled_at is None else returned - cancelled_at,
            "requests": requests,
            "phase": (root / phase).exists(),
            "children": len(multiprocessing.active_children()),
            "artifacts": len(list(temp.iterdir())),
        }
    )
    print(json.dumps(outcome), flush=True)
    server.shutdown()
    server.server_close()


if __name__ == "__main__":
    main()
