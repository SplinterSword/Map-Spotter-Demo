# Data sources

## `us_city_centroids.csv`

City-level centroid coordinates used for offline station enrichment.

- Source: [GeoNames `cities500`](https://download.geonames.org/export/dump/cities500.zip), populated places with population ≥ 500.
- License: **Creative Commons Attribution 4.0 (CC BY 4.0)**. Data © GeoNames — https://www.geonames.org/.
- Derived by `scripts/build_city_centroids.py`, filtering `country code = US`, keeping the most populous entry per normalized `(city, state)` pair.
- Coordinates are **city centroids**, not individual station locations. Every coordinate derived from this file is marked `needs_review` with match type `city_centroid`.

No external geocoding calls are made at runtime or during a normal API request.
