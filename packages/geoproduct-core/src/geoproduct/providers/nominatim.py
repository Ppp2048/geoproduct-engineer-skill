"""``nominatim``: geocoding and reverse geocoding with OpenStreetMap data.

The public instance (nominatim.openstreetmap.org) has a strict usage policy: at most one
request per second, an identifying User-Agent, caching, attribution, and no bulk geocoding.
This provider enforces it: requests are throttled and cached, the provider stays unusable
until ``GEOPRODUCT_USER_AGENT`` is set, and a pipeline may geocode at most
:data:`PUBLIC_MAX_BATCH` records per run against the public instance.

Point ``GEOPRODUCT_NOMINATIM_URL`` at a self-hosted instance to lift the batch limit; its
rate can then be raised with ``GEOPRODUCT_NOMINATIM_RATE``.

Nominatim returns no relevance score, so candidates carry ``score=None``. The
``geocode.records`` stage therefore treats several candidates for one query as ambiguous
and leaves the record unresolved, listing them.
"""

import math
from collections.abc import Mapping
from typing import Any, Final

from geoproduct.errors import GeoProductError
from geoproduct.geo.coordinates import validate_position
from geoproduct.geo.metric import haversine_m
from geoproduct.geo.shapes import area_shape
from geoproduct.providers import osm
from geoproduct.providers.base import (
    GeocodeCandidate,
    GeocodeQuery,
    Provider,
    ProviderInfo,
    ProviderResult,
    ReverseGeocodeQuery,
)
from geoproduct.providers.http import (
    ClientFactory,
    HttpClient,
    HttpResult,
    Throttle,
)
from geoproduct.providers.nominatim_settings import ENV_RATE as ENV_RATE
from geoproduct.providers.nominatim_settings import ENV_URL as ENV_URL
from geoproduct.providers.nominatim_settings import PUBLIC_MAX_BATCH as PUBLIC_MAX_BATCH
from geoproduct.providers.nominatim_settings import PUBLIC_URL as PUBLIC_URL
from geoproduct.providers.nominatim_settings import TERMS_URL as TERMS_URL
from geoproduct.providers.nominatim_settings import describe
from geoproduct.providers.nominatim_settings import endpoint_from_env as endpoint_from_env
from geoproduct.providers.nominatim_settings import is_public as is_public
from geoproduct.providers.nominatim_settings import rate_from_env as rate_from_env
from geoproduct.schemas import Address, ErrorCode, LocationKind

LOCALITY_KEYS: Final = ("city", "town", "village", "hamlet", "municipality", "suburb")


class NominatimProvider(Provider):
    def __init__(
        self,
        client_factory: ClientFactory,
        *,
        endpoint: str = PUBLIC_URL,
        rate: float = 1.0,
        user_agent_set: bool = True,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.public = is_public(self.endpoint)
        self._info = describe(self.endpoint, rate, user_agent_set)
        self.client: HttpClient = client_factory("nominatim", Throttle(rate, 1))

    @property
    def info(self) -> ProviderInfo:
        return self._info

    def geocode(self, query: GeocodeQuery) -> ProviderResult[GeocodeCandidate]:
        params = {
            "q": query.text,
            "format": "jsonv2",
            "limit": str(query.limit),
            "addressdetails": "1",
        }
        if query.country_codes:
            params["countrycodes"] = ",".join(query.country_codes)
        if query.bias is not None:
            west, south, east, north = area_shape(query.bias).bounds
            params["viewbox"] = f"{west:.7f},{north:.7f},{east:.7f},{south:.7f}"
        if query.language:
            params["accept-language"] = query.language
        result = self.client.get_json(f"{self.endpoint}/search", params)
        if not isinstance(result.data, list) or not all(isinstance(x, dict) for x in result.data):
            raise GeoProductError(
                ErrorCode.provider_error, "Nominatim returned an invalid search response."
            )
        items = result.data
        candidates = [c for item in items if (c := candidate(item)) is not None]
        return self._result(candidates, result, truncated=len(items) >= query.limit)

    def reverse_geocode(self, query: ReverseGeocodeQuery) -> ProviderResult[GeocodeCandidate]:
        params = {
            "lat": f"{query.lat:.7f}",
            "lon": f"{query.lon:.7f}",
            "format": "jsonv2",
            "addressdetails": "1",
            "zoom": "18",
        }
        if query.language:
            params["accept-language"] = query.language
        result = self.client.get_json(f"{self.endpoint}/reverse", params)
        if not isinstance(result.data, dict):
            raise GeoProductError(
                ErrorCode.provider_error, "Nominatim returned an invalid reverse response."
            )
        found = candidate(result.data)
        return self._result([found] if found else [], result, truncated=False)

    def _result(
        self, items: list[GeocodeCandidate], result: HttpResult, *, truncated: bool
    ) -> ProviderResult[GeocodeCandidate]:
        return ProviderResult[GeocodeCandidate](
            items=items,
            provider="nominatim",
            licence=osm.LICENCE,
            attribution=self._info.attribution,
            retrieved_at=result.retrieved_at,
            from_cache=result.from_cache,
            request_count=result.requests,
            truncated=truncated,
        )


def candidate(item: Mapping[str, Any]) -> GeocodeCandidate | None:
    """A candidate from one Nominatim ``jsonv2`` result; ``None`` for an error answer."""
    if "error" in item and "lat" not in item and "lon" not in item:
        return None
    try:
        if isinstance(item["lat"], bool) or isinstance(item["lon"], bool):
            raise ValueError("boolean coordinate")
        lat, lon = float(item["lat"]), float(item["lon"])
        validate_position((lon, lat))
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise GeoProductError(
            ErrorCode.provider_error, "Nominatim returned invalid coordinates."
        ) from exc
    details = item.get("address")
    if details is None:
        details = {}
    if not isinstance(details, Mapping):
        raise GeoProductError(ErrorCode.provider_error, "Nominatim returned an invalid address.")
    found = _address(details)
    try:
        rank = int(item.get("place_rank") or 0)
    except (TypeError, ValueError, OverflowError) as exc:
        raise GeoProductError(
            ErrorCode.provider_error, "Nominatim returned an invalid place rank."
        ) from exc
    if found is not None and found.house_number:
        kind = LocationKind.address_point
    elif rank >= 28:
        kind = LocationKind.centroid
    else:
        kind = LocationKind.approximate
    bbox, precision = _extent(item.get("boundingbox"))
    category = f"{item.get('category')}={item.get('type')}" if item.get("category") else None
    if item.get("osm_type") and "osm_id" not in item:
        raise GeoProductError(
            ErrorCode.provider_error, "Nominatim returned an incomplete OSM reference."
        )
    ref = f"{item['osm_type']}/{item['osm_id']}" if item.get("osm_type") else None
    label = str(item.get("display_name") or item.get("name") or f"{lat:.6f}, {lon:.6f}")
    return GeocodeCandidate(
        label=label[:200],
        lon=lon,
        lat=lat,
        kind=kind,
        precision_m=precision,
        score=None,
        category=category[:200] if category else None,
        address=found,
        bbox=bbox,
        provider_ref=ref,
    )


def _address(details: Mapping[str, Any]) -> Address | None:
    country = str(details.get("country_code") or "").upper()
    fields = {
        "house_number": details.get("house_number"),
        "street": details.get("road") or details.get("pedestrian") or details.get("footway"),
        "locality": next((details[k] for k in LOCALITY_KEYS if details.get(k)), None),
        "region": details.get("state") or details.get("province") or details.get("county"),
        "postcode": details.get("postcode"),
        "country_code": country if len(country) == 2 and country.isalpha() else None,
    }
    fields = {k: str(v)[:200] for k, v in fields.items() if v}
    return Address.model_validate(fields) if fields else None


def _extent(box: Any) -> tuple[tuple[float, float, float, float] | None, float | None]:
    """The result's bounding box, and half its diagonal in metres as the precision."""
    if box is None:
        return None, None
    try:
        if not isinstance(box, (list, tuple)) or any(isinstance(v, bool) for v in box):
            raise ValueError("invalid bounding box")
        south, north, west, east = (float(v) for v in box)
        validate_position((west, south))
        validate_position((east, north))
        if south > north:
            raise ValueError("south exceeds north")
    except (TypeError, ValueError, OverflowError) as exc:
        raise GeoProductError(
            ErrorCode.provider_error, "Nominatim returned an invalid bounding box."
        ) from exc
    half_diagonal = haversine_m(west, south, east, north) / 2
    precision = max(1.0, round(half_diagonal, 0)) if math.isfinite(half_diagonal) else None
    return (west, south, east, north), precision
