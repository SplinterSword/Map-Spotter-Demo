"""Integration tests for the station enrichment command."""

from decimal import Decimal
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from fuel.models import FuelStation


def write_gazetteer(path: Path) -> Path:
    path.write_text(
        "city,state,latitude,longitude\nBIG CABIN,OK,36.537865,-95.221358\n",
        encoding="utf-8",
    )
    return path


def make_station(source_id: str, city: str, **overrides):
    values = {
        "source_station_id": source_id,
        "name": f"Stop {source_id}",
        "address": "I-44",
        "city": city,
        "state": "OK",
        "rack_id": "1",
        "retail_price": Decimal("3.00"),
    }
    values.update(overrides)
    return FuelStation.objects.create(**values)


@pytest.mark.django_db
def test_enrichment_persists_city_centroids(tmp_path, capsys):
    gazetteer = write_gazetteer(tmp_path / "cities.csv")
    matched = make_station("1", "Big Cabin")
    unresolved = make_station("2", "Nowhere")

    call_command("geocode_fuel_stations", "--gazetteer", str(gazetteer))
    output = capsys.readouterr().out

    assert "candidates: 2" in output
    assert "city centroids found: 1" in output
    assert "unresolved: 1" in output

    matched.refresh_from_db()
    unresolved.refresh_from_db()
    assert matched.geocoding_status == "needs_review"
    assert matched.geocoding_match_type == "city_centroid"
    assert matched.geocoding_provider == "geonames_cities500"
    assert matched.latitude == Decimal("36.537865")
    assert matched.geocoded_at is not None
    assert unresolved.geocoding_status == "failed"
    assert unresolved.latitude is None


@pytest.mark.django_db
def test_dry_run_does_not_write(tmp_path, capsys):
    gazetteer = write_gazetteer(tmp_path / "cities.csv")
    station = make_station("1", "Big Cabin")

    call_command("geocode_fuel_stations", "--gazetteer", str(gazetteer), "--dry-run")
    output = capsys.readouterr().out

    assert "dry run" in output
    assert "city centroids found: 1" in output
    station.refresh_from_db()
    assert station.geocoding_status == "pending"
    assert station.latitude is None


@pytest.mark.django_db
def test_only_pending_stations_are_processed_by_default(tmp_path, capsys):
    gazetteer = write_gazetteer(tmp_path / "cities.csv")
    make_station("1", "Big Cabin", geocoding_status="needs_review")

    call_command("geocode_fuel_stations", "--gazetteer", str(gazetteer))

    assert "candidates: 0" in capsys.readouterr().out


@pytest.mark.django_db
def test_retry_failed_reprocesses_unresolved_stations(tmp_path, capsys):
    gazetteer = write_gazetteer(tmp_path / "cities.csv")
    make_station("1", "Nowhere")

    call_command("geocode_fuel_stations", "--gazetteer", str(gazetteer))
    capsys.readouterr()
    call_command("geocode_fuel_stations", "--gazetteer", str(gazetteer), "--retry-failed")

    assert "candidates: 1" in capsys.readouterr().out


@pytest.mark.django_db
def test_limit_restricts_candidates(tmp_path, capsys):
    gazetteer = write_gazetteer(tmp_path / "cities.csv")
    make_station("1", "Big Cabin")
    make_station("2", "Big Cabin")

    call_command("geocode_fuel_stations", "--gazetteer", str(gazetteer), "--limit", "1")

    assert "candidates: 1" in capsys.readouterr().out
    assert FuelStation.objects.filter(latitude__isnull=False).count() == 1


@pytest.mark.django_db
def test_missing_gazetteer_raises_command_error(tmp_path):
    with pytest.raises(CommandError, match="No such file"):
        call_command(
            "geocode_fuel_stations",
            "--gazetteer",
            str(tmp_path / "missing.csv"),
        )
