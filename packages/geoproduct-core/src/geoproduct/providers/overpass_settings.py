"""Endpoint policy and discovery metadata. No provider construction."""

from collections.abc import Mapping
from typing import Final

from geoproduct.errors import GeoProductError
from geoproduct.providers import catalog
from geoproduct.providers.base import Capability, ProviderInfo, UsagePolicy
from geoproduct.providers.settings import ENV_USER_AGENT, same_host
from geoproduct.providers.settings import endpoint_from_env as _endpoint
from geoproduct.schemas import ErrorCode, SourceType

ENV_URL: Final = "GEOPRODUCT_OVERPASS_URL"
ENV_TIMEOUT: Final = "GEOPRODUCT_OVERPASS_TIMEOUT_S"
PUBLIC_URL: Final = "https://overpass-api.de/api/interpreter"
DEFAULT_TIMEOUT_S: Final = 90
TERMS_URL: Final = "https://wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances"


def endpoint_from_env(env: Mapping[str, str]) -> str:
    return _endpoint(env, ENV_URL, PUBLIC_URL)


def timeout_from_env(env: Mapping[str, str]) -> int:
    text = env.get(ENV_TIMEOUT, "").strip()
    if not text:
        return DEFAULT_TIMEOUT_S
    if not text.isdigit() or not 10 <= int(text) <= 900:
        raise GeoProductError(
            ErrorCode.invalid_input, f"{ENV_TIMEOUT} must be a whole number from 10 to 900."
        )
    return int(text)


def describe(endpoint: str, timeout_s: int, user_agent_set: bool) -> ProviderInfo:
    public = same_host(endpoint, PUBLIC_URL)
    configured = user_agent_set or not public
    return ProviderInfo(
        name="overpass",
        title="Overpass API (OpenStreetMap features)",
        capabilities=[Capability.features, Capability.buildings],
        source_type=SourceType.osm,
        licence=catalog.LICENCE,
        attribution=f"{catalog.ATTRIBUTION} ({catalog.COPYRIGHT_URL})",
        endpoint=endpoint,
        network=True,
        policy=UsagePolicy(
            max_requests_per_second=1.0,
            max_concurrency=1,
            bulk_allowed=True,
            requires_user_agent=public,
            terms_url=TERMS_URL if public else None,
            notes=f"One query at a time, each limited to {timeout_s} s on the server. "
            "Results are cached in the workspace.",
        ),
        settings=[ENV_USER_AGENT, ENV_URL, ENV_TIMEOUT],
        configured=configured,
        status_note=None
        if configured
        else f"The public instance requires an identifying {ENV_USER_AGENT}.",
    )
