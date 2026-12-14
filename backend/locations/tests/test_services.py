"""Tests for location resolution caching."""

from decimal import Decimal

import pytest

from locations.models import GeocodedAddress
from locations.providers.opencage import ResolvedLocation
from locations.services import normalize_address, resolve_location


def fake_geocode(monkeypatch, calls):
    def fake(address):
        calls.append(address)
        return ResolvedLocation(
            latitude=Decimal("32.7767"),
            longitude=Decimal("-96.7970"),
            formatted="Dallas, TX, USA",
            match_type="city",
            confidence=8,
        )

    monkeypatch.setattr("locations.services.geocode_address", fake)


def test_normalize_address():
    assert normalize_address("  Dallas,   TX ") == "dallas, tx"


@pytest.mark.django_db
def test_coordinates_never_call_geocoder(monkeypatch):
    calls = []
    fake_geocode(monkeypatch, calls)

    point = resolve_location({"latitude": 40.0, "longitude": -100.0})

    assert point.source == "coordinates"
    assert calls == []
    assert GeocodedAddress.objects.count() == 0


@pytest.mark.django_db
def test_address_cache_miss_then_hit(monkeypatch):
    calls = []
    fake_geocode(monkeypatch, calls)

    first = resolve_location({"address": " Dallas, TX "})
    second = resolve_location({"address": "dallas, tx"})

    assert len(calls) == 1
    assert first.cached is False
    assert second.cached is True
    assert (first.latitude, first.longitude) == (second.latitude, second.longitude)
    assert GeocodedAddress.objects.count() == 1
    assert GeocodedAddress.objects.get().query == "dallas, tx"
