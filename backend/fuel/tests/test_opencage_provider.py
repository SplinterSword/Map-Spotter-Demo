"""Tests for the OpenCage adapter — all HTTP is mocked."""

import asyncio
from decimal import Decimal

import httpx
import pytest

from fuel.providers.opencage import (
    MATCH_APPROXIMATE,
    MATCH_PRECISE,
    STATUS_FAILED,
    STATUS_NEEDS_REVIEW,
    STATUS_SUCCESS,
    StationQuery,
    build_query,
    classify_result,
    geocode_stations,
)


def make_station() -> StationQuery:
    return StationQuery(
        source_station_id="1",
        name="WOODSHED OF BIG CABIN",
        address="I-44, EXIT 283 & US-69",
        city="Big Cabin",
        state="OK",
    )


def payload(
    *,
    confidence=10,
    result_type="building",
    country_code="us",
    states=None,
    lat=36.5378651,
    lng=-95.221358,
):
    return {
        "results": [
            {
                "confidence": confidence,
                "formatted": "Big Cabin, OK, USA",
                "geometry": {"lat": lat, "lng": lng},
                "components": {
                    "_type": result_type,
                    "country_code": country_code,
                    "ISO_3166-2": ["US-OK"] if states is None else states,
                },
            }
        ],
        "rate": {"remaining": 9000},
    }


def run(handler, **kwargs):
    return asyncio.run(
        geocode_stations(
            [make_station()],
            "test-key",
            transport=httpx.MockTransport(handler),
            **kwargs,
        )
    )


def test_build_query_strategies():
    station = make_station()
    assert build_query(station) == "WOODSHED OF BIG CABIN, Big Cabin, OK, USA"
    assert (
        build_query(station, "name_address_city_state")
        == "WOODSHED OF BIG CABIN, I-44, EXIT 283 & US-69, Big Cabin, OK, USA"
    )


def test_classify_precise_match():
    outcome = classify_result(payload(), "OK", "1")

    assert outcome.status == STATUS_SUCCESS
    assert outcome.match_type == MATCH_PRECISE
    assert outcome.latitude == Decimal("36.5378651")
    assert outcome.quota_remaining == 9000


def test_classify_approximate_match():
    outcome = classify_result(payload(confidence=6, result_type="place"), "OK", "1")

    assert outcome.status == STATUS_NEEDS_REVIEW
    assert outcome.match_type == MATCH_APPROXIMATE


@pytest.mark.parametrize("result_type", ["fuel", "shop"])
def test_classify_real_poi_match(result_type):
    outcome = classify_result(payload(confidence=9, result_type=result_type), "OK", "1")

    assert outcome.status == STATUS_SUCCESS
    assert outcome.match_type == MATCH_PRECISE


def test_high_confidence_city_is_not_precise():
    outcome = classify_result(payload(confidence=8, result_type="city"), "OK", "1")

    assert outcome.status == STATUS_NEEDS_REVIEW
    assert outcome.match_type == MATCH_APPROXIMATE


@pytest.mark.parametrize("confidence", [0, 4, 5])
def test_classify_rejects_low_confidence(confidence):
    outcome = classify_result(payload(confidence=confidence), "OK", "1")

    assert outcome.status == STATUS_FAILED
    assert outcome.error == "low_confidence"
    assert outcome.latitude is None


def test_classify_rejects_non_us_result():
    outcome = classify_result(payload(country_code="ca", states=["CA-ON"]), "OK", "1")

    assert outcome.status == STATUS_FAILED
    assert outcome.error == "no_us_match"


def test_classify_rejects_wrong_state():
    outcome = classify_result(payload(states=["US-TX"]), "OK", "1")

    assert outcome.status == STATUS_FAILED
    assert outcome.error == "state_mismatch"


def test_classify_handles_empty_results():
    outcome = classify_result({"results": []}, "OK", "1")

    assert outcome.status == STATUS_FAILED
    assert outcome.error == "no_us_match"


def test_mock_request_returns_coordinates():
    def handler(request):
        assert request.url.params["countrycode"] == "us"
        assert request.url.params["key"] == "test-key"
        return httpx.Response(200, json=payload())

    outcome = run(handler)[0]

    assert outcome.status == STATUS_SUCCESS
    assert outcome.latitude == Decimal("36.5378651")


def test_rate_limit_is_retried_with_backoff():
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, json={"status": {"message": "slow down"}})
        return httpx.Response(200, json=payload())

    outcome = run(handler)[0]

    assert outcome.status == STATUS_SUCCESS
    assert outcome.retries == 1
    assert len(calls) == 2


def test_quota_exhaustion_is_reported_without_raising():
    def handler(request):
        return httpx.Response(402, json={"status": {"message": "quota exceeded"}})

    outcome = run(handler)[0]

    assert outcome.status == STATUS_FAILED
    assert outcome.error == "quota_exceeded"


def test_invalid_json_is_reported():
    def handler(request):
        return httpx.Response(200, text="not json")

    outcome = run(handler)[0]

    assert outcome.status == STATUS_FAILED
    assert outcome.error == "invalid_json"
