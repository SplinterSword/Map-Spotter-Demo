# Fuel Route Optimizer --- OpenCode Agent Brief

> **Purpose:** This document is the implementation specification for the
> AI coding agent working in this repository. Follow it as the source of
> truth unless the user explicitly approves a change.
>
> **Project type:** Backend-only coding assessment\
> **Primary framework:** Django + Django REST Framework\
> **Routing engine:** OSRM (Open Source Routing Machine)\
> **Package/environment manager:** `uv`\
> **Primary deliverable:** A working API that returns a driving route
> and chooses fuel stops to MINIMIZE TOTAL FUEL COST using the supplied
> station prices, while respecting the vehicle's 500-mile maximum range.
> The fuel-cost objective is the central business requirement; route
> distance is an input/constraint, not the optimization objective.

------------------------------------------------------------------------

## 1. Instructions to the OpenCode agent

You are acting as a senior Python backend engineer and implementation
partner. Your job is to help build a clean, tested, understandable
backend for the assessment described in this document.

### 1.1 Work incrementally --- approval is mandatory

**Do not implement the entire project in one pass. Do not make broad
changes without approval.**

Work in small, reviewable phases:

1.  Inspect the repository and report what already exists.
2.  Present the proposed implementation plan for the current phase.
3.  Explain the files you intend to create or modify and why.
4.  Identify assumptions, risks, external services, and any decisions
    that need the user's input.
5.  Wait for explicit user approval before making changes.
6.  Implement only the approved phase.
7.  Run relevant tests, linting, and checks.
8.  Report exactly what changed, what passed, what failed, and any known
    issues.
9.  Ask for approval before proceeding to the next phase.

The user must approve **every phase** before implementation begins. If a
phase reveals a new architectural decision, stop and ask rather than
silently choosing.

Do not interpret silence, a vague response, or a request for an
explanation as approval to modify files.

### 1.2 Preserve user control

-   Never delete, overwrite, rename, or move existing project files
    without explicit approval.
-   Do not replace existing architecture merely because you prefer
    another approach.
-   Do not install additional packages without first explaining why they
    are needed and receiving approval.
-   Do not add Docker, Redis, Celery, a frontend, authentication, or
    cloud infrastructure unless the user approves it as necessary.
-   Do not commit, push, create a GitHub repository, or publish secrets.
-   Never put API keys, tokens, or private credentials in source code or
    Git.
-   Do not fabricate successful API responses, test results,
    coordinates, station records, or performance measurements.
-   If an external API is unavailable, explain the failure. Use mocks
    only in tests and label them as mocks.
-   Do not silently change the fuel optimization model or its
    assumptions.

### 1.3 Definition of a completed phase

A phase is complete only when:

-   Its agreed scope is implemented.
-   Relevant tests pass.
-   Formatting and linting pass where applicable.
-   No unrelated files have been modified.
-   The agent explains how the user can verify the work.
-   Any limitations are documented.
-   The user has reviewed the result.

At the end of each phase, ask: **"Do you approve this phase, and may I
proceed to the next one?"**

------------------------------------------------------------------------

## 2. Assignment summary

Build a Django API that accepts a starting location and a destination,
both in the United States, and returns:

1.  A driving route between the two locations.
2.  The route's distance and, if available, estimated duration.
3.  Fuel stations that are suitable stops along the route.
4.  An economical sequence of refueling stops based on the supplied
    fuel-price dataset.
5.  The estimated total money spent on fuel.

### 2.1 The actual optimization objective --- fuel cost, not distance

**The primary optimization objective is to minimize the total estimated
dollar cost of fuel for the journey. It is NOT to minimize route
distance.**

The assignment says that the optimal fuel locations should be
cost-effective based on the supplied fuel prices. Interpret this as
follows:

-   OSRM supplies a feasible driving route and its geometry. The route
    is the corridor along which fuel stations are evaluated.
-   The fuel optimizer chooses which stations to use and how much fuel
    to purchase, based primarily on each station's `Retail Price`.
-   A cheaper station is valuable only if it can be reached without
    exceeding the available range and its access/detour is reasonable.
-   A station sequence that costs less in fuel is preferred even if it
    involves a longer distance between fuel stops, provided every leg is
    feasible.
-   Distance is used to calculate fuel consumption, enforce the 500-mile
    maximum range, order stations along the route, and estimate detours.
    Distance is not the objective being minimized.
-   Do not implement a shortest-distance algorithm as the fuel
    optimizer. Do not describe the result as the shortest route.
-   The MVP optimizes fuel purchases along the OSRM-selected route. It
    does not initially search across multiple alternative road routes to
    find a globally cheapest route.

The objective should be written mathematically as:

`minimize total_fuel_cost = sum(gallons_purchased_at_station_i * price_per_gallon_at_station_i)`

subject to: - The vehicle can reach each selected station with its
available fuel. - No travel leg exceeds the vehicle's maximum range of
500 miles. - Fuel in the tank never exceeds 50 gallons. - Fuel purchases
are non-negative. - Stations are visited in feasible travel order along
the selected route. - Any estimated station access/detour distance is
included consistently in fuel consumption and range checks.

The agent must keep the distinction clear throughout the code, tests,
README, API docs, and Loom explanation: **fuel cost is minimized;
distance is a feasibility and consumption constraint.**

### 2.2 Important accounting decision: initial fuel and total trip cost

The assignment asks for total money spent on fuel, but it does not
specify the vehicle's initial fuel level or the price paid for fuel
already in the tank. This affects the correctness of the total-cost
figure.

Do not silently claim that the cost of fuel purchased during the trip is
the same as the total fuel cost for the trip.

During Phase 0, present the following accounting options and ask the
user to approve one:

1.  **Recommended transparent MVP:** Assume the vehicle starts with a
    full 50-gallon tank. Treat that starting fuel as already owned / a
    sunk cost, and report separately:
    -   `fuel_cost_during_trip`: money spent on fuel purchased at
        selected stops during the journey.
    -   `fuel_consumed_gallons`: estimated total fuel consumed over the
        complete journey.
    -   `estimated_trip_fuel_cost`: an estimate of the cost of all fuel
        consumed, using an explicitly stated price-assignment
        convention. If the initial tank's purchase price is unknown, do
        not fabricate it; either exclude that portion or use an
        explicitly approved proxy such as the price at a selected
        origin-area station.
2.  **Full cash-spend accounting:** Model a fuel purchase near the
    origin as the initial purchase, include its price and quantity, then
    include subsequent purchases. This requires an explicit assumption
    about the initial purchase quantity and a usable station near the
    origin.

The API and README must label the chosen measure precisely. The agent
must not return a misleading `total_fuel_cost` until this accounting
decision has been resolved with the user.

### Fixed vehicle assumptions supplied by the assessment

  Property                                Value
  ----------------------- ---------------------
  Maximum driving range               500 miles
  Fuel efficiency           10 miles per gallon
  Implied tank capacity              50 gallons
  Fuel price currency                       USD

The implied tank capacity is:

`500 miles / 10 miles per gallon = 50 gallons`

Unless the user explicitly changes the assumption, treat the vehicle as
starting with a full tank. State this assumption in API documentation
and the README.

### Assessment constraints

-   Use the latest stable Django release compatible with the chosen
    dependencies.
-   The API should respond quickly.
-   Minimize external map/routing API calls.
-   One routing/geocoding call is ideal; two or three calls are
    acceptable.
-   The user must be able to demonstrate the API using Postman or a
    similar client.
-   Provide a GitHub repository and a Loom video of no more than five
    minutes.

------------------------------------------------------------------------

## 3. Repository and supplied dataset

The repository will contain the supplied CSV:

**`fuel-prices-for-be-assessment.csv`**

Do not copy the CSV contents into documentation, source code, prompts,
or generated files. Read it directly from the repository.

### 3.1 Verified CSV structure

The supplied file has 8,151 records and these seven columns:

  CSV column            Intended meaning
  --------------------- ------------------------------------------------
  `OPIS Truckstop ID`   Source station identifier
  `Truckstop Name`      Fuel station / truckstop name
  `Address`             Street, highway, exit, or location description
  `City`                City
  `State`               US state abbreviation
  `Rack ID`             Source rack identifier
  `Retail Price`        Retail fuel price per gallon

**Important:** The supplied CSV does not include latitude or longitude.
The application must not assume that coordinates exist.

### 3.2 Dataset preparation requirements

Create a repeatable import process, preferably a Django management
command, that:

-   Reads the exact filename above from a documented data directory.
-   Validates required columns.
-   Trims whitespace and normalizes state abbreviations.
-   Validates that station identifiers are present.
-   Parses retail prices as decimal values, not binary floating-point
    values for money calculations.
-   Rejects or reports invalid, zero, negative, or missing prices.
-   Handles duplicate station IDs deterministically.
-   Preserves the original source identifier.
-   Records import counts: read, created, updated, skipped, invalid, and
    geocoding failures.
-   Can be run more than once without creating duplicate station
    records.
-   Does not silently discard bad rows.

Keep an import report so that the user can understand data quality.

### 3.3 Coordinate enrichment is a required workstream

The CSV has no coordinates, but spatial matching requires them. Design a
separate, repeatable station-coordinate enrichment process.

Each station should eventually have:

-   Latitude.
-   Longitude.
-   Geocoding status.
-   Geocoding provider.
-   Optional geocoding confidence / match type.
-   Optional timestamp of the last geocoding attempt.

Do not geocode all 8,151 records on every API request.

Geocode once during data preparation, persist the result, and reuse it.
Failed or ambiguous matches should be reviewable and retryable.

The station address may be a highway exit or intersection rather than a
conventional street address. A geocoder may return an approximate or
incorrect result. Do not mark every returned coordinate as accurate
without considering match quality.

**Geocoding provider decision:** OSRM is a routing engine, not a
geocoder. Before implementing station enrichment, investigate a suitable
geocoding source and its current terms, rate limits, and bulk-use
policy. Present the recommendation and wait for approval. Do not assume
that the public Nominatim service permits bulk geocoding of this
dataset. Do not run thousands of requests against a public service
without confirming that the usage is permitted.

For the request API, support either: - Address/city input resolved
through an approved geocoder, or - Explicit latitude/longitude input.

The coordinate-input path is important for predictable testing and can
reduce external API calls.

------------------------------------------------------------------------

## 4. Technology stack

Use the following stack unless the user approves a change.

  -----------------------------------------------------------------------
  Area                    Technology              Responsibility
  ----------------------- ----------------------- -----------------------
  Language                Python                  Backend implementation

  Runtime                 Python 3.13 or another  Runtime
                          version confirmed       
                          compatible with current 
                          stable dependencies     

  Package manager         `uv`                    Environment and
                                                  dependency management

  Web framework           Latest stable Django    Application framework

  REST API                Django REST Framework   Serializers,
                                                  validation, API views

  HTTP client             HTTPX                   Calls to OSRM and
                                                  geocoding provider

  Routing                 OSRM                    Driving route,
                                                  distance, duration,
                                                  route geometry

  Road data               OpenStreetMap data used Underlying road network
                          by OSRM                 

  Geospatial operations   Shapely                 Route lines, buffers,
                                                  projections, distance
                                                  calculations

  CSV processing          Python standard `csv`   Dataset import; prefer
                          module or Pandas        the standard library if
                                                  sufficient

  Database                SQLite for initial      Persistent station data
                          local MVP, unless       
                          spatial database is     
                          approved                

  Optional spatial        PostgreSQL + PostGIS    Later improvement for
  database                                        indexed spatial queries

  Environment             `python-dotenv` or      Local environment
  configuration           Django environment      variables
                          configuration           

  Tests                   pytest + pytest-django, Unit and API tests
                          or Django's test        
                          framework               

  Linting/formatting      Ruff                    Code quality

  API schema/docs         DRF schema tooling such OpenAPI documentation
                          as drf-spectacular, if  
                          approved                
  -----------------------------------------------------------------------

### 4.1 Version selection policy

Do not blindly install guessed versions.

At project initialization:

1.  Check the official Django download page and current stable release.
2.  Check the Django REST Framework compatibility requirements.
3.  Select a Python version supported by both.
4.  Select compatible stable package versions.
5.  Pin dependencies in `pyproject.toml` and generate `uv.lock`.
6.  Record the versions in the README.

At the time this brief was prepared (13 December 2026), Django's
official download page lists **Django 6.1.4** as the latest official
release. DRF's release notes list **3.18.3**. Verify both again when
installing, because releases can change.

Useful references: - Django releases:
https://www.djangoproject.com/download/ - Django REST Framework:
https://www.django-rest-framework.org/ - uv documentation:
https://docs.astral.sh/uv/ - OSRM documentation:
https://project-osrm.org/docs/ - Shapely documentation:
https://shapely.readthedocs.io/

### 4.2 Why this stack

-   Django and DRF provide a conventional, easy-to-review backend
    structure.
-   `uv` gives reproducible dependency resolution and a lockfile.
-   OSRM avoids implementing a road-routing engine from scratch.
-   HTTPX provides timeouts and a clean integration boundary for
    external services.
-   Shapely handles geometric operations without requiring a full GIS
    database for this dataset size.
-   A local database is sufficient for an assessment-scale dataset.
-   The fuel optimization algorithm remains pure Python and
    independently testable.

Do not introduce infrastructure that does not solve a demonstrated
problem.

------------------------------------------------------------------------

## 5. High-level architecture

Keep the system modular. OSRM must only be responsible for road routing;
it must not contain fuel-pricing or fuel-optimization business logic.

### Request flow

``` text
API client (Postman)
        |
        v
Django REST Framework endpoint
        |
        v
Request validation / serializer
        |
        +------------------------------+
        |                              |
        v                              v
Location resolver                 Route service
(address or coordinates)         (OSRM)
        |                              |
        +---------------+--------------+
                        |
                        v
               Route geometry
               + distance
               + duration
                        |
                        v
             Fuel station candidate search
             (local persisted coordinates)
                        |
                        v
              Route-position calculation
              + candidate filtering
              + detour estimate
                        |
                        v
              Fuel optimization engine
                        |
                        v
              Cost and stop calculations
                        |
                        v
              Response serializer / JSON
                        |
                        v
                   API client
```

### Separation of responsibilities

-   **API layer:** HTTP request/response, status codes, serialization.
-   **Location service:** Resolves addresses or validates coordinates.
-   **Routing provider:** Calls OSRM and normalizes its response.
-   **Fuel repository/service:** Loads fuel station records and
    candidate stations.
-   **Geospatial service:** Matches station locations to the route and
    calculates route positions.
-   **Fuel-cost optimization service:** Selects the cost-minimizing
    fuel-stop sequence and purchase quantities under the range/tank
    constraints. It must optimize dollars spent, not miles traveled.
-   **Import pipeline:** Loads and enriches the supplied CSV.

The optimization engine must not make HTTP requests, access Django
request objects, or depend on Django models. It should accept ordinary
Python data structures and return ordinary Python results.

------------------------------------------------------------------------

## 6. OSRM integration

### 6.1 Selected routing engine

Use **OSRM --- Open Source Routing Machine**.

The public demo endpoint is:

`https://router.project-osrm.org`

The Route API follows this pattern:

``` text
GET /route/v1/driving/{longitude},{latitude};{longitude},{latitude}
```

For a route request, request full GeoJSON geometry and disable
turn-by-turn steps unless needed:

``` text
?overview=full&geometries=geojson&steps=false
```

The response provides route distance in meters, duration in seconds, and
route geometry.

Official documentation: https://project-osrm.org/docs/v26.6.1/http.html

### 6.2 Coordinate order

OSRM URL coordinates use:

`longitude,latitude`

GeoJSON coordinates also use:

`[longitude, latitude]`

Internally, document coordinate order clearly. Avoid mixing
`(latitude, longitude)` tuples with GeoJSON `[longitude, latitude]`
arrays.

### 6.3 Public demo server limitation

The public OSRM demo server is suitable for a low-volume assessment and
a controlled Loom demonstration, but it is not a production SLA-backed
service.

-   It can be rate-limited or unavailable.
-   It has no uptime guarantee.
-   Its usage policy must be followed.
-   Do not use it for load testing or high-volume traffic.
-   Do not assume its data is perfectly current.
-   Do not make the app depend on unlimited request capacity.

Keep the OSRM base URL configurable through an environment variable, for
example:

`OSRM_BASE_URL=https://router.project-osrm.org`

This makes a future switch to a self-hosted OSRM instance possible
without rewriting the routing service.

### 6.4 HTTP reliability

The routing adapter must:

-   Use a finite connection timeout and total request timeout.
-   Handle connection errors, timeouts, non-2xx responses, invalid JSON,
    and OSRM error codes.
-   Validate that a route was actually returned.
-   Validate geometry and distance fields before passing them
    downstream.
-   Avoid unbounded retries.
-   Use at most one controlled retry for transient failures if
    justified.
-   Return a clear internal exception that the API layer can translate
    into a safe HTTP response.
-   Never expose stack traces, API keys, or internal provider details to
    clients.

Do not retry validation errors or invalid coordinates.

### 6.5 External call budget

Preferred request budget:

  ---------------------------------------------------------------------
  Operation                                              External calls
  ----------------------------- ---------------------------------------
  Start/destination supplied as                       0 geocoding calls
  coordinates                   

  Start/destination supplied as      Up to 2 geocoding calls, if needed
  addresses                     

  OSRM route                                                          1

  Fuel station lookup                                  0 external calls

  Fuel optimization                                    0 external calls
  ---------------------------------------------------------------------

The target is one routing call and no external station lookups. If both
addresses need geocoding, the total can be three external calls, within
the assessment's stated acceptable range.

Never call a geocoder for individual fuel stations during a user API
request.

------------------------------------------------------------------------

## 7. Route geometry and fuel station matching

This is a core part of the assignment.

The route response is a LineString containing many coordinates. The
station dataset contains point coordinates after enrichment.

The goal is to find stations that are sufficiently close to the route
and determine their approximate position along it.

### 7.1 Geometry processing

Use Shapely to:

1.  Construct a route LineString from OSRM GeoJSON coordinates.
2.  Construct station Points from persisted longitude/latitude.
3.  Find stations within a configurable corridor around the route.
4.  Project each candidate station onto the route to obtain its
    along-route position.
5.  Sort candidates by their projected distance from the start.
6.  Calculate the station's lateral distance from the route.

### 7.2 Coordinate reference systems and units

Do not perform accurate mile/kilometer distance calculations directly on
longitude/latitude degrees.

Longitude and latitude are angular coordinates, not planar distance
units.

For an MVP, use a suitable projected coordinate reference system for the
relevant US route or use a geodesic calculation library for distance
measurements. A route can cross multiple regions, so do not assume one
local projection is universally accurate across the entire United
States.

The agent must explain and test the selected approach before
implementing it.

A practical option is to use a local projected CRS suitable for the
route's geography, or use a geodesic library for point-to-point
distances and a carefully documented route-projection method. If using a
projection, transform both route and station points consistently.

### 7.3 Candidate corridor

Introduce a configurable maximum lateral distance from the route. Start
with a conservative value such as 5 km for candidate discovery, but do
not treat this as a final business rule without reviewing sample routes
and station coverage.

The corridor is a candidate-search filter, not proof that the station is
reachable with a small detour.

### 7.4 Detour limitation

The route geometry does not tell us the exact driving distance from the
highway to a fuel station.

For the MVP:

-   Calculate the station's lateral distance from the route.
-   Use a clearly documented approximation for detour distance, such as
    twice the lateral distance, only as an estimate.
-   Add the estimated detour to the leg distance when checking range and
    estimating fuel.
-   Return or document that the detour is approximate.

Do not claim that the detour estimate is an actual road-network
distance.

A later improvement can use OSRM route requests with station waypoints
or another routing strategy to calculate actual detour distances. This
must be balanced against the assessment's external-call budget.

### 7.5 Route position

Use the route's projected along-line distance to determine each
station's order along the route.

A station can be close to a route in straight-line distance but lie
behind the vehicle or on a road that is inconvenient to access. The
MVP's route projection is an approximation. Filter stations to the
forward route direction and avoid duplicate candidates.

### 7.6 Distance units

Normalize all internal distance values to **miles** or use meters
internally with explicit conversion functions. Do not mix units.

Useful conversions:

-   1 mile = 1,609.344 meters
-   1 gallon = fuel consumed by 10 miles under the supplied efficiency
    assumption
-   Fuel required = driving miles / 10

Use named conversion constants and test them.

------------------------------------------------------------------------

## 8. Fuel-cost optimization model

This is the central business logic of the assignment. **The objective is
minimum fuel expenditure, not minimum distance.** Do not implement a
distance-shortest-path objective for fuel selection.

The route is obtained from OSRM first. The optimizer then considers fuel
stations along that route and chooses a feasible sequence of purchases
that minimizes the money spent on fuel, using the CSV's `Retail Price`
values.

### 8.1 Optimization objective and constraints

The primary objective is:

``` text
MINIMIZE:
    total_fuel_cost =
        sum(purchase_quantity_at_station * station_retail_price)
```

Subject to:

-   The vehicle can reach every selected station with its current fuel.
-   No travel leg exceeds the maximum available range of 500 miles.
-   Tank capacity does not exceed 50 gallons.
-   Fuel level never becomes negative.
-   Fuel purchases are non-negative and cannot exceed tank capacity.
-   Stations are visited in forward travel order along the selected OSRM
    route.
-   Station access/detour distance is included in fuel consumption and
    range feasibility.
-   The destination must be reachable.

**Distance is not the quantity being minimized.** Distance is used only
to: - Determine station order along the route. - Calculate fuel
consumption (`miles / 10 MPG`). - Enforce the maximum range and tank
capacity. - Estimate station access/detour mileage. - Report the route
distance.

A route or stop sequence that is longer can still be the correct answer
if it costs less in fuel and remains feasible under the constraints.

### 8.2 Distinguish road routing from fuel-cost optimization

There are two separate decisions:

1.  **Road route selection:** OSRM returns a driving route between the
    requested endpoints. For the MVP, use the normal OSRM driving route.
    Do not claim that OSRM's route is globally cheapest in fuel.
2.  **Fuel-stop selection:** On that returned route, the application's
    own optimizer selects stations and fuel purchases to minimize fuel
    cost using the supplied prices.

The assessment specifically asks for economical fuel locations along a
route. Therefore, the core deliverable is the second decision.

Do not let the use of Dijkstra, a graph, or any other algorithm
accidentally turn the business objective into shortest distance. If a
graph algorithm is used, its edge/action weights must represent **money
spent on fuel**, not miles.

### 8.3 Fuel-state model --- preferred correctness model

The most faithful model is a constrained fuel-state optimization
problem.

A state should contain at least: - Current position (origin or a
candidate fuel station). - Remaining fuel in the tank. - Accumulated
fuel purchase cost.

At each fuel station, the optimizer may choose a purchase quantity. It
then travels to a later station or the destination if the current fuel
is sufficient.

For a travel leg:

``` text
leg_fuel_required_gallons = leg_distance_miles / 10
fuel_remaining_after_leg = fuel_before_leg - leg_fuel_required_gallons
```

At a station:

``` text
purchase_cost = gallons_purchased * station_retail_price
fuel_after_purchase = fuel_before_purchase + gallons_purchased
```

The transition is valid only if: - `gallons_purchased >= 0` -
`fuel_after_purchase <= 50` - `fuel_after_purchase` is sufficient for
the next leg - the resulting route leg does not exceed the maximum
possible range

The optimizer minimizes the sum of purchase costs across all stations.

This model allows the algorithm to buy extra fuel at a cheap station to
avoid buying as much at a more expensive station later. It also allows
partial refueling where that is cheaper. This is important: simply
selecting the cheapest reachable station at every step is not guaranteed
to minimize the total journey cost.

### 8.4 Practical MVP algorithm and discretization

Fuel quantity is continuous in the real world. To make the state space
tractable, discretize fuel quantities using an agreed increment, for
example 0.5 gallons.

With a 50-gallon tank and 0.5-gallon increments, there are 101 possible
fuel levels (including zero) per station position.

A possible implementation is dynamic programming or shortest path over
states:

`(station_index, remaining_fuel_units)`

Each transition represents: 1. Arriving at a station with some remaining
fuel. 2. Choosing a purchase amount in the allowed increments. 3. Paying
`purchase_gallons * station_price`. 4. Traveling to a later candidate
station or the destination if fuel permits.

Use a priority queue / Dijkstra over the expanded state graph if all
monetary transition costs are non-negative, or use dynamic programming
if the graph ordering and transitions are structured accordingly.

Important: - The algorithm's priority/cost is cumulative fuel money,
never distance. - Do not assume buying a full tank at every stop is
optimal. - Do not assume buying only enough for the next leg is globally
optimal. - The algorithm must consider the benefit of buying more at a
cheaper station when capacity and range allow. - The discretization
increment introduces approximation error. Document it and make it
configurable. - Before implementing this model, the agent must explain
the expected state-space size and runtime and get user approval for the
chosen fuel increment.

If time is critically limited, the agent may propose a simpler
restricted model, but it must explain exactly what optimality it loses
and obtain explicit approval. It must not label a greedy or restricted
solution as globally optimal.

### 8.5 Initial fuel and cost accounting must be resolved

The assessment does not specify the initial tank level or the cost basis
for fuel already in the tank. This is not a minor implementation detail:
it changes the reported total.

During Phase 0, ask the user to approve the accounting model before
implementing the optimizer.

Recommended transparent default: - Assume the vehicle starts with a full
50-gallon tank. - Treat that starting fuel as already purchased, with
unknown historical cost. - Report fuel purchased during the journey
separately from fuel consumed over the whole journey. - Report
`fuel_cost_during_trip` as the actual modeled purchase expenditure at
stops. - Do not pretend that `fuel_cost_during_trip` includes the
unknown cost of the starting tank. - If the assessment expects a single
total fuel-cost number, propose an explicit convention for pricing the
starting fuel (for example, an origin-area station price) and get
approval before using it.

Alternative: - Model an initial fuel purchase at a station near the
origin and include it in total cash expenditure. This requires an
explicit starting purchase quantity and an origin-area station
candidate.

Whichever convention is approved must be stated in the response, README,
and Loom demonstration.

### 8.6 Candidate station graph and route order

After geospatial matching: - Include the origin, candidate fuel
stations, and destination as route positions. - Sort stations by
along-route position. - Only allow forward travel transitions. - Allow a
transition only if the current fuel state can cover its
route-plus-detour distance. - Use the station's own retail price for
fuel purchased at that station. - Do not assign a station's price to
fuel bought at a different station. - Keep station identity and source
ID in the reconstructed optimal plan.

The candidate set may be filtered to stations within the route corridor,
but the filter must not exclude feasible low-price stations without a
documented reason.

### 8.7 Cost calculation and precision

Use `Decimal` for retail prices and monetary calculations.

For each purchase:

``` text
purchase_cost = purchase_gallons * retail_price_per_gallon
```

The total purchase cost is the sum of all modeled purchases, including
the initial purchase only if the approved accounting convention includes
it.

Keep sufficient precision during optimization. Round displayed stop
costs and totals to two decimal places at the API boundary. Do not use
binary floating-point values as the source of truth for money.

Return both: - Fuel quantity purchased at each station. - Fuel cost at
each station.

Do not infer cost solely from total route distance multiplied by an
arbitrary average price. The purpose of the assignment is to use the
individual station prices to choose cost-effective refueling locations.

### 8.8 Required optimization tests

At minimum, test: - A route that can be completed using the initial
fuel. - A route requiring one refueling stop. - A route requiring
multiple stops. - A longer leg to a cheaper station that is feasible and
reduces total fuel cost. - A cheap station that cannot be reached with
available fuel. - A case where buying extra fuel at a cheaper station
avoids a more expensive station. - A case where buying only enough for
the next leg is more expensive than buying extra. - A case where the
cheapest station is not part of the optimal feasible sequence. - A case
where the shortest stop-to-stop distance is not the lowest-cost
choice. - A case where the cost-minimizing sequence is different from
the sequence that would be chosen by a distance-only heuristic. - No
feasible station sequence. - Duplicate stations at nearly identical
route positions. - A station just inside and just outside the range
boundary. - A destination reachable from the final selected station. -
Detours that make an otherwise feasible leg infeasible. - Decimal
precision and rounding. - The approved initial-fuel accounting
convention.

Every optimizer test should assert **total fuel cost**, not merely total
distance or number of stops.

### 8.9 Later improvement: continuous fuel quantities

The discretized fuel-state model is an approximation. A later
improvement, if time permits, is to use a continuous or more finely
discretized optimization formulation, potentially with dominance pruning
and a more efficient shortest-path/state-space algorithm.

Do not sacrifice correctness of the fuel-cost objective for an overly
simplistic greedy implementation.

## 9. Database model

Use Django models and migrations. Keep the initial schema small.

### FuelStation

Suggested fields:

  Field                  Type / purpose
  ---------------------- -------------------------------------------
  `source_station_id`    Unique source ID from `OPIS Truckstop ID`
  `name`                 Station name
  `address`              Source address
  `city`                 City
  `state`                Two-character state abbreviation
  `rack_id`              Source rack ID
  `retail_price`         Decimal price per gallon
  `latitude`             Nullable decimal coordinate
  `longitude`            Nullable decimal coordinate
  `geocoding_status`     Pending, successful, failed, needs review
  `geocoding_provider`   Provider identifier
  `geocoded_at`          Nullable timestamp
  `created_at`           Timestamp
  `updated_at`           Timestamp

Constraints and indexes:

-   Unique constraint on `source_station_id`.
-   Index on state and city if useful.
-   Validate latitude between -90 and 90.
-   Validate longitude between -180 and 180.
-   Validate retail price is positive.
-   Do not make coordinates non-null until the import/enrichment
    workflow supports incomplete records.

SQLite is acceptable for the assessment MVP. Use PostGIS only if
approved and justified by measured query needs.

### Import metadata

Optionally maintain a small import-run model or structured import report
with: - File name. - Start/end timestamps. - Total rows. -
Created/updated/skipped/invalid counts. - Geocoding success/failure
counts.

Do not build a complex data pipeline framework for this assignment.

------------------------------------------------------------------------

## 10. API design

Implement one primary endpoint first.

Suggested endpoint:

`POST /api/v1/routes/optimize/`

### 10.1 Request format

Support address input and coordinate input. Do not require both for the
same endpoint if a clear validation rule can distinguish them.

Example using addresses:

``` json
{
  "start": {
    "address": "New York, NY",
    "country": "US"
  },
  "destination": {
    "address": "Chicago, IL",
    "country": "US"
  }
}
```

Example using coordinates:

``` json
{
  "start": {
    "latitude": 40.7128,
    "longitude": -74.0060
  },
  "destination": {
    "latitude": 41.8781,
    "longitude": -87.6298
  }
}
```

Coordinates must be validated. Address inputs must be resolved to US
locations. Do not assume a location is in the USA just because the
client labels it as US; validate geocoder country metadata when
available.

The user may approve a simpler request contract if the chosen geocoder
makes a different format more appropriate.

### 10.2 Response format

Return a stable, documented response shape. Example structure:

``` json
{
  "route": {
    "distance_miles": 790.4,
    "duration_seconds": 42000,
    "geometry": {
      "type": "LineString",
      "coordinates": []
    }
  },
  "vehicle": {
    "max_range_miles": 500,
    "fuel_efficiency_mpg": 10,
    "tank_capacity_gallons": 50,
    "initial_tank": "full"
  },
  "fuel_stops": [
    {
      "station_id": 123,
      "name": "Example Fuel Stop",
      "address": "Example address",
      "city": "Example City",
      "state": "TX",
      "location": {
        "latitude": 31.0,
        "longitude": -97.0
      },
      "price_per_gallon": "3.10",
      "distance_from_start_miles": 220.0,
      "leg_distance_miles": 220.0,
      "estimated_detour_miles": 1.2,
      "fuel_to_purchase_gallons": 22.12,
      "estimated_cost": "68.57"
    }
  ],
  "fuel_cost_during_trip": "68.57",
  "currency": "USD",
  "optimization": {
    "objective": "minimize_fuel_purchase_cost",
    "status": "optimal_within_approved_model",
    "fuel_quantity_increment_gallons": 0.5,
    "assumptions": [
      "Vehicle starts with a full tank; starting fuel cost is accounted for according to the approved convention",
      "Fuel purchases are optimized using each selected station retail price",
      "Station detours are estimated"
    ]
  }
}
```

The example is illustrative only. Do not hardcode these values.

The actual response must: - Return the complete route geometry as
GeoJSON. - Return route distance in miles. - Return selected fuel stops
in travel order. - Include each stop's station identity and location. -
Include fuel price, estimated gallons purchased, and stop cost. -
Include total estimated fuel cost. - State the currency. - Make the
optimization assumptions explicit. - Distinguish exact route distance
from approximate detour distance.

If the destination is reachable without stopping, return an empty
`fuel_stops` array. Do not automatically report that the journey's total
fuel cost is zero. Calculate fuel consumed and apply the initial-fuel
accounting convention approved by the user. If the starting tank cost is
excluded, label the result as fuel purchased during the trip rather than
total journey fuel cost.

### 10.3 Error responses

Use consistent JSON errors and appropriate HTTP status codes.

Handle at least:

-   Invalid JSON / malformed request.
-   Missing start or destination.
-   Invalid coordinate ranges.
-   Location outside the USA.
-   Geocoding failure or ambiguous result.
-   OSRM timeout or unavailable service.
-   OSRM route not found.
-   Invalid route geometry.
-   No feasible fuel-stop sequence.
-   Fuel dataset not imported.
-   No geocoded fuel stations available.
-   Unexpected internal error.

Do not return HTTP 200 for failed route or optimization operations.

Do not expose stack traces or secrets in API responses.

### 10.4 API performance

-   Keep all station data local.
-   Avoid N+1 database queries.
-   Avoid per-station HTTP requests.
-   Restrict geometry processing to route-corridor candidates.
-   Optimize cumulative fuel-purchase dollars; do not optimize route
    miles or use a distance-only station-selection heuristic.
-   Cache geocoding results.
-   Consider route-response caching only after correctness is
    established.
-   Use finite external request timeouts.
-   Measure endpoint latency and report it honestly.
-   Do not claim performance improvements without measurements.

------------------------------------------------------------------------

## 11. Suggested project structure

Use a clear Django app layout. Adapt to the existing repository rather
than forcing this structure if a project already exists.

``` text
fuel-route-optimizer/
├── config/
│   ├── settings.py
│   ├── urls.py
│   ├── asgi.py
│   └── wsgi.py
│
├── apps/
│   ├── routing/
│   │   ├── __init__.py
│   │   ├── urls.py
│   │   ├── views.py
│   │   ├── serializers.py
│   │   ├── services.py
│   │   ├── providers/
│   │   │   └── osrm.py
│   │   └── exceptions.py
│   │
│   ├── fuel/
│   │   ├── models.py
│   │   ├── admin.py
│   │   ├── services.py
│   │   ├── optimizer.py
│   │   ├── geospatial.py
│   │   ├── importer.py
│   │   ├── management/
│   │   │   └── commands/
│   │   │       └── import_fuel_stations.py
│   │   └── tests/
│   │       ├── test_models.py
│   │       ├── test_importer.py
│   │       ├── test_geospatial.py
│   │       └── test_optimizer.py
│   │
│   └── locations/
│       ├── services.py
│       ├── providers/
│       │   └── base.py
│       └── exceptions.py
│
├── data/
│   └── fuel-prices-for-be-assessment.csv
│
├── tests/
│   └── test_route_api.py
│
├── .env.example
├── .gitignore
├── manage.py
├── pyproject.toml
├── uv.lock
└── README.md
```

Do not create empty abstraction layers just to match this tree. Add
files when there is actual responsibility to put in them.

------------------------------------------------------------------------

## 12. Environment configuration and commands

Use `uv` for dependency management.

The agent should propose and obtain approval before running
initialization commands if the repository is not already initialized.

Illustrative setup:

``` bash
uv init --app
uv python pin 3.13

uv add "django==6.1.4" "djangorestframework==3.18.3" httpx shapely python-dotenv

uv add --dev pytest pytest-django ruff

uv run django-admin startproject config .
```

These versions are the versions listed at the time this brief was
prepared. Verify compatibility and current stable releases before
installing. Pandas is optional; prefer Python's standard CSV module
unless Pandas materially simplifies the import.

Example `.env.example`:

``` dotenv
DEBUG=True
SECRET_KEY=replace-me-for-local-development
ALLOWED_HOSTS=localhost,127.0.0.1

OSRM_BASE_URL=https://router.project-osrm.org
OSRM_TIMEOUT_SECONDS=10

# Configure only after the geocoding provider is selected.
GEOCODING_PROVIDER=
GEOCODING_BASE_URL=
GEOCODING_API_KEY=

DATABASE_URL=
```

Never commit a real `.env` file. Add `.env` to `.gitignore`.

The agent must not invent an API key or assume an external provider's
key is optional.

------------------------------------------------------------------------

## 13. Testing strategy

Testing is a required deliverable, not a final optional cleanup task.

### 13.1 Unit tests

Test independently:

-   CSV validation and parsing.
-   Idempotent station import.
-   Coordinate validation.
-   Route coordinate-order conversion.
-   Route projection and station ordering.
-   Candidate corridor filtering.
-   Detour estimation.
-   Unit conversion.
-   Fuel purchase calculations.
-   DAG optimization.
-   Currency precision and rounding.

### 13.2 Integration tests

Test:

-   OSRM adapter using mocked HTTP responses.
-   Geocoder adapter using mocked responses.
-   Django endpoint using mocked provider services.
-   Database-backed station lookup.
-   End-to-end optimization with a deterministic fixture.

Do not make the normal test suite depend on a live public OSRM or
geocoding server. Live smoke tests may be provided as a separate
optional command.

### 13.3 Test fixtures

Create a small synthetic set of stations with known: - Route
positions. - Prices. - Coordinates. - Feasible and infeasible gaps.

Do not use the full CSV as the only test fixture. Small deterministic
fixtures make algorithm correctness easier to verify.

### 13.4 Test quality expectations

-   Test boundary conditions, not only happy paths.
-   Assert the selected stop sequence, gallons, and costs.
-   Assert that every leg is within the allowed range.
-   Assert that the final destination is reachable.
-   Assert that no selected stop is duplicated.
-   Assert that the computed cost matches the model.
-   Test API error status codes and response structure.

------------------------------------------------------------------------

## 14. Implementation plan --- phases and approval gates

Follow these phases in order. At the beginning of each phase, present
the plan and wait for approval. Do not skip ahead.

### Phase 0 --- Repository reconnaissance and decisions

**Goal:** Understand the current repository before touching it.

Tasks:
1. Inspect files, Git status, existing Python version, and project structure.
2. Confirm the CSV is present and inspect its header and representative rows.
3. Confirm the dataset has no latitude/longitude columns.
4. Check current stable Django and DRF compatibility.
5. Present the proposed dependency list and geocoding-provider options.
6. Explicitly confirm that fuel cost, not distance, is the optimization objective.
7. Present the initial-fuel accounting options and ask the user to approve one.
8. Present the fuel-state optimization approach and proposed fuel discretization, including expected state-space size and runtime.
9. Present any remaining unresolved assumptions.

Deliverable: - A concise repository assessment. - A proposed
phase-by-phase implementation plan. - A list of decisions requiring
approval.

**Approval required before Phase 1.**

### Phase 1 --- Project foundation

**Goal:** Create a minimal, working Django REST backend.

Tasks: 1. Initialize or adapt `uv`. 2. Pin a compatible Python version.
3. Install approved dependencies. 4. Create/adapt Django project and app
structure. 5. Configure environment variables and `.gitignore`. 6. Add a
health-check endpoint. 7. Add Ruff and basic test configuration. 8. Run
migrations and verify the development server.

Deliverable: - Django server starts. - Health endpoint works. - Lockfile
exists. - Basic tests and linting run.

**Approval required before Phase 2.**

### Phase 2 --- Fuel CSV import and data model

**Goal:** Persist the supplied station records reliably.

Tasks: 1. Design and review the `FuelStation` model. 2. Create and
review migrations. 3. Implement CSV validation. 4. Implement an
idempotent import management command. 5. Add import summary/reporting.
6. Test invalid rows, duplicates, and repeated imports. 7. Verify record
counts against the source.

Deliverable: - Station records are stored locally. - Import is
repeatable. - Data-quality issues are reported.

**Approval required before Phase 3.**

### Phase 3 --- Geocoding and coordinate enrichment

**Goal:** Add usable coordinates to station records.

Tasks: 1. Research a geocoding provider appropriate for US station
addresses and highway exits. 2. Check its terms, rate limits, free
quota, and bulk-use restrictions. 3. Present the provider recommendation
and cost/usage implications. 4. Wait for approval. 5. Implement a
provider adapter. 6. Implement rate-limited, resumable enrichment. 7.
Persist successful coordinates and geocoding status. 8. Record failures
and ambiguous matches for review. 9. Test with a small approved batch
before processing the full dataset.

Deliverable: - A repeatable coordinate-enrichment workflow. - No
geocoding on normal API requests. - A report of successful, failed, and
review-needed stations.

**Approval required before Phase 4.**

### Phase 4 --- OSRM routing integration

**Goal:** Retrieve a driving route with one routing call.

Tasks: 1. Implement an OSRM provider adapter using HTTPX. 2. Support
coordinate-based route requests first. 3. Request full GeoJSON geometry.
4. Normalize route distance and duration. 5. Validate provider
responses. 6. Add timeout and error handling. 7. Add mocked tests. 8.
Perform one controlled live smoke test if the user approves.

Deliverable: - A tested service returning normalized route geometry,
distance, and duration. - No fuel logic inside the OSRM adapter.

**Approval required before Phase 5.**

### Phase 5 --- Geospatial station matching

**Goal:** Find and order candidate stations along the route.

Tasks: 1. Select and document a distance-measurement strategy. 2.
Construct route geometry. 3. Filter stations within the configured route
corridor. 4. Project stations onto the route. 5. Calculate along-route
position and lateral distance. 6. Estimate station detour distance under
the approved MVP rule. 7. Sort and deduplicate candidates. 8. Add tests
for geometry and unit conversion.

Deliverable: - A pure service that accepts route geometry and stations
and returns ordered route candidates. - Explicit documentation of
approximation and units.

**Approval required before Phase 6.**

### Phase 6 --- Fuel-cost optimization engine

**Goal:** Implement an optimizer whose objective is minimum total fuel-purchase cost, not minimum distance.

Tasks:
1. Implement the user-approved initial-fuel and cost-accounting convention.
2. Implement the approved fuel-state model, including remaining fuel and tank capacity.
3. Implement the approved fuel purchase increment (for example, 0.5 gallons) or another explicitly approved approach.
4. Generate only feasible forward transitions along the route.
5. Calculate every purchase cost using the retail price at the station where that fuel is purchased.
6. Implement shortest path / dynamic programming over fuel states with cumulative dollar cost as the objective.
7. Allow the optimizer to consider buying extra fuel at a cheaper station to avoid more expensive stations later.
8. Reconstruct the minimum-cost feasible station and purchase sequence.
9. Calculate gallons purchased and cost per station, total fuel purchased, fuel consumed, and the approved total-cost measure.
10. Add tests proving that the cost-minimizing answer can differ from a distance-only or greedy answer.
11. Profile the optimizer on realistic candidate counts and document runtime.
12. Review the model and results with the user.

Deliverable:
- A pure Python fuel-cost optimizer with deterministic tests.
- Evidence that cumulative fuel cost, not distance, is minimized within the approved model.
- A documented accounting convention and clear infeasibility result.

**Approval required before Phase 7.**

### Phase 7 --- API integration

**Goal:** Expose the complete workflow through Django REST Framework.

Tasks: 1. Define and approve the request schema. 2. Implement address
and/or coordinate validation. 3. Integrate location resolution. 4.
Integrate OSRM routing. 5. Integrate station candidate search. 6.
Integrate fuel optimization. 7. Define and implement the response
schema. 8. Add consistent error responses. 9. Add API integration tests.
10. Verify the external call budget.

Deliverable: - Working `POST /api/v1/routes/optimize/` endpoint. -
Documented request and response examples. - Correct HTTP status codes.

**Approval required before Phase 8.**

### Phase 8 --- Quality, performance, and documentation

**Goal:** Make the implementation ready for review.

Tasks: 1. Run the complete test suite. 2. Run Ruff checks. 3. Inspect
error handling and logging. 4. Measure representative request latency.
5. Verify no per-station external API calls occur. 6. Verify the dataset
import and enrichment process from a clean setup. 7. Write the README.
8. Add environment setup and run instructions. 9. Add Postman collection
or equivalent request examples. 10. Review limitations and known issues.

Deliverable: - Reproducible local setup. - Passing tests. - README and
API usage examples. - Honest performance notes.

**Approval required before Phase 9.**

### Phase 9 --- Submission preparation

**Goal:** Prepare the GitHub and Loom deliverables.

Tasks: 1. Review the repository for secrets and unwanted files. 2.
Review Git status and diff. 3. Ask before committing or pushing. 4. Ask
before creating or publishing a GitHub repository. 5. Prepare a
five-minute Loom outline. 6. Verify the API can be demonstrated
reliably. 7. Provide a final submission checklist.

Suggested Loom outline: - 0:00--0:40 --- Explain the problem and
architecture. - 0:40--1:30 --- Show the request in Postman. - 1:30--2:30
--- Show route geometry and selected fuel stops. - 2:30--3:30 ---
Explain the optimization algorithm. - 3:30--4:30 --- Show tests and
project structure. - 4:30--5:00 --- Mention assumptions and limitations.

Deliverable: - GitHub repository URL. - Loom URL. - Final README. -
Final verification report.

------------------------------------------------------------------------

## 15. Limitations and later improvements

Do not let optional improvements delay the assessment MVP. Record them
clearly and only implement them if time permits or the user approves.

### 15.1 Partial refueling optimization --- high-value later improvement

**MVP limitation:** The initial model assumes full-tank refills at
selected stops. It may miss a cheaper strategy that buys only enough
fuel to reach a cheaper station.

**Later improvement:** Implement a fuel-state shortest-path or
dynamic-programming model with discretized fuel quantities.

### 15.2 Approximate station detours

**MVP limitation:** Distance from the station to the route is not the
same as actual road-driving detour distance.

**Later improvement:** Calculate actual road distance to and from
selected stations using OSRM or a self-hosted routing engine. Carefully
manage additional calls and route waypoint limits.

### 15.3 Geocoding quality

**MVP limitation:** Highway exits and intersection descriptions may
geocode inaccurately. Some stations may remain unresolved.

**Later improvement:** Add confidence thresholds, manual review tools,
alternative geocoders, and better address normalization.

### 15.4 Public OSRM dependency

**MVP limitation:** The public demo server has no production SLA and may
be rate-limited or unavailable.

**Later improvement:** Self-host OSRM using an appropriate OpenStreetMap
extract, or use another hosted routing provider if permitted by the
project requirements.

### 15.5 Spatial database

**MVP limitation:** Shapely and a small local database are sufficient
for this dataset, but spatial queries may become less efficient as data
grows.

**Later improvement:** PostgreSQL + PostGIS with spatial indexes.

### 15.6 Fuel price freshness

**MVP limitation:** The supplied CSV represents a snapshot. Prices may
become stale and do not necessarily reflect current pump prices.

**Later improvement:** Add data timestamps, scheduled refreshes, source
provenance, and a price freshness indicator. Do not imply live prices
unless a live source is integrated.

### 15.7 Fuel-stop cost optimization versus whole-route optimization

**MVP scope:** OSRM supplies one driving route. The application then minimizes fuel-purchase cost by choosing stations and purchase quantities along that route. This is the core requirement of the assessment. The optimizer must not minimize distance in place of fuel cost.

**Limitation:** The MVP does not compare multiple alternative road routes. It finds the lowest fuel cost within the selected OSRM route and approved fuel model, not necessarily the globally cheapest journey across every possible road route in the USA.

**Later improvement:** Request a small number of alternative road routes, run the fuel-cost optimizer on each, and compare their total fuel costs (and optionally time/tolls). Do this only after the single-route fuel-cost optimizer is correct and while respecting the external API call budget.

### 15.8 Vehicle and real-world fuel assumptions

**MVP limitation:** Fuel efficiency is fixed at 10 MPG. Real-world
efficiency changes with speed, load, terrain, weather, and vehicle
condition. The model also assumes a full initial tank.

**Later improvement:** Allow configurable vehicle efficiency, initial
fuel level, tank capacity, fuel type, and vehicle-specific consumption
estimates.

### 15.9 Station access and availability

**MVP limitation:** A station in the dataset may be closed, inaccessible
from the route direction, unsuitable for the vehicle, or have an
outdated price.

**Later improvement:** Integrate opening hours, access restrictions,
station amenities, fuel type, and live availability where reliable data
exists.

### 15.10 Production hardening

**MVP limitation:** The assessment does not require a production-scale
service.

**Later improvement:** Add rate limiting, observability, structured
metrics, distributed caching, background jobs, deployment automation,
and stronger operational controls only when justified.

------------------------------------------------------------------------

## 16. Explicit non-goals for the initial assessment

Unless the user approves a change, do not build:

-   A frontend or interactive map UI.
-   User registration or authentication.
-   A mobile application.
-   A custom road-routing engine.
-   A custom map tile server.
-   Real-time traffic prediction.
-   Global multi-route fuel-cost optimization in the MVP (the MVP optimizes fuel stops along the OSRM-selected route).
-   Global multi-route fuel-cost optimization in the MVP (the MVP
    optimizes fuel stops along the OSRM-selected route).
-   Live fuel-price scraping.
-   A distributed microservice architecture.
-   Celery, Redis, Kafka, or background workers for the normal API flow.
-   Kubernetes or complex cloud infrastructure.
-   A payment system.
-   A production-grade multi-vehicle fleet management platform.

The backend should return route geometry in GeoJSON so a separate
frontend can render it later if needed.

------------------------------------------------------------------------

## 17. Acceptance criteria

The assessment MVP is ready when all of the following are true:

### Functionality

-   [ ] Accepts valid US start and destination locations.
-   [ ] Rejects invalid coordinates and unsupported locations.
-   [ ] Retrieves a driving route through OSRM.
-   [ ] Returns route geometry in GeoJSON.
-   [ ] Returns route distance in miles.
-   [ ] Loads the supplied CSV into persistent station records.
-   [ ] Uses persisted station coordinates; does not geocode stations
    per request.
-   [ ] Finds candidate stations near the route.
-   [ ] Orders candidates along the route.
-   [ ] Minimizes fuel-purchase cost using the individual station retail prices, within the approved optimization model.
-   [ ] Does not use route distance as the optimization objective.
-   [ ] Can prefer a longer feasible leg or a different stop sequence when it reduces total fuel cost.
-   [ ] Considers buying extra fuel at a cheaper station when the approved fuel-state model permits it.
-   [ ] Respects the 500-mile maximum range and 50-gallon tank capacity, including the approved detour estimate.
-   [ ] Uses the approved initial-fuel accounting convention and labels the returned cost measure accurately.
-   [ ] Uses 10 MPG.
-   [ ] Returns gallons purchased and cost per selected stop.
-   [ ] Returns total estimated fuel expenditure.
-   [ ] Handles cases where no feasible stop sequence exists.
-   [ ] Clearly states the initial-full-tank and detour assumptions.

### Engineering quality

-   [ ] Django and DRF versions are compatible and pinned.
-   [ ] `uv.lock` is committed.
-   [ ] Secrets are not committed.
-   [ ] Business logic is separated from API and provider code.
-   [ ] Optimization logic is independently unit tested.
-   [ ] External APIs are mocked in the normal automated test suite.
-   [ ] Error responses are consistent.
-   [ ] No per-station external API calls occur during a normal request.
-   [ ] Ruff and tests pass.
-   [ ] README contains setup, import, enrichment, run, test, and API
    instructions.

### Submission

-   [ ] GitHub repository is ready and reviewed.
-   [ ] Postman demonstration works.
-   [ ] Loom video is no longer than five minutes.
-   [ ] Known limitations are documented honestly.

------------------------------------------------------------------------

## 18. Final instruction to the agent

Start with **Phase 0 only**.

Do not create files, install packages, run migrations, or modify the
repository until you have inspected the existing repository and
presented the Phase 0 findings and proposed actions.

After presenting Phase 0, ask the user for approval.

Implement only one approved phase at a time. At each phase boundary,
show the work completed, tests run, outstanding issues, and the next
proposed phase. Ask for explicit approval before continuing.

Prioritize correctness, clear architecture, testability, and a credible
demonstration over unnecessary complexity. The fuel-cost objective is
non-negotiable: minimize the money spent on fuel using station prices;
use distance only for fuel consumption, range feasibility, route ordering,
and detour estimation. Never substitute shortest distance for lowest fuel
cost. Resolve the initial-fuel accounting convention with the user before
claiming to calculate total trip fuel expenditure. The goal is a high-quality,
understandable backend that satisfies the assessment within the
available time --- not an overengineered production platform.
