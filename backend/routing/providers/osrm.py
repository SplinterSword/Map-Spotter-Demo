"""OSRM routing adapter.

Calls the OSRM Route service over HTTP and returns a normalized ``Route``.
Reference: OSRM HTTP API documentation (v26.6.1),
https://project-osrm.org/docs/v26.6.1/http.html

Coordinate order everywhere in OSRM URLs and GeoJSON is
``longitude,latitude``; this module's ``Coordinate`` dataclass uses the
conventional ``latitude, longitude`` field order and converts at the boundary.

This adapter contains no fuel or pricing logic.
"""

import math
import time
from dataclasses import dataclass

import httpx

from routing.exceptions import (
    InvalidCoordinateError,
    InvalidResponseError,
    ProviderError,
    ProviderUnavailableError,
    RouteNotFoundError,
)

DEFAULT_BASE_URL = "https://router.project-osrm.org"
METERS_PER_MILE = 1609.344

MAX_RETRIES = 1
RETRY_BACKOFF_SECONDS = 0.5


@dataclass(frozen=True)
class Coordinate:
    """A validated geographic coordinate (latitude, longitude)."""

    latitude: float
    longitude: float

    def __post_init__(self):
        for value in (self.latitude, self.longitude):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise InvalidCoordinateError(f"invalid coordinate value: {value!r}")
            if not math.isfinite(value):
                raise InvalidCoordinateError(f"invalid coordinate value: {value!r}")
        if not -90 <= self.latitude <= 90:
            raise InvalidCoordinateError(f"latitude out of range: {self.latitude!r}")
        if not -180 <= self.longitude <= 180:
            raise InvalidCoordinateError(f"longitude out of range: {self.longitude!r}")

    def as_osrm_pair(self) -> str:
        """Format as OSRM expects: ``longitude,latitude``."""
        return f"{self.longitude:.6f},{self.latitude:.6f}"


@dataclass(frozen=True)
class Route:
    """A normalized driving route returned by OSRM."""

    distance_meters: float
    duration_seconds: float
    geometry: dict

    @property
    def distance_miles(self) -> float:
        return self.distance_meters / METERS_PER_MILE


def get_route(
    start: Coordinate,
    destination: Coordinate,
    *,
    base_url: str = DEFAULT_BASE_URL,
    timeout_seconds: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> Route:
    """Return the driving route between two coordinates (one OSRM call,
    plus at most one retry for transient failures)."""
    url = (
        f"{base_url.rstrip('/')}/route/v1/driving/"
        f"{start.as_osrm_pair()};{destination.as_osrm_pair()}"
    )
    params = {"overview": "full", "geometries": "geojson", "steps": "false"}
    timeout = httpx.Timeout(connect=5.0, read=timeout_seconds, write=5.0, pool=5.0)

    with httpx.Client(timeout=timeout, transport=transport) as client:
        attempts = 0
        while True:
            attempts += 1
            try:
                response = client.get(url, params=params)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempts <= MAX_RETRIES:
                    time.sleep(RETRY_BACKOFF_SECONDS)
                    continue
                raise ProviderUnavailableError("OSRM request failed") from exc

            if response.status_code >= 500:
                if attempts <= MAX_RETRIES:
                    time.sleep(RETRY_BACKOFF_SECONDS)
                    continue
                raise ProviderUnavailableError(f"OSRM returned HTTP {response.status_code}")
            if response.status_code != 200:
                # OSRM may report NoRoute with a non-200 HTTP status; the
                # response body is authoritative for provider error codes.
                try:
                    payload = response.json()
                except ValueError:
                    payload = None
                if isinstance(payload, dict) and payload.get("code") == "NoRoute":
                    raise RouteNotFoundError("OSRM found no route between the coordinates")
                raise ProviderError(f"OSRM returned HTTP {response.status_code}")
            return _parse_route(response)


def _parse_route(response: httpx.Response) -> Route:
    try:
        payload = response.json()
    except ValueError as exc:
        raise InvalidResponseError("OSRM returned invalid JSON") from exc

    code = payload.get("code") if isinstance(payload, dict) else None
    if code == "NoRoute":
        raise RouteNotFoundError("OSRM found no route between the coordinates")
    if code != "Ok":
        raise ProviderError(f"OSRM returned error code {code!r}")

    routes = payload.get("routes")
    if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
        raise InvalidResponseError("OSRM response contains no routes")
    route = routes[0]

    return Route(
        distance_meters=_non_negative_number(route.get("distance"), "distance"),
        duration_seconds=_non_negative_number(route.get("duration"), "duration"),
        geometry=_validate_geometry(route.get("geometry")),
    )


def _non_negative_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidResponseError(f"OSRM route {field} is missing or not numeric")
    if not math.isfinite(value) or value < 0:
        raise InvalidResponseError(f"OSRM route {field} is invalid")
    return float(value)


def _validate_geometry(geometry: object) -> dict:
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
        raise InvalidResponseError("OSRM geometry is not a LineString")
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        raise InvalidResponseError("OSRM geometry has too few coordinates")
    for pair in coordinates:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise InvalidResponseError("OSRM geometry coordinate is malformed")
        longitude, latitude = pair
        for value in (longitude, latitude):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise InvalidResponseError("OSRM geometry coordinate is not numeric")
            if not math.isfinite(value):
                raise InvalidResponseError("OSRM geometry coordinate is not finite")
        if not (-90 <= latitude <= 90) or not (-180 <= longitude <= 180):
            raise InvalidResponseError("OSRM geometry coordinate out of range")
    return geometry
