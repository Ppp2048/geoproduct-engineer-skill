"""Operator-owned endpoint and graph declaration. No endpoint in a pipeline."""

import re
from collections.abc import Mapping

from geoproduct.errors import GeoProductError
from geoproduct.providers.settings import endpoint_from_env
from geoproduct.schemas import ErrorCode

KEYS = [
    "GEOPRODUCT_ROUTING_" + k
    for k in ("URL", "ENGINE", "PROFILE", "DATA_VERSION", "LICENCE", "ATTRIBUTION")
]
PROFILES = {
    "osrm": ("driving", "cycling", "walking"),
    "valhalla": ("auto", "bicycle", "pedestrian"),
}
LIMIT = 100


def from_env(env: Mapping[str, str]) -> dict[str, str]:
    url = endpoint_from_env(env, KEYS[0], "")
    config = {k.removeprefix("GEOPRODUCT_ROUTING_").lower(): env.get(k, "").strip() for k in KEYS}
    config["url"] = url
    if (
        len(url) > 160
        or any(ch.isspace() or ch in chr(92) + "?#" for ch in url)
        or any(len(v) > 200 or not v.isprintable() for v in config.values())
        or (config["engine"] and config["engine"] not in PROFILES)
        or (config["profile"] and config["profile"] not in PROFILES.get(config["engine"], ()))
        or (
            config["data_version"]
            and not re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", config["data_version"])
        )
    ):
        raise GeoProductError(
            ErrorCode.invalid_input,
            "Invalid GEOPRODUCT_ROUTING configuration. Check endpoint and graph settings.",
        )
    for field in ("licence", "attribution", "data_version"):
        if config[field].casefold() in {
            "unknown",
            "none",
            "unspecified",
            "n/a",
            "unverified",
            "pending",
        }:
            raise GeoProductError(
                ErrorCode.invalid_input,
                "Routing requires known graph rights, attribution and version.",
            )
    return config
