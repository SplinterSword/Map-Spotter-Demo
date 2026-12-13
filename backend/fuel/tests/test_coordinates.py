"""Tests for the committed coordinates artifact and its synchronization."""

import csv
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.management import call_command

from fuel.coordinates import (
    export_coordinates,
    load_coordinates,
    sync_coordinates,
    sync_on_migrate,
)
from fuel.importer import REQUIRED_COLUMNS
from fuel.models import FuelStation

ENTRY = {
    "latitude": "36.537865",
    "longitude": "-95.221358",
    "geocoding_status": "success",
    "geocoding_provider": "opencage",
    "geocoding_match_type": "opencage_precise",
    "geocoded_at": "2026-12-13T15:00:00Z",
    "opencage_attempted_at": "2026-12-13T15:00:00Z",
}


def make_station(source_id: str = "1", **overrides):
    values = {
        "source_station_id": source_id,
        "name": f"Stop {source_id}",
        "address": "I-44",
        "city": "Big Cabin",
        "state": "OK",
        "rack_id": "1",
        "retail_price": Decimal("3.00"),
    }
    values.update(overrides)
    return FuelStation.objects.create(**values)


def test_export_and_load_roundtrip(tmp_path):
    path = tmp_path / "station_coordinates.json"
    export_coordinates(path, {"7": ENTRY, "9": ENTRY})

    assert load_coordinates(path) == {"7": ENTRY, "9": ENTRY}
    assert path.exists()
    assert not Path(str(path) + ".tmp").exists()
    text = path.read_text(encoding="utf-8")
    assert text.index('"7"') < text.index('"9"')


def test_load_missing_file_returns_empty(tmp_path):
    assert load_coordinates(tmp_path / "missing.json") == {}


@pytest.mark.django_db
def test_sync_applies_entry_and_is_idempotent(coordinates_file):
    station = make_station()
    export_coordinates(coordinates_file, {"1": ENTRY, "404": ENTRY})

    assert sync_coordinates(coordinates_file) == 1
    station.refresh_from_db()
    assert station.latitude == Decimal("36.537865")
    assert station.longitude == Decimal("-95.221358")
    assert station.geocoding_provider == "opencage"
    assert station.geocoding_match_type == "opencage_precise"
    assert station.geocoding_status == "success"
    assert station.geocoded_at is not None
    assert station.opencage_attempted_at is not None

    assert sync_coordinates(coordinates_file) == 1


@pytest.mark.django_db
def test_sync_missing_file_is_noop(tmp_path):
    make_station()
    assert sync_coordinates(tmp_path / "missing.json") == 0


@pytest.mark.django_db
def test_sync_on_migrate_tolerates_missing_file(coordinates_file):
    sync_on_migrate()


@pytest.mark.django_db
def test_sync_command_applies_entries(coordinates_file, capsys):
    station = make_station()
    export_coordinates(coordinates_file, {"1": ENTRY})

    call_command("sync_station_coordinates")

    assert "stations updated: 1" in capsys.readouterr().out
    station.refresh_from_db()
    assert station.latitude == Decimal("36.537865")


@pytest.mark.django_db
def test_failed_attempt_entry_is_portable(coordinates_file):
    station = make_station(
        geocoding_provider="geonames_cities500",
        geocoding_status="needs_review",
        latitude=Decimal("36.100000"),
        longitude=Decimal("-95.200000"),
    )
    export_coordinates(
        coordinates_file,
        {
            "1": {
                **ENTRY,
                "geocoding_status": "needs_review",
                "geocoding_provider": "geonames_cities500",
                "geocoding_match_type": "city_centroid",
                "latitude": "36.100000",
                "longitude": "-95.200000",
            }
        },
    )

    assert sync_coordinates(coordinates_file) == 1
    station.refresh_from_db()
    assert station.opencage_attempted_at is not None
    # Legacy centroid entries are normalized: no fallback coordinates survive.
    assert station.latitude is None
    assert station.longitude is None
    assert station.geocoding_status == "failed"
    assert station.geocoding_provider == "opencage"


@pytest.mark.django_db
def test_import_command_syncs_coordinates(tmp_path, coordinates_file, capsys):
    csv_path = tmp_path / "stations.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(REQUIRED_COLUMNS)
        writer.writerow(["1", "Stop", "I-44", "Big Cabin", "OK", "1", "3.0"])
    export_coordinates(coordinates_file, {"1": ENTRY})

    call_command("import_fuel_stations", "--csv", str(csv_path))

    assert "coordinates synced: 1" in capsys.readouterr().out
    station = FuelStation.objects.get(source_station_id="1")
    assert station.latitude == Decimal("36.537865")
    assert station.geocoding_provider == "opencage"
