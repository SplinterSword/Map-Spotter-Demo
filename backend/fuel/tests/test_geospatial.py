"""Tests for route/station geospatial matching (synthetic coordinates)."""

from dataclasses import dataclass
from decimal import Decimal

import pytest
from routing.providers.osrm import METERS_PER_MILE, Route

from fuel.geospatial import InvalidRouteGeometryError, find_candidates
from fuel.services import list_opencage_stations


@dataclass(frozen=True)
class FakeStation:
    source_station_id: str
    name: str = "Stop"
    address: str = "I-40"
    city: str = "Town"
    state: str = "OK"
    retail_price: Decimal = Decimal("3.00")
    latitude: Decimal | None = None
    longitude: Decimal | None = None


def make_route(coordinates, distance_meters=850_000.0):
    return Route(
        distance_meters=distance_meters,
        duration_seconds=36000.0,
        geometry={"type": "LineString", "coordinates": coordinates},
    )


# Straight east-west route along latitude 40, lon -100 -> -90.
ROUTE = make_route([[-100.0, 40.0], [-90.0, 40.0]])


def test_on_route_station_position_and_detour():
    station = FakeStation("1", latitude=Decimal("40.0"), longitude=Decimal("-95.0"))

    candidates = find_candidates(ROUTE, [station], corridor_meters=10_000)

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.along_route_miles == pytest.approx(0.5 * ROUTE.distance_miles, rel=0.02)
    assert candidate.lateral_miles == pytest.approx(0.0, abs=0.01)
    assert candidate.estimated_detour_miles == pytest.approx(0.0, abs=0.02)
    assert candidate.projected_latitude == pytest.approx(40.0, abs=0.01)


def test_lateral_offset_and_detour_estimate():
    # 0.01 degrees of latitude is about 1.11 km.
    station = FakeStation("1", latitude=Decimal("40.01"), longitude=Decimal("-95.0"))

    candidates = find_candidates(ROUTE, [station], corridor_meters=10_000)

    assert len(candidates) == 1
    candidate = candidates[0]
    expected_miles = 0.01 * 110574 / METERS_PER_MILE
    assert candidate.lateral_miles == pytest.approx(expected_miles, rel=0.05)
    assert candidate.estimated_detour_miles == pytest.approx(2 * expected_miles, rel=0.05)


def test_station_beyond_corridor_is_excluded():
    station = FakeStation("1", latitude=Decimal("40.1"), longitude=Decimal("-95.0"))

    assert find_candidates(ROUTE, [station], corridor_meters=2_000) == []


def test_station_inside_expanded_bbox_but_outside_raw_bbox_is_found():
    # Latitude 40.05 is north of the raw route bbox (exactly 40) but the
    # lateral distance (~5.5 km) is inside a 10 km corridor.
    station = FakeStation("1", latitude=Decimal("40.05"), longitude=Decimal("-95.0"))

    candidates = find_candidates(ROUTE, [station], corridor_meters=10_000)

    assert len(candidates) == 1


def test_candidates_are_sorted_by_along_route_position():
    stations = [
        FakeStation("3", latitude=Decimal("40.0"), longitude=Decimal("-92.0")),
        FakeStation("1", latitude=Decimal("40.0"), longitude=Decimal("-98.0")),
        FakeStation("2", latitude=Decimal("40.0"), longitude=Decimal("-95.0")),
    ]

    candidates = find_candidates(ROUTE, stations, corridor_meters=10_000)

    assert [c.station.source_station_id for c in candidates] == ["1", "2", "3"]
    positions = [c.along_route_miles for c in candidates]
    assert positions == sorted(positions)


def test_ties_break_by_source_station_id():
    stations = [
        FakeStation("9", latitude=Decimal("40.0"), longitude=Decimal("-95.0")),
        FakeStation("2", latitude=Decimal("40.0"), longitude=Decimal("-95.0")),
    ]

    candidates = find_candidates(ROUTE, stations, corridor_meters=10_000)

    assert [c.station.source_station_id for c in candidates] == ["2", "9"]


def test_duplicate_source_ids_are_deduplicated():
    station = FakeStation("1", latitude=Decimal("40.0"), longitude=Decimal("-95.0"))

    candidates = find_candidates(ROUTE, [station, station], corridor_meters=10_000)

    assert len(candidates) == 1


def test_stations_without_coordinates_are_skipped():
    station = FakeStation("1", latitude=None, longitude=None)

    assert find_candidates(ROUTE, [station], corridor_meters=10_000) == []


@pytest.mark.parametrize(
    "geometry",
    [
        {"type": "Point", "coordinates": [[-100.0, 40.0], [-90.0, 40.0]]},
        {"type": "LineString", "coordinates": [[-100.0, 40.0]]},
        {"type": "LineString", "coordinates": [[-100.0, 40.0], [-90.0, 99.0]]},
        None,
    ],
)
def test_invalid_geometry_raises(geometry):
    route = Route(distance_meters=1000.0, duration_seconds=1.0, geometry=geometry)

    with pytest.raises(InvalidRouteGeometryError):
        find_candidates(route, [], corridor_meters=10_000)


@pytest.mark.django_db
def test_list_opencage_stations_only_returns_opencage_coordinates():
    from fuel.models import FuelStation

    def create(source_id, **overrides):
        values = {
            "source_station_id": source_id,
            "name": "Stop",
            "address": "I-40",
            "city": "Town",
            "state": "OK",
            "rack_id": "1",
            "retail_price": Decimal("3.00"),
        }
        values.update(overrides)
        return FuelStation.objects.create(**values)

    create(
        "1",
        geocoding_provider="opencage",
        geocoding_status="success",
        latitude=Decimal("40.0"),
        longitude=Decimal("-95.0"),
    )
    # Legacy centroid-sourced row: must never be a candidate.
    create(
        "2",
        geocoding_provider="geonames_cities500",
        geocoding_status="needs_review",
        latitude=Decimal("40.0"),
        longitude=Decimal("-95.0"),
    )
    create("3", geocoding_provider="opencage", geocoding_status="failed")
    create("4")

    ids = [s.source_station_id for s in list_opencage_stations()]

    assert ids == ["1"]
