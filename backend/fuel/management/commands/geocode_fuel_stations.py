"""Management command for offline station coordinate enrichment."""

import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from datetime import time as clock_time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from fuel.coordinates import export_coordinates, load_coordinates, station_entry
from fuel.models import FuelStation, GeocodingCheckpoint
from fuel.providers.opencage import (
    STATUS_NEEDS_REVIEW,
    STATUS_SUCCESS,
    StationQuery,
    geocode_stations,
)

UPDATED_FIELDS = [
    "latitude",
    "longitude",
    "geocoding_status",
    "geocoding_provider",
    "geocoding_match_type",
    "geocoded_at",
    "opencage_attempted_at",
]

CHECKPOINT_PK = 1
ABORT_ERRORS = {"quota_exceeded", "key_disabled", "aborted"}


def next_utc_reset(now: datetime) -> datetime:
    """OpenCage free-trial quotas reset at midnight UTC."""
    return datetime.combine(now.date() + timedelta(days=1), clock_time.min, tzinfo=UTC)


class Command(BaseCommand):
    help = "Enrich fuel stations with persisted coordinates."

    def add_arguments(self, parser):
        parser.add_argument(
            "--query-strategy",
            choices=["name_city_state", "name_address_city_state"],
            default="name_city_state",
            help="OpenCage query format.",
        )
        parser.add_argument("--limit", type=int, default=None, help="Process at most N stations.")
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report results without writing to the database or JSON artifact.",
        )

    def handle(self, *args, **options):
        self.handle_opencage(options)

    def handle_opencage(self, options):
        api_key = settings.OPENCAGE_API_KEY
        if not api_key:
            raise CommandError("OPENCAGE_API_KEY is not set; add it to .env")

        strategy = options["query_strategy"]
        checkpoint = GeocodingCheckpoint.objects.filter(pk=CHECKPOINT_PK).first()
        if checkpoint is None:
            checkpoint = GeocodingCheckpoint(pk=CHECKPOINT_PK)
        if checkpoint.strategy != strategy:
            raise CommandError(
                f"Checkpoint uses {checkpoint.strategy!r}; rerun with "
                f"--query-strategy {checkpoint.strategy!r} or reset the checkpoint"
            )

        now = timezone.now()
        if checkpoint.quota_reset_at and now >= checkpoint.quota_reset_at:
            checkpoint.requests_today = 0
            checkpoint.quota_reset_at = None
            checkpoint.save(update_fields=["requests_today", "quota_reset_at"])

        budget = (
            settings.OPENCAGE_DAILY_LIMIT
            - checkpoint.requests_today
            - settings.OPENCAGE_SAFETY_MARGIN
        )
        if budget <= 0:
            self.stdout.write(
                "\n".join(
                    [
                        "Station enrichment (opencage)",
                        "  daily budget exhausted",
                        f"  requests used today: {checkpoint.requests_today}",
                        f"  resume after: {checkpoint.quota_reset_at or next_utc_reset(now)}",
                    ]
                )
            )
            return

        batch_size = budget
        if options["limit"] is not None:
            batch_size = min(batch_size, options["limit"])
        coordinates_path = Path(settings.STATION_COORDINATES_PATH)
        try:
            attempted_ids = set(load_coordinates(coordinates_path))
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        stations = self.select_opencage_stations(attempted_ids, batch_size)
        if not stations:
            self.stdout.write(
                "Station enrichment (opencage)\n  candidates: 0 (all stations attempted)"
            )
            return

        queries = [StationQuery.from_station(station) for station in stations]
        by_id = {station.source_station_id: station for station in stations}

        # Flush every completed attempt to the JSON artifact immediately so
        # progress is visible (and crash-safe) during long daily batches.
        merged = load_coordinates(coordinates_path) if not options["dry_run"] else {}

        def apply_outcome(station, outcome):
            station.opencage_attempted_at = now
            if outcome.status in (STATUS_SUCCESS, STATUS_NEEDS_REVIEW):
                station.latitude = outcome.latitude
                station.longitude = outcome.longitude
                station.geocoding_status = outcome.status
                station.geocoding_provider = "opencage"
                station.geocoding_match_type = outcome.match_type
                station.geocoded_at = now
            else:
                # No fallback coordinates: a failed lookup leaves the station
                # without coordinates rather than substituting an approximation.
                station.latitude = None
                station.longitude = None
                station.geocoding_status = FuelStation.GeocodingStatus.FAILED
                station.geocoding_provider = "opencage"
                station.geocoding_match_type = None
                station.geocoded_at = None

        def record_outcome(query, outcome):
            station = by_id[query.source_station_id]
            apply_outcome(station, outcome)
            merged[station.source_station_id] = station_entry(station)
            export_coordinates(coordinates_path, merged)

        self.stderr.write(
            f"Starting {len(queries)} SDK requests at "
            f"{settings.OPENCAGE_RATE_LIMIT_PER_SECOND} req/s"
        )
        started = time.monotonic()
        outcomes = geocode_stations(
            queries,
            api_key,
            rate_per_second=settings.OPENCAGE_RATE_LIMIT_PER_SECOND,
            query_strategy=strategy,
            quota_floor=settings.OPENCAGE_SAFETY_MARGIN,
            on_outcome=None if options["dry_run"] else record_outcome,
        )
        elapsed = time.monotonic() - started

        abort_index = next(
            (index for index, outcome in enumerate(outcomes) if outcome.error in ABORT_ERRORS),
            len(outcomes),
        )
        active = outcomes[:abort_index]

        counts = Counter(outcome.status for outcome in active)
        errors = Counter(outcome.error for outcome in active if outcome.error)
        # Re-applying is idempotent; the DB write must not depend on the
        # adapter having invoked the JSON-flush callback.
        updated = []
        for outcome in active:
            station = by_id[outcome.station_id]
            apply_outcome(station, outcome)
            updated.append(station)

        reset_at = next(
            (outcome.quota_reset_at for outcome in reversed(active) if outcome.quota_reset_at),
            next_utc_reset(now),
        )
        quota = next(
            (
                outcome.quota_remaining
                for outcome in reversed(active)
                if outcome.quota_remaining is not None
            ),
            None,
        )

        if not options["dry_run"]:
            with transaction.atomic():
                if updated:
                    FuelStation.objects.bulk_update(updated, UPDATED_FIELDS)
                checkpoint.last_station_pk = (
                    stations[len(active) - 1].pk if active else checkpoint.last_station_pk
                )
                checkpoint.requests_today += len(active)
                checkpoint.quota_reset_at = reset_at
                checkpoint.precise_count += counts[STATUS_SUCCESS]
                checkpoint.approx_count += counts[STATUS_NEEDS_REVIEW]
                checkpoint.failed_count += counts["failed"]
                checkpoint.save()

        prefix = "dry run: " if options["dry_run"] else ""
        lines = [
            f"Station enrichment ({prefix}opencage)",
            f"  candidates: {len(active)} of {len(stations)} selected",
            f"  requests: {len(active)}",
            f"  precise matches: {counts[STATUS_SUCCESS]}",
            f"  approximate matches: {counts[STATUS_NEEDS_REVIEW]}",
            f"  failed (no coordinates): {counts['failed']}",
            f"  written: {0 if options['dry_run'] else len(updated)}",
            f"  coordinates file entries: {len(load_coordinates(coordinates_path))}",
            f"  elapsed seconds: {elapsed:.1f}",
            f"  errors: {dict(errors) if errors else 'none'}",
            f"  cumulative precise/approx/failed: "
            f"{checkpoint.precise_count}/{checkpoint.approx_count}/{checkpoint.failed_count}",
        ]
        if quota is not None:
            lines.append(f"  quota remaining: {quota}")
        if abort_index < len(outcomes):
            lines.append(f"  quota exhausted; resume after: {checkpoint.quota_reset_at}")
        self.stdout.write("\n".join(lines))

    @staticmethod
    def select_opencage_stations(attempted_ids: set[str], budget: int):
        queryset = FuelStation.objects.filter(
            opencage_attempted_at__isnull=True,
        ).exclude(source_station_id__in=attempted_ids)
        return list(queryset.order_by("pk")[:budget])
