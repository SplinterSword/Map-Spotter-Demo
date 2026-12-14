"""Resolve API location input to coordinates, with a persistent cache."""

from dataclasses import dataclass
from decimal import Decimal

from django.utils import timezone

from locations.models import GeocodedAddress
from locations.providers.opencage import geocode_address


@dataclass(frozen=True)
class ResolvedPoint:
    latitude: float
    longitude: float
    source: str
    query: str | None = None
    formatted: str | None = None
    cached: bool = False


def normalize_address(address: str) -> str:
    """Normalize an address for cache lookup."""
    return " ".join(address.strip().casefold().split())


def resolve_location(value: dict) -> ResolvedPoint:
    """Resolve a validated serializer location dict (coordinates or address)."""
    if "address" in value and value["address"]:
        query = normalize_address(value["address"])
        cached = GeocodedAddress.objects.filter(query=query).first()
        if cached is not None:
            cached.last_used_at = timezone.now()
            cached.save(update_fields=["last_used_at"])
            return ResolvedPoint(
                latitude=float(cached.latitude),
                longitude=float(cached.longitude),
                source="address",
                query=query,
                formatted=cached.formatted,
                cached=True,
            )

        resolved = geocode_address(value["address"].strip())
        GeocodedAddress.objects.create(
            query=query,
            formatted=resolved.formatted,
            latitude=Decimal(str(resolved.latitude)),
            longitude=Decimal(str(resolved.longitude)),
            provider="opencage",
            match_type=resolved.match_type,
            confidence=resolved.confidence,
        )
        return ResolvedPoint(
            latitude=float(resolved.latitude),
            longitude=float(resolved.longitude),
            source="address",
            query=query,
            formatted=resolved.formatted,
        )

    return ResolvedPoint(
        latitude=value["latitude"],
        longitude=value["longitude"],
        source="coordinates",
    )
