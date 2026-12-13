"""Offline city-centroid enrichment for fuel stations.

The supplied CSV contains highway exits rather than street addresses, so no
public geocoder can resolve them reliably in bulk. City centroids from the
bundled, CC-BY-licensed GeoNames gazetteer are used instead. Every resulting
coordinate is explicitly marked ``needs_review``: it is a city-level
approximation, never a verified station location.

This module makes no HTTP requests and has no Django dependencies.
"""

import csv
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

CITY_CENTROID_PROVIDER = "geonames_cities500"
CITY_CENTROID_MATCH_TYPE = "city_centroid"

STATUS_FAILED = "failed"
STATUS_NEEDS_REVIEW = "needs_review"

REQUIRED_COLUMNS = {"city", "state", "latitude", "longitude"}


@dataclass(frozen=True)
class GeocodingOutcome:
    latitude: Decimal | None
    longitude: Decimal | None
    status: str
    match_type: str | None
    provider: str


def normalize_city(name: str) -> str:
    """Normalize a city name for gazetteer lookup."""
    return " ".join(re.sub(r"[^\w\s]", " ", name).upper().split())


def load_city_centroids(
    path: Path,
) -> dict[tuple[str, str], tuple[Decimal, Decimal]]:
    """Load the gazetteer into a ``(city, state) -> (lat, lon)`` mapping."""
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"gazetteer missing columns: {', '.join(sorted(missing))}")
        centroids: dict[tuple[str, str], tuple[Decimal, Decimal]] = {}
        for row in reader:
            key = (normalize_city(row["city"]), row["state"].strip().upper())
            centroids[key] = (Decimal(row["latitude"]), Decimal(row["longitude"]))
    return centroids


def geocode_station(
    city: str,
    state: str,
    centroids: dict[tuple[str, str], tuple[Decimal, Decimal]],
) -> GeocodingOutcome:
    """Look up a station's city centroid; report failure when absent."""
    coordinates = centroids.get((normalize_city(city), state.strip().upper()))
    if coordinates is None:
        return GeocodingOutcome(
            latitude=None,
            longitude=None,
            status=STATUS_FAILED,
            match_type=None,
            provider=CITY_CENTROID_PROVIDER,
        )
    return GeocodingOutcome(
        latitude=coordinates[0],
        longitude=coordinates[1],
        status=STATUS_NEEDS_REVIEW,
        match_type=CITY_CENTROID_MATCH_TYPE,
        provider=CITY_CENTROID_PROVIDER,
    )
