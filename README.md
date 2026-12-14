# Fuel Route Optimizer

A Django REST API that returns a driving route between two US locations and chooses refueling stops to **minimize the money spent on fuel** — not the distance driven.

## Demo video

_Add Loom link here (5 minutes maximum)._

## What this is

A backend-only assessment project: one API endpoint that chains CSV import, coordinate enrichment, OSRM routing, route-based station matching, and a fuel-cost optimizer. Inputs are either latitude/longitude or plain US addresses; output is a GeoJSON route, cost-optimal fuel stops, gallons to buy, and estimated cost in USD.

## Technology

| Area | Technology | Role |
|---|---|---|
| Language | Python 3.14.10 | Backend logic |
| Package/env manager | `uv` 0.12.2 (`uv.lock`) | Reproducible dependencies |
| Web framework | Django 6.1.4 | App framework, ORM, migrations |
| REST API | Django REST Framework 3.18.3 | Serializers, views, validation |
| Routing | OSRM public demo | Driving route, distance, duration, GeoJSON geometry |
| HTTP client | HTTPX 0.29.0 | Calls to OSRM and OpenCage |
| Geocoding | OpenCage SDK (`opencage` 3.5.1) | Station + address geocoding |
| Geospatial | Shapely 2.2.0 + pyproj 3.8.0 | Projection, route/station matching, geodesic distances |
| CSV | Python standard `csv` | Dataset import |
| Money | `Decimal` | Exact price/cost arithmetic |
| Database | SQLite | Local persistent station/cache data |
| Config | `python-dotenv` 1.2.4 | `.env` loading |
| Tests | pytest 9.2.0 + pytest-django 4.14.0 | Unit + mocked API tests |
| Lint/format | Ruff 0.17.7 | Code quality |
| API examples | Postman collection | Demonstrable requests and assertions |

## What the assessment asks for

- A driving route between a start and destination in the United States.
- Route distance (miles) and, when available, estimated duration.
- Suitable fuel stops from the supplied CSV, in travel order.
- An economical sequence of refueling stops based on the CSV's `Retail Price`.
- Estimated money spent on fuel, with the vehicle's **500-mile maximum range**, **10 MPG**, **50-gallon tank**, and USD prices respected.
- Distance is used for consumption, range checks, ordering, and detours — **never as the optimization objective**.

## Baseline assumptions I took

- US-only start and destination; each endpoint is given as coordinates or a US address.
- The vehicle starts with a **full 50-gallon tank**. That fuel is already owned, so its historical cost is **excluded** from `fuel_cost_during_trip`.
- **500-mile maximum range**, **10 MPG**, 50-gallon tank; every leg is checked including its estimated detour.
- Purchases are discretized in **0.5-gallon increments**. The result is optimal *within that approved model*, not with continuous quantities.
- A station detour is estimated as **twice its lateral distance** from the route — an approximation, not a real road-network distance.
- **One OSRM driving route** is used; alternative-route comparison is out of scope.
- Station coordinates come only from **OpenCage**. A failed lookup has no coordinates and there is no centroid fallback.
- Fuel prices are the supplied CSV snapshot (USD, static); stations are assumed accessible and open.
- Address geocoding results are cached; an uncached request uses at most **2 geocoding calls + 1 OSRM call**, and no geocoding happens per station or per API request for stations.

## Challenges I faced

- **The CSV had no coordinates.** Addresses like `I-44, EXIT 283 & US-69` are highway exits, not street addresses. Census returned `No_Match`; Photon/Nominatim public bulk use was disallowed. I switched to OpenCage and matched stations by **name + city + state**, which finds real fuel POIs for named chains.
- **Data cleanup.** The initial CSV had **8,151 rows**. I excluded **620 Canadian rows** (US-only scope) and collapsed **905 duplicate station IDs** using **last-row-wins** (487 duplicate groups had conflicting prices), arriving at **6,626 unique US stations**. Whitespace was trimmed, states normalized, and prices parsed as `Decimal`.
- **Geocoding quota.** The OpenCage free trial allows 2,500 requests/day at 1 req/s. I built a **checkpoint system** and a committed `station_coordinates.json` that is flushed after **every** processed station, so enrichment resumed safely across **3 days** and multiple keys. A fresh clone gets all coordinates with zero API spend.
- **No centroid fallback.** The early city-centroid method was removed entirely; a migration and sync normalize legacy entries to `failed` with null coordinates.
- **Cost is not distance.** Nearest-first/greedy stop choices are frequently wrong. I implemented dynamic programming over fuel states with exact integer money arithmetic, proving cost-optimal sequences can differ from distance-optimal ones.
- **Accounting and edge cases.** Starting fuel is treated as sunk and excluded; `NoRoute` sometimes arrives with HTTP 400, which needed explicit body-code mapping; infeasible routes return 422 instead of a misleading 200.

## How I did it

```text
CSV import → OpenCage enrichment (checkpointed, JSON artifact) → DB sync
→ OSRM route → geospatial matching (corridor, projection, detours)
→ fuel-cost DP optimizer → DRF API response
```

The optimizer minimizes `Σ(gallons purchased × station price)` under range, tank, and forward-order constraints. All station data stays local; routing is one OSRM call. Enrichment results are committed as data, so anyone cloning the repository reproduces the same behavior.

**Address caching:** resolved addresses are stored in the `GeocodedAddress` table keyed by a normalized query. A repeated address request hits that cache with **zero new OpenCage calls** (verified live: `cached: false` → `cached: true`). No fuel station is ever geocoded during a request.

## How to run it

```bash
uv sync
cp .env.example .env          # add OPENCAGE_API_KEY for address input / enrichment
uv run python backend/manage.py migrate
uv run python backend/manage.py import_fuel_stations
uv run python backend/manage.py sync_station_coordinates
uv run python backend/manage.py runserver
```

Try the API:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/routes/optimize/ \
  -H 'Content-Type: application/json' \
  -d '{"start":{"latitude":32.7767,"longitude":-96.7970},"destination":{"latitude":39.7392,"longitude":-104.9903}}'

curl -X POST http://127.0.0.1:8000/api/v1/routes/optimize/ \
  -H 'Content-Type: application/json' \
  -d '{"start":{"address":"Dallas, TX"},"destination":{"address":"Denver, CO"}}'
```

Checks: `uv run pytest -q` (159 passing), `uv run ruff check .`, `uv run ruff format --check .`.

## Postman collection

I created a ready-to-run collection at [`postman/Fuel Route Optimizer.postman_collection.json`](postman/Fuel%20Route%20Optimizer.postman_collection.json).

To use it: start the server (`uv run python backend/manage.py runserver`), then in Postman choose **File → Import** and select that file. Check the collection's `base_url` variable (default `http://127.0.0.1:8000`). Run the requests in order: health check → coordinate routes 1–3 → address routes 4–6 (request 5 repeats the same address to show the cache hit) → error cases. Each request has built-in assertions for status codes, GeoJSON shape, two-decimal costs, and error `code` values; use **Run collection** to see pass/fail results.

## Key things to know

- The objective is **minimum fuel purchase cost**; distance is only a feasibility/consumption constraint.
- `fuel_cost_during_trip` counts purchases at stops only — the initial full tank is excluded.
- Infeasible routes return **HTTP 422** `no_feasible_fuel_plan`; errors use a consistent JSON `code`/`message` envelope.
- Final data: **6,626 stations**, **5,829 usable coordinates** (2,046 precise, 3,783 approximate), 797 failed; **159 tests** passing.
- Live verification example: Dallas → Denver, ~795 miles, 4 cost-optimized stops, **$84.92** trip fuel cost.

## Limitations

Approximate (city-level) OpenCage matches remain; public OSRM has no SLA; the 0.5-gallon discretization introduces a small approximation; no alternative road routes or live prices are compared.

## Go deeper

**To go in depth, read the [technical documentation](TECHNICAL_DOCUMENTATION.md) — it covers the full architecture, algorithms, data pipeline, API contract, decisions, and operational runbook.** Request examples are in the [Postman collection](postman/Fuel%20Route%20Optimizer.postman_collection.json).
