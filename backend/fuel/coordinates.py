"""Committed station-coordinate artifact and database synchronization.

Enrichment results are persisted to ``data/station_coordinates.json`` so they
survive clones: anyone who clones the repository gets the same coordinates
without spending geocoding quota. The local database remains the query layer;
this module syncs the JSON artifact into it.
"""

import json
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.db import OperationalError, ProgrammingError

from .models import FuelStation

SYNC_FIELDS = [
    "latitude",
    "longitude",
    "geocoding_status",
    "geocoding_provider",
    "geocoding_match_type",
    "geocoded_at",
    "opencage_attempted_at",
]


def _format_datetime(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse_decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation, TypeError, ValueError:
        return None


def _parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def station_entry(station: FuelStation) -> dict:
    """Serialize one station's enrichment state for the JSON artifact."""
    return {
        "latitude": str(station.latitude) if station.latitude is not None else None,
        "longitude": str(station.longitude) if station.longitude is not None else None,
        "geocoding_status": station.geocoding_status,
        "geocoding_provider": station.geocoding_provider,
        "geocoding_match_type": station.geocoding_match_type,
        "geocoded_at": _format_datetime(station.geocoded_at),
        "opencage_attempted_at": _format_datetime(station.opencage_attempted_at),
    }


def load_coordinates(path: Path) -> dict[str, dict]:
    """Load the artifact; a missing file means no enrichment has run yet."""
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    stations = data.get("stations") if isinstance(data, dict) else None
    return stations if isinstance(stations, dict) else {}


def export_coordinates(path: Path, stations: dict[str, dict]) -> None:
    """Write the artifact atomically (temp file, then rename)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "stations": stations}
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp_path.replace(path)


def sync_coordinates(path: Path) -> int:
    """Apply artifact entries to matching stations; return rows updated."""
    entries = load_coordinates(path)
    if not entries:
        return 0

    stations: dict[str, FuelStation] = {}
    ids = list(entries)
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        for station in FuelStation.objects.filter(source_station_id__in=chunk):
            stations[station.source_station_id] = station
    if not stations:
        return 0

    updated = []
    for source_id, station in stations.items():
        entry = entries[source_id]
        if entry.get("geocoding_provider") != "opencage":
            # Legacy centroid entries carry no usable coordinates: normalize
            # them to a failed OpenCage attempt without fallback coordinates.
            station.latitude = None
            station.longitude = None
            station.geocoding_status = FuelStation.GeocodingStatus.FAILED
            station.geocoding_provider = "opencage"
            station.geocoding_match_type = None
            station.geocoded_at = None
        else:
            station.latitude = _parse_decimal(entry.get("latitude"))
            station.longitude = _parse_decimal(entry.get("longitude"))
            station.geocoding_status = entry.get("geocoding_status") or station.geocoding_status
            station.geocoding_provider = "opencage"
            station.geocoding_match_type = entry.get("geocoding_match_type")
            station.geocoded_at = _parse_datetime(entry.get("geocoded_at"))
        station.opencage_attempted_at = _parse_datetime(entry.get("opencage_attempted_at"))
        updated.append(station)

    FuelStation.objects.bulk_update(updated, SYNC_FIELDS)
    return len(updated)


def sync_on_migrate(**kwargs) -> None:
    """post_migrate hook: sync the artifact when the schema is ready.

    Failures are swallowed so migrations never break because the artifact or
    table is unavailable (e.g. during test database creation).
    """
    try:
        sync_coordinates(Path(settings.STATION_COORDINATES_PATH))
    except OperationalError, ProgrammingError, OSError, ValueError:
        return
