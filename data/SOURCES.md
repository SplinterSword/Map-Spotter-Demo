# Data sources

## `us_city_centroids.csv`

City-level centroid coordinates used for offline station enrichment.

- Source: [GeoNames `cities500`](https://download.geonames.org/export/dump/cities500.zip), populated places with population ≥ 500.
- License: **Creative Commons Attribution 4.0 (CC BY 4.0)**. Data © GeoNames — https://www.geonames.org/.
- Derived by `scripts/build_city_centroids.py`, filtering `country code = US`, keeping the most populous entry per normalized `(city, state)` pair.
- Coordinates are **city centroids**, not individual station locations. Every coordinate derived from this file is marked `needs_review` with match type `city_centroid`.

## OpenCage enrichment (optional upgrade)

- Source: [OpenCage geocoding API](https://opencagedata.com/api), used only by the offline `geocode_fuel_stations --provider opencage` command.
- One request per station, paced to the configured plan limits; results are stored directly in `FuelStation.latitude` / `longitude`.
- Match classification: `confidence >= 8` with a precise result type becomes `success` / `opencage_precise`; `confidence 6–7` becomes `needs_review` / `opencage_approx`; lower-confidence or wrong-country/state results keep the existing city centroid.
- Attribution: geocoding data © OpenStreetMap contributors and other OpenCage sources — https://opencagedata.com/.
- No external geocoding calls are made at runtime or during a normal API request.

## `station_coordinates.json` (committed enrichment artifact)

- Contains one entry per attempted station, keyed by `OPIS Truckstop ID`, with latitude/longitude, geocoding status/provider/match type, and timestamps. Failed attempts are included so cloners never re-spend quota on stations already tried.
- Written atomically by `geocode_fuel_stations --provider opencage` after each batch; commit it after each enrichment day.
- On a fresh clone it is loaded into the local database automatically: `post_migrate` syncs it after migrations, and `import_fuel_stations` syncs it after importing the CSV. `sync_station_coordinates` re-syncs on demand. No geocoding calls are made during startup or API requests.
