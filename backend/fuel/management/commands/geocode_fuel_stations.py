"""Management command for offline station coordinate enrichment."""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from fuel.geocoding import STATUS_FAILED, geocode_station, load_city_centroids
from fuel.models import FuelStation

UPDATED_FIELDS = [
    "latitude",
    "longitude",
    "geocoding_status",
    "geocoding_provider",
    "geocoding_match_type",
    "geocoded_at",
]


class Command(BaseCommand):
    help = "Enrich fuel stations with bundled city-centroid coordinates."

    def add_arguments(self, parser):
        parser.add_argument(
            "--gazetteer",
            type=Path,
            default=None,
            help="City centroid CSV (defaults to CITY_CENTROIDS_PATH).",
        )
        parser.add_argument("--limit", type=int, default=None, help="Process at most N stations.")
        parser.add_argument(
            "--retry-failed",
            action="store_true",
            help="Retry failed and needs-review stations instead of pending ones.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report results without writing to the database.",
        )

    def handle(self, *args, **options):
        path = options["gazetteer"] or Path(settings.CITY_CENTROIDS_PATH)
        try:
            centroids = load_city_centroids(path)
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc

        stations = self.select_stations(options)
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

    @staticmethod
    def select_stations(options):
        queryset = FuelStation.objects.all()
        if options["retry_failed"]:
            queryset = queryset.filter(
                Q(geocoding_status=STATUS_FAILED) | Q(geocoding_status="needs_review")
            )
        else:
            queryset = queryset.filter(geocoding_status=FuelStation.GeocodingStatus.PENDING)
        queryset = queryset.order_by("source_station_id")
        if options["limit"] is not None:
            queryset = queryset[: options["limit"]]
        return list(queryset)
