"""Tests for the OSRM adapter — all HTTP is mocked."""

import math

import httpx
import pytest

from routing.exceptions import (
    InvalidCoordinateError,
    InvalidResponseError,
    ProviderError,
    ProviderUnavailableError,
    RouteNotFoundError,
)
from routing.providers.osrm import Coordinate, get_route

START = Coordinate(latitude=40.7128, longitude=-74.0060)
DESTINATION = Coordinate(latitude=41.8781, longitude=-87.6298)
GEOMETRY = {
    "type": "LineString",
    "coordinates": [[-74.006, 40.7128], [-80.0, 41.0], [-87.6298, 41.8781]],
}


def ok_payload(**route_overrides):
    route = {
        "distance": 160934.4,
        "duration": 7200.0,
        "geometry": GEOMETRY,
    }
    route.update(route_overrides)
    return {"code": "Ok", "routes": [route]}


def make_transport(handler):
    calls = []

    def recording(request):
        calls.append(request)
        return handler(request, len(calls))

    return httpx.MockTransport(recording), calls


def test_successful_route_is_normalized():
    transport, calls = make_transport(lambda req, n: httpx.Response(200, json=ok_payload()))

    route = get_route(START, DESTINATION, transport=transport)

    assert route.distance_meters == 160934.4
    assert route.distance_miles == pytest.approx(100.0)
    assert route.duration_seconds == 7200.0
    assert route.geometry == GEOMETRY
    assert len(calls) == 1


def test_request_uses_longitude_latitude_order_and_params():
    transport, calls = make_transport(lambda req, n: httpx.Response(200, json=ok_payload()))

    get_route(START, DESTINATION, transport=transport)

    request = calls[0]
    assert request.url.path == ("/route/v1/driving/-74.006000,40.712800;-87.629800,41.878100")
    assert request.url.params["overview"] == "full"
    assert request.url.params["geometries"] == "geojson"
    assert request.url.params["steps"] == "false"


@pytest.mark.parametrize(
    "latitude,longitude",
    [
        (91.0, 0.0),
        (-91.0, 0.0),
        (0.0, 181.0),
        (0.0, -181.0),
        (math.nan, 0.0),
        (0.0, math.inf),
        (True, 0.0),
    ],
)
def test_invalid_coordinates_raise_before_http(latitude, longitude):
    def handler(request, n):  # pragma: no cover - must never run
        raise AssertionError("HTTP must not be called for invalid coordinates")

    transport, calls = make_transport(handler)

    with pytest.raises(InvalidCoordinateError):
        Coordinate(latitude=latitude, longitude=longitude)
    assert calls == []


def test_no_route_maps_to_route_not_found():
    transport, calls = make_transport(
        lambda req, n: httpx.Response(200, json={"code": "NoRoute", "routes": []})
    )

    with pytest.raises(RouteNotFoundError):
        get_route(START, DESTINATION, transport=transport)
    assert len(calls) == 1


def test_no_route_with_http_400_maps_to_route_not_found():
    transport, calls = make_transport(
        lambda req, n: httpx.Response(400, json={"code": "NoRoute", "message": "Impossible route"})
    )

    with pytest.raises(RouteNotFoundError):
        get_route(START, DESTINATION, transport=transport)
    assert len(calls) == 1


def test_other_error_codes_map_to_provider_error():
    transport, calls = make_transport(
        lambda req, n: httpx.Response(200, json={"code": "InvalidQuery"})
    )

    with pytest.raises(ProviderError):
        get_route(START, DESTINATION, transport=transport)
    assert len(calls) == 1


def test_server_error_is_retried_once_then_unavailable():
    transport, calls = make_transport(lambda req, n: httpx.Response(500))

    with pytest.raises(ProviderUnavailableError):
        get_route(START, DESTINATION, transport=transport)
    assert len(calls) == 2


def test_server_error_then_success():
    def handler(request, n):
        if n == 1:
            return httpx.Response(503)
        return httpx.Response(200, json=ok_payload())

    transport, calls = make_transport(handler)

    route = get_route(START, DESTINATION, transport=transport)

    assert route.distance_meters == 160934.4
    assert len(calls) == 2


def test_client_error_is_not_retried():
    transport, calls = make_transport(lambda req, n: httpx.Response(400))

    with pytest.raises(ProviderError):
        get_route(START, DESTINATION, transport=transport)
    assert len(calls) == 1


def test_timeout_is_retried_once_then_unavailable():
    def handler(request, n):
        raise httpx.ReadTimeout("timed out", request=request)

    transport, calls = make_transport(handler)

    with pytest.raises(ProviderUnavailableError):
        get_route(START, DESTINATION, transport=transport)
    assert len(calls) == 2


def test_invalid_json_is_invalid_response():
    transport, calls = make_transport(lambda req, n: httpx.Response(200, text="not json"))

    with pytest.raises(InvalidResponseError):
        get_route(START, DESTINATION, transport=transport)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"code": "Ok"},
        {"code": "Ok", "routes": []},
        {"code": "Ok", "routes": [{"duration": 1.0, "geometry": GEOMETRY}]},
        {"code": "Ok", "routes": [{"distance": -1.0, "duration": 1.0, "geometry": GEOMETRY}]},
        {"code": "Ok", "routes": [{"distance": 1.0, "geometry": GEOMETRY}]},
        ok_payload(geometry={"type": "Point", "coordinates": [[0, 0], [1, 1]]}),
        ok_payload(geometry={"type": "LineString", "coordinates": [[0, 0]]}),
        ok_payload(geometry={"type": "LineString", "coordinates": [[0, 0], [999, 0]]}),
        ok_payload(geometry={"type": "LineString", "coordinates": [[0, 0], ["x", 0]]}),
        ok_payload(geometry=None),
    ],
)
def test_malformed_payloads_are_invalid_responses(payload):
    transport, calls = make_transport(lambda req, n: httpx.Response(200, json=payload))

    with pytest.raises(InvalidResponseError):
        get_route(START, DESTINATION, transport=transport)
    assert len(calls) == 1
