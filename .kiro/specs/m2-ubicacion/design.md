# Design Document — M2: Ubicación (Location Services)

## Overview

M2 adds the two location endpoints defined in the API contract:

- `GET /api/v1/locations/resolve` — takes `lat`/`lon` and returns the country,
  region and city at those coordinates via Nominatim (OSM reverse geocoding).
- `GET /api/v1/locations/search` — takes a city-name query `q` and returns up
  to five matching cities via the Open-Meteo Geocoding API.

Both endpoints are purely read-side from the browser's perspective. Neither
requires authentication. M4 (`/api/v1/risk`) calls `resolve` internally to
determine which weather providers to activate. M5 (the React frontend) calls
`search` when the user denies geolocation permission.

Performance and rate-limit constraints drive most of the design: Nominatim
allows at most 1 request per second and Open-Meteo imposes reasonable call
budgets. An in-process LRU-style cache (TTL 15 min) absorbs repeated lookups.
Supabase persists resolved locations so that server restarts still benefit from
prior lookups — but Supabase is never on the critical path; a failure there
does not block the response.

## Architecture

### Request flow — `/resolve`

```mermaid
flowchart TD
    A[GET /api/v1/locations/resolve?lat&lon] --> B[ResolveView]
    B --> C{Validate params}
    C -- invalid --> D[400 Bad Request]
    C -- valid --> E[round_coords → Coordinate_Key]
    E --> F{In-memory cache hit?}
    F -- hit --> G[200 cached result]
    F -- miss --> H{Supabase: find_by_rounded_coords}
    H -- found --> I[Store in cache]
    I --> G
    H -- not found --> J[reverse_geocode via Nominatim]
    J -- error --> K[503 Location service unavailable]
    J -- ok --> L{find_by_iso_code → country_id}
    L -- found --> M[upsert_location in Supabase]
    L -- not found --> N[Skip Supabase write, log warning]
    M --> O[Store in cache]
    N --> O
    O --> P[200 result]
```

### Request flow — `/search`

```mermaid
flowchart TD
    A[GET /api/v1/locations/search?q] --> B[SearchView]
    B --> C{Validate q}
    C -- invalid --> D[400 Bad Request]
    C -- valid --> E[normalize_query → Normalized_Query]
    E --> F{In-memory cache hit?}
    F -- hit --> G[200 cached result]
    F -- miss --> H[search_cities via Open-Meteo Geocoding]
    H -- error --> I[503 City search unavailable]
    H -- ok --> J[Store in cache]
    J --> K[200 results]
```

### Module layout

```
apps/locations/
  cache.py        — LocationCache singleton, round_coords, normalize_query
  external.py     — reverse_geocode, search_cities, ExternalServiceError
  repositories.py — CountryRepository + LocationRepository with M2 methods
  views.py        — SupabaseConnectionView (unchanged), ResolveView, SearchView
  urls.py         — three routes
```

No new Django app is created. All code lives inside the existing
`apps/locations/` app.

## Components and Interfaces

### `apps/locations/cache.py`

```python
import time
from typing import Any

TTL_SECONDS: int = 900  # 15 minutes

class LocationCache:
    """Process-level in-memory cache with a fixed TTL.

    Keys follow these conventions:
      resolve lookups: "resolve:{rounded_lat}:{rounded_lon}"
      search  lookups: "search:{normalized_q}"

    The singleton instance is ``location_cache`` at module level.
    """
    def __init__(self) -> None:
        self._store: dict[str, dict[str, Any]] = {}

    def get(self, key: str) -> dict | None:
        """Return the cached value or None if absent/expired."""
        entry = self._store.get(key)
        if entry is None or self._is_expired(entry):
            return None
        return entry["value"]

    def set(self, key: str, value: dict) -> None:
        """Store value under key with the current timestamp."""
        self._store[key] = {"value": value, "ts": time.monotonic()}

    def _is_expired(self, entry: dict[str, Any]) -> bool:
        return (time.monotonic() - entry["ts"]) >= TTL_SECONDS


location_cache = LocationCache()


def round_coords(lat: float, lon: float) -> tuple[float, float]:
    """Round lat/lon to the nearest 0.05 degree.

    Property: for all valid coordinates,
      abs(result - raw) <= 0.025
      result % 0.05 ≈ 0  (within float tolerance)
    """
    factor = 20.0  # 1 / 0.05
    return round(round(lat * factor) / factor, 10), round(round(lon * factor) / factor, 10)


def normalize_query(q: str) -> str:
    """Return lowercase, whitespace-stripped form of q.

    Property (idempotence):
      normalize_query(normalize_query(q)) == normalize_query(q)
    """
    return q.strip().lower()
```

**Design decisions:**

- `time.monotonic()` is used instead of `time.time()` so the TTL is not
  affected by wall-clock adjustments.
- The singleton `location_cache` is imported directly by both views; no
  dependency injection is needed at this scale.
- The cache is not thread-safe beyond CPython's GIL. Under Gunicorn with
  multiple workers each worker maintains its own independent cache, which is
  acceptable (the requirements explicitly state process-level only).

---

### `apps/locations/external.py`

```python
import time
import httpx
from typing import Any

NOMINATIM_URL = "https://nominatim.openstreetmap.org/reverse"
OPENMETEO_GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
USER_AGENT = "Hauntcast-Weather (github.com/Rambiku/Hauntcast-Weather)"
TIMEOUT = 10.0

_last_nominatim_call: float = 0.0  # module-level rate-limit guard


class ExternalServiceError(Exception):
    def __init__(self, service: str, detail: str) -> None:
        self.service = service
        self.detail = detail
        super().__init__(f"{service}: {detail}")


def reverse_geocode(lat: float, lon: float) -> dict[str, Any]:
    """Call Nominatim and return {country_code, region, city}.

    Rate-limits itself to at most 1 request per second (process-level).
    Raises ExternalServiceError on any failure.
    """
    global _last_nominatim_call
    wait = 1.0 - (time.monotonic() - _last_nominatim_call)
    if wait > 0:
        time.sleep(wait)

    try:
        resp = httpx.get(
            NOMINATIM_URL,
            params={"format": "json", "lat": lat, "lon": lon,
                    "zoom": 10, "addressdetails": 1},
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        _last_nominatim_call = time.monotonic()
        data = resp.json()
    except httpx.TimeoutException as exc:
        raise ExternalServiceError("nominatim", f"Request timed out: {exc}") from exc
    except httpx.HTTPStatusError as exc:
        raise ExternalServiceError(
            "nominatim", f"HTTP {exc.response.status_code}"
        ) from exc
    except Exception as exc:
        raise ExternalServiceError("nominatim", str(exc)) from exc

    address = data.get("address")
    country_code_raw = data.get("address", {}).get("country_code")
    if not address or not country_code_raw:
        raise ExternalServiceError(
            "nominatim", "Nominatim returned unrecognised data"
        )

    country_code = country_code_raw.upper()
    region = (
        address.get("state")
        or address.get("region")
        or address.get("county")
        or ""
    )
    city = (
        address.get("city")
        or address.get("town")
        or address.get("village")
        or address.get("municipality")
        or ""
    )

    return {"country_code": country_code, "region": region, "city": city}


def search_cities(q: str) -> list[dict[str, Any]]:
    """Call Open-Meteo Geocoding and return up to 5 city dicts.

    Each dict has: {name, region, country_code, lat, lon}.
    Returns [] when the API finds no matches.
    Raises ExternalServiceError on any HTTP/network failure.
    """
    try:
        resp = httpx.get(
            OPENMETEO_GEOCODING_URL,
            params={"name": q, "count": 5, "language": "es"},
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
    except httpx.TimeoutException as exc:
        raise ExternalServiceError(
            "open_meteo_geocoding", f"Request timed out: {exc}"
        ) from exc
    except httpx.HTTPStatusError as exc:
        raise ExternalServiceError(
            "open_meteo_geocoding", f"HTTP {exc.response.status_code}"
        ) from exc
    except Exception as exc:
        raise ExternalServiceError("open_meteo_geocoding", str(exc)) from exc

    results_raw = data.get("results") or []
    return [
        {
            "name": r.get("name", ""),
            "region": r.get("admin1", ""),
            "country_code": r.get("country_code", "").upper(),
            "lat": r.get("latitude"),
            "lon": r.get("longitude"),
        }
        for r in results_raw
    ]
```

**Design decisions:**

- The rate-limit guard uses `time.monotonic()` to be immune to clock drift.
  It is a module-level float rather than a lock-protected structure because the
  GIL is sufficient for a single float read/write; a true thread-safe
  implementation would add complexity without meaningful benefit for one
  Nominatim request at a time.
- `ExternalServiceError` is a plain `Exception` subclass rather than a DRF
  exception. Views catch it and convert it to a `Response(503)`. This keeps
  `external.py` decoupled from Django.
- Open-Meteo Geocoding uses `admin1` for `region` (the first administrative
  division returned by that API).

---

### `apps/locations/repositories.py`

```python
from __future__ import annotations
from typing import Any
from core.supabase_client import get_client
from core.supabase_repository import SupabaseRepository


class CountryRepository(SupabaseRepository):
    table_name = "countries"

    def find_by_iso_code(self, iso_code: str) -> dict[str, Any] | None:
        """Return the countries row for iso_code, or None if not found."""
        return (
            get_client()
            .table("countries")
            .select("*")
            .eq("iso_code", iso_code)
            .maybe_single()
            .execute()
            .data
        )


class LocationRepository(SupabaseRepository):
    table_name = "locations"

    def find_by_rounded_coords(
        self, lat: float, lon: float
    ) -> dict[str, Any] | None:
        """Return the locations row matching exactly lat and lon (already rounded),
        or None if not found."""
        return (
            get_client()
            .table("locations")
            .select("*, countries(iso_code, name)")
            .eq("latitude", lat)
            .eq("longitude", lon)
            .limit(1)
            .maybe_single()
            .execute()
            .data
        )

    def upsert_location(
        self,
        country_id: str,
        name: str,
        region: str,
        latitude: float,
        longitude: float,
    ) -> dict[str, Any] | None:
        """Insert or update the location row identified by (country_id, name, region).

        Uses the unique_location constraint for conflict resolution.
        Returns the resulting row or None on failure.
        """
        result = (
            get_client()
            .table("locations")
            .upsert(
                {
                    "country_id": country_id,
                    "name": name,
                    "region": region,
                    "latitude": latitude,
                    "longitude": longitude,
                },
                on_conflict="country_id,name,region",
            )
            .select("*")
            .execute()
        )
        return result.data[0] if result.data else None
```

**Design decisions:**

- `find_by_rounded_coords` joins `countries` via the FK to retrieve
  `iso_code` and `name` without a second query. The view only needs `iso_code`
  to build the response; the join keeps the round-trip count at one.
- `upsert_location` uses `on_conflict="country_id,name,region"` matching the
  `unique_location` constraint in `schema.sql`. This is idempotent — calling
  it twice with the same data produces the same result.
- Both methods call `get_client()` directly (following the pattern established
  by `apps/recommendations/repositories.py`) rather than relying on the
  inherited `.table` property, because the queries are more complex than simple
  CRUD.

---

### `apps/locations/views.py`

```python
from __future__ import annotations
import logging
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from core.supabase_client import get_client, SupabaseNotConfiguredError
from core.exceptions import handle_supabase_unavailable

from .cache import location_cache, round_coords, normalize_query
from .external import reverse_geocode, search_cities, ExternalServiceError
from .repositories import CountryRepository, LocationRepository

logger = logging.getLogger(__name__)

country_repo = CountryRepository()
location_repo = LocationRepository()


class SupabaseConnectionView(APIView):
    """Unchanged from M0."""
    @handle_supabase_unavailable
    def get(self, request):
        try:
            result = get_client().table("countries").select("*").limit(5).execute()
            return Response({"success": True,
                             "message": "Conexión con Supabase exitosa",
                             "data": result.data})
        except SupabaseNotConfiguredError:
            raise
        except Exception as e:
            return Response({"success": False, "error": str(e)},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ResolveView(APIView):
    """GET /api/v1/locations/resolve?lat=&lon="""

    @handle_supabase_unavailable
    def get(self, request):
        # 1. Validate parameters
        try:
            lat = float(request.query_params["lat"])
        except (KeyError, TypeError, ValueError):
            return Response(
                {"error": "Missing or invalid parameter: lat"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            lon = float(request.query_params["lon"])
        except (KeyError, TypeError, ValueError):
            return Response(
                {"error": "Missing or invalid parameter: lon"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
            return Response(
                {"error": "Coordinates out of range"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 2. Round to Coordinate_Key
        r_lat, r_lon = round_coords(lat, lon)
        cache_key = f"resolve:{r_lat}:{r_lon}"

        # 3. Cache hit
        cached = location_cache.get(cache_key)
        if cached:
            return Response(cached)

        # 4. Supabase lookup
        try:
            row = location_repo.find_by_rounded_coords(r_lat, r_lon)
        except Exception as exc:
            logger.warning("Supabase lookup failed: %s", exc)
            row = None

        if row:
            country_code = (row.get("countries") or {}).get("iso_code", "")
            result = {
                "lat": lat, "lon": lon,
                "country_code": country_code,
                "region": row.get("region", ""),
                "city": row.get("name", ""),
            }
            location_cache.set(cache_key, result)
            return Response(result)

        # 5. Nominatim call
        try:
            geo = reverse_geocode(lat, lon)
        except ExternalServiceError as exc:
            return Response(
                {"error": "Location service unavailable", "detail": exc.detail},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        result = {
            "lat": lat, "lon": lon,
            "country_code": geo["country_code"],
            "region": geo["region"],
            "city": geo["city"],
        }

        # 6. Try to persist to Supabase (non-critical)
        try:
            country_row = country_repo.find_by_iso_code(geo["country_code"])
            if country_row:
                location_repo.upsert_location(
                    country_id=country_row["id"],
                    name=geo["city"],
                    region=geo["region"],
                    latitude=r_lat,
                    longitude=r_lon,
                )
            else:
                logger.warning(
                    "Country %s not in countries table; skipping location upsert.",
                    geo["country_code"],
                )
        except Exception as exc:
            logger.warning("Supabase write failed (non-critical): %s", exc)

        # 7. Cache and return
        location_cache.set(cache_key, result)
        return Response(result)


class SearchView(APIView):
    """GET /api/v1/locations/search?q="""

    def get(self, request):
        # 1. Validate q
        q = request.query_params.get("q")
        if q is None:
            return Response(
                {"error": "Missing required parameter: q"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(q.strip()) < 2:
            return Response(
                {"error": "Query too short: minimum 2 characters"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 2. Normalise
        norm_q = normalize_query(q)
        cache_key = f"search:{norm_q}"

        # 3. Cache hit
        cached = location_cache.get(cache_key)
        if cached:
            return Response(cached)

        # 4. External call
        try:
            results = search_cities(norm_q)
        except ExternalServiceError as exc:
            return Response(
                {"error": "City search unavailable", "detail": exc.detail},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        payload = {"results": results}
        location_cache.set(cache_key, payload)
        return Response(payload)
```

**Design decisions:**

- `@handle_supabase_unavailable` is applied to `ResolveView` only. `SearchView`
  does not touch Supabase at all, so the decorator is unnecessary.
- The Supabase write in `ResolveView` is wrapped in a bare `except Exception`
  with `logger.warning`. The requirements state: "if Supabase fails, log and
  continue" (Requirement 1.15). This means that a Supabase outage during the
  write path does **not** produce a 503.
- Module-level `country_repo` and `location_repo` singletons are created once
  at import time. This avoids constructing a new repository object per request.

---

### `apps/locations/urls.py`

```python
from django.urls import path
from .views import SupabaseConnectionView, ResolveView, SearchView

urlpatterns = [
    path("test-connection/", SupabaseConnectionView.as_view()),
    path("resolve", ResolveView.as_view(), name="location-resolve"),
    path("search", SearchView.as_view(), name="location-search"),
]
```

Note: no trailing slash on `resolve` and `search`, consistent with the API
contract (`GET /api/v1/locations/resolve`).

---

### `config/urls.py` — existing entry for locations

The root URL config already includes locations; confirm that it uses the
`apps/locations/urls.py` module under `/api/v1/locations/`. No change is
needed if the existing include is already in place.

## Data Models

No new Supabase tables are created by M2. The module uses two existing tables.

### `countries`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | Looked up via `find_by_iso_code` before inserting a location |
| `name` | `varchar(100)` | Country name (unused by M2) |
| `iso_code` | `char(2)` UNIQUE | Queried by `CountryRepository.find_by_iso_code` |
| `timezone` | `varchar(100)` | Not used by M2 |

### `locations`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | Generated |
| `country_id` | `uuid` FK | `countries.id` — mandatory; obtained from `find_by_iso_code` |
| `name` | `varchar(150)` | City name (from Nominatim `address.city` / `town` / etc.) |
| `region` | `varchar(150)` | From Nominatim `address.state` / `region` / `county` |
| `latitude` | `numeric(10,7)` | Rounded to 0.05° before storage |
| `longitude` | `numeric(10,7)` | Rounded to 0.05° before storage |
| UNIQUE | `(country_id, name, region)` | Used for upsert conflict resolution |

### Response shape (from API contract)

**`/resolve`:**
```json
{ "lat": -16.409, "lon": -71.537, "country_code": "PE", "region": "Arequipa", "city": "Arequipa" }
```

**`/search`:**
```json
{ "results": [{ "name": "Arequipa", "region": "Arequipa", "country_code": "PE", "lat": -16.409, "lon": -71.537 }] }
```

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all
valid executions of a system — essentially, a formal statement about what the
system should do. Properties serve as the bridge between human-readable
specifications and machine-verifiable correctness guarantees.*

Three pure functions in `cache.py` are ideal candidates for property-based
testing with Hypothesis: `round_coords`, `normalize_query`, and the
`LocationCache._is_expired` predicate.

---

### Property 1: `round_coords` produces valid multiples of 0.05°

*For any* latitude in [−90, 90] and longitude in [−180, 180],
`round_coords(lat, lon)` returns `(r_lat, r_lon)` such that
`abs(r_lat - lat) <= 0.025` and `abs(r_lon - lon) <= 0.025`, and both
`r_lat` and `r_lon` are multiples of 0.05 within floating-point tolerance
(`abs((r_lat * 20) - round(r_lat * 20)) < 1e-9`).

**Validates: Requirements 1.5, 3.5**

---

### Property 2: `round_coords` is idempotent

*For any* latitude in [−90, 90] and longitude in [−180, 180],
applying `round_coords` twice gives the same result as applying it once:
`round_coords(*round_coords(lat, lon)) == round_coords(lat, lon)`.

**Validates: Requirements 1.5, 3.5**

---

### Property 3: `normalize_query` is idempotent

*For any* string `q`, `normalize_query(normalize_query(q)) == normalize_query(q)`.

**Validates: Requirements 3.6**

---

### Property 4: `normalize_query` produces lowercase, stripped output

*For any* string `q`, the result of `normalize_query(q)` is equal to
`q.strip().lower()`: it has no leading or trailing whitespace and contains no
uppercase characters.

**Validates: Requirements 3.6**

---

### Property 5: Cache entries older than the TTL are always expired

*For any* cache entry whose recorded timestamp is more than `TTL_SECONDS`
(900 s) in the past, `LocationCache._is_expired(entry)` returns `True`.
Conversely, for any entry recorded less than `TTL_SECONDS / 2` seconds ago,
`_is_expired(entry)` returns `False`.

**Validates: Requirements 3.1**

---

**Property reflection note:** Properties 1 and 2 both concern `round_coords`
but are non-redundant: Property 1 verifies the rounding magnitude (correctness
of the output value) while Property 2 verifies idempotence (stability under
re-application). Properties 3 and 4 both concern `normalize_query` but are
non-redundant: Property 3 checks idempotence, Property 4 checks the actual
character-level contract.

## Error Handling

| Scenario | Behaviour |
|---|---|
| `lat` absent or not a float | 400 `{"error": "Missing or invalid parameter: lat"}` |
| `lon` absent or not a float | 400 `{"error": "Missing or invalid parameter: lon"}` |
| `lat` out of [−90, 90] or `lon` out of [−180, 180] | 400 `{"error": "Coordinates out of range"}` |
| `q` absent | 400 `{"error": "Missing required parameter: q"}` |
| `q` shorter than 2 chars after strip | 400 `{"error": "Query too short: minimum 2 characters"}` |
| Nominatim timeout | 503 `{"error": "Location service unavailable", "detail": "..."}` |
| Nominatim HTTP 4xx/5xx | 503 (same shape) |
| Nominatim returns unrecognised body | 503 `{"error": "Location service unavailable", "detail": "Nominatim returned unrecognised data"}` |
| Open-Meteo Geocoding timeout or HTTP error | 503 `{"error": "City search unavailable", "detail": "..."}` |
| Supabase unreachable during read in `ResolveView` | Logged as warning; flow continues to Nominatim call |
| Supabase unreachable during write in `ResolveView` | Logged as warning; response is still 200 from Nominatim data |
| Supabase credentials absent | 503 via `@handle_supabase_unavailable` (affects read path only) |
| Open-Meteo Geocoding returns no results | 200 `{"results": []}` |

The "Supabase on the read path, Nominatim on the write path" asymmetry is
intentional: if Supabase is fully down, `ResolveView` can still answer with
Nominatim data (Requirement 1.15). The `@handle_supabase_unavailable`
decorator on `ResolveView` intercepts only the initial Supabase read; the
write path uses a manual try/except so a write failure does not produce 503.

## Testing Strategy

### Property-based tests (Hypothesis)

Library: **Hypothesis** (`from hypothesis import given, strategies as st`).
Each property test runs a minimum of 100 examples.

| Test | Property |
|---|---|
| `test_round_coords_within_tolerance` | Property 1: result within 0.025° of input, multiple of 0.05 |
| `test_round_coords_idempotent` | Property 2: `round_coords(*round_coords(lat,lon)) == round_coords(lat,lon)` |
| `test_normalize_query_idempotent` | Property 3: `normalize(normalize(q)) == normalize(q)` |
| `test_normalize_query_lowercase_stripped` | Property 4: result lowercase and stripped |
| `test_cache_expiry_invariant` | Property 5: expired entries always detected |

Tag each test with a comment referencing its design property:
```python
# Feature: m2-ubicacion, Property 1: round_coords within tolerance
```

Strategies to use:
- `st.floats(min_value=-90, max_value=90)` for latitudes
- `st.floats(min_value=-180, max_value=180)` for longitudes
- `st.text()` for query strings
- `st.floats(min_value=0, max_value=10000)` for cache age in seconds

### Unit / example tests

| Test | Covers |
|---|---|
| `test_resolve_missing_lat` | Requirement 1.2 — 400 when lat absent |
| `test_resolve_invalid_lat` | Requirement 1.2 — 400 for non-float lat |
| `test_resolve_missing_lon` | Requirement 1.3 — 400 when lon absent |
| `test_resolve_out_of_range` | Requirement 1.4 — 400 for lat=91 |
| `test_resolve_cache_hit` | Requirement 1.6 — Nominatim mock not called on cache hit |
| `test_resolve_supabase_hit` | Requirement 1.7-1.8 — returns DB row, stores in cache |
| `test_resolve_nominatim_path` | Requirement 1.9-1.10 — calls Nominatim when cache/DB miss |
| `test_resolve_country_not_in_db` | Requirement 1.11 — skips upsert if country missing, returns 200 |
| `test_resolve_nominatim_timeout` | Requirement 1.12 — 503 on Nominatim timeout |
| `test_resolve_nominatim_bad_body` | Requirement 1.13 — 503 on unrecognised body |
| `test_resolve_supabase_down_still_200` | Requirement 1.15 — Supabase failure does not block 200 |
| `test_search_missing_q` | Requirement 2.2 — 400 |
| `test_search_q_too_short` | Requirement 2.3 — 400 |
| `test_search_cache_hit` | Requirement 2.4 — Open-Meteo mock not called on cache hit |
| `test_search_no_results` | Requirement 2.7 — 200 with empty array |
| `test_search_external_error` | Requirement 2.8 — 503 on Open-Meteo error |
| `test_error_shape_4xx` | Requirement 6.1 — all 4xx bodies have `error` key |
| `test_error_shape_5xx` | Requirement 6.2 — all 503 bodies have `error` and `detail` keys |

Provider tests use `unittest.mock.patch` or `pytest-mock` to replace
`reverse_geocode` and `search_cities` with controlled fakes. No live HTTP
calls are made in tests.
