"""Management command for syncing committed coordinates into the database."""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from fuel.coordinates import sync_coordinates


class Command(BaseCommand):
    help = "Load data/station_coordinates.json into the fuel station table."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            type=Path,
            default=None,
            help="Coordinates JSON (defaults to STATION_COORDINATES_PATH).",
        )

    def handle(self, *args, **options):
        path = options["file"] or Path(settings.STATION_COORDINATES_PATH)
        try:
            updated = sync_coordinates(path)
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            "\n".join(
                [
                    f"Station coordinates sync ({path})",
                    f"  stations updated: {updated}",
                ]
            )
        )
