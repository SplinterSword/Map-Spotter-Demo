"""API integration tests — OSRM mocked, stations seeded in the test DB."""

import json
from decimal import Decimal

import pytest
from django.test import Client
from fuel.models import FuelStation
from locations.providers.opencage import (
    AmbiguousLocation,
    GeocodingUnavailableError,
    LocationNotFoundError,
    LocationOutsideUS,
)

from routing.exceptions import (
    ProviderError,
    ProviderUnavailableError,
    RouteNotFoundError,
)
from routing.providers.osrm import METERS_PER_MILE, Route

URL = "/api/v1/routes/optimize/"
GEOMETRY = {"type": "LineString", "coordinates": [[-100.0, 40.0], [-90.0, 40.0]]}
REQUEST = {
    "start": {"latitude": 40.0, "longitude": -100.0},
    "destination": {"latitude": 40.0, "longitude": -90.0},
}


def fake_route(miles):
    return Route(
        distance_meters=miles * METERS_PER_MILE,
        duration_seconds=43200.0,
        geometry=GEOMETRY,
    )


def patch_route(monkeypatch, route_or_exc, calls=None):
    def fake_get_route(start, destination, **kwargs):
        if calls is not None:
            calls.append((start, destination))
        if isinstance(route_or_exc, Exception):
            raise route_or_exc
        return route_or_exc

    monkeypatch.setattr("routing.services.get_route", fake_get_route)


def seed_station(source_id, longitude, price="3.00", **overrides):
    values = {
        "source_station_id": source_id,
        "name": f"Stop {source_id}",
        "address": "I-40",
        "city": "Town",
        "state": "OK",
        "rack_id": "1",
        "retail_price": Decimal(price),
        "geocoding_provider": "opencage",
        "geocoding_status": "success",
        "latitude": Decimal("40.0"),
        "longitude": Decimal(str(longitude)),
    }
    values.update(overrides)
    return FuelStation.objects.create(**values)


def post(client, payload=REQUEST):
    return client.post(URL, data=json.dumps(payload), content_type="application/json")


@pytest.mark.django_db
def test_happy_path_returns_cost_optimized_plan(monkeypatch):
    calls = []
    patch_route(monkeypatch, fake_route(800.0), calls)
    seed_station("100", -95.0)

    response = post(Client())

    assert response.status_code == 200
    body = response.json()
    assert body["route"]["distance_miles"] == pytest.approx(800.0)
    assert body["route"]["duration_seconds"] == 43200
    assert len(calls) == 1

    assert len(body["fuel_stops"]) == 1
    stop = body["fuel_stops"][0]
    assert stop["source_station_id"] == "100"
    assert stop["fuel_to_purchase_gallons"] == 30.0
    assert stop["estimated_cost"] == "90.00"
    assert Decimal(stop["price_per_gallon"]) == Decimal("3.00")

    assert body["fuel_cost_during_trip"] == "90.00"
    assert body["fuel_consumed_gallons"] == 80.0
    assert body["currency"] == "USD"
    assert body["optimization"]["objective"] == "minimize_fuel_purchase_cost"
    assert body["optimization"]["status"] == "optimal_within_discretized_model"
    assert body["optimization"]["candidates_considered"] == 1


@pytest.mark.django_db
def test_reachable_without_stopping_returns_empty_stops(monkeypatch):
    patch_route(monkeypatch, fake_route(300.0))
    seed_station("100", -95.0)

    response = post(Client())

    assert response.status_code == 200
    body = response.json()
    assert body["fuel_stops"] == []
    assert body["fuel_cost_during_trip"] == "0.00"
    assert body["fuel_consumed_gallons"] == 30.0


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"start": {"latitude": 40.0, "longitude": -100.0}},
        {
            "start": {"latitude": 91.0, "longitude": -100.0},
            "destination": {"latitude": 40.0, "longitude": -90.0},
        },
        {
            "start": {"latitude": "north", "longitude": -100.0},
            "destination": {"latitude": 40.0, "longitude": -90.0},
        },
    ],
)
def test_invalid_requests_return_400(payload):
    response = post(Client(), payload)

    assert response.status_code == 400


@pytest.mark.django_db
def test_no_route_returns_404(monkeypatch):
    patch_route(monkeypatch, RouteNotFoundError("none"))

    response = post(Client())

    assert response.status_code == 404
    assert response.json()["code"] == "route_not_found"


@pytest.mark.django_db
def test_routing_unavailable_returns_502(monkeypatch):
    patch_route(monkeypatch, ProviderUnavailableError("down"))

    response = post(Client())

    assert response.status_code == 502
    assert response.json()["code"] == "routing_unavailable"


@pytest.mark.django_db
def test_provider_error_returns_502(monkeypatch):
    patch_route(monkeypatch, ProviderError("bad code"))

    response = post(Client())

    assert response.status_code == 502
    assert response.json()["code"] == "routing_provider_error"


@pytest.mark.django_db
def test_no_geocoded_stations_returns_503(monkeypatch):
    patch_route(monkeypatch, fake_route(800.0))

    response = post(Client())

    assert response.status_code == 503
    assert response.json()["code"] == "fuel_data_unavailable"


@pytest.mark.django_db
def test_infeasible_plan_returns_422(monkeypatch):
    patch_route(monkeypatch, fake_route(800.0))
    # Only station is near the start; the remaining ~720 miles exceed range.
    seed_station("100", -99.0)

    response = post(Client())

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "no_feasible_fuel_plan"
    assert body["route_distance_miles"] == pytest.approx(800.0)


def patch_geocode(monkeypatch, calls, error=None):
    from decimal import Decimal

    from locations.providers.opencage import ResolvedLocation

    def fake(address):
        calls.append(address)
        if error is not None:
            raise error
        return ResolvedLocation(
            latitude=Decimal("32.7767"),
            longitude=Decimal("-96.7970"),
            formatted="Dallas, TX, USA",
            match_type="city",
            confidence=8,
        )

    monkeypatch.setattr("locations.services.geocode_address", fake)


ADDRESS_REQUEST = {
    "start": {"address": "Dallas, TX"},
    "destination": {"latitude": 31.9686, "longitude": -99.9018},
}


@pytest.mark.django_db
def test_address_request_resolves_and_caches(monkeypatch):
    patch_route(monkeypatch, fake_route(300.0))
    calls = []
    patch_geocode(monkeypatch, calls)
    seed_station("100", -95.0)

    first = post(Client(), ADDRESS_REQUEST)
    second = post(Client(), ADDRESS_REQUEST)

    assert first.status_code == 200
    assert second.status_code == 200
    assert len(calls) == 1
    body = second.json()
    assert body["locations"]["start"]["source"] == "address"
    assert body["locations"]["start"]["cached"] is True
    assert body["locations"]["start"]["formatted"] == "Dallas, TX, USA"
    assert body["locations"]["destination"]["source"] == "coordinates"


@pytest.mark.django_db
def test_coordinates_request_never_geocodes(monkeypatch):
    patch_route(monkeypatch, fake_route(300.0))
    calls = []
    patch_geocode(monkeypatch, calls)
    seed_station("100", -95.0)

    response = post(Client())

    assert response.status_code == 200
    assert calls == []
    assert response.json()["locations"]["start"]["source"] == "coordinates"


@pytest.mark.parametrize(
    "payload",
    [
        {
            "start": {"address": "Dallas, TX", "latitude": 32.7, "longitude": -96.8},
            "destination": {"latitude": 40.0, "longitude": -90.0},
        },
        {"start": {"latitude": 32.7}, "destination": {"latitude": 40.0, "longitude": -90.0}},
        {"start": {}, "destination": {"latitude": 40.0, "longitude": -90.0}},
    ],
)
def test_invalid_location_forms_return_400(payload):
    assert post(Client(), payload).status_code == 400


@pytest.mark.django_db
@pytest.mark.parametrize(
    "error,code",
    [
        (LocationNotFoundError("none"), "location_not_found"),
        (LocationOutsideUS("outside"), "location_outside_us"),
        (AmbiguousLocation("ambiguous"), "ambiguous_location"),
        (GeocodingUnavailableError("down"), "geocoding_unavailable"),
    ],
)
def test_geocoding_errors_return_expected_status(monkeypatch, error, code):
    calls = []
    patch_geocode(monkeypatch, calls, error=error)

    response = post(Client(), ADDRESS_REQUEST)

    expected = 502 if code == "geocoding_unavailable" else 400
    assert response.status_code == expected
    assert response.json()["code"] == code
