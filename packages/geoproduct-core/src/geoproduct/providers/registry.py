"""Providers available to stages, looked up by name."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping
from threading import RLock
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import httpx2

    from geoproduct.providers.http import HttpClient, Throttle
from geoproduct.errors import GeoProductError
from geoproduct.providers import overture_settings
from geoproduct.providers.base import Capability, Provider, ProviderInfo, unsupported_capability
from geoproduct.providers.catalog import fixture_info, overture_info
from geoproduct.providers.settings import HttpSettings
from geoproduct.schemas import ErrorCode
from geoproduct.workspace import Workspace


class ProviderRegistry:
    def __init__(self, providers: Iterable[Provider] = ()) -> None:
        self._providers: dict[str, Provider] = {}
        self._pending: dict[str, tuple[Callable[[], ProviderInfo], Callable[[], Provider]]] = {}
        self._lock = RLock()
        for provider in providers:
            self.add(provider)

    def _reserve(self, name: str) -> None:
        if name in self._providers or name in self._pending:
            raise ValueError(f"provider already registered: {name}")

    def add(self, provider: Provider) -> None:
        name = provider.info.name
        with self._lock:
            self._reserve(name)
            self._providers[name] = provider

    def _defer(self, info: ProviderInfo, factory: Callable[[], Provider]) -> None:
        self._defer_described(lambda: info, factory)

    def _defer_described(
        self, describe: Callable[[], ProviderInfo], factory: Callable[[], Provider]
    ) -> None:
        with self._lock:
            name = describe().name
            self._reserve(name)
            self._pending[name] = (describe, factory)

    def get(self, name: str) -> Provider:
        # One instance per registry keeps a single throttle across concurrent calls.
        with self._lock:
            if name in self._providers:
                return self._providers[name]
            if name in self._pending:
                describe, factory = self._pending[name]
                info = describe()
                provider = factory()
                if provider.info != info:
                    raise ValueError(f"Provider metadata changed during initialization: {name}")
                self._providers[name] = provider
                del self._pending[name]
                return provider
            raise GeoProductError(
                ErrorCode.not_found,
                f"No provider is called '{name}'.",
                details={"provider": name, "available": self.names()},
                hint="Use one of the available providers.",
            ) from None

    def describe(self, name: str) -> ProviderInfo:
        """Return a detached description without activating a built-in."""
        with self._lock:
            info = self._pending[name][0]() if name in self._pending else self.get(name).info
            return info.model_copy(deep=True)

    def require_info(self, name: str, capability: Capability) -> ProviderInfo:
        """Check a planned use without creating clients or loading provider data."""
        with self._lock:
            if name in self._pending:
                info = self._pending[name][0]()
                if capability not in info.capabilities:
                    raise unsupported_capability(name, capability)
            else:
                provider = self.get(name)
                if not provider.supports(capability):
                    raise provider.unsupported_error(capability)
                info = provider.info
        if not info.configured:
            raise GeoProductError(
                ErrorCode.auth_missing,
                f"Provider '{name}' is not configured. {info.status_note or ''}".strip(),
                details={
                    "provider": name,
                    "credentials": list(info.credentials),
                    "settings": list(info.settings),
                },
                hint="Set the environment variables it lists, then try again.",
            )
        return info.model_copy(deep=True)

    def require(self, name: str, capability: Capability) -> Provider:
        self.require_info(name, capability)
        return self.get(name)

    def names(self) -> list[str]:
        with self._lock:
            return sorted(self._providers.keys() | self._pending.keys())

    def infos(self) -> list[ProviderInfo]:
        with self._lock:
            return [self.describe(name) for name in self.names()]


def default_providers() -> ProviderRegistry:
    """The providers that work offline, with no configuration."""

    return _local_providers(HttpSettings(), {}, None)


def _local_providers(
    settings: HttpSettings, env: Mapping[str, str], workspace: Workspace | None
) -> ProviderRegistry:
    catalog = overture_settings.from_env(env)

    def overture() -> Provider:
        from geoproduct.providers.overture import OvertureProvider

        return OvertureProvider(settings, catalog, workspace)

    def fixture() -> Provider:
        from geoproduct.providers.fixture import FixtureProvider

        return FixtureProvider()

    registry = ProviderRegistry()
    registry._defer(fixture_info(), fixture)
    registry._defer_described(lambda: overture_info(catalog), overture)
    return registry


def builtin_providers(
    workspace: Workspace | None = None,
    env: Mapping[str, str] | None = None,
    *,
    transport: httpx2.BaseTransport | None = None,
) -> ProviderRegistry:
    """Fixture, optional Overture, OSM and self-hosted routing configured by the operator.

    Nothing is sent over the network until a stage or tool calls a live provider. Without
    ``GEOPRODUCT_USER_AGENT`` the public endpoints are listed but not usable. ``transport``
    replaces the network in tests.
    """
    from geoproduct.providers import nominatim_settings, overpass_settings

    env = os.environ if env is None else env
    settings = HttpSettings.from_env(env, workspace)
    agent = settings.user_agent is not None
    url = nominatim_settings.endpoint_from_env(env)
    rate = nominatim_settings.rate_from_env(env, nominatim_settings.is_public(url))
    interpreter = overpass_settings.endpoint_from_env(env)
    timeout = overpass_settings.timeout_from_env(env)

    def client(name: str, throttle: Throttle) -> HttpClient:
        from geoproduct.providers.http import HttpClient

        return HttpClient(name, settings, throttle, transport=transport)

    def geocoder() -> Provider:
        from geoproduct.providers.nominatim import NominatimProvider

        return NominatimProvider(client, endpoint=url, rate=rate, user_agent_set=agent)

    def features() -> Provider:
        from geoproduct.providers.overpass import OverpassProvider

        return OverpassProvider(
            client, endpoint=interpreter, timeout_s=timeout, user_agent_set=agent
        )

    from geoproduct.providers import routing_settings, stac_settings
    from geoproduct.providers.catalog import routing_info, stac_info

    stac_config = stac_settings.from_env(env)

    def stac() -> Provider:
        from geoproduct.providers.stac import StacProvider

        return StacProvider(stac_config, settings, transport)

    config = routing_settings.from_env(env)

    def routing() -> Provider:
        from geoproduct.providers.routing import RoutingProvider

        return RoutingProvider(config, settings, transport)

    registry = _local_providers(settings, env, workspace)
    registry._defer(routing_info(config), routing)
    registry._defer_described(lambda: stac_info(stac_config), stac)
    registry._defer(nominatim_settings.describe(url, rate, agent), geocoder)
    registry._defer(overpass_settings.describe(interpreter, timeout, agent), features)
    return registry
