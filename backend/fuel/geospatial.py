"""Match fuel stations to a driving route.

Stations are projected onto an azimuthal-equidistant plane centered on the
route's bounding box (``pyproj``), ordered by their position along the route,
and filtered by geodesic lateral distance from it. Along-route distances are
scaled by projection fraction against OSRM's authoritative route distance.

Coordinates here are station-level (OpenCage) positions; callers pass only
stations that have them. This module has no Django model dependencies.

Detour distance is estimated as twice the lateral distance from the route —
an approximation, not a road-network distance.
"""

import math
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from pyproj import CRS, Geod, Transformer
from routing.providers.osrm import METERS_PER_MILE, Route
from shapely.geometry import LineString, Point

# Approximate meters per degree for the bounding-box prefilter only; the
# authoritative lateral measurement is geodesic (Geod.inv).
METERS_PER_DEGREE_LATITUDE = 110574.0
METERS_PER_DEGREE_LONGITUDE_EQUATOR = 111320.0


class InvalidRouteGeometryError(ValueError):
    """The route geometry cannot be used for station matching."""


class StationLike(Protocol):
    source_station_id: str
    name: str
    address: str
    city: str
    state: str
    retail_price: Decimal
    latitude: Decimal | None
    longitude: Decimal | None


@dataclass(frozen=True)
class RouteCandidate:
    station: StationLike
    along_route_miles: float
    lateral_miles: float
    estimated_detour_miles: float
    projected_latitude: float
    projected_longitude: float


def _route_coordinates(route: Route) -> list[tuple[float, float]]:
    geometry = route.geometry
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
        raise InvalidRouteGeometryError("geometry is not a LineString")
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        raise InvalidRouteGeometryError("geometry has too few coordinates")
    pairs = []
    for pair in coordinates:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise InvalidRouteGeometryError("geometry coordinate is malformed")
        longitude, latitude = pair
        for value in (longitude, latitude):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise InvalidRouteGeometryError("geometry coordinate is not numeric")
            if not math.isfinite(value):
                raise InvalidRouteGeometryError("geometry coordinate is not finite")
        if not (-90 <= latitude <= 90) or not (-180 <= longitude <= 180):
            raise InvalidRouteGeometryError("geometry coordinate out of range")
        pairs.append((float(longitude), float(latitude)))
    if route.distance_meters <= 0 or not math.isfinite(route.distance_meters):
        raise InvalidRouteGeometryError("route distance is invalid")
    return pairs


def _densify(pairs, geod, max_segment_meters: float = 1000.0):
    """Insert intermediate points along each polyline segment so long
    segments stay accurate under projection. Interpolation is linear in
    lon/lat because the route is defined by its polyline; short real-world
    OSRM segments pass through unchanged."""
    densified = [pairs[0]]
    for (lon1, lat1), (lon2, lat2) in zip(pairs, pairs[1:], strict=False):
        segment_meters = geod.inv(lon1, lat1, lon2, lat2)[2]
        steps = max(1, math.ceil(segment_meters / max_segment_meters))
        for i in range(1, steps):
            fraction = i / steps
            densified.append((lon1 + (lon2 - lon1) * fraction, lat1 + (lat2 - lat1) * fraction))
        densified.append((lon2, lat2))
    return densified


def find_candidates(
    route: Route,
    stations,
    *,
    corridor_meters: float,
) -> list[RouteCandidate]:
    """Return stations within ``corridor_meters`` of the route, in travel order."""
    pairs = _route_coordinates(route)
    longitudes = [lon for lon, _ in pairs]
    latitudes = [lat for _, lat in pairs]
    center_lon = (min(longitudes) + max(longitudes)) / 2
    center_lat = (min(latitudes) + max(latitudes)) / 2

    crs = CRS.from_proj4(
        f"+proj=aeqd +lat_0={center_lat} +lon_0={center_lon} +datum=WGS84 +units=m +no_defs"
    )
    transformer = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    geod = Geod(ellps="WGS84")
    densified = _densify(pairs, geod)
    projected = transformer.transform([lon for lon, _ in densified], [lat for _, lat in densified])
    line = LineString(list(zip(projected[0], projected[1], strict=True)))
    if line.length <= 0:
        raise InvalidRouteGeometryError("route geometry has zero length")

    # Expanded bounding box prefilter (degrees), so only plausible stations
    # are projected; the geodesic lateral check below is authoritative.
    dlat = corridor_meters / METERS_PER_DEGREE_LATITUDE
    cos_lat = max(0.01, math.cos(math.radians(center_lat)))
    dlon = corridor_meters / (METERS_PER_DEGREE_LONGITUDE_EQUATOR * cos_lat)
    min_lon, max_lon = min(longitudes) - dlon, max(longitudes) + dlon
    min_lat, max_lat = min(latitudes) - dlat, max(latitudes) + dlat

    candidates: dict[str, RouteCandidate] = {}
    for station in stations:
        if station.latitude is None or station.longitude is None:
            continue
        if station.source_station_id in candidates:
            continue
        lat = float(station.latitude)
        lon = float(station.longitude)
        if not (min_lon <= lon <= max_lon and min_lat <= lat <= max_lat):
            continue

        x, y = transformer.transform(lon, lat)
        along_projected = line.project(Point(x, y))
        projected_point = line.interpolate(along_projected)
        proj_lon, proj_lat = transformer.transform(
            projected_point.x, projected_point.y, direction="INVERSE"
        )
        lateral_meters = geod.inv(lon, lat, proj_lon, proj_lat)[2]
        if lateral_meters > corridor_meters:
            continue

        along_miles = (along_projected / line.length) * route.distance_miles
        lateral_miles = lateral_meters / METERS_PER_MILE
        candidates[station.source_station_id] = RouteCandidate(
            station=station,
            along_route_miles=along_miles,
            lateral_miles=lateral_miles,
            estimated_detour_miles=2 * lateral_miles,
            projected_latitude=proj_lat,
            projected_longitude=proj_lon,
        )

    return sorted(
        candidates.values(),
        key=lambda c: (c.along_route_miles, c.station.source_station_id),
    )
