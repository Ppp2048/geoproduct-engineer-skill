"""Offline discovery and first-use contracts for built-in providers."""

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from geoproduct.providers.base import Provider
from geoproduct.providers.fixture import FixtureProvider
from geoproduct.providers.registry import ProviderRegistry, builtin_providers


@pytest.mark.parametrize("selected", ["fixture", "nominatim", "overpass"])
def test_discovery_imports_only_selected_runtime(selected: str) -> None:
    script = """
import sys
from geoproduct.providers.registry import builtin_providers

def loaded():
    return {name for name in ("fixture", "nominatim", "overpass", "osm", "http")
            if "geoproduct.providers." + name in sys.modules}

from geoproduct.providers.base import Capability
from geoproduct.errors import GeoProductError

unconfigured = builtin_providers(env={})
for capability, code in [
    (Capability.geocode, "auth_missing"),
    (Capability.features, "capability_unsupported"),
]:
    try:
        unconfigured.require("nominatim", capability)
    except GeoProductError as exc:
        assert exc.code.value == code
    else:
        raise AssertionError("expected a refusal")
assert unconfigured.require_info("fixture", Capability.features).name == "fixture"
assert not loaded(), loaded()

env = {"GEOPRODUCT_USER_AGENT": "offline-test"}
registry = builtin_providers(env=env)
env.clear()
assert registry.names() == ["fixture", "nominatim", "overpass"]
infos = {info.name: info for info in registry.infos()}
assert not loaded(), loaded()
selected = sys.argv[1]
provider = registry.get(selected)
assert provider.info == infos[selected]
assert provider.info.configured
expected = {selected} if selected == "fixture" else {selected, "osm", "http"}
assert loaded() == expected, loaded()
assert registry.get(selected) is provider
"""
    subprocess.run([sys.executable, "-c", script, selected], check=True, timeout=60)


def test_concurrent_lookup_shares_provider_and_throttle() -> None:
    registry = builtin_providers(env={})
    gate = Barrier(8)

    def lookup(_: int) -> Provider:
        gate.wait(timeout=15)
        return registry.get("overpass")

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(lookup, range(8)))
    assert all(result is results[0] for result in results)


def test_pending_names_reserved_and_descriptions_defensive() -> None:
    registry = builtin_providers(env={})
    registry.infos()[0].capabilities.clear()
    with pytest.raises(ValueError, match="already registered"):
        registry.add(FixtureProvider())
    assert registry.infos()[0] == registry.get("fixture").info


def test_failed_initialization_does_not_poison_registry() -> None:
    registry = ProviderRegistry()
    fixture = FixtureProvider()
    attempts = 0

    def unstable() -> Provider:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("unavailable")
        return fixture

    registry._defer(fixture.info, unstable)
    with pytest.raises(RuntimeError, match="unavailable"):
        registry.get("fixture")
    assert registry.names() == ["fixture"]
    assert registry.get("fixture") is fixture
    assert attempts == 2
