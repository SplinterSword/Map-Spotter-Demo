"""Management command for offline station coordinate enrichment."""

import asyncio
import time
from collections import Counter
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from fuel.geocoding import (
    CITY_CENTROID_PROVIDER,
    STATUS_FAILED,
    geocode_station,
    load_city_centroids,
)
from fuel.models import FuelStation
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
]


class Command(BaseCommand):
    help = "Enrich fuel stations with persisted coordinates."

    def add_arguments(self, parser):
        parser.add_argument(
            "--provider",
            choices=["geonames", "opencage"],
            default="geonames",
            help="Coordinate source (default: bundled GeoNames city centroids).",
        )
        parser.add_argument(
            "--gazetteer",
            type=Path,
            default=None,
            help="City centroid CSV (geonames provider only).",
        )
        parser.add_argument(
            "--query-strategy",
            choices=["name_city_state", "name_address_city_state"],
            default="name_city_state",
            help="OpenCage query format (opencage provider only).",
        )
        parser.add_argument("--limit", type=int, default=None, help="Process at most N stations.")
        parser.add_argument(
            "--retry-failed",
            action="store_true",
            help="Retry failed and needs-review stations (geonames provider only).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report results without writing to the database.",
        )

    def handle(self, *args, **options):
        if options["provider"] == "opencage":
            self.handle_opencage(options)
        else:
            self.handle_geonames(options)

    def handle_geonames(self, options):
        path = options["gazetteer"] or Path(settings.CITY_CENTROIDS_PATH)
        try:
            centroids = load_city_centroids(path)
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc

        stations = self.select_geonames_stations(options)
        matched = 0
        failed = 0
        attempted_at = timezone.now()

        for station in stations:
            outcome = geocode_station(station.city, station.state, centroids)
            station.latitude = outcome.latitude
            station.longitude = outcome.longitude
            station.geocoding_status = outcome.status
            station.geocoding_provider = outcome.provider
            station.geocoding_match_type = outcome.match_type
            station.geocoded_at = attempted_at
            if outcome.status == STATUS_FAILED:
                failed += 1
            else:
                matched += 1

        if not options["dry_run"] and stations:
            FuelStation.objects.bulk_update(stations, UPDATED_FIELDS)

        prefix = "dry run: " if options["dry_run"] else ""
        self.stdout.write(
            "\n".join(
                [
                    f"Station enrichment ({prefix}{path})",
                    f"  gazetteer entries: {len(centroids)}",
                    f"  candidates: {len(stations)}",
                    f"  city centroids found: {matched}",
                    f"  unresolved: {failed}",
                    f"  written: {0 if options['dry_run'] else len(stations)}",
                    "  provider: geonames_cities500 (city-level, needs_review)",
                ]
            )
        )

    def handle_opencage(self, options):
        api_key = settings.OPENCAGE_API_KEY
        if not api_key:
            raise CommandError("OPENCAGE_API_KEY is not set; add it to .env")

        stations = self.select_opencage_stations(options)
        if not stations:
            self.stdout.write("Station enrichment (opencage)\n  candidates: 0")
            return

        queries = [StationQuery.from_station(station) for station in stations]
        started = time.monotonic()
        outcomes = asyncio.run(
            geocode_stations(
                queries,
                api_key,
                base_url=settings.OPENCAGE_BASE_URL,
                rate_per_second=settings.OPENCAGE_RATE_LIMIT_PER_SECOND,
                parallelism=settings.OPENCAGE_MAX_PARALLEL,
                query_strategy=options["query_strategy"],
            )
        )
        elapsed = time.monotonic() - started

        by_id = {station.source_station_id: station for station in stations}
        counts = Counter(outcome.status for outcome in outcomes)
        errors = Counter(outcome.error for outcome in outcomes if outcome.error)
        quota = next(
            (o.quota_remaining for o in reversed(outcomes) if o.quota_remaining is not None),
            None,
        )

        updated = []
        for outcome in outcomes:
            if outcome.status not in (STATUS_SUCCESS, STATUS_NEEDS_REVIEW):
                continue
            station = by_id[outcome.station_id]
            station.latitude = outcome.latitude
            station.longitude = outcome.longitude
            station.geocoding_status = outcome.status
            station.geocoding_provider = "opencage"
            station.geocoding_match_type = outcome.match_type
            station.geocoded_at = timezone.now()
            updated.append(station)

        if not options["dry_run"] and updated:
            FuelStation.objects.bulk_update(updated, UPDATED_FIELDS)

        prefix = "dry run: " if options["dry_run"] else ""
        lines = [
            f"Station enrichment ({prefix}opencage)",
            f"  candidates: {len(stations)}",
            f"  requests: {len(outcomes)}",
            f"  precise matches: {counts[STATUS_SUCCESS]}",
            f"  approximate matches: {counts[STATUS_NEEDS_REVIEW]}",
            f"  failed (city centroid kept): {counts['failed']}",
            f"  written: {0 if options['dry_run'] else len(updated)}",
            f"  elapsed seconds: {elapsed:.1f}",
            f"  errors: {dict(errors) if errors else 'none'}",
        ]
        if quota is not None:
            lines.append(f"  quota remaining: {quota}")
        self.stdout.write("\n".join(lines))

    @staticmethod
    def select_geonames_stations(options):
        queryset = FuelStation.objects.all()
        if options["retry_failed"]:
            queryset = queryset.filter(
                Q(geocoding_status=STATUS_FAILED) | Q(geocoding_status="needs_review")
            )
        else:
            queryset = queryset.filter(geocoding_status=FuelStation.GeocodingStatus.PENDING)
        return Command._limit(queryset, options["limit"])

    @staticmethod
    def select_opencage_stations(options):
        queryset = FuelStation.objects.filter(geocoding_provider=CITY_CENTROID_PROVIDER)
        return Command._limit(queryset, options["limit"])

    @staticmethod
    def _limit(queryset, limit):
        queryset = queryset.order_by("source_station_id")
        if limit is not None:
            queryset = queryset[:limit]
        return list(queryset)
