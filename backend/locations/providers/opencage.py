"""Address geocoding via the official OpenCage SDK.

Used only when a client supplies an address instead of coordinates. The SDK
is injectable for mocked tests; no station geocoding happens here.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.conf import settings
from opencage.geocoder import (
    ForbiddenError,
    InvalidInputError,
    NetworkError,
    NetworkTimeoutError,
    NotAuthorizedError,
    OpenCageGeocode,
    RateLimitExceededError,
    UnknownError,
)
from pyproj import Geod

PROVIDER_NAME = "opencage"
AMBIGUITY_DISTANCE_METERS = 5000.0


class LocationError(Exception):
    """Base class for user-facing location resolution failures."""


class LocationNotFoundError(LocationError):
    pass


class LocationOutsideUS(LocationError):
    pass


class AmbiguousLocation(LocationError):
    pass


class GeocodingUnavailableError(LocationError):
    pass


@dataclass(frozen=True)
class ResolvedLocation:
    latitude: Decimal
    longitude: Decimal
    formatted: str
    match_type: str | None
    confidence: int | None


def _decimal(value: object, *, low: int, high: int) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"invalid geocoding coordinate: {value!r}") from exc
    if not (low <= parsed <= high):
        raise ValueError(f"geocoding coordinate out of range: {value!r}")
    return parsed


def geocode_address(address: str, geocoder: OpenCageGeocode | None = None) -> ResolvedLocation:
    """Resolve a US address string to one unambiguous coordinate pair."""
    if geocoder is None:
        geocoder = OpenCageGeocode(settings.OPENCAGE_API_KEY)

    try:
        results = geocoder.geocode(
            address,
            countrycode="us",
            limit=5,
            language="en",
            no_annotations=1,
        )
    except (
        RateLimitExceededError,
        ForbiddenError,
        NotAuthorizedError,
        NetworkTimeoutError,
        NetworkError,
        UnknownError,
        InvalidInputError,
    ) as exc:
        raise GeocodingUnavailableError("Geocoding service unavailable") from exc

    if not results:
        raise LocationNotFoundError(f"No US location found for {address!r}")
    for result in results:
        components = result.get("components") or {}
        if str(components.get("country_code") or "").upper() != "US":
            raise LocationOutsideUS(f"Location is outside the United States: {address!r}")

    first = results[0]
    components = first.get("components") or {}
    confidence = first.get("confidence")
    if len(results) > 1:
        second = results[1]
        second_confidence = second.get("confidence")
        if confidence is not None and second_confidence == confidence:
            first_lat = (first.get("geometry") or {}).get("lat")
            first_lon = (first.get("geometry") or {}).get("lng")
            second_lat = (second.get("geometry") or {}).get("lat")
            second_lon = (second.get("geometry") or {}).get("lng")
            if None not in (first_lat, first_lon, second_lat, second_lon):
                distance = Geod(ellps="WGS84").inv(
                    float(first_lon), float(first_lat), float(second_lon), float(second_lat)
                )[2]
                if distance > AMBIGUITY_DISTANCE_METERS:
                    raise AmbiguousLocation(f"Ambiguous address: {address!r}")

    geometry = first.get("geometry") or {}
    return ResolvedLocation(
        latitude=_decimal(geometry.get("lat"), low=-90, high=90),
        longitude=_decimal(geometry.get("lng"), low=-180, high=180),
        formatted=str(first.get("formatted") or address),
        match_type=str(components.get("_type") or "") or None,
        confidence=int(confidence) if confidence is not None else None,
    )
