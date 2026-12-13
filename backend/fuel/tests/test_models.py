"""Database constraint tests for FuelStation."""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction

from fuel.models import FuelStation


def make_station(**overrides):
    values = {
        "source_station_id": "1",
        "name": "Stop",
        "address": "I-10",
        "city": "Town",
        "state": "TX",
        "rack_id": "9",
        "retail_price": Decimal("3.00"),
    }
    values.update(overrides)
    return FuelStation(**values)


@pytest.mark.django_db
def test_defaults_and_nullable_coordinates():
    station = make_station()
    station.save()

    assert station.geocoding_status == FuelStation.GeocodingStatus.PENDING
    assert station.latitude is None
    assert station.longitude is None
    assert station.geocoded_at is None


@pytest.mark.django_db
def test_source_station_id_is_unique():
    make_station().save()

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_station().save()


@pytest.mark.django_db
@pytest.mark.parametrize("price", [Decimal("0"), Decimal("-1")])
def test_retail_price_must_be_positive(price):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_station(retail_price=price).save()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "coordinates",
    [{"latitude": Decimal("91")}, {"longitude": Decimal("-181")}],
)
def test_out_of_range_coordinates_are_rejected(coordinates):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_station(**coordinates).save()
