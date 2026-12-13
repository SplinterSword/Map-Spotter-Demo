"""Integration tests for the import management command."""

import csv
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from fuel.importer import REQUIRED_COLUMNS
from fuel.models import FuelStation


def write_csv(path: Path, rows: list[list[str]]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(REQUIRED_COLUMNS)
        writer.writerows(rows)
    return path


def sample_rows():
    return [
        ["1", "STOP A", "I-10 EXIT 2", "Town", "TX", "9", "3.0"],
        ["1", "STOP A RENAMED", "I-10 EXIT 2", "Town", "TX", "9", "4.0"],
        ["2", "CANADIAN STOP", "Hwy 1", "Toronto", "ON", "8", "5.0"],
        ["3", "BAD PRICE", "I-10", "Town", "TX", "7", "abc"],
        ["4", "STOP B", "I-20", "Other", "CA", "6", "2.5"],
    ]


@pytest.mark.django_db
def test_import_creates_last_wins_records_and_report(tmp_path, capsys):
    path = write_csv(tmp_path / "stations.csv", sample_rows())

    call_command("import_fuel_stations", "--csv", str(path))
    output = capsys.readouterr().out

    assert "rows read: 5" in output
    assert "created: 2" in output
    assert "duplicate rows: 1" in output
    assert "conflicting-price groups: 1" in output
    assert "skipped non-US rows: 1" in output
    assert "invalid rows: 1" in output

    renamed = FuelStation.objects.get(source_station_id="1")
    assert renamed.name == "STOP A RENAMED"
    assert renamed.retail_price == Decimal("4.0")
    assert FuelStation.objects.count() == 2
    assert not FuelStation.objects.filter(source_station_id__in={"2", "3"}).exists()


@pytest.mark.django_db
def test_import_is_idempotent(tmp_path, capsys):
    path = write_csv(tmp_path / "stations.csv", sample_rows())
    call_command("import_fuel_stations", "--csv", str(path))
    capsys.readouterr()

    call_command("import_fuel_stations", "--csv", str(path))
    output = capsys.readouterr().out

    assert "created: 0" in output
    assert "updated: 2" in output
    assert FuelStation.objects.count() == 2


@pytest.mark.django_db
def test_dry_run_does_not_write(tmp_path, capsys):
    path = write_csv(tmp_path / "stations.csv", sample_rows())

    call_command("import_fuel_stations", "--csv", str(path), "--dry-run")
    output = capsys.readouterr().out

    assert "dry run" in output
    assert "created: 2" in output
    assert FuelStation.objects.count() == 0


@pytest.mark.django_db
def test_missing_file_raises_command_error(tmp_path):
    with pytest.raises(CommandError, match="No such file"):
        call_command("import_fuel_stations", "--csv", str(tmp_path / "missing.csv"))


@pytest.mark.django_db
def test_missing_column_raises_command_error(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("OPIS Truckstop ID,Retail Price\n1,3.0\n", encoding="utf-8")

    with pytest.raises(CommandError, match="missing required columns"):
        call_command("import_fuel_stations", "--csv", str(path))
