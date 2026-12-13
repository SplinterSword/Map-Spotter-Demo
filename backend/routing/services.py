"""Compose routing, geospatial matching, and fuel optimization."""

from decimal import Decimal

from django.conf import settings
from fuel.geospatial import find_candidates
from fuel.optimizer import FUEL_INCREMENT_GALLONS, StopInput, optimize
from fuel.services import list_opencage_stations

from routing.providers.osrm import Coordinate, get_route

CENT = Decimal("0.01")


class FuelDataUnavailableError(Exception):
    """No stations with stored coordinates are available."""


class NoFeasibleFuelPlanError(Exception):
    """No feasible refueling sequence exists within range constraints."""

    def __init__(self, route_distance_miles: float):
        super().__init__("No feasible fuel plan exists for this route")
        self.route_distance_miles = route_distance_miles


def _money(value: Decimal) -> str:
    return str(value.quantize(CENT))


def optimize_route(start: Coordinate, destination: Coordinate, *, transport=None) -> dict:
    """Return the API response payload for a coordinate-to-coordinate journey."""
    route = get_route(
        start,
        destination,
        base_url=settings.OSRM_BASE_URL,
        timeout_seconds=settings.OSRM_TIMEOUT_SECONDS,
        transport=transport,
    )

    stations = list(list_opencage_stations())
    if not stations:
        raise FuelDataUnavailableError("No geocoded fuel stations are available")

    candidates = find_candidates(route, stations, corridor_meters=settings.ROUTE_CORRIDOR_METERS)
    stop_inputs = [
        StopInput(
            source_station_id=candidate.station.source_station_id,
            along_route_miles=candidate.along_route_miles,
            estimated_detour_miles=candidate.estimated_detour_miles,
            price_per_gallon=candidate.station.retail_price,
        )
        for candidate in candidates
    ]
    result = optimize(route.distance_miles, stop_inputs)
    if not result.feasible:
        raise NoFeasibleFuelPlanError(route.distance_miles)

    by_source_id = {candidate.station.source_station_id: candidate for candidate in candidates}
    fuel_stops = []
    previous_along = 0.0
    previous_detour = 0.0
    for planned in result.stops:
        candidate = by_source_id[planned.source_station_id]
        station = candidate.station
        leg_miles = (
            (planned.along_route_miles - previous_along)
            + previous_detour
            + planned.estimated_detour_miles
        )
        fuel_stops.append(
            {
                "station_id": station.pk,
                "source_station_id": station.source_station_id,
                "name": station.name,
                "address": station.address,
                "city": station.city,
                "state": station.state,
                "location": {
                    "latitude": float(station.latitude),
                    "longitude": float(station.longitude),
                },
                "price_per_gallon": str(station.retail_price),
                "distance_from_start_miles": round(planned.along_route_miles, 4),
                "leg_distance_miles": round(leg_miles, 4),
                "estimated_detour_miles": round(planned.estimated_detour_miles, 4),
                "fuel_to_purchase_gallons": float(planned.gallons_purchased),
                "estimated_cost": _money(planned.cost),
            }
        )
        previous_along = planned.along_route_miles
        previous_detour = planned.estimated_detour_miles

    return {
        "route": {
            "distance_miles": round(route.distance_miles, 4),
            "duration_seconds": int(round(route.duration_seconds)),
            "geometry": route.geometry,
        },
        "vehicle": {
            "max_range_miles": 500,
            "fuel_efficiency_mpg": 10,
            "tank_capacity_gallons": 50,
            "initial_tank": "full",
        },
        "fuel_stops": fuel_stops,
        "fuel_cost_during_trip": _money(result.fuel_cost_during_trip),
        "fuel_consumed_gallons": float(result.fuel_consumed_gallons),
        "ending_fuel_gallons": float(result.ending_fuel_gallons),
        "currency": "USD",
        "optimization": {
            "objective": "minimize_fuel_purchase_cost",
            "status": "optimal_within_discretized_model",
            "fuel_quantity_increment_gallons": str(FUEL_INCREMENT_GALLONS),
            "candidates_considered": len(candidates),
            "assumptions": [
                "Vehicle starts with a full 50-gallon tank; its cost is "
                "excluded from fuel_cost_during_trip.",
                "Fuel purchases are optimized to minimize total purchase "
                "cost using each station's retail price.",
                "Fuel quantities are discretized in 0.5-gallon increments; "
                "the result is optimal within that model.",
                "Station detours are estimated as twice the lateral distance from the route.",
                "Station coordinates come from locally stored OpenCage "
                "geocoding; no per-request geocoding occurs.",
            ],
        },
    }
