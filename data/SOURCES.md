# Data sources

## OpenCage enrichment

- Source: [OpenCage geocoding API](https://opencagedata.com/api), used only by the offline `geocode_fuel_stations` management command. There is no fallback geocoding method: a failed lookup leaves the station without coordinates.
- One request per station, paced to the configured plan limits; results are stored in `FuelStation.latitude` / `longitude` and in `station_coordinates.json`.
- Match classification: `confidence >= 8` with a precise result type becomes `success` / `opencage_precise`; `confidence 6–7` becomes `needs_review` / `opencage_approx`; lower-confidence or wrong-country/state results become `failed` with no coordinates.
- Attribution: geocoding data © OpenStreetMap contributors and other OpenCage sources — https://opencagedata.com/.
- No external geocoding calls are made at runtime or during a normal API request.

## `station_coordinates.json` (committed enrichment artifact)

- Contains one entry per attempted station, keyed by `OPIS Truckstop ID`, with latitude/longitude (null when the lookup failed), geocoding status/provider/match type, and timestamps. Failed attempts are included so cloners never re-spend quota on stations already tried.
- Written atomically after every entry by `geocode_fuel_stations`; commit it after each enrichment day.
- On a fresh clone it is loaded into the local database automatically: `post_migrate` syncs it after migrations, and `import_fuel_stations` syncs it after importing the CSV. `sync_station_coordinates` re-syncs on demand. No geocoding calls are made during startup or API requests.
