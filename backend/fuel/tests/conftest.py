"""Shared fixtures: isolate the committed coordinates artifact per test."""

import pytest


@pytest.fixture(autouse=True)
def coordinates_file(tmp_path, settings):
    path = tmp_path / "station_coordinates.json"
    settings.STATION_COORDINATES_PATH = str(path)
    return path
