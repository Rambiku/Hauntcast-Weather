# Requirements Document

## Introduction

Module M2 provides the backend location services for Hauntcast Weather.
Given a pair of coordinates it resolves the country, region and city via
reverse geocoding (Nominatim/OSM). Given a text query it returns matching
cities via Open-Meteo Geocoding, for users who deny browser location access.
Both endpoints cache their results in memory and persist resolved locations
to Supabase so that future lookups avoid repeated external calls.

M2 covers the two backend endpoints only. The browser-side `watchPosition`
loop belongs to M5; the `/api/v1/risk` endpoint belongs to M4.

## Glossary

- **Resolve_Endpoint**: `GET /api/v1/locations/resolve` — takes `lat` and `lon`
  and returns the country, region and city at those coordinates.
- **Search_Endpoint**: `GET /api/v1/locations/search` — takes a city-name
  string `q` and returns up to five matching cities.
- **Nominatim**: the OpenStreetMap reverse-geocoding service at
  `https://nominatim.openstreetmap.org/reverse`.
- **OpenMeteoGeocoding**: the Open-Meteo city-search service at
  `https://geocoding-api.open-meteo.com/v1/search`.
- **In_Memory_Cache**: a process-level dictionary that stores recent results
  with a time-to-live (TTL) of 10–15 minutes.
- **Coordinate_Key**: a coordinate pair rounded to 0.05° used as the cache
  key for `resolve` lookups, so nearby points reuse the same result.
- **Normalized_Query**: the lowercase, whitespace-stripped form of `q`, used
  as the cache key for `search` lookups.
- **LocationRepository**: the repository class in `apps/locations/repositories.py`
  that provides read/write access to the `locations` Supabase table.
- **CountryRepository**: the repository class in `apps/locations/repositories.py`
  that provides read access to the `countries` Supabase table.
- **Country_Code**: an ISO 3166-1 alpha-2 two-letter code (e.g. `"PE"`, `"US"`).

---

## Requirements

### Requirement 1: Resolve coordinates to location

**User Story:** As the alert engine (M4), I want to resolve a coordinate pair
to country, region and city, so that I can select the correct weather providers
and label alerts with a human-readable location.

#### Acceptance Criteria

1. WHEN `GET /api/v1/locations/resolve` is called with valid `lat` and `lon`
   query parameters, THE Resolve_Endpoint SHALL return HTTP 200 with a JSON
   body containing `lat`, `lon`, `country_code`, `region` and `city`.

2. WHEN the `lat` parameter is absent or not a valid float, THE
   Resolve_Endpoint SHALL return HTTP 400 with
   `{"error": "Missing or invalid parameter: lat"}`.

3. WHEN the `lon` parameter is absent or not a valid float, THE
   Resolve_Endpoint SHALL return HTTP 400 with
   `{"error": "Missing or invalid parameter: lon"}`.

4. WHEN the `lat` value is outside the range −90 to 90 or the `lon` value is
   outside the range −180 to 180, THE Resolve_Endpoint SHALL return HTTP 400
   with `{"error": "Coordinates out of range"}`.

5. WHEN a valid coordinate pair is received, THE Resolve_Endpoint SHALL round
   both values to the nearest 0.05° to form the Coordinate_Key before any
   cache or database lookup.

6. WHEN the Coordinate_Key is present in the In_Memory_Cache and the cached
   entry is less than 15 minutes old, THE Resolve_Endpoint SHALL return the
   cached result without calling Nominatim or Supabase.

7. WHEN the Coordinate_Key is not in the In_Memory_Cache, THE Resolve_Endpoint
   SHALL query the LocationRepository for an existing row whose rounded
   latitude and longitude match the Coordinate_Key.

8. WHEN a matching row is found in Supabase, THE Resolve_Endpoint SHALL store
   the result in the In_Memory_Cache and return it without calling Nominatim.

9. WHEN no matching row exists in Supabase, THE Resolve_Endpoint SHALL call
   Nominatim with the original coordinates, a timeout of 10 seconds and the
   `User-Agent` header `Hauntcast-Weather (github.com/Rambiku/Hauntcast-Weather)`.

10. WHEN Nominatim returns a valid response, THE Resolve_Endpoint SHALL store
    the result in the In_Memory_Cache, upsert a row in the `locations` table
    via LocationRepository, and return HTTP 200.

11. WHEN saving a location to Supabase, THE Resolve_Endpoint SHALL resolve the
    `country_id` UUID from the CountryRepository using the Country_Code before
    inserting; if the country is not in the `countries` table, the row is
    skipped and the response is still returned from the Nominatim data.

12. IF Nominatim returns an HTTP error or times out, THEN THE Resolve_Endpoint
    SHALL return HTTP 503 with
    `{"error": "Location service unavailable", "detail": "<reason>"}`.

13. IF Nominatim returns a 200 response whose body lacks recognisable location
    fields (`country_code`, `address`), THEN THE Resolve_Endpoint SHALL return
    HTTP 503 with
    `{"error": "Location service unavailable", "detail": "Nominatim returned unrecognised data"}`.

14. WHILE the Nominatim rate limit applies, THE Resolve_Endpoint SHALL enforce
    a minimum interval of 1 second between successive Nominatim requests at
    the process level.

15. IF Supabase is unreachable when attempting to read or write location data,
    THEN THE Resolve_Endpoint SHALL still call Nominatim and return the result;
    the Supabase failure SHALL be logged but SHALL NOT prevent a 200 response
    when Nominatim succeeds.

---

### Requirement 2: Search cities by name

**User Story:** As a user who has denied geolocation permission, I want to
search for a city by name so that I can still see risk information for my
location.

#### Acceptance Criteria

1. WHEN `GET /api/v1/locations/search` is called with a `q` parameter of two
   or more characters after stripping whitespace, THE Search_Endpoint SHALL
   return HTTP 200 with a JSON body containing a `results` array of up to five
   objects, each with `name`, `region`, `country_code`, `lat` and `lon`.

2. WHEN the `q` parameter is absent, THE Search_Endpoint SHALL return HTTP 400
   with `{"error": "Missing required parameter: q"}`.

3. WHEN the `q` parameter has fewer than two characters after stripping
   whitespace, THE Search_Endpoint SHALL return HTTP 400 with
   `{"error": "Query too short: minimum 2 characters"}`.

4. WHEN the Normalized_Query is present in the In_Memory_Cache and the cached
   entry is less than 15 minutes old, THE Search_Endpoint SHALL return the
   cached result without calling OpenMeteoGeocoding.

5. WHEN the Normalized_Query is not in the In_Memory_Cache, THE
   Search_Endpoint SHALL call OpenMeteoGeocoding with `name=<q>`, `count=5`,
   `language=es` and a timeout of 10 seconds.

6. WHEN OpenMeteoGeocoding returns results, THE Search_Endpoint SHALL store
   the result in the In_Memory_Cache under the Normalized_Query key and return
   HTTP 200.

7. WHEN OpenMeteoGeocoding returns no results for the query, THE
   Search_Endpoint SHALL return HTTP 200 with `{"results": []}`.

8. IF OpenMeteoGeocoding returns an HTTP error or times out, THEN THE
   Search_Endpoint SHALL return HTTP 503 with
   `{"error": "City search unavailable", "detail": "<reason>"}`.

---

### Requirement 3: In-memory cache behaviour

**User Story:** As the backend, I want to avoid hitting external services on
every request so that response times stay low and rate limits are respected.

#### Acceptance Criteria

1. THE In_Memory_Cache SHALL store entries with a TTL between 10 and 15
   minutes; entries older than 15 minutes SHALL be treated as absent.

2. THE In_Memory_Cache SHALL be keyed by Coordinate_Key for `resolve` lookups
   and by Normalized_Query for `search` lookups.

3. WHEN a fresh external result is received, THE In_Memory_Cache SHALL be
   updated before the response is returned to the caller.

4. THE In_Memory_Cache SHALL be process-level only; it is not shared across
   server workers and is not persisted to Supabase or any other store.

5. FOR ALL Coordinate_Key values, the rounding function SHALL produce a value
   that is a multiple of 0.05 (property: `abs(rounded - raw) <= 0.025`).

6. FOR ALL Normalized_Query values, the normalisation function SHALL produce a
   string that is lowercase, has no leading or trailing whitespace, and equals
   the Normalized_Query of any equivalent mixed-case or padded input (round-trip
   property: `normalize(normalize(q)) == normalize(q)`).

---

### Requirement 4: Repository extensions

**User Story:** As a developer, I want LocationRepository and CountryRepository
to expose the specific query methods M2 needs so that views never call
`supabase.table()` directly.

#### Acceptance Criteria

1. THE LocationRepository SHALL expose a method `find_by_rounded_coords` that
   accepts rounded latitude and longitude and returns a matching row or `None`.

2. THE LocationRepository SHALL expose a method `upsert_location` that inserts
   a new row or updates the existing row for the same `(country_id, name, region)`
   triple, using the `unique_location` constraint defined in the schema.

3. THE CountryRepository SHALL expose a method `find_by_iso_code` that accepts
   a Country_Code string and returns the matching row or `None`.

4. WHEN any repository method encounters a Supabase error, THE
   LocationRepository and CountryRepository SHALL propagate the exception to
   the caller without swallowing it; the view layer is responsible for mapping
   it to an HTTP response.

---

### Requirement 5: HTTP client behaviour

**User Story:** As the backend, I want all outbound HTTP calls to follow
project-wide rules so that external services are not abused and failures are
detected quickly.

#### Acceptance Criteria

1. THE Resolve_Endpoint SHALL use `httpx` for all outbound HTTP calls with a
   default timeout of 10 seconds for both connect and read.

2. THE Search_Endpoint SHALL use `httpx` for all outbound HTTP calls with a
   default timeout of 10 seconds for both connect and read.

3. WHEN calling Nominatim, THE Resolve_Endpoint SHALL include the header
   `User-Agent: Hauntcast-Weather (github.com/Rambiku/Hauntcast-Weather)`.

4. WHEN calling OpenMeteoGeocoding, THE Search_Endpoint SHALL include the
   header `User-Agent: Hauntcast-Weather (github.com/Rambiku/Hauntcast-Weather)`.

5. IF any outbound HTTP call raises an `httpx.TimeoutException`, THEN the
   calling endpoint SHALL treat it as a provider failure and return HTTP 503.

6. IF any outbound HTTP call raises an `httpx.HTTPStatusError` with status 4xx
   or 5xx, THEN the calling endpoint SHALL treat it as a provider failure and
   return HTTP 503.

---

### Requirement 6: Error response consistency

**User Story:** As a frontend developer, I want all error responses to follow
a predictable shape so that the UI can display a clear message in every failure
case.

#### Acceptance Criteria

1. THE Resolve_Endpoint and THE Search_Endpoint SHALL return all 4xx error
   bodies in the shape `{"error": "<human-readable message>"}`.

2. THE Resolve_Endpoint and THE Search_Endpoint SHALL return all 503 error
   bodies in the shape `{"error": "<message>", "detail": "<cause>"}`.

3. THE Resolve_Endpoint and THE Search_Endpoint SHALL never return an empty
   body or a non-JSON body for any error condition.

4. IF Supabase credentials are absent from the environment, THEN THE
   Resolve_Endpoint SHALL return HTTP 503 via the `@handle_supabase_unavailable`
   decorator from `core.exceptions`, consistent with all other endpoints in the
   project.
