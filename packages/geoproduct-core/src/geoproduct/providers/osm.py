"""Turning OpenStreetMap elements and tags into records, footprints and addresses.

Used by the Nominatim and Overpass providers. Nothing here guesses: a value that cannot be
read from the tags as stated (a height of "about 12 m", a country that is not a two-letter
code) is left out of the typed fields and kept only as the raw tag.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final, cast

import shapely
from shapely.geometry import LineString, MultiLineString, MultiPoint, Point, Polygon, mapping
from shapely.geometry.base import BaseGeometry

from geoproduct.geo.coordinates import validate_geometry, validate_position
from geoproduct.geo.shapes import from_shape
from geoproduct.providers.base import BuildingFootprint
from geoproduct.providers.catalog import ATTRIBUTION as ATTRIBUTION
from geoproduct.providers.catalog import COPYRIGHT_URL as COPYRIGHT_URL
from geoproduct.providers.catalog import LICENCE as LICENCE
from geoproduct.schemas import Address, LocationKind, Record

CATEGORY_KEYS: Final = (
    "amenity",
    "shop",
    "office",
    "healthcare",
    "tourism",
    "leisure",
    "craft",
    "emergency",
    "railway",
    "aeroway",
    "highway",
    "public_transport",
    "man_made",
    "historic",
    "power",
    "building",
    "landuse",
    "natural",
    "place",
    "boundary",
)
"""Which tag names a record's category, in order of preference after the queried keys."""

AREA_KEYS: Final = frozenset(
    {
        "aeroway",
        "amenity",
        "boundary",
        "building",
        "building:part",
        "craft",
        "healthcare",
        "historic",
        "landuse",
        "leisure",
        "man_made",
        "military",
        "natural",
        "office",
        "place",
        "public_transport",
        "shop",
        "tourism",
    }
)
LINE_VALUES: Final = {"natural": {"coastline", "tree_row", "cliff", "ridge"}}
ID_TAGS: Final = {
    "gers": ("ref:gers", "gers"),
    "website": ("website", "contact:website", "url"),
    "phone": ("phone", "contact:phone"),
    "email": ("email", "contact:email"),
    "wikidata": ("wikidata",),
}
ALIAS_TAGS: Final = ("official_name", "alt_name", "short_name", "old_name")
_NUMBER = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(m|metres|meters)?\s*$")


def osm_id(element: Mapping[str, Any]) -> str:
    return f"{element['type']}/{element['id']}"


def is_area(tags: Mapping[str, str], closed: bool) -> bool:
    """Whether a closed way describes an area rather than a ring-shaped line."""
    if not closed or tags.get("area") == "no":
        return False
    if tags.get("area") == "yes":
        return True
    return any(key in tags and tags[key] not in LINE_VALUES.get(key, ()) for key in AREA_KEYS)


def _coords(points: Iterable[Mapping[str, Any]]) -> list[tuple[float, float]]:
    return [_position(p) for p in points]


def _position(point: Mapping[str, Any]) -> tuple[float, float]:
    try:
        values = (point["lon"], point["lat"])
    except (KeyError, TypeError) as exc:
        raise ValueError("geometry: missing longitude or latitude") from exc
    validate_position(values)
    return float(values[0]), float(values[1])


def _way_coordinates(element: Mapping[str, Any]) -> list[tuple[float, float]]:
    geometry = element.get("geometry")
    if geometry is None:
        return []
    if not isinstance(geometry, list):
        raise ValueError("geometry: way geometry must be an array")
    coords = _coords(geometry)
    if len(coords) == 1:
        raise ValueError("geometry: a way needs at least two positions")
    return coords


def _validate_relation_members(members: Any) -> None:
    if not isinstance(members, list):
        raise ValueError("geometry: relation members must be an array")
    for index, member in enumerate(members):
        if not isinstance(member, Mapping):
            raise ValueError("geometry: relation member must be an object")
        kind = member.get("type")
        if kind not in ("node", "way", "relation"):
            raise ValueError("geometry: unsupported relation member type")
        if kind == "node":
            if "lat" not in member and "lon" not in member:
                raise ValueError("geometry: relation node is unexpanded")
            try:
                _position(member)
            except ValueError as exc:
                raise ValueError(f"geometry: relation member {index}: {exc}") from None
        elif kind == "way":
            try:
                coordinates = _way_coordinates(member)
            except ValueError as exc:
                raise ValueError(f"geometry: relation member {index}: {exc}") from None
            if not coordinates:
                raise ValueError(f"geometry: relation way member {index} is unexpanded")
        elif kind == "relation":
            raise ValueError("geometry: nested relation reference is not supported")


def _rings(members: Sequence[Mapping[str, Any]], role: str) -> list[Polygon]:
    """Assemble relation ways into closed, non-intersecting polygon rings.

    Way order in an OSM relation is not a topological instruction. Members are joined only
    when their *endpoints* match. A geometric union before assembly is unsafe because GEOS
    nodes an interior crossing, which can turn crossing member lines into invented faces.
    """
    lines = [
        (index, coords, LineString(coords))
        for index, member in enumerate(members)
        if member.get("type") == "way"
        and member.get("role", "") == role
        and len(coords := _way_coordinates(member)) >= 2
    ]
    if not lines:
        return []
    for index, _, line in lines:
        if not line.is_simple:
            raise ValueError(f"geometry: relation {role or 'outer'} member {index} self-intersects")
    _reject_member_crossings(lines, role)

    by_endpoint: dict[tuple[float, float], list[int]] = {}
    for line_index, (_, coords, _) in enumerate(lines):
        start, end = coords[0], coords[-1]
        if start == end:
            continue
        by_endpoint.setdefault(start, []).append(line_index)
        by_endpoint.setdefault(end, []).append(line_index)
    if any(len(indices) != 2 for indices in by_endpoint.values()):
        raise ValueError(f"geometry: relation {role or 'outer'} members do not form closed rings")

    remaining = set(range(len(lines)))
    rings: list[Polygon] = []
    while remaining:
        first = remaining.pop()
        member_index, first_coords, _ = lines[first]
        coords = list(first_coords)
        start, end = coords[0], coords[-1]
        while end != start:
            choices = [line_index for line_index in by_endpoint[end] if line_index in remaining]
            if len(choices) != 1:
                raise ValueError(
                    f"geometry: relation {role or 'outer'} members cannot be ordered into a ring"
                )
            next_line = choices[0]
            remaining.remove(next_line)
            _, next_coords, _ = lines[next_line]
            if next_coords[0] == end:
                coords.extend(next_coords[1:])
            elif next_coords[-1] == end:
                coords.extend(reversed(next_coords[:-1]))
            else:  # The endpoint index should make this impossible; do not guess an orientation.
                raise ValueError(
                    f"geometry: relation {role or 'outer'} member {member_index} has "
                    "inconsistent endpoints"
                )
            end = coords[-1]
        ring = LineString(coords)
        if len(coords) < 4 or not ring.is_simple:
            raise ValueError(
                f"geometry: relation {role or 'outer'} members do not form a simple ring"
            )
        polygon = Polygon(coords)
        if polygon.is_empty or not polygon.is_valid or polygon.area == 0:
            raise ValueError(f"geometry: relation {role or 'outer'} members form an invalid ring")
        rings.append(polygon)

    for index, polygon_ring in enumerate(rings):
        for other in rings[index + 1 :]:
            if polygon_ring.intersects(other):
                raise ValueError(f"geometry: relation {role or 'outer'} rings overlap or touch")
    return rings


def _reject_member_crossings(
    lines: Sequence[tuple[int, list[tuple[float, float]], LineString]], role: str
) -> None:
    """Reject crossings, overlaps and T-junctions; only a shared endpoint may touch."""
    for index, (member_index, coords, line) in enumerate(lines):
        for other_member_index, other_coords, other_line in lines[index + 1 :]:
            intersection = line.intersection(other_line)
            if intersection.is_empty:
                continue
            endpoints = {coords[0], coords[-1]} & {other_coords[0], other_coords[-1]}
            if _only_shared_endpoints(intersection, endpoints):
                continue
            raise ValueError(
                f"geometry: relation {role or 'outer'} members {member_index} and "
                f"{other_member_index} intersect away from shared endpoints"
            )


def _only_shared_endpoints(intersection: BaseGeometry, endpoints: set[tuple[float, float]]) -> bool:
    if intersection.geom_type == "Point":
        return _point_coords(cast(Point, intersection)) in endpoints
    if intersection.geom_type == "MultiPoint":
        points = cast(MultiPoint, intersection)
        return all(_point_coords(point) in endpoints for point in points.geoms)
    return False


def _point_coords(point: Point) -> tuple[float, float]:
    return float(point.x), float(point.y)


def element_shape(element: Mapping[str, Any]) -> BaseGeometry | None:
    """The geometry of an element returned with ``out geom``, or ``None`` if it has none."""
    tags = element.get("tags") or {}
    match element.get("type"):
        case "node":
            if "lat" not in element and "lon" not in element:
                return None
            return Point(_position(element))
        case "way":
            coords = _way_coordinates(element)
            if len(coords) < 2:
                return None
            closed = len(coords) >= 4 and coords[0] == coords[-1]
            return Polygon(coords) if is_area(tags, closed) else LineString(coords)
        case "relation":
            members = element.get("members")
            if members is None:
                members = []
            _validate_relation_members(members)
            if tags.get("type") in ("multipolygon", "boundary"):
                outers = _rings(members, "outer") or _rings(members, "")
                if not outers:
                    return None
                shape = shapely.union_all(outers)
                inners = _rings(members, "inner")
                if inners:
                    if any(not shape.contains(inner) for inner in inners):
                        raise ValueError(
                            "geometry: relation inner ring is not contained by an outer ring"
                        )
                    shape = shape.difference(shapely.union_all(inners))
                if (
                    shape.is_empty
                    or shape.geom_type not in ("Polygon", "MultiPolygon")
                    or not shape.is_valid
                ):
                    raise ValueError("geometry: relation polygon topology is invalid")
                return shape
            lines = [
                LineString(coords)
                for m in members
                if m.get("type") == "way" and len(coords := _way_coordinates(m)) >= 2
            ]
            points = [
                Point(_position(m)) for m in members if m.get("type") == "node" and "lat" in m
            ]
            if lines and points:
                raise ValueError("geometry: mixed node and way relation geometry is not supported")
            if lines:
                return MultiLineString(lines)
            return MultiPoint(points) if points else None
    return None


def rounded(shape: BaseGeometry) -> dict[str, Any]:
    """GeoJSON for a shape, with coordinates rounded to 7 decimals (about 1 cm)."""
    validate_geometry(mapping(shape))
    return from_shape(shapely.set_precision(shape, 1e-7)).model_dump(mode="json")


def address(tags: Mapping[str, str]) -> Address | None:
    country = tags.get("addr:country", "").strip().upper()
    fields = {
        "full": tags.get("addr:full"),
        "house_number": tags.get("addr:housenumber"),
        "street": tags.get("addr:street") or tags.get("addr:place"),
        "locality": tags.get("addr:city") or tags.get("addr:town") or tags.get("addr:village"),
        "region": tags.get("addr:state") or tags.get("addr:province"),
        "postcode": tags.get("addr:postcode"),
        "country_code": country if re.fullmatch(r"[A-Z]{2}", country) else None,
    }
    fields = {k: v.strip()[:200] for k, v in fields.items() if v and v.strip()}
    return Address.model_validate(fields) if fields else None


def category(tags: Mapping[str, str], preferred: Sequence[str] = ()) -> tuple[str, str] | None:
    for key in (*preferred, *CATEGORY_KEYS):
        if tags.get(key):
            return key, tags[key]
    return None


def number(text: str | None) -> float | None:
    """A plain number, optionally in metres; anything else (ranges, feet, "approx") is None."""
    if text is None or not (match := _NUMBER.match(text)):
        return None
    return float(match.group(1))


def to_record(
    element: Mapping[str, Any], shape: BaseGeometry, preferred_keys: Sequence[str] = ()
) -> Record:
    tags: dict[str, str] = {str(k): str(v) for k, v in (element.get("tags") or {}).items()}
    ref = osm_id(element)
    found = category(tags, preferred_keys)
    used = {"name", *ALIAS_TAGS}
    if found:
        used.add(found[0])
    external = {"osm": ref}
    for key, names in ID_TAGS.items():
        value = next((tags[n] for n in names if tags.get(n)), None)
        if value and len(value) <= 200:
            external[key] = value
    aliases = [
        alias.strip()[:200]
        for key in ALIAS_TAGS
        for alias in tags.get(key, "").split(";")
        if alias.strip()
    ]
    attributes = {
        key[:200]: {"value": value, "basis": "fact"}
        for key, value in sorted(tags.items())
        if key not in used and not key.startswith("addr:")
    }
    kind = LocationKind.centroid
    if shape.geom_type in ("Polygon", "MultiPolygon") and "building" in tags:
        kind = LocationKind.building_footprint
    elif shape.geom_type == "Point" and "addr:housenumber" in tags:
        kind = LocationKind.address_point
    name = tags.get("name")
    return Record.model_validate(
        {
            "id": f"osm:{ref}",
            "name": name[:200] if name else None,
            "aliases": list(dict.fromkeys(aliases)),
            "category": f"{found[0]}={found[1]}"[:200] if found else None,
            "external_ids": external,
            "address": address(tags),
            "attributes": attributes,
            "geometry": rounded(shape),
            "location": {"kind": kind, "method": f"osm:{element['type']}"},
        }
    )


def to_footprint(element: Mapping[str, Any], shape: BaseGeometry) -> BuildingFootprint | None:
    if shape.geom_type not in ("Polygon", "MultiPolygon"):
        return None
    tags: dict[str, str] = {str(k): str(v) for k, v in (element.get("tags") or {}).items()}
    name = tags.get("name")
    return BuildingFootprint.model_validate(
        {
            "ref": {"provider": "osm", "id": osm_id(element)},
            "geometry": rounded(shape),
            "name": name[:200] if name else None,
            "address": address(tags),
            "levels": number(tags.get("building:levels")),
            "height_m": number(tags.get("height")),
            "tags": {k[:200]: v[:2000] for k, v in sorted(tags.items()) if v},
        }
    )
