"""Pure parsing, validation and deduplication of the supplied fuel CSV.

This module deliberately has no Django dependencies: it works with ordinary
Python data structures so it can be tested without a database.
"""

import csv
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

REQUIRED_COLUMNS = (
    "OPIS Truckstop ID",
    "Truckstop Name",
    "Address",
    "City",
    "State",
    "Rack ID",
    "Retail Price",
)

# 50 US states plus the District of Columbia.
US_STATES = frozenset(
    {
        "AL",
        "AK",
        "AZ",
        "AR",
        "CA",
        "CO",
        "CT",
        "DE",
        "DC",
        "FL",
        "GA",
        "HI",
        "ID",
        "IL",
        "IN",
        "IA",
        "KS",
        "KY",
        "LA",
        "ME",
        "MD",
        "MA",
        "MI",
        "MN",
        "MS",
        "MO",
        "MT",
        "NE",
        "NV",
        "NH",
        "NJ",
        "NM",
        "NY",
        "NC",
        "ND",
        "OH",
        "OK",
        "OR",
        "PA",
        "RI",
        "SC",
        "SD",
        "TN",
        "TX",
        "UT",
        "VT",
        "VA",
        "WA",
        "WV",
        "WI",
        "WY",
    }
)

CANADIAN_PROVINCES = frozenset({"AB", "BC", "MB", "NB", "NS", "ON", "QC", "SK", "YT"})

MAX_SAMPLE_ISSUES = 20


class MissingColumnsError(ValueError):
    """Raised when the CSV does not contain all required columns."""


@dataclass(frozen=True)
class StationRecord:
    source_station_id: str
    name: str
    address: str
    city: str
    state: str
    rack_id: str
    retail_price: Decimal


@dataclass
class ImportReport:
    rows_read: int = 0
    valid_rows: int = 0
    created: int = 0
    updated: int = 0
    duplicate_rows: int = 0
    conflicting_price_groups: int = 0
    skipped_non_us: int = 0
    invalid_rows: int = 0
    sample_issues: list[str] = field(default_factory=list)

    def note_issue(self, line_number: int, reason: str) -> None:
        if len(self.sample_issues) < MAX_SAMPLE_ISSUES:
            self.sample_issues.append(f"line {line_number}: {reason}")


def validate_columns(fieldnames: Iterable[str | None]) -> None:
    """Fail loudly when a required CSV column is absent."""
    present = {name for name in fieldnames if name is not None}
    missing = [column for column in REQUIRED_COLUMNS if column not in present]
    if missing:
        raise MissingColumnsError(f"missing required columns: {', '.join(missing)}")


def parse_row(row: Mapping[str, str | None]) -> tuple[StationRecord | None, str | None]:
    """Validate and normalize one CSV row.

    Returns a ``(record, None)`` pair on success or ``(None, reason)`` on
    rejection. Reasons are ``missing_station_id``, ``non_us_state``, or
    ``invalid_price``.
    """
    values = {column: (row.get(column) or "").strip() for column in REQUIRED_COLUMNS}

    station_id = values["OPIS Truckstop ID"]
    if not station_id:
        return None, "missing_station_id"

    state = values["State"].upper()
    if state not in US_STATES:
        return None, "non_us_state"

    try:
        price = Decimal(values["Retail Price"])
    except InvalidOperation:
        return None, "invalid_price"
    if not price.is_finite() or price <= 0:
        return None, "invalid_price"

    return (
        StationRecord(
            source_station_id=station_id,
            name=values["Truckstop Name"],
            address=values["Address"],
            city=values["City"],
            state=state,
            rack_id=values["Rack ID"],
            retail_price=price,
        ),
        None,
    )


def collect_records(
    rows: Iterable[Mapping[str, str | None]], report: ImportReport
) -> dict[str, StationRecord]:
    """Deduplicate rows by station ID; the last valid row wins."""
    stations: dict[str, StationRecord] = {}
    conflicting: set[str] = set()

    for line_number, row in enumerate(rows, start=2):
        report.rows_read += 1
        record, reason = parse_row(row)
        if record is None:
            if reason == "non_us_state":
                report.skipped_non_us += 1
            else:
                report.invalid_rows += 1
            report.note_issue(line_number, reason or "unknown_reason")
            continue

        report.valid_rows += 1
        previous = stations.get(record.source_station_id)
        if previous is not None:
            report.duplicate_rows += 1
            if previous.retail_price != record.retail_price:
                conflicting.add(record.source_station_id)
        stations[record.source_station_id] = record

    report.conflicting_price_groups = len(conflicting)
    return stations


def read_stations(path: Path, report: ImportReport) -> list[StationRecord]:
    """Read a CSV file and return one record per unique US station ID."""
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        validate_columns(reader.fieldnames or [])
        return list(collect_records(reader, report).values())
