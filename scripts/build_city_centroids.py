"""Build the bundled city-centroid gazetteer from a GeoNames dump.

Source: https://download.geonames.org/export/dump/cities500.zip (CC BY 4.0).

Usage:
    python scripts/build_city_centroids.py /path/to/cities500.zip data/us_city_centroids.csv
"""

import csv
import io
import re
import sys
import zipfile
from pathlib import Path


def normalize_city(name: str) -> str:
    """Match the normalization used by fuel.geocoding at lookup time."""
    return " ".join(re.sub(r"[^\w\s]", " ", name).upper().split())


def build(zip_path: Path, output_path: Path) -> None:
    """Write city,state,latitude,longitude rows for US populated places."""
    best: dict[tuple[str, str], tuple[int, str, str]] = {}
    with zipfile.ZipFile(zip_path) as archive:
        text_name = next(name for name in archive.namelist() if name.endswith(".txt"))
        with io.TextIOWrapper(archive.open(text_name), encoding="utf-8") as handle:
            for line in handle:
                fields = line.rstrip("\n").split("\t")
                if len(fields) < 15 or fields[8] != "US":
                    continue
                city = normalize_city(fields[2])
                state = fields[10].upper()
                if not city or len(state) != 2:
                    continue
                key = (city, state)
                try:
                    population = int(fields[14] or 0)
                except ValueError:
                    population = 0
                if key not in best or population > best[key][0]:
                    best[key] = (population, fields[4], fields[5])

    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["city", "state", "latitude", "longitude"])
        for (city, state), (_, latitude, longitude) in sorted(best.items()):
            writer.writerow([city, state, latitude, longitude])

    print(f"wrote {len(best)} city centroids to {output_path}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: build_city_centroids.py CITIES500_ZIP OUTPUT_CSV")
    build(Path(sys.argv[1]), Path(sys.argv[2]))
