"""OpenCage geocoding adapter built on the official Python SDK.

The SDK handles HTTP, encoding, JSON parsing and API error codes. This module
only adds station query construction, conservative match classification and
sequential pacing for the free trial's 1 request/second limit. It has no
Django dependency and is mockable by injecting a fake geocoder.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Protocol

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

PROVIDER_NAME = "opencage"

STATUS_SUCCESS = "success"
STATUS_NEEDS_REVIEW = "needs_review"
STATUS_FAILED = "failed"

MATCH_PRECISE = "opencage_precise"
MATCH_APPROXIMATE = "opencage_approx"

# OpenCage's _type set is broader than its documented "common values" list:
# real fuel stations come back as "fuel" or "shop". City-level results are
# deliberately excluded even when their confidence is high.
PRECISE_TYPES = frozenset(
    {"fuel", "shop", "amenity", "business", "building", "house", "road", "place"}
)


class StationLike(Protocol):
    """The station fields needed to build a query."""

    source_station_id: str
    name: str
    address: str
    city: str
    state: str


@dataclass(frozen=True)
class LookupOutcome:
    station_id: str
    status: str
    latitude: Decimal | None = None
    longitude: Decimal | None = None
    match_type: str | None = None
    formatted: str | None = None
    error: str | None = None
    quota_remaining: int | None = None
    quota_reset_at: datetime | None = None


@dataclass(frozen=True)
class StationQuery:
    source_station_id: str
    name: str
    address: str
    city: str
    state: str

    @classmethod
    def from_station(cls, station: StationLike) -> StationQuery:
        return cls(
            source_station_id=station.source_station_id,
            name=station.name,
            address=station.address,
            city=station.city,
            state=station.state,
        )


def build_query(station: StationQuery, strategy: str = "name_city_state") -> str:
    """Build the free-form query string for one station."""
    if strategy == "name_address_city_state":
        parts = [station.name, station.address, station.city, station.state]
    else:
        parts = [station.name, station.city, station.state]
    parts.append("USA")
    return ", ".join(part for part in parts if part.strip())


def _as_decimal(value: object) -> Decimal | None:
    try:
        return Decimal(str(value))
    except InvalidOperation, TypeError, ValueError:
        return None


def classify_result(payload: dict, station_state: str, station_id: str) -> LookupOutcome:
    """Apply conservative quality rules to one raw OpenCage response."""
    results = payload.get("results") or []
    rate = payload.get("rate") or {}
    try:
        quota = int(rate["remaining"])
    except KeyError, TypeError, ValueError:
        quota = None

    quota_reset = None
    try:
        reset_value = rate.get("reset")
        if reset_value is not None:
            quota_reset = datetime.fromtimestamp(int(reset_value), tz=UTC)
    except TypeError, ValueError, OverflowError, OSError:
        quota_reset = None

    failure = LookupOutcome(
        station_id=station_id,
        status=STATUS_FAILED,
        error="no_us_match",
        quota_remaining=quota,
        quota_reset_at=quota_reset,
    )
    if not results:
        return failure

    best = results[0]
    components = best.get("components") or {}
    if str(components.get("country_code") or "").upper() != "US":
        return failure

    state_code = None
    for code in components.get("ISO_3166-2") or []:
        if isinstance(code, str) and code.upper().startswith("US-"):
            state_code = code.upper().split("-", 1)[1]
            break
    if state_code and state_code != station_state.strip().upper():
        return LookupOutcome(
            station_id=station_id,
            status=STATUS_FAILED,
            error="state_mismatch",
            quota_remaining=quota,
            quota_reset_at=quota_reset,
        )

    geometry = best.get("geometry") or {}
    latitude = _as_decimal(geometry.get("lat"))
    longitude = _as_decimal(geometry.get("lng"))
    if (
        latitude is None
        or longitude is None
        or not (-90 <= latitude <= 90)
        or not (-180 <= longitude <= 180)
    ):
        return LookupOutcome(
            station_id=station_id,
            status=STATUS_FAILED,
            error="invalid_coordinates",
            quota_remaining=quota,
            quota_reset_at=quota_reset,
        )

    try:
        confidence = int(best.get("confidence") or 0)
    except TypeError, ValueError:
        confidence = 0
    result_type = str(components.get("_type") or "unknown")

    if confidence >= 8 and result_type in PRECISE_TYPES:
        status, match_type = STATUS_SUCCESS, MATCH_PRECISE
    elif confidence >= 6:
        status, match_type = STATUS_NEEDS_REVIEW, MATCH_APPROXIMATE
    else:
        return LookupOutcome(
            station_id=station_id,
            status=STATUS_FAILED,
            error="low_confidence",
            quota_remaining=quota,
            quota_reset_at=quota_reset,
        )

    return LookupOutcome(
        station_id=station_id,
        status=status,
        latitude=latitude,
        longitude=longitude,
        match_type=match_type,
        formatted=str(best.get("formatted") or ""),
        quota_remaining=quota,
        quota_reset_at=quota_reset,
    )


def geocode_stations(
    stations: list[StationQuery],
    api_key: str,
    *,
    rate_per_second: float = 1.0,
    query_strategy: str = "name_city_state",
    geocoder: OpenCageGeocode | None = None,
    quota_floor: int | None = None,
    on_outcome: Callable[[StationQuery, LookupOutcome], None] | None = None,
) -> list[LookupOutcome]:
    """Geocode stations sequentially, paced to the plan's request rate.

    ``on_outcome`` (when given) is invoked with each completed attempt before
    the next request starts, so callers can flush progress incrementally.
    Quota/key aborts are not reported through it.
    """
    if geocoder is None:
        geocoder = OpenCageGeocode(api_key)
    interval = 1.0 / rate_per_second if rate_per_second > 0 else 0.0

    outcomes: list[LookupOutcome] = []

    def emit(station: StationQuery, outcome: LookupOutcome) -> None:
        outcomes.append(outcome)
        if on_outcome is not None:
            on_outcome(station, outcome)

    for index, station in enumerate(stations):
        if index and interval:
            time.sleep(interval)
        try:
            payload = geocoder.geocode(
                build_query(station, query_strategy),
                countrycode="us",
                limit=5,
                language="en",
                no_annotations=1,
                raw_response=True,
            )
        except RateLimitExceededError:
            outcomes.append(
                LookupOutcome(
                    station_id=station.source_station_id,
                    status=STATUS_FAILED,
                    error="quota_exceeded",
                )
            )
            break
        except ForbiddenError, NotAuthorizedError:
            outcomes.append(
                LookupOutcome(
                    station_id=station.source_station_id,
                    status=STATUS_FAILED,
                    error="key_disabled",
                )
            )
            break
        except NetworkTimeoutError, NetworkError, UnknownError:
            emit(
                station,
                LookupOutcome(
                    station_id=station.source_station_id,
                    status=STATUS_FAILED,
                    error="network_error",
                ),
            )
            continue
        except InvalidInputError:
            emit(
                station,
                LookupOutcome(
                    station_id=station.source_station_id,
                    status=STATUS_FAILED,
                    error="invalid_input",
                ),
            )
            continue
        outcome = classify_result(payload, station.state, station.source_station_id)
        if (
            quota_floor is not None
            and outcome.quota_remaining is not None
            and outcome.quota_remaining <= quota_floor
        ):
            outcomes.append(
                LookupOutcome(
                    station_id=station.source_station_id,
                    status=STATUS_FAILED,
                    error="quota_exceeded",
                    quota_remaining=outcome.quota_remaining,
                    quota_reset_at=outcome.quota_reset_at,
                )
            )
            break
        emit(station, outcome)

    return outcomes
