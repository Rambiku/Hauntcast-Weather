# Implementation Plan: M2 · Ubicación (Location Services)

## Overview

Implement the two location endpoints (`/resolve` and `/search`) plus their
supporting modules: an in-process cache, an HTTP client layer for Nominatim
and Open-Meteo Geocoding, repository extensions for `locations` and `countries`,
updated views, updated URL routing, and a full test suite (property-based with
Hypothesis + unit tests with mocks).

All code lives inside the existing `apps/locations/` app. No new Django app,
no Django ORM, no live HTTP calls in tests.

## Tasks

- [x] 1. Create `apps/locations/cache.py` — in-memory cache and coordinate helpers
  - Write `LocationCache` class with `get`, `set`, and `_is_expired` using `time.monotonic()` and `TTL_SECONDS = 900`
  - Write `round_coords(lat, lon)` that rounds both values to the nearest 0.05° using `factor = 20.0`
  - Write `normalize_query(q)` that returns `q.strip().lower()`
  - Export module-level singleton `location_cache = LocationCache()`
  - _Requirements: 1.5, 1.6, 2.4, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_

- [x] 2. Create `apps/locations/external.py` — HTTP client for Nominatim and Open-Meteo Geocoding
  - [x] 2.1 Implement `ExternalServiceError(Exception)` with `service: str` and `detail: str` attributes
    - _Requirements: 1.12, 1.13, 2.8_
  - [x] 2.2 Implement `reverse_geocode(lat, lon)` for Nominatim
    - Use `httpx.get` with `timeout=10.0` and `User-Agent: Hauntcast-Weather (github.com/Rambiku/Hauntcast-Weather)`
    - Enforce 1-second rate limit between calls via module-level `_last_nominatim_call: float`
    - Parse `address.country_code` (uppercased), `address.state/region/county` → `region`, `address.city/town/village/municipality` → `city`
    - Raise `ExternalServiceError("nominatim", ...)` on `httpx.TimeoutException`, `httpx.HTTPStatusError`, or body missing `address`/`country_code`
    - _Requirements: 1.9, 1.12, 1.13, 1.14, 5.1, 5.3, 5.5, 5.6_
  - [x] 2.3 Implement `search_cities(q)` for Open-Meteo Geocoding
    - Use `httpx.get` with `params={"name": q, "count": 5, "language": "es"}`, `timeout=10.0`, and `User-Agent` header
    - Map each result to `{name, region (admin1), country_code (uppercased), lat (latitude), lon (longitude)}`
    - Return `[]` when `data.get("results")` is empty or absent
    - Raise `ExternalServiceError("open_meteo_geocoding", ...)` on timeout or HTTP error
    - _Requirements: 2.5, 2.7, 2.8, 5.2, 5.4, 5.5, 5.6_

- [x] 3. Extend `apps/locations/repositories.py` — add M2 query methods
  - Keep existing `CountryRepository` and `LocationRepository` class definitions
  - Add `CountryRepository.find_by_iso_code(iso_code)` → queries `countries` table with `.eq("iso_code", iso_code).maybe_single()`, returns row dict or `None`
  - Add `LocationRepository.find_by_rounded_coords(lat, lon)` → queries `locations` joined with `countries(iso_code, name)` via `.select("*, countries(iso_code, name)")`, filters by exact `latitude` and `longitude`, returns single row or `None`
  - Add `LocationRepository.upsert_location(country_id, name, region, latitude, longitude)` → upserts with `on_conflict="country_id,name,region"`, returns first row of result or `None`
  - Do not swallow Supabase exceptions; let the caller handle them
  - _Requirements: 4.1, 4.2, 4.3, 4.4_

- [x] 4. Update `apps/locations/views.py` — add `ResolveView` and `SearchView`
  - Keep `SupabaseConnectionView` unchanged
  - Add module-level singletons `country_repo = CountryRepository()` and `location_repo = LocationRepository()`
  - Implement `ResolveView(APIView)` for `GET /api/v1/locations/resolve`:
    - Parse and validate `lat` and `lon` as floats; return 400 `{"error": "Missing or invalid parameter: lat/lon"}` on missing/non-float
    - Return 400 `{"error": "Coordinates out of range"}` when `lat` outside [−90, 90] or `lon` outside [−180, 180]
    - Call `round_coords` to get cache key `f"resolve:{r_lat}:{r_lon}"`
    - Return cached result if `location_cache.get(cache_key)` is not None
    - Try `location_repo.find_by_rounded_coords`; on exception log warning and continue; on hit store in cache and return 200
    - Call `reverse_geocode`; on `ExternalServiceError` return 503 `{"error": "Location service unavailable", "detail": exc.detail}`
    - Try `country_repo.find_by_iso_code` + `location_repo.upsert_location`; wrap in bare `except Exception` with `logger.warning` (non-critical)
    - Store result in cache and return 200 with `{lat, lon, country_code, region, city}`
    - Decorate with `@handle_supabase_unavailable`
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 1.10, 1.11, 1.12, 1.13, 1.15, 6.1, 6.2, 6.3, 6.4_
  - Implement `SearchView(APIView)` for `GET /api/v1/locations/search`:
    - Return 400 `{"error": "Missing required parameter: q"}` when `q` is absent
    - Return 400 `{"error": "Query too short: minimum 2 characters"}` when `q.strip()` has fewer than 2 characters
    - Call `normalize_query` to get cache key `f"search:{norm_q}"`
    - Return cached result if `location_cache.get(cache_key)` is not None
    - Call `search_cities(norm_q)`; on `ExternalServiceError` return 503 `{"error": "City search unavailable", "detail": exc.detail}`
    - Store `{"results": results}` in cache and return 200
    - Do NOT apply `@handle_supabase_unavailable` (SearchView does not access Supabase)
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 6.1, 6.2, 6.3_

- [x] 5. Update `apps/locations/urls.py` — register the two new routes
  - Import `ResolveView` and `SearchView` from `.views`
  - Add `path("resolve", ResolveView.as_view(), name="location-resolve")` (no trailing slash)
  - Add `path("search", SearchView.as_view(), name="location-search")` (no trailing slash)
  - Keep existing `path("test-connection/", ...)` entry
  - _Requirements: 1.1, 2.1_

- [x] 6. Checkpoint — verify wiring before writing tests
  - Run `python manage.py check` and confirm 0 errors
  - Ensure all tests pass, ask the user if questions arise.

- [x] 7. Create `tests/test_m2_properties.py` — Hypothesis property-based tests
  - [x]* 7.1 Write property test for `round_coords` within tolerance
    - **Property 1: `round_coords` produces values within 0.025° of input and that are multiples of 0.05°**
    - Use `st.floats(min_value=-90, max_value=90)` for lat and `st.floats(min_value=-180, max_value=180)` for lon
    - Assert `abs(r_lat - lat) <= 0.025` and `abs(r_lon - lon) <= 0.025`
    - Assert `abs((r_lat * 20) - round(r_lat * 20)) < 1e-9` (and same for lon)
    - Add comment `# Feature: m2-ubicacion, Property 1`
    - **Validates: Requirements 1.5, 3.5**
  - [x]* 7.2 Write property test for `round_coords` idempotence
    - **Property 2: applying `round_coords` twice gives the same result as once**
    - `round_coords(*round_coords(lat, lon)) == round_coords(lat, lon)`
    - Add comment `# Feature: m2-ubicacion, Property 2`
    - **Validates: Requirements 1.5, 3.5**
  - [x]* 7.3 Write property test for `normalize_query` idempotence
    - **Property 3: `normalize_query(normalize_query(q)) == normalize_query(q)` for all strings**
    - Use `st.text()`
    - Add comment `# Feature: m2-ubicacion, Property 3`
    - **Validates: Requirements 3.6**
  - [x]* 7.4 Write property test for `normalize_query` output format
    - **Property 4: result is lowercase and has no leading/trailing whitespace**
    - Assert result equals `q.strip().lower()`
    - Add comment `# Feature: m2-ubicacion, Property 4`
    - **Validates: Requirements 3.6**
  - [x]* 7.5 Write property test for `LocationCache` expiry invariant
    - **Property 5: entries older than TTL_SECONDS are always expired; entries younger than TTL_SECONDS/2 are never expired**
    - Use `st.floats(min_value=TTL_SECONDS + 1, max_value=10000)` for old ages and `st.floats(min_value=0, max_value=TTL_SECONDS/2 - 1)` for fresh ages
    - Construct synthetic `{"value": {}, "ts": time.monotonic() - age}` entries and call `cache._is_expired(entry)`
    - Add comment `# Feature: m2-ubicacion, Property 5`
    - **Validates: Requirements 3.1**

- [x] 8. Create `tests/test_m2_foundations.py` — unit tests with mocks
  - [x]* 8.1 Write unit tests for `ResolveView` parameter validation
    - `test_resolve_missing_lat` → GET without lat → 400 `{"error": "Missing or invalid parameter: lat"}`
    - `test_resolve_invalid_lat` → GET with `lat=abc` → 400 same shape
    - `test_resolve_missing_lon` → GET without lon → 400 `{"error": "Missing or invalid parameter: lon"}`
    - `test_resolve_out_of_range` → GET with `lat=91` → 400 `{"error": "Coordinates out of range"}`
    - Use Django test `Client` or DRF `APIClient`; patch `reverse_geocode` so no HTTP calls escape
    - _Requirements: 1.2, 1.3, 1.4_
  - [x]* 8.2 Write unit tests for `ResolveView` cache and Nominatim paths
    - `test_resolve_cache_hit` → pre-populate `location_cache`, assert `reverse_geocode` is NOT called
    - `test_resolve_nominatim_path` → empty cache, patch `reverse_geocode` to return fixture data, assert 200 and correct body
    - `test_resolve_nominatim_timeout` → patch `reverse_geocode` to raise `ExternalServiceError("nominatim", "...")`, assert 503
    - `test_resolve_supabase_down_still_200` → patch `location_repo.find_by_rounded_coords` to raise `Exception`, patch `reverse_geocode` to return fixture data, assert 200
    - _Requirements: 1.6, 1.9, 1.10, 1.12, 1.15_
  - [x]* 8.3 Write unit tests for `SearchView`
    - `test_search_missing_q` → GET without q → 400 `{"error": "Missing required parameter: q"}`
    - `test_search_q_too_short` → GET with `q=a` → 400 `{"error": "Query too short: minimum 2 characters"}`
    - `test_search_cache_hit` → pre-populate cache, assert `search_cities` is NOT called
    - `test_search_no_results` → patch `search_cities` to return `[]`, assert 200 `{"results": []}`
    - `test_search_external_error` → patch `search_cities` to raise `ExternalServiceError`, assert 503
    - _Requirements: 2.2, 2.3, 2.4, 2.7, 2.8_

- [x] 9. Final checkpoint — full test suite green
  - Run `python -m pytest tests/test_m2_properties.py tests/test_m2_foundations.py -v`
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Sub-tasks marked with `*` are optional and can be skipped for a faster MVP; core implementation tasks (1–5, and the two checkpoints) are never optional.
- Each task references specific requirements from `requirements.md` for traceability.
- Tests use `unittest.mock.patch` or `pytest-mock` to replace `reverse_geocode` and `search_cities`; no live HTTP calls leave the process during testing.
- On Windows, run `python` (not `python3`) for all commands.
- Never call `supabase.table()` directly from views or services — use the repository methods only.
- Property tests use `st.floats` with `allow_nan=False, allow_infinity=False` to stay within valid coordinate ranges.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1", "2.1"] },
    { "id": 1, "tasks": ["2.2", "2.3"] },
    { "id": 2, "tasks": ["3"] },
    { "id": 3, "tasks": ["4"] },
    { "id": 4, "tasks": ["5"] },
    { "id": 5, "tasks": ["6"] },
    { "id": 6, "tasks": ["7.1", "7.2", "7.3", "7.4", "7.5"] },
    { "id": 7, "tasks": ["8.1", "8.2", "8.3"] },
    { "id": 8, "tasks": ["9"] }
  ]
}
```
