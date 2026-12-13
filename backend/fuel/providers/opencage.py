"""OpenCage geocoding adapter for offline station enrichment.

OpenCage deliberately accepts one location per request; large datasets are
processed with paced parallel requests. This module has no Django dependency
and is fully mockable with ``httpx.MockTransport``.

Reference: https://opencagedata.com/api (retrieved via Context7).
"""

import asyncio
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Protocol

import httpx

PROVIDER_NAME = "opencage"
DEFAULT_BASE_URL = "https://api.opencagedata.com/geocode/v1/json"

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

BACKOFF_SECONDS = 0.5
MAX_RATE_LIMIT_RETRIES = 2
MAX_TRANSPORT_RETRIES = 1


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
    retries: int = 0
    quota_remaining: int | None = None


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


def classify_result(
    payload: dict, station_state: str, station_id: str, retries: int = 0
) -> LookupOutcome:
    """Apply conservative quality rules to one OpenCage response."""
    results = payload.get("results") or []
    rate = payload.get("rate") or {}
    try:
        quota = int(rate["remaining"])
    except KeyError, TypeError, ValueError:
        quota = None

    failure = LookupOutcome(
        station_id=station_id,
        status=STATUS_FAILED,
        error="no_us_match",
        retries=retries,
        quota_remaining=quota,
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
            retries=retries,
            quota_remaining=quota,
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
            retries=retries,
            quota_remaining=quota,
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
            retries=retries,
            quota_remaining=quota,
        )

    return LookupOutcome(
        station_id=station_id,
        status=status,
        latitude=latitude,
        longitude=longitude,
        match_type=match_type,
        formatted=str(best.get("formatted") or ""),
        retries=retries,
        quota_remaining=quota,
    )


class _Pacer:
    """Space out request starts to stay within the plan's requests/second."""

    def __init__(self, rate_per_second: float):
        self.interval = 1.0 / rate_per_second if rate_per_second > 0 else 0.0
        self.lock = asyncio.Lock()
        self.next_at = 0.0

    async def wait(self) -> None:
        if not self.interval:
            return
        async with self.lock:
            loop = asyncio.get_running_loop()
            now = loop.time()
            delay = self.next_at - now
            if delay > 0:
                await asyncio.sleep(delay)
                now = loop.time()
            self.next_at = now + self.interval


async def geocode_stations(
    stations: list[StationQuery],
    api_key: str,
    *,
    base_url: str = DEFAULT_BASE_URL,
    rate_per_second: float = 1.0,
    parallelism: int = 1,
    query_strategy: str = "name_city_state",
    timeout_seconds: float = 20.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[LookupOutcome]:
    """Geocode every station with paced, bounded parallel requests."""
    abort = asyncio.Event()
    pacer = _Pacer(rate_per_second)
    semaphore = asyncio.Semaphore(max(1, parallelism))
    timeout = httpx.Timeout(timeout_seconds, connect=min(5.0, timeout_seconds))
    limits = httpx.Limits(max_connections=max(1, parallelism))

    async with httpx.AsyncClient(timeout=timeout, limits=limits, transport=transport) as client:
        tasks = [
            _lookup(
                client,
                station,
                api_key,
                base_url,
                pacer,
                semaphore,
                abort,
                query_strategy,
            )
            for station in stations
        ]
        return await asyncio.gather(*tasks)


async def _lookup(
    client: httpx.AsyncClient,
    station: StationQuery,
    api_key: str,
    base_url: str,
    pacer: _Pacer,
    semaphore: asyncio.Semaphore,
    abort: asyncio.Event,
    strategy: str,
) -> LookupOutcome:
    if abort.is_set():
        return LookupOutcome(
            station_id=station.source_station_id,
            status=STATUS_FAILED,
            error="aborted",
        )

    params = {
        "q": build_query(station, strategy),
        "key": api_key,
        "countrycode": "us",
        "limit": 5,
        "language": "en",
    }
    retries = 0

    async with semaphore:
        while True:
            await pacer.wait()
            if abort.is_set():
                return LookupOutcome(
                    station_id=station.source_station_id,
                    status=STATUS_FAILED,
                    error="aborted",
                    retries=retries,
                )
            try:
                response = await client.get(base_url, params=params)
            except httpx.TimeoutException, httpx.TransportError:
                if retries < MAX_TRANSPORT_RETRIES:
                    retries += 1
                    await asyncio.sleep(BACKOFF_SECONDS * retries)
                    continue
                return LookupOutcome(
                    station_id=station.source_station_id,
                    status=STATUS_FAILED,
                    error="transport_error",
                    retries=retries,
                )

            status_code = response.status_code
            if status_code in (402, 403):
                abort.set()
                return LookupOutcome(
                    station_id=station.source_station_id,
                    status=STATUS_FAILED,
                    error="quota_exceeded" if status_code == 402 else "key_disabled",
                    retries=retries,
                )
            if status_code == 429 and retries < MAX_RATE_LIMIT_RETRIES:
                retries += 1
                await asyncio.sleep(BACKOFF_SECONDS * (2**retries))
                continue
            if status_code >= 500 and retries < MAX_TRANSPORT_RETRIES:
                retries += 1
                await asyncio.sleep(BACKOFF_SECONDS * retries)
                continue
            if status_code != 200:
                return LookupOutcome(
                    station_id=station.source_station_id,
                    status=STATUS_FAILED,
                    error=f"http_{status_code}",
                    retries=retries,
                )
            try:
                payload = response.json()
            except ValueError:
                return LookupOutcome(
                    station_id=station.source_station_id,
                    status=STATUS_FAILED,
                    error="invalid_json",
                    retries=retries,
                )
            return classify_result(payload, station.state, station.source_station_id, retries)
