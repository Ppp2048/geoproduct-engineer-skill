"""Validate provider configuration without importing runtime clients."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final
from urllib.parse import urlsplit

from geoproduct import __version__
from geoproduct.errors import GeoProductError
from geoproduct.schemas.errors import ErrorCode
from geoproduct.workspace import Workspace

MAX_RESPONSE_BYTES: Final = 50 * 1024 * 1024
ENV_USER_AGENT: Final = "GEOPRODUCT_USER_AGENT"
ENV_CACHE_TTL_HOURS: Final = "GEOPRODUCT_CACHE_TTL_HOURS"
DEFAULT_CACHE_TTL_HOURS: Final = 24 * 7

_USER_AGENT = re.compile(r"^[\x20-\x7e]{3,200}$")


def endpoint_from_env(env: Mapping[str, str], variable: str, default: str) -> str:
    """A provider endpoint from the environment, or ``default`` when it is not set.

    The URL is shown in the providers resource and recorded in run manifests, so it may not
    carry a user name, password, query or fragment, where a key could hide. The value is
    never repeated in the error.
    """
    text = env.get(variable, "").strip()
    if not text:
        return default
    try:
        parts = urlsplit(text)
        valid = (
            parts.scheme in ("http", "https")
            and bool(parts.hostname)
            and parts.username is None
            and parts.password is None
            and not parts.query
            and not parts.fragment
        )
        _ = parts.port  # raises ValueError for a malformed port
    except ValueError:
        valid = False
    if not valid:
        raise GeoProductError(
            ErrorCode.invalid_input,
            f"{variable} must be an http or https URL with a host, and no user name, "
            "password, query or fragment.",
            hint="Keep credentials out of endpoint URLs; GeoProduct never sends any.",
        )
    return text.rstrip("/")


def same_host(url: str, other: str) -> bool:
    """Whether two URLs name the same host, ignoring case, scheme, port and path."""
    return urlsplit(url).hostname == urlsplit(other).hostname


@dataclass(frozen=True)
class HttpSettings:
    user_agent: str | None = None
    """Identifies the application to the services; ``None`` when not configured."""
    cache_dir: Path | None = None
    """Where responses are cached; ``None`` disables the cache."""
    cache_ttl_s: float = DEFAULT_CACHE_TTL_HOURS * 3600.0
    timeout_s: float = 30.0
    max_bytes: int = MAX_RESPONSE_BYTES
    max_retries: int = 2
    max_retry_wait_s: float = 10.0
    """Longer waits are left to the caller (the engine retries stages with backoff)."""

    @classmethod
    def from_env(cls, env: Mapping[str, str], workspace: Workspace | None) -> "HttpSettings":
        agent = env.get(ENV_USER_AGENT, "").strip() or None
        if agent is not None and not _USER_AGENT.match(agent):
            raise GeoProductError(
                ErrorCode.invalid_input,
                f"{ENV_USER_AGENT} must be 3 to 200 printable ASCII characters.",
                hint="For example: 'my-project/1.0 (contact: you@example.org)'.",
            )
        ttl_hours = float(DEFAULT_CACHE_TTL_HOURS)
        if text := env.get(ENV_CACHE_TTL_HOURS, "").strip():
            try:
                ttl_hours = float(text)
            except ValueError:
                ttl_hours = -1.0
            if not 0 <= ttl_hours <= 24 * 365:
                raise GeoProductError(
                    ErrorCode.invalid_input,
                    f"{ENV_CACHE_TTL_HOURS} must be a number of hours from 0 to 8760.",
                    hint="Use 0 to turn the response cache off.",
                )
        cache_dir = None
        if workspace is not None and ttl_hours > 0:
            cache_dir = workspace.path("cache", "http")
        return cls(user_agent=agent, cache_dir=cache_dir, cache_ttl_s=ttl_hours * 3600.0)

    def header(self) -> str | None:
        if self.user_agent is None:
            return None
        return f"{self.user_agent} geoproduct-core/{__version__}"
