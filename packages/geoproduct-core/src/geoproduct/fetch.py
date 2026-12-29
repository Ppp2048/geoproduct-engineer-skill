"""Fetching one source document, safely and politely.

Used to keep a copy of a source the agent cites, so its content hash can be recorded and
evidence excerpts can be checked against its text. It is not a crawler: one URL per call,
no link following beyond redirects.

Safety rules:

- only ``http`` and ``https`` URLs, without user names or passwords in them;
- only public addresses. The check runs when the connection is made, on the address
  actually used, so a host name that resolves to a private, loopback, link-local or
  otherwise reserved address is refused, including through DNS rebinding or a redirect;
- proxies from the environment are ignored, so the check cannot be bypassed through one;
- an allowlist of content types, a size cap, a time limit and at most five redirects;
- ``robots.txt`` is respected for the configured User-Agent.
"""

import hashlib
import ipaddress
import json
import math
import multiprocessing
import os
import re
import socket
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser
from multiprocessing.connection import wait
from pathlib import Path
from typing import Any, Final
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpcore2
import httpx2

from geoproduct.errors import GeoProductError
from geoproduct.pdf_evidence import PdfInfo, extract_pdf
from geoproduct.schemas.errors import ErrorCode, GeoError

MAX_FETCH_BYTES: Final = 20 * 1024 * 1024
MAX_REDIRECTS: Final = 5
TIMEOUT_S: Final = 30.0
MAX_ROBOTS_BYTES: Final = 512 * 1024
_FETCH_SLOTS = threading.BoundedSemaphore(4)
POLL_S: Final = 0.025

CONTENT_TYPES: Final = {
    "text/html": "html",
    "application/xhtml+xml": "html",
    "text/plain": "text",
    "text/markdown": "text",
    "text/csv": "csv",
    "application/csv": "csv",
    "application/json": "json",
    "application/geo+json": "geojson",
    "application/vnd.geo+json": "geojson",
    "application/xml": "xml",
    "text/xml": "xml",
    "application/pdf": "pdf",
}
"""Accepted content types and the kind each is stored as."""

SUFFIX_KINDS: Final = {
    ".csv": "csv",
    ".geojson": "geojson",
    ".json": "json",
    ".txt": "text",
    ".md": "text",
    ".html": "html",
    ".htm": "html",
    ".xml": "xml",
    ".pdf": "pdf",
}
"""Used when a server sends a generic type such as ``application/octet-stream``."""

GENERIC_TYPES: Final = frozenset({"application/octet-stream", "binary/octet-stream", ""})

CARRIES_IPV4: Final = (
    ipaddress.IPv6Network("64:ff9b::/96"),  # NAT64, well-known prefix (RFC 6052)
    ipaddress.IPv6Network("::/96"),  # IPv4-compatible (deprecated by RFC 4291)
)
"""IPv6 ranges whose last 32 bits are an IPv4 address that the packets may reach."""


@dataclass(frozen=True)
class Fetched:
    url: str
    """The URL fetched, after redirects."""
    content_type: str
    kind: str
    body: bytes
    sha256: str
    retrieved_at: datetime
    text: str | None
    """Plain text for excerpt checks, with PDF pages separated by form feeds."""
    pdf: PdfInfo | None = None


@dataclass(frozen=True)
class _Page:
    status: int
    headers: httpx2.Headers
    body: bytes

    @property
    def location(self) -> str | None:
        if self.status in (301, 302, 303, 307, 308):
            return self.headers.get("location")
        return None

    @property
    def charset(self) -> str | None:
        match = re.search(r"charset=([\w.:-]+)", self.headers.get("content-type", ""), re.I)
        return match.group(1) if match else None


def _refused(message: str, url: str, hint: str | None = None) -> GeoProductError:
    return GeoProductError(ErrorCode.policy_refused, message, details={"url": url[:500]}, hint=hint)


def is_public(address: str) -> bool:
    """Whether an address is global. An IPv6 address that carries an IPv4 one is judged by
    the IPv4 address: ``ipaddress`` calls ``64:ff9b::7f00:1`` global, but through a NAT64
    gateway it reaches 127.0.0.1 (audit GP-10)."""
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif any(ip in network for network in CARRIES_IPV4):
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip.is_global and not ip.is_multicast


class _PublicOnlyBackend(httpcore2.NetworkBackend):
    """Resolves the host itself and connects only to a public address it checked."""

    def __init__(self) -> None:
        self._inner = httpcore2.SyncBackend()

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore2.NetworkStream:
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            raise httpcore2.ConnectError(f"cannot resolve {host}") from None
        addresses = list(dict.fromkeys(str(info[4][0]) for info in infos))
        if not addresses or not all(is_public(a) for a in addresses):
            raise _refused(
                "The URL points to a private, local or reserved network address.",
                host,
                hint="Only public web addresses can be fetched.",
            )
        return self._inner.connect_tcp(addresses[0], port, timeout, local_address, socket_options)

    def connect_unix_socket(
        self, path: str, timeout: float | None = None, socket_options: Iterable[Any] | None = None
    ) -> httpcore2.NetworkStream:
        raise _refused("Unix sockets cannot be fetched.", path)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


class _GuardedTransport(httpx2.HTTPTransport):
    def __init__(self) -> None:
        super().__init__(trust_env=False)
        self._pool = httpcore2.ConnectionPool(
            ssl_context=httpx2.create_ssl_context(trust_env=False),
            max_connections=4,
            network_backend=_PublicOnlyBackend(),
            retries=0,
        )


def check_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise _refused("Only http and https URLs can be fetched.", url)
    if parts.username or parts.password:
        raise _refused(
            "URLs with a user name or password are not fetched.",
            url,
            hint="Remove the credentials; sources must be publicly readable.",
        )
    return url


class _Text(HTMLParser):
    SKIP: Final = frozenset({"script", "style", "noscript", "template", "svg"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self._skipping += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self._skipping:
            self._skipping -= 1

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self.parts.append(data)


def plain_text(body: bytes, kind: str, charset: str | None = None) -> str | None:
    """Text for excerpt checks: markup removed and whitespace collapsed."""
    if kind == "pdf":
        return None
    text = body.decode(charset or "utf-8", errors="replace")
    if kind in ("html", "xml"):
        parser = _Text()
        parser.feed(text)
        parser.close()
        text = " ".join(parser.parts)
    return " ".join(text.split())


def normalise_for_match(text: str) -> str:
    """Case, quotes, dashes and whitespace folded, so a faithful excerpt still matches."""
    text = text.casefold()
    text = re.sub("[\u2018\u2019\u201b\u2032`]", "'", text)
    text = re.sub("[\u201c\u201d\u201e\u2033]", '"', text)
    text = re.sub("[\u2010-\u2015\u2212]", "-", text)
    return " ".join(text.split())


def _kind(content_type: str, url: str) -> str | None:
    if content_type in CONTENT_TYPES:
        return CONTENT_TYPES[content_type]
    if content_type in GENERIC_TYPES:
        path = urlsplit(url).path.lower()
        return next((k for s, k in SUFFIX_KINDS.items() if path.endswith(s)), None)
    return None


def _fetch_worker(
    result_path: str,
    user_agent: str,
    max_bytes: int,
    timeout_s: float,
    url: str | Path,
    respect_robots: bool,
) -> None:
    payload: dict[str, Any]
    try:
        fetcher = Fetcher(user_agent, max_bytes=max_bytes, timeout_s=timeout_s)
        if isinstance(url, Path):
            with url.open("rb") as stream:
                body = stream.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise GeoProductError(ErrorCode.too_large, "PDF exceeds the fetch limit.")
            text, info = extract_pdf(body)
            result = Fetched(
                str(url),
                "application/pdf",
                "pdf",
                body,
                hashlib.sha256(body).hexdigest(),
                datetime.now(UTC),
                text,
                info,
            )
        else:
            result = fetcher._fetch_in_process(url, respect_robots=respect_robots)
        with open(result_path, "wb") as handle:
            handle.write(result.body)
        payload = {
            "url": result.url,
            "content_type": result.content_type,
            "kind": result.kind,
            "sha256": result.sha256,
            "retrieved_at": result.retrieved_at.isoformat(),
            "text": result.text,
            **({"pdf": result.pdf.model_dump()} if result.pdf else {}),
        }
    except GeoProductError as exc:
        payload = {"error": exc.error.model_dump(mode="json")}
    except Exception:
        payload = {
            "error": GeoProductError(
                ErrorCode.internal, "The fetch worker failed."
            ).error.model_dump(mode="json")
        }
    with open(result_path + ".json", "w", encoding="utf-8") as handle:
        json.dump(payload, handle)


def _watch_parent(deadline: float) -> None:
    """Exit on parent death or deadline, even while the fetch thread is blocked in DNS.

    The sentinel is an OS process handle on Windows and a pipe on POSIX. This requires
    the child interpreter to have started and its watchdog thread to be scheduled.
    Abrupt exit deliberately does not claim to remove the parent's temporary directory.
    """
    parent = multiprocessing.parent_process()
    if parent is not None:
        wait([parent.sentinel], timeout=max(0.0, deadline - time.monotonic()))
        os._exit(70)


def _run_fetch_worker(
    worker: Callable[..., None], deadline: float, args: tuple[object, ...]
) -> None:
    threading.Thread(target=_watch_parent, args=(deadline,), daemon=True).start()
    worker(*args)


@dataclass
class _FetchOperation:
    stop: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)
    result: Fetched | None = None
    error: BaseException | None = None


def _read_result(result_path: str, max_bytes: int, local_pdf: Path | None = None) -> Fetched:
    """Accept only a complete, bounded, typed payload with a matching body digest."""
    with open(result_path + ".json", "rb") as handle:
        # JSON escaping can use six bytes per character; leave room for metadata.
        limit = max_bytes * 6 + 65536
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("oversized fetch metadata")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("invalid fetch metadata")
    if set(value) == {"error"}:
        error = GeoError.model_validate(value["error"])
        raise GeoProductError(
            error.code,
            error.message,
            stage=error.stage,
            retryable=error.retryable,
            details=error.details,
            hint=error.hint,
        )
    pdf = PdfInfo.model_validate(value.pop("pdf")) if "pdf" in value else None
    strings = {"url", "content_type", "kind", "sha256", "retrieved_at"}
    if set(value) != strings | {"text"} or not all(isinstance(value[key], str) for key in strings):
        raise ValueError("invalid fetch metadata fields")
    if not (value["text"] is None or isinstance(value["text"], str)):
        raise ValueError("invalid fetch text")
    if local_pdf is None:
        check_url(value["url"])
    elif value["url"] != str(local_pdf) or value["kind"] != "pdf":
        raise ValueError("mismatched local PDF")
    if _kind(value["content_type"], value["url"]) != value["kind"]:
        raise ValueError("invalid fetch content type")
    if (pdf is not None) != (value["kind"] == "pdf"):
        raise ValueError("invalid PDF metadata")
    if pdf is not None:
        pdf.check(value["text"])
    elif value["text"] is None:
        raise ValueError("invalid fetch text kind")
    retrieved_at = datetime.fromisoformat(value["retrieved_at"])
    if retrieved_at.tzinfo is None:
        raise ValueError("invalid fetch timestamp")
    with open(result_path, "rb") as handle:
        body = handle.read(max_bytes + 1)
    if len(body) > max_bytes or hashlib.sha256(body).hexdigest() != value["sha256"]:
        raise ValueError("invalid fetch body size or digest")
    return Fetched(
        url=value["url"],
        content_type=value["content_type"],
        kind=value["kind"],
        body=body,
        sha256=value["sha256"],
        retrieved_at=retrieved_at,
        text=value["text"],
        pdf=pdf,
    )


class Fetcher:
    def __init__(
        self,
        user_agent: str,
        *,
        max_bytes: int = MAX_FETCH_BYTES,
        timeout_s: float = TIMEOUT_S,
        transport: httpx2.BaseTransport | None = None,
    ) -> None:
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be finite and positive")
        if max_bytes <= 0 or max_bytes > MAX_FETCH_BYTES:
            raise ValueError(f"max_bytes must be between 1 and {MAX_FETCH_BYTES}")
        if transport is not None and not isinstance(transport, httpx2.MockTransport):
            raise ValueError("Only trusted, offline MockTransport hooks may be injected")
        self.user_agent = user_agent
        self.max_bytes = max_bytes
        self.timeout_s = timeout_s
        self._transport = transport

    def fetch(
        self,
        url: str,
        *,
        respect_robots: bool = True,
        cancelled: Callable[[], bool] | None = None,
    ) -> Fetched:
        """Fetch within one caller wait budget, including admission and cleanup.

        The deadline begins at entry. Under normal interpreter/OS scheduling, waiting
        ends at the deadline or within POLL_S of cancellation. The callback must be
        nonblocking. This is not a hard real-time guarantee against OS suspension,
        interpreter starvation or thread creation stalls.

        Startup, network IO, result reading and reaping run in a daemon supervisor.
        On timeout/cancellation the caller returns without awaiting OS cleanup; that
        supervisor retains its admission slot until the child is reaped and temporary
        files removed. At most four operations (including delayed cleanup) are admitted
        per process. A permanently stuck OS call sacrifices a slot, never spawns an
        unbounded replacement. Success is exposed only after cleanup and a final check.

        Injected transports are restricted to trusted offline MockTransport hooks.
        They have the same caller wait budget but no SSRF protection or forced thread
        termination; handlers must not perform network IO or persistence. A stuck hook
        retains a slot until it returns. Production networking uses the guarded child.
        """
        deadline = time.monotonic() + self.timeout_s
        if not isinstance(url, str):
            raise ValueError("Expected URL")
        check_url(url)
        return self._wait_for_result(url, respect_robots, cancelled, deadline)

    def read_pdf(self, path: Path, *, cancelled: Callable[[], bool] | None = None) -> Fetched:
        """Read an already workspace-authorized PDF in the same bounded child."""
        if self._transport is not None or not isinstance(path, Path):
            raise ValueError("Local PDF reading requires a path and no transport")
        return self._wait_for_result(
            path, False, cancelled, time.monotonic() + min(self.timeout_s, TIMEOUT_S)
        )

    def _wait_for_result(
        self,
        url: str | Path,
        respect_robots: bool,
        cancelled: Callable[[], bool] | None,
        deadline: float,
    ) -> Fetched:
        operation = _FetchOperation()

        def check() -> float:
            if cancelled is not None and cancelled():
                raise GeoProductError(ErrorCode.cancelled, "The fetch was cancelled.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise GeoProductError(ErrorCode.timeout, "The fetch deadline expired.")
            return remaining

        slots = _FETCH_SLOTS
        while not slots.acquire(timeout=min(check(), POLL_S)):
            pass
        try:
            check()
            supervisor = threading.Thread(
                target=self._supervise,
                args=(operation, deadline, url, respect_robots, slots),
                name="geoproduct-fetch-supervisor",
                daemon=True,
            )
            supervisor.start()
        except BaseException:
            slots.release()
            raise
        try:
            while not operation.done.wait(timeout=min(check(), POLL_S)):
                pass
            check()
            if operation.error is not None:
                raise operation.error
            assert operation.result is not None
            return operation.result
        finally:
            operation.stop.set()

    def _supervise(
        self,
        operation: _FetchOperation,
        deadline: float,
        url: str | Path,
        respect_robots: bool,
        slots: threading.BoundedSemaphore,
    ) -> None:
        process = None
        result_dir = None

        def stopped() -> bool:
            return operation.stop.is_set() or time.monotonic() >= deadline

        try:
            if stopped():
                return
            if self._transport is not None and isinstance(url, str):
                operation.result = self._fetch_in_process(url, respect_robots=respect_robots)
                return
            ctx = multiprocessing.get_context("spawn")
            result_dir = tempfile.TemporaryDirectory(prefix="geoproduct-fetch-")
            result_path = os.path.join(result_dir.name, "result")
            process = ctx.Process(
                target=_run_fetch_worker,
                args=(
                    _fetch_worker,
                    deadline,
                    (
                        result_path,
                        self.user_agent,
                        self.max_bytes,
                        self.timeout_s,
                        url,
                        respect_robots,
                    ),
                ),
                daemon=True,
            )
            if stopped():
                return
            process.start()
            while not stopped():
                process.join(timeout=POLL_S)
                if not process.is_alive():
                    if stopped():
                        return
                    if process.exitcode != 0:
                        raise ValueError("fetch worker exited unexpectedly")
                    operation.result = _read_result(
                        result_path, self.max_bytes, url if isinstance(url, Path) else None
                    )
                    return
        except GeoProductError as exc:
            operation.error = exc
        except BaseException as exc:
            operation.error = GeoProductError(
                ErrorCode.provider_unavailable,
                f"The fetch worker failed ({type(exc).__name__}).",
            )
        finally:
            # OS cleanup is best effort and asynchronous after failure. Never release
            # admission while a child or owned directory is still outstanding.
            while True:
                try:
                    if process is not None:
                        if process.pid is not None:
                            if process.is_alive():
                                process.terminate()
                            process.join(timeout=0.2)
                            if process.is_alive():
                                process.kill()
                                process.join()
                        process.close()
                        process = None
                    if result_dir is not None:
                        result_dir.cleanup()
                        result_dir = None
                    break
                except (OSError, ValueError):
                    # multiprocessing.active_children() in another thread can race
                    # with poll/join on POSIX. close() may briefly still see a live
                    # child; retry without losing ownership or releasing admission.
                    time.sleep(POLL_S)
            slots.release()
            operation.done.set()

    def _fetch_in_process(self, url: str, *, respect_robots: bool) -> Fetched:
        check_url(url)
        with httpx2.Client(
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout_s,
            follow_redirects=False,
            transport=self._transport or _GuardedTransport(),
            trust_env=False,
        ) as client:
            if respect_robots:
                self._check_robots(client, url)
            for _ in range(MAX_REDIRECTS + 1):
                page = self._get(client, url, self.max_bytes)
                if location := page.location:
                    url = check_url(urljoin(url, location))
                    if respect_robots:
                        self._check_robots(client, url)
                    continue
                return self._result(url, page)
        raise _refused(f"More than {MAX_REDIRECTS} redirects.", url)

    def _get(self, client: httpx2.Client, url: str, limit: int) -> _Page:
        try:
            with client.stream("GET", url) as response:
                declared = response.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > limit:
                    raise self._too_large(url, limit)
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > limit:
                        raise self._too_large(url, limit)
                    chunks.append(chunk)
                return _Page(response.status_code, response.headers, b"".join(chunks))
        except httpx2.TimeoutException:
            raise GeoProductError(
                ErrorCode.timeout,
                f"The server did not answer within {self.timeout_s:g} s.",
                details={"url": url[:500]},
            ) from None
        except httpx2.TransportError as exc:
            raise GeoProductError(
                ErrorCode.provider_unavailable,
                f"The URL could not be fetched ({type(exc).__name__}).",
                details={"url": url[:500]},
                hint="Check the address, or try again later.",
            ) from None

    def _result(self, url: str, page: _Page) -> Fetched:
        if page.status != 200:
            code = ErrorCode.not_found if page.status in (404, 410) else ErrorCode.provider_error
            raise GeoProductError(
                code,
                f"The server answered with HTTP {page.status}.",
                details={"url": url[:500], "status": page.status},
            )
        header = page.headers.get("content-type", "")
        content_type = header.split(";", 1)[0].strip().lower()
        kind = _kind(content_type, url)
        if kind is None:
            raise _refused(
                f"Content type '{content_type or 'none'}' is not accepted.",
                url,
                hint="Accepted: HTML, plain text, CSV, JSON, GeoJSON, XML and PDF.",
            )
        body = page.body
        text, info = (
            extract_pdf(body) if kind == "pdf" else (plain_text(body, kind, page.charset), None)
        )
        return Fetched(
            url=url,
            content_type=content_type or "application/octet-stream",
            kind=kind,
            body=body,
            sha256=hashlib.sha256(body).hexdigest(),
            retrieved_at=datetime.now(UTC),
            text=text,
            pdf=info,
        )

    def _check_robots(self, client: httpx2.Client, url: str) -> None:
        parts = urlsplit(url)
        robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
        try:
            page = self._get(client, robots_url, MAX_ROBOTS_BYTES)
        except GeoProductError as exc:
            if exc.code in (ErrorCode.policy_refused, ErrorCode.timeout, ErrorCode.cancelled):
                raise
            return
        if page.status in (401, 403):
            raise _refused("The site's robots.txt cannot be read; it forbids access.", url)
        if page.status != 200:
            return
        parser = RobotFileParser()
        parser.parse(page.body.decode("utf-8", errors="replace").splitlines())
        if not parser.can_fetch(self.user_agent, url):
            raise _refused(
                "The site's robots.txt does not allow fetching this URL.",
                url,
                hint="Cite the source without fetching it; its excerpts stay unchecked.",
            )

    @staticmethod
    def _too_large(url: str, limit: int) -> GeoProductError:
        return GeoProductError(
            ErrorCode.too_large,
            f"The document is larger than {limit // (1024 * 1024) or 1} MB.",
            details={"url": url[:500], "limit_bytes": limit},
        )
