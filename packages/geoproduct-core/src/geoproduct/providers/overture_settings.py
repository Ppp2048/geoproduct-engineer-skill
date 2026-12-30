"""Snapshot the operator catalogue and probe extras without importing DuckDB."""

import importlib.util
from collections.abc import Mapping

from pydantic import StrictBool, ValidationError

from geoproduct.errors import GeoProductError
from geoproduct.providers.base import Release, Theme
from geoproduct.schemas import Contract, ErrorCode
from geoproduct.schemas._base import ShortText, Text

ENV_CATALOG = "GEOPRODUCT_OVERTURE_CATALOG"
EXTRA = "Install geoproduct-core[overture] for DuckDB, spatial and httpfs."
MODULES = ("duckdb", "duckdb_extension_spatial", "duckdb_extension_httpfs")


class Terms(Contract):
    licence: ShortText
    attribution: Text


class Catalog(Contract):
    release: Release
    themes: dict[Theme, Terms]
    directory: str | None = None
    network: StrictBool = False
    spatial_index: StrictBool = False


def from_env(env: Mapping[str, str]) -> Catalog | None:
    raw = env.get(ENV_CATALOG)
    if not raw:
        return None
    try:
        return Catalog.model_validate_json(raw)
    except ValidationError:
        raise GeoProductError(
            ErrorCode.policy_refused,
            "Invalid Overture catalogue. Review release and theme settings.",
        ) from None


def installed() -> bool:
    return all(importlib.util.find_spec(module) is not None for module in MODULES)
