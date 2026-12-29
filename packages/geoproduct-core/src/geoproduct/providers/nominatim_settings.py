"""Endpoint policy and discovery metadata. No provider construction."""

from collections.abc import Mapping
from typing import Final

from geoproduct.errors import GeoProductError
from geoproduct.providers import catalog
from geoproduct.providers.base import Capability, ProviderInfo, UsagePolicy
from geoproduct.providers.settings import ENV_USER_AGENT, same_host
from geoproduct.providers.settings import endpoint_from_env as _endpoint
from geoproduct.schemas import ErrorCode, SourceType

ENV_URL: Final = "GEOPRODUCT_NOMINATIM_URL"
ENV_RATE: Final = "GEOPRODUCT_NOMINATIM_RATE"
PUBLIC_URL: Final = "https://nominatim.openstreetmap.org"
PUBLIC_MAX_BATCH: Final = 100
"""Our own cap for one run against the public instance, which does not allow bulk use."""
TERMS_URL: Final = "https://operations.osmfoundation.org/policies/nominatim/"


def endpoint_from_env(env: Mapping[str, str]) -> str:
    return _endpoint(env, ENV_URL, PUBLIC_URL)


def is_public(endpoint: str) -> bool:
    """The OSMF instance, however its URL is written (case, scheme, trailing slash)."""
    return same_host(endpoint, PUBLIC_URL)


def rate_from_env(env: Mapping[str, str], public: bool) -> float:
    text = env.get(ENV_RATE, "").strip()
    if not text or public:
        return 1.0
    try:
        rate = float(text)
    except ValueError:
        rate = 0.0
    if not 0 < rate <= 100:
        raise GeoProductError(
            ErrorCode.invalid_input,
            f"{ENV_RATE} must be a number of requests per second above 0 and at most 100.",
        )
    return rate


def describe(endpoint: str, rate: float, user_agent_set: bool) -> ProviderInfo:
    public = is_public(endpoint)
    policy = UsagePolicy(
        max_requests_per_second=rate,
        max_concurrency=1,
        bulk_allowed=not public,
        max_batch=PUBLIC_MAX_BATCH if public else None,
        requires_user_agent=public,
        terms_url=TERMS_URL if public else None,
        notes="Results are cached in the workspace; repeated queries are not sent again.",
    )
    configured = user_agent_set or not public
    return ProviderInfo(
        name="nominatim",
        title="Nominatim (OpenStreetMap geocoder)",
        capabilities=[Capability.geocode, Capability.reverse_geocode],
        source_type=SourceType.osm,
        licence=catalog.LICENCE,
        attribution=f"{catalog.ATTRIBUTION} ({catalog.COPYRIGHT_URL})",
        endpoint=endpoint,
        network=True,
        policy=policy,
        settings=[ENV_USER_AGENT, ENV_URL, ENV_RATE],
        configured=configured,
        status_note=None
        if configured
        else f"The public instance requires an identifying {ENV_USER_AGENT}.",
    )
