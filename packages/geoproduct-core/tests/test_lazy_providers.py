"""Offline discovery and first-use contracts for built-in providers."""

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from geoproduct.providers.base import Provider
from geoproduct.providers.fixture import FixtureProvider
from geoproduct.providers.registry import ProviderRegistry, builtin_providers


@pytest.mark.parametrize(
    "selected", ["fixture", "nominatim", "overpass", "overture", "routing", "stac"]
)
def test_discovery_imports_only_selected_runtime(selected: str) -> None:
    script = """
import sys
from geoproduct.providers.registry import builtin_providers

def loaded():
    return {name for name in ("fixture", "nominatim", "overpass", "overture", "routing",
                                "stac", "osm", "http")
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
assert registry.names() == [
    "fixture", "nominatim", "overpass", "overture", "routing", "stac"]
infos = {info.name: info for info in registry.infos()}
assert not loaded(), loaded()
selected = sys.argv[1]
provider = registry.get(selected)
assert provider.info == infos[selected]
if selected == "overture":
    expected = {"overture", "http"}
elif selected=="stac":
    assert not provider.info.configured
    assert "rasterio" not in sys.modules
    expected={"stac","http"}
elif selected == "routing":
    assert not provider.info.configured
    expected={"routing","http"}
else:
    assert provider.info.configured
    expected = {selected} if selected == "fixture" else {selected, "osm", "http"}
assert not any(m == "duckdb" or m.startswith("duckdb_extension_") for m in sys.modules)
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


def test_overture_without_extra_is_discoverable() -> None:
    script = """
import importlib.util
import sys
from geoproduct.providers.registry import builtin_providers, default_providers
from geoproduct.providers.base import Capability
from geoproduct.errors import GeoProductError

original = importlib.util.find_spec
importlib.util.find_spec = lambda name: None if name.startswith("duckdb") else original(name)
for registry in (default_providers(), builtin_providers(env={})):
    assert "overture" in registry.names()
    assert not registry.describe("overture").configured
    try:
        registry.require("overture", Capability.features)
    except GeoProductError as exc:
        assert exc.code.value == "auth_missing"
        assert "geoproduct-core[overture]" in str(exc)
    else:
        raise AssertionError("missing dependency permitted")
    assert "geoproduct.providers.overture" not in sys.modules
    assert "duckdb" not in sys.modules
"""
    subprocess.run([sys.executable, "-c", script], check=True, timeout=60)


def test_overture_catalogue_is_captured_before_first_use() -> None:
    import json

    key = "GEOPRODUCT_OVERTURE_CATALOG"
    env = {key: json.dumps({"release": "2026-01-01.0", "network": True, "themes": {}})}
    registry = builtin_providers(env=env)
    env.clear()
    assert registry.describe("overture").network
    assert registry.get("overture").info.network
