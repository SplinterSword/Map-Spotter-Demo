"""Tests for the fuel-cost optimizer.

Every test asserts exact Decimal purchase costs: the objective under test is
dollars spent, not distance or stop counts.
"""

from decimal import Decimal

import pytest

from fuel.optimizer import StopInput, optimize


def stop(source_id, along, price, detour=0.0):
    return StopInput(
        source_station_id=source_id,
        along_route_miles=along,
        estimated_detour_miles=detour,
        price_per_gallon=Decimal(price),
    )


def plan(result):
    return [(s.source_station_id, s.gallons_purchased) for s in result.stops]


def test_no_stop_needed_costs_nothing_but_consumes_fuel():
    result = optimize(300.0, [])

    assert result.feasible
    assert result.stops == []
    assert result.fuel_cost_during_trip == Decimal("0")
    # Starting fuel is sunk (excluded from cost) but still consumed.
    assert result.fuel_consumed_gallons == Decimal("30")
    assert result.ending_fuel_gallons == Decimal("20")


def test_one_stop_required():
    result = optimize(800.0, [stop("A", 400.0, "3.00")])

    assert result.feasible
    assert plan(result) == [("A", Decimal("30"))]
    assert result.fuel_cost_during_trip == Decimal("90.00")
    assert result.ending_fuel_gallons == Decimal("0")


def test_multiple_stops():
    result = optimize(1200.0, [stop("A", 400.0, "3.00"), stop("B", 800.0, "3.00")])

    assert plan(result) == [("A", Decimal("30")), ("B", Decimal("40"))]
    assert result.fuel_cost_during_trip == Decimal("210.00")


def test_buy_extra_at_cheap_station_avoids_expensive_one():
    result = optimize(
        900.0,
        [stop("CHEAP", 400.0, "2.00"), stop("EXP", 700.0, "5.00")],
    )

    # Fill up at CHEAP (40 gal) and skip EXP entirely: $80 beats
    # partial-at-CHEAP + expensive fill at EXP ($140).
    assert plan(result) == [("CHEAP", Decimal("40"))]
    assert result.fuel_cost_during_trip == Decimal("80.00")


def test_partial_fill_when_next_station_is_cheaper():
    result = optimize(
        900.0,
        [stop("EXP", 400.0, "5.00"), stop("CHEAP", 700.0, "2.00")],
    )

    # Buy only enough at EXP to reach CHEAP, then fill there: $140,
    # beating a full tank at EXP straight to the destination ($200).
    assert plan(result) == [("EXP", Decimal("20")), ("CHEAP", Decimal("20"))]
    assert result.fuel_cost_during_trip == Decimal("140.00")


def test_skipping_near_expensive_for_farther_cheap_station():
    result = optimize(
        900.0,
        [
            stop("NEAR_EXP", 250.0, "6.00"),
            stop("FAR_CHEAP", 480.0, "2.00"),
            stop("LATE_EXP", 600.0, "6.00"),
        ],
    )

    # The distance-greedy choice stops early at NEAR_EXP; the cost optimum
    # drives 480 mi on the initial tank and buys only at FAR_CHEAP.
    assert plan(result) == [("FAR_CHEAP", Decimal("40"))]
    assert result.fuel_cost_during_trip == Decimal("80.00")


def test_partial_fill_at_cheap_beats_fill_up_everywhere():
    result = optimize(
        1000.0,
        [
            stop("S1", 300.0, "3.00"),
            stop("S2", 550.0, "2.00"),
            stop("S3", 800.0, "5.00"),
        ],
    )

    # Filling up at every stop ($390) is far worse than buying at S1 only
    # enough to reach cheap S2, filling there, and skipping S3 ($105).
    assert plan(result) == [("S1", Decimal("5")), ("S2", Decimal("45"))]
    assert result.fuel_cost_during_trip == Decimal("105.00")


def test_cheap_station_beyond_initial_range_reached_after_a_stop():
    result = optimize(
        800.0,
        [stop("MID", 300.0, "4.00"), stop("CHEAP", 600.0, "1.00")],
    )

    # CHEAP (600 mi) is unreachable on the initial tank but optimal via MID.
    assert plan(result) == [("MID", Decimal("10")), ("CHEAP", Decimal("20"))]
    assert result.fuel_cost_during_trip == Decimal("60.00")


def test_no_feasible_sequence_when_gap_exceeds_range():
    result = optimize(1000.0, [stop("A", 200.0, "3.00"), stop("B", 800.0, "1.00")])

    assert not result.feasible
    assert result.stops == []
    assert result.fuel_cost_during_trip == Decimal("0")
    assert result.fuel_consumed_gallons is None


def test_detour_can_make_a_leg_infeasible():
    result = optimize(800.0, [stop("A", 400.0, "3.00", detour=120.0)])

    assert not result.feasible


def test_detour_is_included_in_driving_and_cost():
    result = optimize(800.0, [stop("A", 400.0, "3.00", detour=10.0)])

    assert result.feasible
    assert plan(result) == [("A", Decimal("32"))]
    assert result.fuel_cost_during_trip == Decimal("96.00")
    assert result.driven_miles == 810.0
    assert result.fuel_consumed_gallons == Decimal("82")


def test_exactly_max_range_is_feasible():
    result = optimize(500.0, [])

    assert result.feasible
    assert result.ending_fuel_gallons == Decimal("0")
    assert result.fuel_consumed_gallons == Decimal("50")


def test_just_beyond_max_range_is_infeasible_without_stops():
    result = optimize(501.0, [])

    assert not result.feasible


def test_same_position_cheaper_station_wins():
    result = optimize(
        800.0,
        [stop("EXP", 400.0, "5.00"), stop("CHEAP", 400.0, "2.00")],
    )

    assert plan(result) == [("CHEAP", Decimal("30"))]
    assert result.fuel_cost_during_trip == Decimal("60.00")


def test_eight_decimal_place_prices_are_exact():
    result = optimize(800.0, [stop("A", 400.0, "2.68733333")])

    assert plan(result) == [("A", Decimal("30"))]
    assert result.fuel_cost_during_trip == Decimal("80.6199999")


@pytest.mark.parametrize("price", ["0", "-1.00"])
def test_non_positive_price_is_rejected(price):
    with pytest.raises(ValueError):
        optimize(100.0, [stop("A", 50.0, price)])


def test_unsorted_stops_are_rejected():
    with pytest.raises(ValueError):
        optimize(1000.0, [stop("B", 800.0, "3.00"), stop("A", 200.0, "3.00")])


def test_stop_beyond_destination_is_rejected():
    with pytest.raises(ValueError):
        optimize(100.0, [stop("A", 150.0, "3.00")])
