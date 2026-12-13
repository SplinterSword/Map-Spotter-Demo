"""Integration tests for the station enrichment command."""

from decimal import Decimal
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from fuel.models import FuelStation
from fuel.providers.opencage import LookupOutcome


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


@pytest.mark.django_db
def test_opencage_requires_api_key(settings):
    settings.OPENCAGE_API_KEY = ""

    with pytest.raises(CommandError, match="OPENCAGE_API_KEY"):
        call_command("geocode_fuel_stations", "--provider", "opencage")


@pytest.mark.django_db
def test_opencage_persists_coordinates(settings, monkeypatch, capsys):
    settings.OPENCAGE_API_KEY = "test-key"
    station = make_station("1", "Big Cabin", geocoding_provider="geonames_cities500")

    async def fake(stations, api_key, **kwargs):
        assert api_key == "test-key"
        assert [query.source_station_id for query in stations] == ["1"]
        return [
            LookupOutcome(
                station_id="1",
                status="success",
                latitude=Decimal("36.537865"),
                longitude=Decimal("-95.221358"),
                match_type="opencage_precise",
            )
        ]

    monkeypatch.setattr("fuel.management.commands.geocode_fuel_stations.geocode_stations", fake)
    call_command("geocode_fuel_stations", "--provider", "opencage")
    output = capsys.readouterr().out

    station.refresh_from_db()
    assert "precise matches: 1" in output
    assert station.geocoding_status == "success"
    assert station.geocoding_provider == "opencage"
    assert station.geocoding_match_type == "opencage_precise"
    assert station.latitude == Decimal("36.537865")
    assert station.geocoded_at is not None


@pytest.mark.django_db
def test_opencage_dry_run_does_not_write(settings, monkeypatch):
    settings.OPENCAGE_API_KEY = "test-key"
    station = make_station(
        "1",
        "Big Cabin",
        geocoding_provider="geonames_cities500",
        geocoding_status="needs_review",
    )

    async def fake(stations, api_key, **kwargs):
        return [
            LookupOutcome(
                station_id="1",
                status="success",
                latitude=Decimal("36.537865"),
                longitude=Decimal("-95.221358"),
                match_type="opencage_precise",
            )
        ]

    monkeypatch.setattr("fuel.management.commands.geocode_fuel_stations.geocode_stations", fake)
    call_command("geocode_fuel_stations", "--provider", "opencage", "--dry-run")

    station.refresh_from_db()
    assert station.geocoding_status == "needs_review"
    assert station.geocoding_provider == "geonames_cities500"
    assert station.latitude is None


@pytest.mark.django_db
def test_opencage_failure_keeps_existing_centroid(settings, monkeypatch):
    settings.OPENCAGE_API_KEY = "test-key"
    station = make_station(
        "1",
        "Big Cabin",
        geocoding_provider="geonames_cities500",
        geocoding_status="needs_review",
        latitude=Decimal("36.100000"),
        longitude=Decimal("-95.200000"),
    )

    async def fake(stations, api_key, **kwargs):
        return [LookupOutcome(station_id="1", status="failed", error="low_confidence")]

    monkeypatch.setattr("fuel.management.commands.geocode_fuel_stations.geocode_stations", fake)
    call_command("geocode_fuel_stations", "--provider", "opencage")

    station.refresh_from_db()
    assert station.geocoding_status == "needs_review"
    assert station.latitude == Decimal("36.100000")
    assert station.geocoding_provider == "geonames_cities500"


@pytest.mark.django_db
def test_opencage_only_targets_stations_on_city_centroids(settings, monkeypatch, capsys):
    settings.OPENCAGE_API_KEY = "test-key"
    make_station("1", "Big Cabin", geocoding_provider="opencage")

    async def fake(stations, api_key, **kwargs):
        raise AssertionError("no requests should be made")

    monkeypatch.setattr("fuel.management.commands.geocode_fuel_stations.geocode_stations", fake)
    call_command("geocode_fuel_stations", "--provider", "opencage")

    assert "candidates: 0" in capsys.readouterr().out
