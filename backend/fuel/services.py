"""Database queries for fuel-station candidates."""

from .models import FuelStation


def list_opencage_stations():
    """Stations with OpenCage coordinates — the only routing candidates.

    Failed lookups and not-yet-attempted stations carry no coordinates and
    are excluded; there is no other coordinate source.
    """
    return FuelStation.objects.filter(
        geocoding_provider="opencage",
        latitude__isnull=False,
        longitude__isnull=False,
    ).order_by("pk")
