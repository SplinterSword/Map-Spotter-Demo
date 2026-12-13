"""Tests for the resumable OpenCage enrichment checkpoint."""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.management import call_command
from django.utils import timezone

from fuel.coordinates import export_coordinates, load_coordinates
from fuel.models import FuelStation, GeocodingCheckpoint
from fuel.providers.opencage import (
    STATUS_FAILED,
    STATUS_SUCCESS,
    LookupOutcome,
)


def make_station(source_id: str, **overrides):
    values = {
        "source_station_id": source_id,
        "name": f"Stop {source_id}",
        "address": "I-10",
        "city": "Big Cabin",
        "state": "OK",
        "rack_id": "1",
        "retail_price": Decimal("3.00"),
        "geocoding_provider": "geonames_cities500",
        "geocoding_status": "needs_review",
        "latitude": Decimal("36.100000"),
        "longitude": Decimal("-95.200000"),
    }
    values.update(overrides)
    return FuelStation.objects.create(**values)


def patch_geocoder(monkeypatch, outcomes_for):
    """Install a fake async geocoder that returns outcomes for its stations."""

    def fake(stations, api_key, **kwargs):
        return outcomes_for(stations)

    monkeypatch.setattr("fuel.management.commands.geocode_fuel_stations.geocode_stations", fake)


def success(station, **overrides):
    values = {
        "station_id": station.source_station_id,
        "status": STATUS_SUCCESS,
        "latitude": Decimal("36.537865"),
        "longitude": Decimal("-95.221358"),
        "match_type": "opencage_precise",
    }
    values.update(overrides)
    return LookupOutcome(**values)


@pytest.mark.django_db
def test_checkpoint_advances_cursor_and_caps_batch(settings, monkeypatch):
    settings.OPENCAGE_API_KEY = "test-key"
    settings.OPENCAGE_DAILY_LIMIT = 2
    settings.OPENCAGE_SAFETY_MARGIN = 0
    make_station("1")
    second = make_station("2")
    third = make_station("3")
    queried = []

    def outcomes_for(stations):
        queried.extend(station.source_station_id for station in stations)
        return [success(station) for station in stations]

    patch_geocoder(monkeypatch, outcomes_for)
    call_command("geocode_fuel_stations", "--provider", "opencage")

    checkpoint = GeocodingCheckpoint.objects.get(pk=1)
    assert queried == ["1", "2"]
    assert checkpoint.requests_today == 2
    assert checkpoint.last_station_pk == second.pk
    assert checkpoint.precise_count == 2
    third.refresh_from_db()
    assert third.geocoding_provider == "geonames_cities500"


@pytest.mark.django_db
def test_limit_caps_the_batch(settings, monkeypatch):
    settings.OPENCAGE_API_KEY = "test-key"
    make_station("1")
    make_station("2")
    make_station("3")
    queried = []

    def outcomes_for(stations):
        queried.extend(station.source_station_id for station in stations)
        return [success(station) for station in stations]

    patch_geocoder(monkeypatch, outcomes_for)
    call_command("geocode_fuel_stations", "--provider", "opencage", "--limit", "2")

    assert queried == ["1", "2"]


@pytest.mark.django_db
def test_resume_after_day_rollover_skips_upgraded_stations(settings, monkeypatch):
    settings.OPENCAGE_API_KEY = "test-key"
    settings.OPENCAGE_DAILY_LIMIT = 2
    settings.OPENCAGE_SAFETY_MARGIN = 0
    make_station("1", geocoding_provider="opencage")
    third = make_station("3")
    checkpoint = GeocodingCheckpoint.objects.create(
        pk=1,
        last_station_pk=third.pk - 1,
        requests_today=2,
        quota_reset_at=timezone.now() - timedelta(hours=1),
        precise_count=1,
    )

    patch_geocoder(monkeypatch, lambda stations: [success(station) for station in stations])
    call_command("geocode_fuel_stations", "--provider", "opencage")

    checkpoint.refresh_from_db()
    assert checkpoint.requests_today == 1
    assert checkpoint.precise_count == 2
    assert checkpoint.last_station_pk == third.pk


@pytest.mark.django_db
def test_json_attempts_are_skipped(settings, monkeypatch, capsys):
    settings.OPENCAGE_API_KEY = "test-key"
    make_station("1")
    export_coordinates(
        Path(settings.STATION_COORDINATES_PATH),
        {
            "1": {
                "latitude": "36.100000",
                "longitude": "-95.200000",
                "geocoding_status": "needs_review",
                "geocoding_provider": "geonames_cities500",
                "geocoding_match_type": "city_centroid",
                "geocoded_at": None,
                "opencage_attempted_at": "2026-12-13T00:00:00Z",
            }
        },
    )
    patch_geocoder(monkeypatch, lambda stations: pytest.fail("no requests expected"))

    call_command("geocode_fuel_stations", "--provider", "opencage")

    assert "candidates: 0" in capsys.readouterr().out


@pytest.mark.django_db
def test_budget_exhausted_makes_no_requests(settings, monkeypatch, capsys):
    settings.OPENCAGE_API_KEY = "test-key"
    make_station("1")
    GeocodingCheckpoint.objects.create(
        pk=1,
        requests_today=settings.OPENCAGE_DAILY_LIMIT,
        quota_reset_at=timezone.now() + timedelta(hours=3),
    )
    patch_geocoder(monkeypatch, lambda stations: pytest.fail("no requests expected"))

    call_command("geocode_fuel_stations", "--provider", "opencage")

    assert "daily budget exhausted" in capsys.readouterr().out


@pytest.mark.django_db
def test_failed_stations_are_marked_attempted_once(settings, monkeypatch):
    settings.OPENCAGE_API_KEY = "test-key"
    station = make_station("1")
    calls = []

    def outcomes_for(stations):
        calls.extend(stations)
        return [
            LookupOutcome(
                station_id=station.source_station_id,
                status=STATUS_FAILED,
                error="low_confidence",
            )
            for station in stations
        ]

    patch_geocoder(monkeypatch, outcomes_for)
    call_command("geocode_fuel_stations", "--provider", "opencage")
    checkpoint = GeocodingCheckpoint.objects.get(pk=1)
    checkpoint.quota_reset_at = timezone.now() - timedelta(hours=1)
    checkpoint.save()
    call_command("geocode_fuel_stations", "--provider", "opencage")

    station.refresh_from_db()
    assert station.opencage_attempted_at is not None
    assert station.latitude == Decimal("36.100000")
    assert checkpoint.failed_count == 1
    assert len(calls) == 1


@pytest.mark.django_db
def test_dry_run_does_not_touch_checkpoint(settings, monkeypatch):
    settings.OPENCAGE_API_KEY = "test-key"
    make_station("1")
    patch_geocoder(monkeypatch, lambda stations: [success(station) for station in stations])

    call_command("geocode_fuel_stations", "--provider", "opencage", "--dry-run")

    assert not GeocodingCheckpoint.objects.filter(pk=1).exists()


@pytest.mark.django_db
def test_quota_reset_from_response_is_persisted(settings, monkeypatch):
    settings.OPENCAGE_API_KEY = "test-key"
    make_station("1")
    reset_at = timezone.now() + timedelta(hours=6)
    patch_geocoder(
        monkeypatch,
        lambda stations: [success(station, quota_reset_at=reset_at) for station in stations],
    )

    call_command("geocode_fuel_stations", "--provider", "opencage")

    assert GeocodingCheckpoint.objects.get(pk=1).quota_reset_at == reset_at


@pytest.mark.django_db
def test_json_is_flushed_after_each_entry(settings, monkeypatch):
    settings.OPENCAGE_API_KEY = "test-key"
    make_station("1")
    make_station("2")
    path = Path(settings.STATION_COORDINATES_PATH)
    snapshots = []

    def fake_sync(stations, api_key, **kwargs):
        results = []
        for query in stations:
            if kwargs.get("on_outcome") is not None:
                kwargs["on_outcome"](query, success(query))
            results.append(success(query))
            snapshots.append(set(load_coordinates(path)))
        return results

    monkeypatch.setattr(
        "fuel.management.commands.geocode_fuel_stations.geocode_stations", fake_sync
    )
    call_command("geocode_fuel_stations", "--provider", "opencage")

    assert snapshots == [{"1"}, {"1", "2"}]


@pytest.mark.django_db
def test_dry_run_writes_no_json_entries(settings, monkeypatch):
    settings.OPENCAGE_API_KEY = "test-key"
    make_station("1")

    def fake_sync(stations, api_key, **kwargs):
        assert kwargs.get("on_outcome") is None
        return [success(query) for query in stations]

    monkeypatch.setattr(
        "fuel.management.commands.geocode_fuel_stations.geocode_stations", fake_sync
    )
    call_command("geocode_fuel_stations", "--provider", "opencage", "--dry-run")

    assert load_coordinates(Path(settings.STATION_COORDINATES_PATH)) == {}


@pytest.mark.django_db
def test_quota_abort_does_not_mark_unprocessed_stations(settings, monkeypatch):
    settings.OPENCAGE_API_KEY = "test-key"
    first = make_station("1")
    second = make_station("2")
    make_station("3")
    patch_geocoder(
        monkeypatch,
        lambda stations: [
            success(stations[0]),
            LookupOutcome(
                station_id=stations[1].source_station_id,
                status=STATUS_FAILED,
                error="quota_exceeded",
            ),
            LookupOutcome(
                station_id=stations[2].source_station_id, status=STATUS_FAILED, error="aborted"
            ),
        ],
    )

    call_command("geocode_fuel_stations", "--provider", "opencage")

    checkpoint = GeocodingCheckpoint.objects.get(pk=1)
    assert checkpoint.requests_today == 1
    assert checkpoint.last_station_pk == first.pk
    second.refresh_from_db()
    assert second.opencage_attempted_at is None
