"""Tests for the pure CSV importer."""

import csv
from decimal import Decimal

import pytest

from fuel.importer import (
    REQUIRED_COLUMNS,
    ImportReport,
    MissingColumnsError,
    collect_records,
    parse_row,
    read_stations,
    validate_columns,
)


def make_row(**overrides):
    row = {
        "OPIS Truckstop ID": "1",
        "Truckstop Name": "  STOP NAME  ",
        "Address": " I-10, EXIT 2 ",
        "City": " Town ",
        "State": " tx ",
        "Rack ID": " 9 ",
        "Retail Price": " 3.00733333 ",
    }
    row.update(overrides)
    return row


def test_parse_row_trims_and_normalizes():
    record, reason = parse_row(make_row())

    assert reason is None
    assert record.source_station_id == "1"
    assert record.name == "STOP NAME"
    assert record.address == "I-10, EXIT 2"
    assert record.city == "Town"
    assert record.state == "TX"
    assert record.rack_id == "9"
    assert record.retail_price == Decimal("3.00733333")


@pytest.mark.parametrize("bad_price", ["", "0", "-1", "abc", "NaN", "Infinity"])
def test_invalid_prices_are_rejected(bad_price):
    record, reason = parse_row(make_row(**{"Retail Price": bad_price}))

    assert record is None
    assert reason == "invalid_price"


def test_missing_station_id_is_rejected():
    record, reason = parse_row(make_row(**{"OPIS Truckstop ID": "  "}))

    assert record is None
    assert reason == "missing_station_id"


@pytest.mark.parametrize("state", ["ON", "AB", "ZZ", ""])
def test_non_us_states_are_rejected(state):
    record, reason = parse_row(make_row(State=state))

    assert record is None
    assert reason == "non_us_state"


def test_missing_columns_raise():
    with pytest.raises(MissingColumnsError, match="missing required columns"):
        validate_columns(["OPIS Truckstop ID", "Retail Price"])


def test_last_valid_row_wins_and_conflicts_are_counted():
    rows = [
        make_row(**{"Retail Price": "3.0"}),
        make_row(**{"Retail Price": "4.0"}),
        make_row(**{"OPIS Truckstop ID": "2", "Retail Price": "2.5"}),
        make_row(**{"OPIS Truckstop ID": "3", "State": "ON"}),
        make_row(**{"OPIS Truckstop ID": "4", "Retail Price": "oops"}),
    ]
    report = ImportReport()

    records = collect_records(rows, report)

    assert set(records) == {"1", "2"}
    assert records["1"].retail_price == Decimal("4.0")
    assert report.rows_read == 5
    assert report.valid_rows == 3
    assert report.duplicate_rows == 1
    assert report.conflicting_price_groups == 1
    assert report.skipped_non_us == 1
    assert report.invalid_rows == 1


def test_read_stations_parses_a_csv_file(tmp_path):
    path = tmp_path / "stations.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(REQUIRED_COLUMNS)
        writer.writerow(["1", "STOP", "I-10", "Town", "TX", "9", "3.0"])
    report = ImportReport()

    records = read_stations(path, report)

    assert len(records) == 1
    assert records[0].retail_price == Decimal("3.0")
    assert report.rows_read == 1
