"""Integration tests for the station enrichment command (OpenCage only)."""

from decimal import Decimal

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from fuel.models import FuelStation
from fuel.providers.opencage import LookupOutcome


def make_station(source_id: str, city: str = "Big Cabin", **overrides):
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


def success_outcome(station_id="1"):
    return LookupOutcome(
        station_id=station_id,
        status="success",
        latitude=Decimal("36.537865"),
        longitude=Decimal("-95.221358"),
        match_type="opencage_precise",
    )


@pytest.mark.django_db
def test_opencage_requires_api_key(settings):
    settings.OPENCAGE_API_KEY = ""

    with pytest.raises(CommandError, match="OPENCAGE_API_KEY"):
        call_command("geocode_fuel_stations")


@pytest.mark.django_db
def test_opencage_persists_coordinates(settings, monkeypatch, capsys):
    settings.OPENCAGE_API_KEY = "test-key"
    station = make_station("1")

    def fake(stations, api_key, **kwargs):
        assert api_key == "test-key"
        assert [query.source_station_id for query in stations] == ["1"]
        return [success_outcome("1")]

    monkeypatch.setattr("fuel.management.commands.geocode_fuel_stations.geocode_stations", fake)
    call_command("geocode_fuel_stations")
    output = capsys.readouterr().out

    station.refresh_from_db()
    assert "precise matches: 1" in output
    assert station.geocoding_status == "success"
    assert station.geocoding_provider == "opencage"
    assert station.geocoding_match_type == "opencage_precise"
    assert station.latitude == Decimal("36.537865")
    assert station.geocoded_at is not None
    assert station.opencage_attempted_at is not None


@pytest.mark.django_db
def test_opencage_dry_run_does_not_write(settings, monkeypatch):
    settings.OPENCAGE_API_KEY = "test-key"
    station = make_station("1")

    def fake(stations, api_key, **kwargs):
        return [success_outcome("1")]

    monkeypatch.setattr("fuel.management.commands.geocode_fuel_stations.geocode_stations", fake)
    call_command("geocode_fuel_stations", "--dry-run")

    station.refresh_from_db()
    assert station.geocoding_status == "pending"
    assert station.geocoding_provider is None
    assert station.latitude is None


@pytest.mark.django_db
def test_failed_lookup_leaves_no_coordinates(settings, monkeypatch):
    settings.OPENCAGE_API_KEY = "test-key"
    station = make_station(
        "1",
        latitude=Decimal("36.100000"),
        longitude=Decimal("-95.200000"),
    )

    def fake(stations, api_key, **kwargs):
        return [LookupOutcome(station_id="1", status="failed", error="low_confidence")]

    monkeypatch.setattr("fuel.management.commands.geocode_fuel_stations.geocode_stations", fake)
    call_command("geocode_fuel_stations")

    station.refresh_from_db()
    assert station.geocoding_status == "failed"
    assert station.geocoding_provider == "opencage"
    assert station.latitude is None
    assert station.longitude is None
    assert station.geocoding_match_type is None
    assert station.opencage_attempted_at is not None


@pytest.mark.django_db
def test_only_unattempted_stations_are_processed(settings, monkeypatch, capsys):
    settings.OPENCAGE_API_KEY = "test-key"
    make_station("1", opencage_attempted_at=timezone.now())

    def fake(stations, api_key, **kwargs):
        raise AssertionError("no requests should be made")

    monkeypatch.setattr("fuel.management.commands.geocode_fuel_stations.geocode_stations", fake)
    call_command("geocode_fuel_stations")

    assert "candidates: 0" in capsys.readouterr().out
