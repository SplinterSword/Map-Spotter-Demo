"""Tests for the SDK-backed OpenCage adapter — no live API calls."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from opencage.geocoder import (
    ForbiddenError,
    InvalidInputError,
    NetworkError,
    RateLimitExceededError,
)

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


class FakeGeocoder:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def geocode(self, query, **kwargs):
        self.calls.append((query, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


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


def test_quota_reset_is_parsed_from_response():
    data = payload()
    reset = int(datetime(2026, 12, 14, tzinfo=UTC).timestamp())
    data["rate"]["reset"] = reset

    outcome = classify_result(data, "OK", "1")

    assert outcome.quota_reset_at == datetime.fromtimestamp(reset, tz=UTC)


def test_geocode_stations_calls_sdk_with_expected_parameters():
    geocoder = FakeGeocoder([payload()])

    outcomes = geocode_stations([make_station()], "key", rate_per_second=0, geocoder=geocoder)

    assert outcomes[0].status == STATUS_SUCCESS
    assert outcomes[0].latitude == Decimal("36.5378651")
    query, kwargs = geocoder.calls[0]
    assert query == "WOODSHED OF BIG CABIN, Big Cabin, OK, USA"
    assert kwargs["countrycode"] == "us"
    assert kwargs["raw_response"] is True


def test_rate_limit_exceeded_aborts_batch():
    geocoder = FakeGeocoder([RateLimitExceededError("quota")])
    stations = [make_station(), StationQuery("2", "Other", "I-10", "Town", "OK")]

    outcomes = geocode_stations(stations, "key", rate_per_second=0, geocoder=geocoder)

    assert len(outcomes) == 1
    assert outcomes[0].error == "quota_exceeded"
    assert len(geocoder.calls) == 1


def test_quota_floor_stops_before_http_402():
    data = payload()
    data["rate"]["remaining"] = 5
    geocoder = FakeGeocoder([data])
    stations = [make_station(), StationQuery("2", "Other", "I-10", "Town", "OK")]

    outcomes = geocode_stations(
        stations, "key", rate_per_second=0, geocoder=geocoder, quota_floor=25
    )

    assert len(outcomes) == 1
    assert outcomes[0].error == "quota_exceeded"
    assert outcomes[0].quota_remaining == 5
    assert len(geocoder.calls) == 1


def test_on_outcome_called_per_attempt_but_not_on_abort():
    geocoder = FakeGeocoder([payload(), NetworkError("offline"), RateLimitExceededError("quota")])
    stations = [
        make_station(),
        StationQuery("2", "Other", "I-10", "Town", "OK"),
        StationQuery("3", "Third", "I-10", "Town", "OK"),
    ]
    seen = []

    outcomes = geocode_stations(
        stations,
        "key",
        rate_per_second=0,
        geocoder=geocoder,
        on_outcome=lambda query, outcome: seen.append((query.source_station_id, outcome.status)),
    )

    assert seen == [("1", STATUS_SUCCESS), ("2", STATUS_FAILED)]
    assert outcomes[-1].error == "quota_exceeded"


def test_forbidden_aborts_batch():
    geocoder = FakeGeocoder([ForbiddenError("disabled")])

    outcomes = geocode_stations([make_station()], "key", rate_per_second=0, geocoder=geocoder)

    assert outcomes[0].error == "key_disabled"


def test_network_error_marks_failed_and_continues():
    geocoder = FakeGeocoder([NetworkError("offline"), payload()])
    stations = [make_station(), StationQuery("2", "Other", "I-10", "Town", "OK")]

    outcomes = geocode_stations(stations, "key", rate_per_second=0, geocoder=geocoder)

    assert outcomes[0].error == "network_error"
    assert outcomes[1].status == STATUS_SUCCESS
    assert len(geocoder.calls) == 2


def test_invalid_input_marks_failed():
    geocoder = FakeGeocoder([InvalidInputError("bad")])

    outcomes = geocode_stations([make_station()], "key", rate_per_second=0, geocoder=geocoder)

    assert outcomes[0].status == STATUS_FAILED
    assert outcomes[0].error == "invalid_input"
