"""Tests for offline city-centroid geocoding."""

from decimal import Decimal
from pathlib import Path

import pytest

from fuel.geocoding import (
    CITY_CENTROID_MATCH_TYPE,
    CITY_CENTROID_PROVIDER,
    STATUS_FAILED,
    STATUS_NEEDS_REVIEW,
    geocode_station,
    load_city_centroids,
    normalize_city,
)
from fuel.models import FuelStation


def write_gazetteer(path: Path) -> Path:
    path.write_text(
        "city,state,latitude,longitude\n"
        "BIG CABIN,OK,36.537865,-95.221358\n"
        "TOMAH,WI,44.019207,-90.501948\n",
        encoding="utf-8",
    )
    return path


def test_normalize_city():
    assert normalize_city("  Big Cabin, OK ") == "BIG CABIN OK"
    assert normalize_city("Castleton-On-Hudson") == "CASTLETON ON HUDSON"


def test_load_city_centroids(tmp_path):
    centroids = load_city_centroids(write_gazetteer(tmp_path / "cities.csv"))

    assert centroids[("BIG CABIN", "OK")] == (
        Decimal("36.537865"),
        Decimal("-95.221358"),
    )


def test_load_city_centroids_rejects_missing_columns(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("city,state\nBIG CABIN,OK\n", encoding="utf-8")

    with pytest.raises(ValueError, match="missing columns"):
        load_city_centroids(path)


def test_matched_station_is_marked_needs_review(tmp_path):
    centroids = load_city_centroids(write_gazetteer(tmp_path / "cities.csv"))

    outcome = geocode_station("big cabin", "ok", centroids)

    assert outcome.status == STATUS_NEEDS_REVIEW
    assert outcome.match_type == CITY_CENTROID_MATCH_TYPE
    assert outcome.provider == CITY_CENTROID_PROVIDER
    assert outcome.latitude == Decimal("36.537865")
    assert outcome.longitude == Decimal("-95.221358")


def test_unmatched_station_fails_gracefully(tmp_path):
    centroids = load_city_centroids(write_gazetteer(tmp_path / "cities.csv"))

    outcome = geocode_station("Nowhere", "OK", centroids)

    assert outcome.status == STATUS_FAILED
    assert outcome.latitude is None
    assert outcome.longitude is None
    assert outcome.match_type is None


def test_statuses_are_valid_model_choices():
    choices = {value for value, _ in FuelStation.GeocodingStatus.choices}

    assert {STATUS_FAILED, STATUS_NEEDS_REVIEW} <= choices
