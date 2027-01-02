"""Self-hosted routing only. Validate provider responses before caching them."""

import json
from dataclasses import replace
from decimal import Decimal
from typing import Any

import httpx2
import shapely

from geoproduct.engine.fingerprint import sha256_json
from geoproduct.errors import GeoProductError
from geoproduct.geo.antimeridian_v3 import normalize_feature_collection
from geoproduct.geo.coordinates import validate_finite_number, validate_geometry, validate_position
from geoproduct.geo.shapes import to_shape
from geoproduct.providers.base import Capability, Provider, ProviderInfo, ProviderResult
from geoproduct.providers.catalog import routing_info
from geoproduct.providers.http import HttpClient, Throttle
from geoproduct.providers.settings import HttpSettings
from geoproduct.schemas import Contract, ErrorCode
from geoproduct.schemas._base import ShortText
from geoproduct.schemas.geometry import PolygonalGeometry


class Estimate(Contract):
    distance_m: float | None = None
    duration_s: float | None = None
    polygon: PolygonalGeometry | None = None
    reported_version: ShortText | None = None


def _number(value: Any) -> float:
    validate_finite_number(value)
    if value < 0:
        raise ValueError
    return float(value)


def _parse(raw: Any, engine: str, minutes: int | None) -> Estimate:
    if not isinstance(raw, dict) or "error" in raw or "error_code" in raw:
        raise ValueError
    if minutes is not None:
        if (
            raw["type"] != "FeatureCollection"
            or not isinstance(raw["features"], list)
            or not raw["features"]
            or "crs" in raw
        ):
            raise ValueError
        polygons: list[Any] = []
        for feature in raw["features"]:
            properties = feature["properties"]
            if (
                feature["type"] != "Feature"
                or properties["metric"] != "time"
                or _number(properties["contour"]) != minutes
                or "crs" in feature
                or "crs" in feature["geometry"]
            ):
                raise ValueError
            geom = feature["geometry"]
            validate_geometry(geom)
            if geom["type"] not in ("Polygon", "MultiPolygon"):
                raise ValueError
            polygons.extend(
                [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
            )
        geometry = {"type": "MultiPolygon", "coordinates": polygons}
        _, report = normalize_feature_collection(
            {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": geometry}]},
            lambda: None,
        )
        if report["changed_features"] or shapely.get_coordinate_dimension(to_shape(geometry)) != 2:
            raise ValueError
        return Estimate.model_validate({"polygon": geometry})
    if engine == "osrm":
        if raw["code"] != "Ok" or not isinstance(raw["routes"], list) or len(raw["routes"]) != 1:
            raise ValueError
        route = raw["routes"][0]
        return Estimate(
            distance_m=_number(route["distance"]),
            duration_s=_number(route["duration"]),
            reported_version=raw.get("data_version"),
        )
    trip = raw["trip"]
    if type(trip["status"]) is not int or trip["status"] != 0 or trip["units"] != "kilometers":
        raise ValueError
    summary = trip["summary"]
    return Estimate(
        distance_m=_number(_number(summary["length"]) * 1000), duration_s=_number(summary["time"])
    )


def _decode_path(encoded: str) -> list[tuple[float, float]]:
    """Valhalla single-leg polyline6, in geographic longitude/latitude order."""
    if not isinstance(encoded, str) or not 4 <= len(encoded) <= 100_000:
        raise ValueError("Invalid Valhalla polyline6")
    coords = []
    lat = lon = index = 0

    def delta() -> int:
        nonlocal index
        value = 0
        for shift in range(0, 30, 5):
            if index >= len(encoded):
                raise ValueError("Invalid Valhalla polyline6")
            part = ord(encoded[index]) - 63
            index += 1
            if not 0 <= part <= 63:
                raise ValueError("Invalid Valhalla polyline6")
            value |= (part & 31) << shift
            if part < 32:
                return ~(value >> 1) if value & 1 else value >> 1
        raise ValueError("Invalid Valhalla polyline6")

    while index < len(encoded):
        lat += delta()
        lon += delta()
        point = (lon / 1e6, lat / 1e6)
        validate_position(point)
        coords.append(point)
        if len(coords) > 5000:
            raise ValueError("Invalid Valhalla polyline6")
    if len(coords) < 2 or len(set(coords)) < 2:
        raise ValueError("Invalid Valhalla polyline6")
    return coords


class RoutingProvider(Provider):
    def __init__(
        self, config: dict[str, str], settings: HttpSettings, transport: httpx2.BaseTransport | None
    ):
        self._info = routing_info(config)
        self._config = dict(config)
        cache = settings.cache_dir
        if cache:
            cache = cache / sha256_json(config)
        self._client = HttpClient(
            "routing",
            replace(settings, cache_dir=cache, max_bytes=min(settings.max_bytes, 2_000_000)),
            Throttle(2),
            transport=transport,
        )

    @property
    def info(self) -> ProviderInfo:
        return self._info.model_copy(deep=True)

    def verify(self, engine: str, profile: str, version: str, operation: Capability) -> None:
        if not self._info.configured:
            raise GeoProductError(
                ErrorCode.auth_missing, "Configure the self-hosted routing graph first."
            )
        if not self.supports(operation):
            raise self.unsupported_error(operation)
        if (engine, profile, version) != tuple(
            self._config[k] for k in ("engine", "profile", "data_version")
        ):
            raise GeoProductError(
                ErrorCode.invalid_input,
                "Routing engine, profile or graph version differs from operator configuration.",
            )

    def query(
        self,
        origin: tuple[float, float],
        destination: tuple[float, float] | None,
        minutes: int | None,
    ) -> ProviderResult[Estimate]:
        return self._query(origin, destination, minutes, None)

    def route_with_path(
        self,
        origin: tuple[float, float],
        destination: tuple[float, float],
        *,
        exclude: list[tuple[float, float]] | None = None,
        half_width: float = 0.0005,
    ) -> tuple[ProviderResult[Estimate], list[tuple[float, float]]]:
        """Return timing and path from the same validated Valhalla response."""
        if self._config["engine"] != "valhalla":
            raise GeoProductError(ErrorCode.invalid_input, "Path verification requires Valhalla.")
        paths: list[list[tuple[float, float]]] = []
        rings = []
        if exclude:
            if len(exclude) > 8 or not 0.0001 <= half_width <= 0.002:
                raise ValueError("Invalid exclusion budget")
            for x, y in exclude:
                validate_position([x, y])
                w = half_width
                ring = [
                    (x - w, y - w),
                    (x + w, y - w),
                    (x + w, y + w),
                    (x - w, y + w),
                    (x - w, y - w),
                ]
                for point in ring:
                    validate_position(point)
                rings.append(ring)
        result = self._query(origin, destination, None, paths, rings)
        return result, paths[0]

    def _query(
        self,
        origin: tuple[float, float],
        destination: tuple[float, float] | None,
        minutes: int | None,
        paths: list[list[tuple[float, float]]] | None,
        rings: list[list[tuple[float, float]]] | None = None,
    ) -> ProviderResult[Estimate]:
        config = self._config
        engine, profile = config["engine"], config["profile"]
        self.verify(
            engine,
            profile,
            config["data_version"],
            Capability.route if minutes is None else Capability.isochrone,
        )
        points = [origin]
        if destination is not None:
            points.append(destination)
        try:
            if (minutes is None) == (destination is None) or (
                minutes is not None and (type(minutes) is not int or not 1 <= minutes <= 60)
            ):
                raise ValueError
            for point in points:
                validate_position(point)
                if len(point) != 2:
                    raise ValueError
        except ValueError as exc:
            raise GeoProductError(
                ErrorCode.invalid_input, "Invalid route points or contour time."
            ) from exc
        if engine == "osrm":
            coords = ";".join(f"{Decimal(str(x)):f},{Decimal(str(y)):f}" for x, y in points)
            path = f"/route/v1/{profile}/{coords}"
            params = {"overview": "false", "steps": "false", "alternatives": "false"}
        else:
            payload: dict[str, Any] = {
                "locations": [{"lon": x, "lat": y} for x, y in points],
                "costing": profile,
            }
            path = "/route"
            if minutes is not None:
                path = "/isochrone"
                payload.update(contours=[{"time": minutes}], polygons=True, denoise=0)
            else:
                payload.update(units="kilometers")
                if paths is not None:
                    payload.update(shape_format="polyline6")
                    if rings:
                        payload.update(exclude_polygons=rings)
            params = {"json": json.dumps(payload, allow_nan=False, separators=(",", ":"))}

        parsed: list[Estimate] = []

        def check(data: Any) -> GeoProductError | None:
            try:
                estimate = _parse(data, engine, minutes)
                if paths is not None:
                    legs = data["trip"]["legs"]
                    if not isinstance(legs, list) or len(legs) != 1:
                        raise ValueError
                    paths.append(_decode_path(legs[0]["shape"]))
                parsed.append(estimate)
            except (
                KeyError,
                ValueError,
                TypeError,
                IndexError,
                OverflowError,
                shapely.errors.GEOSException,
            ):
                return GeoProductError(
                    ErrorCode.provider_error,
                    "No usable route or invalid routing response. Check graph and units.",
                )
            return None

        try:
            response = self._client.get_json(config["url"] + path, params, check=check)
        except GeoProductError as exc:
            # Error pages can echo coordinates and private graph details.
            raise GeoProductError(exc.code, str(exc), details={"provider": "routing"}) from None
        return ProviderResult[Estimate](
            items=parsed,
            provider="routing",
            retrieved_at=response.retrieved_at,
            from_cache=response.from_cache,
            request_count=response.requests,
        )
