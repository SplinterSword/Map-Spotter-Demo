"""Management command for importing the supplied fuel station CSV."""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fuel.coordinates import sync_coordinates
from fuel.importer import ImportReport, MissingColumnsError, read_stations
from fuel.models import FuelStation


class Command(BaseCommand):
    help = "Import fuel stations from the supplied CSV (last row wins)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--csv",
            type=Path,
            default=None,
            help="Path to the CSV file (defaults to FUEL_CSV_PATH).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Parse and report without writing to the database.",
        )

    def handle(self, *args, **options):
        path = options["csv"] or Path(settings.FUEL_CSV_PATH)
        report = ImportReport()
        try:
            records = read_stations(path, report)
        except (OSError, MissingColumnsError) as exc:
            raise CommandError(str(exc)) from exc

        existing_ids = set(FuelStation.objects.values_list("source_station_id", flat=True))
        report.created = sum(
            1 for record in records if record.source_station_id not in existing_ids
        )
        report.updated = len(records) - report.created

        synced = 0
        if not options["dry_run"]:
            with transaction.atomic():
                for record in records:
                    FuelStation.objects.update_or_create(
                        source_station_id=record.source_station_id,
                        defaults={
                            "name": record.name,
                            "address": record.address,
                            "city": record.city,
                            "state": record.state,
                            "rack_id": record.rack_id,
                            "retail_price": record.retail_price,
                        },
                    )
            synced = sync_coordinates(Path(settings.STATION_COORDINATES_PATH))

        self.stdout.write(self.format_report(report, path, options["dry_run"], synced))

    @staticmethod
    def format_report(report: ImportReport, path: Path, dry_run: bool, synced: int = 0) -> str:
        prefix = "dry run: " if dry_run else ""
        lines = [
            f"Fuel station import ({prefix}{path})",
            f"  rows read: {report.rows_read}",
            f"  valid rows: {report.valid_rows}",
            f"  created: {report.created}",
            f"  updated: {report.updated}",
            f"  duplicate rows: {report.duplicate_rows}",
            f"  conflicting-price groups: {report.conflicting_price_groups}",
            f"  skipped non-US rows: {report.skipped_non_us}",
            f"  invalid rows: {report.invalid_rows}",
            f"  coordinates synced: {synced}",
        ]
        if report.sample_issues:
            lines.append("  sample issues:")
            lines.extend(f"    {issue}" for issue in report.sample_issues)
        return "\n".join(lines)
