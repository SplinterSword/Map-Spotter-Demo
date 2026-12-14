"""Tests for address geocoding (mocked SDK)."""

from decimal import Decimal

import pytest
from opencage.geocoder import NetworkError, RateLimitExceededError

from locations.providers.opencage import (
    AmbiguousLocation,
    GeocodingUnavailableError,
    LocationNotFoundError,
    LocationOutsideUS,
    geocode_address,
)


def result(lat, lng, *, country="us", confidence=8, formatted="Dallas, TX", kind="city"):
    return {
        "confidence": confidence,
        "formatted": formatted,
        "geometry": {"lat": lat, "lng": lng},
        "components": {"country_code": country, "_type": kind},
    }


class FakeGeocoder:
    def __init__(self, results, error=None):
        self.results = results
        self.error = error
        self.calls = []

    def geocode(self, query, **kwargs):
        self.calls.append((query, kwargs))
        if self.error is not None:
            raise self.error
        return self.results


def test_success():
    geocoder = FakeGeocoder([result(32.7767, -96.7970)])

    resolved = geocode_address("Dallas, TX", geocoder=geocoder)

    assert resolved.latitude == Decimal("32.7767")
    assert resolved.longitude == Decimal("-96.7970")
    assert resolved.formatted == "Dallas, TX"
    assert resolved.confidence == 8
    query, kwargs = geocoder.calls[0]
    assert query == "Dallas, TX"
    assert kwargs["countrycode"] == "us"


def test_no_results():
    with pytest.raises(LocationNotFoundError):
        geocode_address("Nowhere", geocoder=FakeGeocoder([]))


def test_non_us_result():
    with pytest.raises(LocationOutsideUS):
        geocode_address("Paris", geocoder=FakeGeocoder([result(48.8, 2.3, country="fr")]))


def test_ambiguous_results():
    results = [
        result(32.7767, -96.7970),
        result(40.7128, -74.0060, formatted="New York, NY"),
    ]

    with pytest.raises(AmbiguousLocation):
        geocode_address("Springfield", geocoder=FakeGeocoder(results))


def test_sdk_errors_map_to_unavailable():
    with pytest.raises(GeocodingUnavailableError):
        geocode_address("Dallas", geocoder=FakeGeocoder([], error=NetworkError("offline")))
    with pytest.raises(GeocodingUnavailableError):
        geocode_address("Dallas", geocoder=FakeGeocoder([], error=RateLimitExceededError("quota")))
