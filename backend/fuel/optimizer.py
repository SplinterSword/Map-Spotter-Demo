"""Minimum-fuel-cost stop selection along a fixed driving route.

The objective is dollars spent on fuel purchases,
``sum(gallons_purchased * station_price)`` — never distance. Distance is
used only for consumption (10 MPG), range feasibility (500 miles), station
order, and detour estimation.

Model (approved in Phase 0):
- Vehicle starts with a full 50-gallon tank. That fuel is already owned, so
  its cost is excluded: ``fuel_cost_during_trip`` counts purchases at
  selected stops only.
- Fuel quantities are discretized to 0.5-gallon units (101 tank levels).
  Leg fuel is rounded up to whole units, so feasibility is conservative.
- Dynamic programming over ``(position, fuel_units)`` states in forward
  travel order. Departure-cost prefix minima make this O(pairs x 101).
- Money is exact integer arithmetic: prices have at most 8 decimal places,
  so a fuel unit's cost is handled scaled by 2*10^8 and converted back to
  ``Decimal`` only at the boundary. No floats touch money.

This module has no Django, HTTP, or database dependencies.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

FUEL_INCREMENT_GALLONS = Decimal("0.5")
TANK_CAPACITY_GALLONS = Decimal("50")
FUEL_EFFICIENCY_MPG = Decimal("10")
MAX_RANGE_MILES = 500.0

UNITS_PER_GALLON = int(1 / FUEL_INCREMENT_GALLONS)  # 2
TANK_UNITS = int(TANK_CAPACITY_GALLONS * UNITS_PER_GALLON)  # 100
MILES_PER_UNIT = float(FUEL_EFFICIENCY_MPG * FUEL_INCREMENT_GALLONS)  # 5.0

_PRICE_SCALE = 10**8
# Internal costs are dollars * 2 * 10^8 (units are half-gallons).
_COST_SCALE = 2 * _PRICE_SCALE


@dataclass(frozen=True)
class StopInput:
    """One candidate station along the route, in travel order."""

    source_station_id: str
    along_route_miles: float
    estimated_detour_miles: float
    price_per_gallon: Decimal


@dataclass(frozen=True)
class PlannedStop:
    source_station_id: str
    price_per_gallon: Decimal
    gallons_purchased: Decimal
    cost: Decimal
    along_route_miles: float
    estimated_detour_miles: float


@dataclass(frozen=True)
class OptimizationResult:
    feasible: bool
    stops: list[PlannedStop]
    fuel_cost_during_trip: Decimal
    fuel_consumed_gallons: Decimal | None
    ending_fuel_gallons: Decimal | None
    driven_miles: float


def _price_units(price: Decimal) -> int:
    scaled = price * _PRICE_SCALE
    if scaled != scaled.to_integral_value() or price <= 0:
        raise ValueError(f"invalid price per gallon: {price!r}")
    return int(scaled)


def _validate(route_distance_miles: float, stops: Sequence[StopInput]) -> list[int]:
    if (
        isinstance(route_distance_miles, bool)
        or not math.isfinite(route_distance_miles)
        or route_distance_miles < 0
    ):
        raise ValueError(f"invalid route distance: {route_distance_miles!r}")
    price_units = []
    previous_along = 0.0
    for stop in stops:
        for value in (stop.along_route_miles, stop.estimated_detour_miles):
            if isinstance(value, bool) or not math.isfinite(value) or value < 0:
                raise ValueError(f"invalid stop position/detour: {stop!r}")
        if stop.along_route_miles > route_distance_miles:
            raise ValueError(f"stop lies beyond the destination: {stop!r}")
        if stop.along_route_miles < previous_along:
            raise ValueError("stops must be in travel order (non-decreasing along)")
        previous_along = stop.along_route_miles
        price_units.append(_price_units(stop.price_per_gallon))
    return price_units


def optimize(route_distance_miles: float, stops: Sequence[StopInput]) -> OptimizationResult:
    """Return the minimum-purchase-cost feasible plan, or an infeasible result."""
    price_units = _validate(route_distance_miles, stops)
    count = len(stops)
    origin, destination = 0, count + 1

    along = [0.0] + [s.along_route_miles for s in stops] + [route_distance_miles]
    detour = [0.0] + [s.estimated_detour_miles for s in stops] + [0.0]

    def leg_units(i: int, j: int) -> int:
        miles = (along[j] - along[i]) + detour[i] + detour[j]
        return math.ceil(miles / MILES_PER_UNIT - 1e-9)

    # dist[position][fuel] = min internal cost on arrival with that fuel.
    dist: list[list[int | None]] = [[None] * (TANK_UNITS + 1) for _ in range(count + 2)]
    pred: list[list[tuple[int, int] | None]] = [[None] * (TANK_UNITS + 1) for _ in range(count + 2)]
    dist[origin][TANK_UNITS] = 0

    for i in range(origin, destination):
        unit_price = price_units[i - 1] if 1 <= i <= count else 0
        # Best departure cost per departure fuel level (prefix minimum).
        dep_cost: list[int | None] = [None] * (TANK_UNITS + 1)
        dep_arrival: list[int | None] = [None] * (TANK_UNITS + 1)
        best_value: int | None = None
        best_arrival: int = 0
        for g in range(TANK_UNITS + 1):
            arrived = dist[i][g]
            if arrived is not None:
                value = arrived - g * unit_price
                if best_value is None or value < best_value:
                    best_value = value
                    best_arrival = g
            if best_value is not None:
                dep_cost[g] = best_value + g * unit_price
                dep_arrival[g] = best_arrival

        for j in range(i + 1, destination + 1):
            if (along[j] - along[i]) + detour[i] > MAX_RANGE_MILES:
                break  # later stops are even farther; detours are >= 0
            needed = leg_units(i, j)
            if needed > TANK_UNITS:
                continue
            for g in range(needed, TANK_UNITS + 1):
                cost = dep_cost[g]
                if cost is None:
                    continue
                arrival_fuel = g - needed
                current = dist[j][arrival_fuel]
                if current is None or cost < current:
                    dist[j][arrival_fuel] = cost
                    pred[j][arrival_fuel] = (i, g, dep_arrival[g])

    final_row = dist[destination]
    feasible_fuels = [f for f, cost in enumerate(final_row) if cost is not None]
    if not feasible_fuels:
        return OptimizationResult(
            feasible=False,
            stops=[],
            fuel_cost_during_trip=Decimal("0"),
            fuel_consumed_gallons=None,
            ending_fuel_gallons=None,
            driven_miles=0.0,
        )

    ending_units = min(feasible_fuels, key=lambda f: (final_row[f], -f))
    total_cost = Decimal(final_row[ending_units]) / Decimal(_COST_SCALE)

    planned_reversed: list[PlannedStop] = []
    purchased_units_total = 0
    position, fuel = destination, ending_units
    while position != origin:
        prev_position, departure_fuel, arrival_fuel = pred[position][fuel]
        purchase_units = departure_fuel - arrival_fuel
        if prev_position >= 1 and purchase_units > 0:
            stop = stops[prev_position - 1]
            purchased_units_total += purchase_units
            gallons = Decimal(purchase_units) * FUEL_INCREMENT_GALLONS
            planned_reversed.append(
                PlannedStop(
                    source_station_id=stop.source_station_id,
                    price_per_gallon=stop.price_per_gallon,
                    gallons_purchased=gallons,
                    cost=gallons * stop.price_per_gallon,
                    along_route_miles=stop.along_route_miles,
                    estimated_detour_miles=stop.estimated_detour_miles,
                )
            )
        position, fuel = prev_position, arrival_fuel

    planned = list(reversed(planned_reversed))
    ending_gallons = Decimal(ending_units) * FUEL_INCREMENT_GALLONS
    purchased_gallons = Decimal(purchased_units_total) * FUEL_INCREMENT_GALLONS
    return OptimizationResult(
        feasible=True,
        stops=planned,
        fuel_cost_during_trip=total_cost,
        fuel_consumed_gallons=TANK_CAPACITY_GALLONS + purchased_gallons - ending_gallons,
        ending_fuel_gallons=ending_gallons,
        driven_miles=route_distance_miles + sum(s.estimated_detour_miles for s in planned),
    )
