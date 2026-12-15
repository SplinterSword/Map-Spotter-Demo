# Technical Documentation — Fuel Route Optimizer

This document is the in-depth reference for the project. For a short overview, see [README.md](README.md).

---

## 1. Scope and objective

### 1.1 What the service does

`POST /api/v1/routes/optimize/` accepts a start and destination (coordinates or US addresses), asks OSRM for one driving route, finds fuel stations near that route using persisted coordinates, and chooses refueling stops and purchase quantities that **minimize total money spent on fuel**.

### 1.2 The objective function

```text
MINIMIZE   total_fuel_cost = Σ (gallons_purchased_at_station_i × retail_price_i)
```

Subject to:

- Vehicle can reach every selected station with available fuel.
- No travel leg exceeds **500 miles** (including estimated detours).
- Tank never exceeds **50 gallons**; fuel never negative; purchases non-negative.
- Stations visited in forward travel order along the OSRM route.
- Destination reachable from the final selected station.
- Fuel quantities discretized to **0.5 gallons**.

**Distance is not the objective.** It is used for fuel consumption (`miles / 10 MPG`), range/tank feasibility, station ordering, and detour estimation.

### 1.3 Approved decisions (Phase 0 gate)

| Decision | Choice |
|---|---|
| Accounting | Full 50-gallon start; starting fuel treated as sunk and **excluded** from `fuel_cost_during_trip` |
| Fuel increment | **0.5 gallons** (101 tank levels), documented as an approximation |
| Duplicate CSV IDs | **Last row wins**, deterministic |
| Canadian rows | **Excluded** (US-only scope) |
| Project layout | Django root in `backend/`; CSV stays at repository root |
| Geocoding | OpenCage only; no centroid fallback |
| Corridor | 10 km, configurable |
| Ambiguous addresses | Strict HTTP 400 |
| Failed stations | Leave 797 as documented failures; no centroid fallback and no retry |

---

## 2. Stack and versions

Verified from `pyproject.toml` / `uv.lock` at implementation time:

| Component | Version |
|---|---|
| Python | 3.14.10 |
| uv | 0.12.2 |
| Django | 6.1.4 |
| Django REST Framework | 3.18.3 |
| HTTPX | 0.29.0 |
| Shapely | 2.2.0 |
| pyproj | 3.8.0 |
| python-dotenv | 1.2.4 |
| OpenCage SDK (`opencage`) | 3.5.1 |
| pytest / pytest-django | 9.2.0 / 4.14.0 |
| Ruff | 0.17.7 |
| Database | SQLite (`backend/db.sqlite3`) |

No PostGIS, Redis, Celery, Docker, frontend, or authentication. Dependencies are pinned and `uv.lock` is committed.

Environment (`.env`, gitignored; see `.env.example`):

```dotenv
OPENCAGE_API_KEY=
```

`.env.example` contains only the OpenCage key. All other settings (OSRM URL and timeout, route corridor, geocoding rate/quota) have defaults in `backend/config/settings.py` and can be overridden in `.env` when needed.

---

## 3. Repository layout

```text
backend/
  config/          settings.py, urls.py, wsgi.py, asgi.py
  manage.py
  fuel/            models, CSV importer, geospatial matching, optimizer,
                   coordinates artifact service, management commands, tests
  routing/         providers/osrm.py, serializers, services, views, urls, tests
  locations/       geocoded-address cache, OpenCage provider, resolution service, tests
  health/          GET /health/
  tests/           shared tests
data/
  station_coordinates.json   committed enrichment artifact
  SOURCES.md                 attribution
fuel-prices-for-be-assessment.csv
postman/           collection with request examples and assertions
scripts/           (removed with centroid method)
pyproject.toml, uv.lock, .python-version, .env.example
```

Apps are registered in `INSTALLED_APPS`: `django.contrib.*`, `rest_framework`, `health`, `fuel`, `routing`, `locations`.

---

## 4. Data model

### 4.1 `FuelStation` (`fuel/models.py`)

| Field | Type | Notes |
|---|---|---|
| `source_station_id` | `CharField(32)`, unique | Original `OPIS Truckstop ID`, preserved as string |
| `name`, `address`, `city`, `state`, `rack_id` | `CharField` | Trimmed/normalized on import |
| `retail_price` | `DecimalField(12, 8)` | Exact money, never float |
| `latitude`, `longitude` | `DecimalField(9, 6)`, nullable | Only OpenCage coordinates; null on failure |
| `geocoding_status` | choices | `pending`, `success`, `needs_review`, `failed` |
| `geocoding_provider` | `CharField(64)`, nullable | `opencage` for all attempted stations |
| `geocoding_match_type` | `CharField(64)`, nullable | `opencage_precise` / `opencage_approx` |
| `geocoded_at`, `opencage_attempted_at` | `DateTimeField`, nullable | Enrichment timestamps |
| `created_at`, `updated_at` | timestamps | — |

Constraints: unique `source_station_id`; index on `(state, city)`; `CheckConstraint(condition=Q(retail_price__gt=0))`; lat/long bounds that allow NULL.

### 4.2 `GeocodingCheckpoint` (`fuel/models.py`)

Singleton (`pk=1`) for daily quota tracking: `strategy`, `last_station_pk`, `requests_today`, `quota_reset_at`, `precise_count`, `approx_count`, `failed_count`, `updated_at`. Station-level resume is driven by the JSON attempted-set; the checkpoint mainly prevents quota overrun.

### 4.3 `GeocodedAddress` (`locations/models.py`)

Persistent cache for API address geocoding: unique normalized `query`, `formatted`, `latitude`, `longitude`, `provider`, `match_type`, `confidence`, `created_at`, `last_used_at`. Repeats hit this table with zero external calls.

### 4.4 Migrations

- `fuel/0001_initial` — `FuelStation`.
- `fuel/0002_geocodingcheckpoint_and_more` — checkpoint + `opencage_attempted_at`.
- `fuel/0003_clear_centroid_coordinates` — data migration clearing legacy centroid coordinates to null/pending (intentional, irreversible).
- `locations/0001_initial` — `GeocodedAddress`.

---

## 5. CSV import pipeline

`manage.py import_fuel_stations [--csv PATH] [--dry-run]`

1. Read the exact filename from `FUEL_CSV_PATH` with `csv.DictReader`, `encoding="utf-8-sig"`; required columns validated up front (missing → `CommandError`).
2. Trim whitespace; uppercase state codes; parse `Retail Price` with `Decimal` (reject missing, zero, negative, NaN/Infinity, non-numeric).
3. Exclude the 9 Canadian province codes → **620 rows removed** (US-only scope).
4. Deduplicate by `source_station_id`, **last valid row wins** → **905 duplicate rows collapsed**; 487 duplicate groups had conflicting prices.
5. Persist with `update_or_create` in one transaction → **6,626 rows** from 8,151 raw records; safe to re-run (second run reports `created=0`).
6. Structured report: rows read, valid, created, updated, duplicate rows, conflicting-price groups, non-US skipped, invalid rows, capped sample issues. No silent discards.
7. At the end, sync `station_coordinates.json` into the DB if it exists (`sync_coordinates`).

The importer and its tests use `Decimal` throughout; no CSV contents are copied into docs or source.

---

## 6. Coordinate enrichment (OpenCage only)

### 6.1 Why this design

The CSV has no coordinates and its `Address` field describes highway exits. Census geocoding returned `No_Match`; public Photon/Nominatim disallow bulk use. The official OpenCage SDK with query `name, city, state, USA` finds real POI matches for named chains (~25% precise in pilot, ~58% approximate, ~17% failed).

No fallback method exists: a failed lookup stores null coordinates, status `failed`, provider `opencage`.

### 6.2 Classification (`fuel/providers/opencage.py`)

- `country_code` must be `us`; `ISO_3166-2` state code must match the station state when present.
- `confidence >= 8` and `_type` in `{fuel, shop, amenity, business, building, house, road, place}` → `success` / `opencage_precise`.
- `confidence 6–7` → `needs_review` / `opencage_approx`.
- Below 6, no result, or validation failure → `failed`, no coordinates.
- OpenCage's `confidence` measures bounding-box size, **not correctness**; `_type` identifies what matched. Both are used.

### 6.3 Resumable, realtime artifact

`manage.py geocode_fuel_stations [--limit N] [--dry-run] [--query-strategy ...]`

- One request per station via the SDK, paced to `OPENCAGE_RATE_LIMIT_PER_SECOND` (free trial: 1/s).
- Stops at the daily quota floor (`OPENCAGE_DAILY_LIMIT - requests_today - OPENCAGE_SAFETY_MARGIN`) or when `rate.remaining <= floor`; never hits HTTP 402.
- Selection: stations with `opencage_attempted_at IS NULL` and ID not already in the JSON artifact.
- **Every completed attempt is merged into `data/station_coordinates.json` immediately** (atomic temp-file + rename), so progress is live and crash-safe. DB rows/checkpoint are batch-written at the end.
- Artifact shape: `{"version": 1, "stations": {"<source_station_id>": {...}}}`, sorted keys; failed entries carry `latitude: null`.
- 6,626 keys now exist; 5,829 have usable OpenCage coordinates (2,046 precise, 3,783 approximate), 797 failed. 216 early legacy centroid keys remain as attempted markers and are normalized on sync.
- Across a 3-day free-trial campaign with multiple keys, each run resumed from the artifact; the checkpoint was reset only between runs.

### 6.4 Sync and clone behavior

`fuel/coordinates.py` provides `load_coordinates`, `export_coordinates`, `sync_coordinates`, `sync_on_migrate`:

- `post_migrate` signal and the CSV importer both call `sync_coordinates` (guarded; missing file/table is a no-op).
- `manage.py sync_station_coordinates [--file PATH]` re-syncs on demand; last run updated 6,626 rows.
- Legacy non-OpenCage entries are normalized to failed/null during sync, so no centroid can ever become a routing candidate.
- A fresh clone: `uv sync` → `migrate` → `import_fuel_stations` (auto-sync) → `runserver`, with zero geocoding calls.

---

## 7. OSRM adapter (`routing/providers/osrm.py`)

- `Coordinate(latitude, longitude)` validates finiteness and ranges; `as_osrm_pair()` formats **`longitude,latitude`** to 6 decimals.
- Request: `GET {base}/route/v1/driving/{lon},{lat};{lon},{lat}?overview=full&geometries=geojson&steps=false`.
- Timeouts: connect 5 s, read `OSRM_TIMEOUT_SECONDS`, write/pool 5 s. One bounded retry for transport errors/5xx (0.5 s backoff); 4xx not retried.
- `Route` holds `distance_meters`, `duration_seconds`, `geometry` (validated GeoJSON `LineString`, ≥2 finite in-range pairs), and `distance_miles = meters / 1609.344`.
- Error mapping: `NoRoute` → `RouteNotFoundError` (including when OSRM returns it with **HTTP 400** — body code is authoritative); other non-Ok codes/4xx → `ProviderError`; exhausted retries → `ProviderUnavailableError`; malformed payload → `InvalidResponseError`.
- Mocked tests inject `httpx.MockTransport`. A live NYC→Chicago smoke test returned 790.5 mi, 14.84 h, 12,821 geometry points; later live checks covered several other corridors and error cases.

---

## 8. Geospatial matching (`fuel/geospatial.py`)

1. Validate route geometry; build an azimuthal-equidistant projection centered on the route bbox.
2. **Densify each polyline segment** (≤1 km, linear interpolation between given vertices). Without this, AEQD bends parallels into arcs and a sparse 2-point route's chord can deviate ~12 km at midpoint.
3. Project the route to a Shapely `LineString`; bbox-prefilter stations using an expanded box (`METERS_PER_DEGREE_LATITUDE=110574`, equator longitude 111320, divided by `cos(center_lat)`).
4. For each survivor: `project(Point)` → along-route fraction; inverse-transform the projected point; geodesic lateral distance via `pyproj.Geod.inv`.
5. Keep `lateral <= ROUTE_CORRIDOR_METERS` (default 10,000). Along-route miles = fraction × OSRM distance; detour ≈ **2 × lateral miles**.
6. Dedupe by `source_station_id`; sort by `(along_route_miles, source_station_id)`.

`fuel/services.py::list_opencage_stations()` returns only `provider="opencage"` stations **with coordinates** — no centroid/legacy row can enter the candidate set.

---

## 9. Fuel-cost optimizer (`fuel/optimizer.py`)

### 9.1 Model

Positions: `0` origin, `1..n` candidates (travel order), `n+1` destination. Fuel units: 0.5 gal → 101 levels (`TANK_UNITS=100` = full 50 gal). Leg fuel = `ceil(leg_miles / 5 - 1e-9)` units, conservative. Leg distance `i→j = (along_j − along_i) + detour_i + detour_j`.

### 9.2 Algorithm

`dist[position][fuel]` = minimum internal cost on arrival with that fuel. For each position, a running prefix minimum gives the best departure cost for each fuel level in O(101):

```text
value(g) = dist[i][g] − g × unit_price(i)
best(g)  = min over arrival f ≤ g of value(f)
departure_cost(g) = best(g) + g × unit_price(i)
```

Then transitions to each forward `j` with `needed = leg_units(i,j)` write `dist[j][g−needed]`, storing `(i, departure_fuel, arrival_fuel)` predecessors. Transitions beyond 500 miles are pruned with `break` (later stations are farther). Destination pick: minimum cost, then maximum ending fuel.

Money is exact integer arithmetic: price scaled by 10⁸ (8 decimal places from CSV), cost by `2×10⁸`; `Decimal` only at the API boundary. Floats never touch money.

### 9.3 Accounting

Initial full tank is sunk and excluded from `fuel_cost_during_trip`. Conservation gives `fuel_consumed = 50 + purchased − ending`. `driven_miles = route + chosen detours`.

### 9.4 Complexity and measurement

O(pairs × 101). Measured synthetic benchmarks: n=100 → 0.011 s; n=200 → 0.027 s; n=300 → 0.039 s.

### 9.5 Tests

19 tests assert exact `Decimal` costs: no-stop accounting, one/multi-stop, buy-extra-at-cheap, partial-fill, skip-near-expensive, beyond-range cheap station, infeasible gaps, detour feasibility/accounting, 500.0 vs 501 boundary, same-position cheaper wins, 8-decimal exactness, invalid inputs. Two hand-written expectations were corrected during development because the optimizer found *cheaper* plans — the tests assert verified optima.

---

## 10. API contract

### 10.1 Endpoint

`POST /api/v1/routes/optimize/` — unauthenticated; `GET /health/` for liveness.

Each endpoint accepts **either** `address` (2–200 chars) **or** `latitude` + `longitude`; `country` is accepted but ignored (US enforced via `countrycode=us`). Both/neither → 400 before any external call.

```json
{"start": {"address": "Dallas, TX"},
 "destination": {"latitude": 39.7392, "longitude": -104.9903}}
```

### 10.2 Response (key fields)

```json
{
  "route": {"distance_miles": 795.2, "duration_seconds": 51588,
            "geometry": {"type": "LineString", "coordinates": [[-96.79, 32.77], "..."]}},
  "vehicle": {"max_range_miles": 500, "fuel_efficiency_mpg": 10,
              "tank_capacity_gallons": 50, "initial_tank": "full"},
  "fuel_stops": [{"station_id": 1, "source_station_id": "66341",
                  "name": "...", "address": "...", "city": "Harrold", "state": "TX",
                  "location": {"latitude": 34.5, "longitude": -99.0},
                  "price_per_gallon": "2.68733333",
                  "distance_from_start_miles": 173.1663,
                  "leg_distance_miles": 173.2616,
                  "estimated_detour_miles": 0.0953,
                  "fuel_to_purchase_gallons": 17.5, "estimated_cost": "47.03"}],
  "fuel_cost_during_trip": "83.84",
  "fuel_consumed_gallons": 80.0,
  "ending_fuel_gallons": 0.0,
  "currency": "USD",
  "locations": {"start": {"source": "address", "query": "dallas, tx",
                          "formatted": "Dallas, Texas, United States of America",
                          "cached": true, "latitude": 32.776272, "longitude": -96.796856},
                "destination": {"source": "coordinates", "query": null,
                                "formatted": null, "cached": false, "...": "..."}}
}
```

Money strings are quantized to 2 decimals at the boundary. Stop costs sum to `fuel_cost_during_trip` within rounding; fuel conservation holds exactly. The response has **no** `optimization` block; the assumptions (full tank, 0.5-gal discretization, estimated detours, OpenCage-only coordinates) are documented in README and this file.

### 10.3 Errors

| Condition | HTTP | `code` |
|---|---|---|
| Validation (missing/out-of-range/both/neither) | 400 | DRF detail |
| Address not found / outside US / ambiguous | 400 | `location_not_found`, `location_outside_us`, `ambiguous_location` |
| OSRM no route | 404 | `route_not_found` |
| Infeasible fuel plan | 422 | `no_feasible_fuel_plan` (+ `route_distance_miles`) |
| Geocoding unavailable | 502 | `geocoding_unavailable` |
| OSRM unavailable / error / invalid geometry | 502 | `routing_unavailable`, `routing_provider_error` |
| No geocoded stations | 503 | `fuel_data_unavailable` |

Envelope: `{"code": "...", "message": "..."}`; no stack traces or provider internals exposed.

### 10.4 External call budget

Coordinates-only: **0 geocoding + 1 OSRM**. Address, cache miss: **1 geocoding + 1 OSRM**. Two addresses, both misses: **2 + 1** — within the brief's acceptable maximum. Cache hits and station lookups cost zero. No geocoding during normal station candidate search.

---

## 11. Address resolution (`locations/`)

`resolve_location(value)`: coordinates → `ResolvedPoint(source="coordinates")` with zero calls. Address → normalized key (`casefold`, collapse whitespace) → `GeocodedAddress` lookup; hit returns cached coordinates with `cached: true` and refreshes `last_used_at`; miss calls `geocode_address`, validates, stores, and returns. Errors are mapped by the view as in §10.3.

Provider queries OpenCage with `countrycode="us"`, `limit=5`, `language="en"`, `no_annotations=1`. All returned results must be US. If the two top results have equal confidence and are >5 km apart, `AmbiguousLocation` is raised. SDK quota/forbidden/network errors map to `GeocodingUnavailableError`.

Live verification: first Dallas request `cached: false`, repeat `cached: true` with zero new geocoding calls; address→address Dallas→Denver returned 200 with 4 stops and $84.92. The cache behavior is still implemented and tested; only its Postman example was removed.

---

## 12. Testing

- **159 tests passing**; Ruff check/format clean; `makemigrations --check` clean; `manage.py check` clean.
- Unit tests: importer, model constraints, coordinate sync/atomic JSON writes, OSRM adapter, geospatial math, optimizer, provider adapters.
- Integration tests: Django test client with mocked OSRM + mocked geocoding + seeded station DB; exact cost assertions; full error-code matrix; cache hit/miss.
- **No live external calls in the automated suite.** All live checks were manual: an OSRM NYC→Chicago smoke test, 2-station enrichment checks, the full 3-day OpenCage campaign, address cache checks, and multiple live route/error requests.
- Tests proving cost ≠ distance include `test_partial_fill_when_next_station_is_cheaper`, `test_skipping_near_expensive_for_farther_cheap_station`, and `test_buy_extra_at_cheap_station_avoids_expensive_one`.

---

## 13. Operations runbook

### Fresh clone

```bash
uv sync
cp .env.example .env            # add real OPENCAGE_API_KEY if addresses/enrichment are needed
uv run python backend/manage.py migrate
uv run python backend/manage.py import_fuel_stations
uv run python backend/manage.py sync_station_coordinates
uv run python backend/manage.py runserver
```

### Enrichment resume / key rotation

```bash
uv run python backend/manage.py geocode_fuel_stations [--limit N] [--dry-run]
```

Stop the batch before resetting the checkpoint:

```bash
uv run python backend/manage.py shell -c \
  "from fuel.models import GeocodingCheckpoint; GeocodingCheckpoint.objects.update(requests_today=0, quota_reset_at=None)"
```

After any batch finishes: `migrate` (if 0003 pending) and `sync_station_coordinates`, then commit `data/station_coordinates.json`. Never commit `.env` or the real key.

### Verification

```bash
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
curl http://127.0.0.1:8000/health/
```

Postman collection: `postman/Fuel Route Optimizer.postman_collection.json` — 8 requests with assertions: health check, coordinate routes 1–3, address routes 4–5, and 400/404 error examples. Cache-hit and 422 examples were deliberately removed.

---

## 14. Performance and limitations

- Optimizer benchmarks above; endpoint latency is dominated by OSRM and the free-trial 1 req/s geocoding pace.
- Station coordinates include ~64% approximate matches: city-level points can be miles from the actual exit; the 10 km corridor is a deliberate trade-off.
- 797 stations have no coordinates and cannot be candidates; sparse regions may return HTTP 422.
- Public OSRM has no SLA; prices are a static snapshot; no alternative-route comparison; no continuous fuel quantities.
- Address geocoding on the free trial is for assessment/demo use only; permanent storage of trial results is outside OpenCage's stated terms.

---

## 15. Attribution and provenance

- Fuel prices: supplied `fuel-prices-for-be-assessment.csv` (OPIS IDs), read directly from the repository.
- Routing: OSRM public demo, OpenStreetMap data — https://project-osrm.org/.
- Geocoding: OpenCage, data © OpenStreetMap contributors — https://opencagedata.com/.
- Earlier GeoNames city-centroid data was removed; its file and license note no longer apply to runtime behavior.
