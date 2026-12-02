# Requirements Document

## Introduction

This spec covers the rest of module M4: the alert engine `services/alert_engine.py` and the endpoint
`GET /api/v1/risk?lat=&lon=`. The first piece of M4, `services/risk_scale.py`, is already in `main`
(spec `m4-risk-scale`), and so are the M3 providers, the M2 location endpoints and the M1 recommendation
and emergency-number repositories.

Given a coordinate pair, the endpoint resolves the country, asks every provider that covers that country
for alerts, merges the results, removes duplicates, computes the overall Skull_Scale level, builds
`sources_status`, and attaches recommendations and emergency numbers. The response follows the
`/api/v1/risk` shape of `docs/api-contract.md` exactly.

The central rule is "Never fake calm" (`product.md`): level 0 is returned only when every consulted provider
answered successfully and found nothing. A failed provider never turns into a quiet map.

Consumers: the frontend (M5, first with mocks and from Hito B with this endpoint) and, later, the
notification service (M7).

### Out of scope

- Persisting alerts in Supabase (`weather_alerts`, `weather_observations`) as cache or history. The current
  schema cannot store a full HazardAlert: `weather_alerts` has no `kind`, `official_recommendation`,
  `source_url` or `area_name` column, and its `severity` column holds five text values, not 0–4. The schema
  belongs to M1. This deviates from the README line "Caché en weather_alerts y weather_observations".
  The providers already cache for 900 s in memory and the engine caches the full response (Requirement 10).
  Storing history in Supabase needs a schema extension and is to be confirmed with the team.
- A degraded mode that queries only the global providers when the location cannot be resolved. It would be a
  better product, but it needs a nullable `country_code` in the contract, which requires a PR approved by both
  teammates.
- Notifications (M7), the frontend (M5), changes to providers (M3), changes to `services/risk_scale.py`,
  changes to `docs/api-contract.md`, and changes to the Supabase schema.

### Design decisions recorded here

- **Provider selection.** The engine queries every registered provider whose `covers(country_code)` is true.
  This gives Peru: SENAMHI, Open-Meteo, USGS, GDACS. United States: NWS, Open-Meteo, USGS, GDACS. Mexico: SMN,
  Open-Meteo, USGS, GDACS. Other countries: Open-Meteo, USGS, GDACS. This deviates from the README table in two
  places: Open-Meteo is always queried (it is the global fallback in `tech.md` and the only source of
  `radiacion_uv`, an MVP hazard), and GDACS is always queried (it is the source of `ciclon_tropical`, an MVP
  hazard, and M3 already delivers it).
- **Failure level.** When there are no alerts and at least one consulted provider failed, the overall level is
  UNKNOWN_LEVEL (2), consistent with "unknown data never lowers the risk".
- **Partial results.** A provider that returns `ok=False` with alerts keeps those alerts and is reported as
  failed. A provider that returns `ok=True` with no alerts means the source was reached and found nothing.
- **Duplicates.** The duplicate key is `(source, id)`. An estimated alert is never removed because an official
  alert for the same hazard exists, since that could lower the displayed risk.
- **Output order.** Level descending, then official before estimated, then `starts_at`, then `id`.
- **Unresolvable location.** The MVP answers 503, like `/api/v1/locations/resolve`.
- **All providers failed.** The response is 200 with `alerts: []`, every `sources_status` entry with `ok: false`
  and `overall_level` 2, so that the frontend can explain what failed.
- **Provider instances.** One instance per provider is created lazily and reused for the life of the process,
  to keep each provider's own TTLCache.
- **Reuse of M2.** The endpoint reuses the same location resolution as `ResolveView`. How that logic is shared
  is a design decision, constrained by Requirement 4.

## Glossary

- **Alert_Engine**: the module `services/alert_engine.py`.
- **Risk_Endpoint**: the view served at `GET /api/v1/risk`, in `apps/alerts/views.py` and `apps/alerts/urls.py`.
- **Skull_Scale**: the 0–4 integer scale defined in `.kiro/steering/hazards.md`.
- **Level**: an `int` on the Skull_Scale.
- **UNKNOWN_LEVEL**: the constant 2 from `services/risk_scale.py`.
- **MAX_ESTIMATED_LEVEL**: the constant 3 from `services/risk_scale.py`.
- **Provider**: an object with a `name` attribute, a `covers(country_code)` method and a
  `fetch_alerts(lat, lon)` method, as defined by the `WeatherProvider` protocol in
  `integrations/weather_providers/base.py`.
- **Registered_Provider**: a Provider in the Alert_Engine registry: NWS, Open-Meteo, USGS, SENAMHI, SMN and GDACS.
- **Consulted_Provider**: a Registered_Provider whose `covers` returns true for the resolved country code.
- **HazardAlert**: the normalized alert dataclass in `integrations/weather_providers/base.py`.
- **ProviderResult**: the dataclass with `source`, `ok`, `alerts` and `error`.
- **Partial_Result**: a ProviderResult with `ok=False` that contains at least one alert.
- **Valid_Alert**: an instance of HazardAlert whose `level` is an `int` (not a `bool`) from 0 to 4, whose
  `hazard` is in `VALID_HAZARD_SLUGS`, whose `kind` is `"official"` or `"estimated"`, and whose `id`, `source`
  and `starts_at` are each a `str`.
- **Malformed_Alert**: an object that is not a Valid_Alert.
- **Expired_Alert**: a HazardAlert whose `ends_at` is not null and is earlier than the current UTC time.
- **Active_Alert**: a Valid_Alert that is not an Expired_Alert.
- **Final_Alerts**: the Active_Alerts remaining after deduplication, in output order.
- **Source_Status**: one entry of `sources_status`, with fields `source`, `ok` and `error`.
- **Provider_Status**: a Source_Status whose `source` is the name of a Consulted_Provider.
- **Auxiliary_Status**: a Source_Status whose `source` is `"recommendations"` or `"emergency_numbers"`.
- **Overall_Level**: the `overall_level` field of the response.
- **Coordinate_Key**: a latitude and longitude pair rounded to the nearest 0.05°.
- **Response_Cache**: the in-memory cache of full `/api/v1/risk` responses, keyed by Coordinate_Key.
- **Global_Deadline**: the maximum time the Alert_Engine waits for all Consulted_Providers together.
- **Dedupe**: the Alert_Engine function that removes duplicate alerts.
- **Recommendation_Repository**: `RecommendationRepository` in `apps/recommendations/repositories.py`.
- **Emergency_Repository**: `EmergencyNumberRepository` in `apps/recommendations/repositories.py`.
- **Location_Resolver**: the shared location resolution of M2 (in-memory cache, then Supabase, then Nominatim).
- **Contract**: `docs/api-contract.md`.

---

## Requirements

### Requirement 1: Risk endpoint and response shape

**User Story:** As a frontend developer, I want one endpoint that returns the risk at a point in the shape
fixed by the Contract, so that the frontend can replace its mocks with real data without changes.

#### Acceptance Criteria

1. THE Risk_Endpoint SHALL serve `GET /api/v1/risk`, registered from `apps/alerts/urls.py` and included in
   `config/urls.py` under `api/v1/`, with the route `risk` and no trailing slash.
2. WHEN a valid request is received, THE Risk_Endpoint SHALL respond with HTTP 200 and a JSON object containing
   exactly the keys `location`, `overall_level`, `updated_at`, `sources_status`, `alerts`, `recommendations`
   and `emergency_numbers`.
3. THE Risk_Endpoint SHALL set `location` to an object with the keys `lat`, `lon`, `country_code`, `region`
   and `city`.
4. THE Risk_Endpoint SHALL serialize every alert with exactly the HazardAlert fields `id`, `hazard`, `level`,
   `kind`, `source`, `title`, `description`, `official_recommendation`, `area_name`, `starts_at`, `ends_at`
   and `source_url`.
5. THE Risk_Endpoint SHALL serialize every Source_Status with exactly the keys `source`, `ok` and `error`,
   where `error` is null when `ok` is true.
6. THE Risk_Endpoint SHALL NOT change the response shape defined in the Contract.
7. THE Risk_Endpoint SHALL return `updated_at` as the UTC time at which the response was calculated, in
   ISO 8601 format with the suffix `Z`.
8. THE Risk_Endpoint SHALL use snake_case JSON keys.
9. THE Risk_Endpoint SHALL return a non-empty JSON body for every response, including errors.

### Requirement 2: Parameter validation

**User Story:** As an API client, I want clear errors for bad coordinates, so that I can fix the request.

#### Acceptance Criteria

1. IF the query parameter `lat` is absent or is not a number, THEN THE Risk_Endpoint SHALL respond with
   HTTP 400 and the body `{"error": "Missing or invalid parameter: lat"}`.
2. IF the query parameter `lon` is absent or is not a number, THEN THE Risk_Endpoint SHALL respond with
   HTTP 400 and the body `{"error": "Missing or invalid parameter: lon"}`.
3. IF `lat` is outside -90 to 90 inclusive or `lon` is outside -180 to 180 inclusive, THEN THE Risk_Endpoint
   SHALL respond with HTTP 400 and the body `{"error": "Coordinates out of range"}`.
4. IF both `lat` and `lon` are invalid, THEN THE Risk_Endpoint SHALL report the error for `lat`.
5. IF `lat` or `lon` is `nan` or `inf`, THEN THE Risk_Endpoint SHALL respond with HTTP 400 and the body
   `{"error": "Coordinates out of range"}`.

### Requirement 3: Location resolution failure

**User Story:** As a frontend developer, I want a clear error when the place cannot be identified, so that I
can offer city search instead of showing a wrong risk.

#### Acceptance Criteria

1. WHEN a valid request is received, THE Risk_Endpoint SHALL obtain `country_code`, `region` and `city` from the
   Location_Resolver.
2. IF the Location_Resolver cannot resolve the coordinates, THEN THE Risk_Endpoint SHALL respond with HTTP 503
   and the body `{"error": "Location service unavailable", "detail": <description>}`.
3. IF the Location_Resolver cannot resolve the coordinates, THEN THE Risk_Endpoint SHALL NOT query any Provider.
4. IF Supabase is unavailable while the Location_Resolver reads or writes a location, THEN THE Location_Resolver
   SHALL continue with the Nominatim result, as it does for `/api/v1/locations/resolve`.

### Requirement 4: Reuse of M2 without breaking it

**User Story:** As a maintainer, I want the risk endpoint to use the same location logic as `/resolve`, so that
both endpoints agree and M2 keeps working.

#### Acceptance Criteria

1. THE Risk_Endpoint SHALL use the same Location_Resolver logic as `GET /api/v1/locations/resolve` and SHALL NOT
   make an HTTP request to the application itself.
2. THE Risk_Endpoint SHALL NOT duplicate the cache, Supabase and Nominatim resolution code of
   `apps/locations/views.py`.
3. WHEN the change is complete, THE test suite in `tests/test_m2_foundations.py` SHALL pass without
   modification.
4. WHEN the change is complete, THE `GET /api/v1/locations/resolve` endpoint SHALL return the same status codes
   and bodies as before the change.

### Requirement 5: Provider selection

**User Story:** As the alert engine, I want to consult every provider that covers the country, so that official
sources and global fallbacks both contribute.

#### Acceptance Criteria

1. WHEN the Alert_Engine receives a country code, THE Alert_Engine SHALL consult every Registered_Provider whose
   `covers` returns true for that code.
2. WHERE the country code is `PE`, THE Alert_Engine SHALL consult SENAMHI, Open-Meteo, USGS and GDACS.
3. WHERE the country code is `US`, THE Alert_Engine SHALL consult NWS, Open-Meteo, USGS and GDACS.
4. WHERE the country code is `MX`, THE Alert_Engine SHALL consult SMN, Open-Meteo, USGS and GDACS.
5. WHERE the country code is any other value, THE Alert_Engine SHALL consult Open-Meteo, USGS and GDACS.
6. THE Alert_Engine SHALL list each Consulted_Provider exactly once in `sources_status`.
7. THE Alert_Engine SHALL NOT list a Registered_Provider that does not cover the country in `sources_status`.
8. IF `covers` of a Registered_Provider raises an exception, THEN THE Alert_Engine SHALL treat that Provider as a
   Consulted_Provider that failed, with `ok` false and an `error` that describes the exception.

### Requirement 6: Provider instances and import safety

**User Story:** As an operator, I want one reusable instance per provider and a safe import, so that provider
caches work and the project starts without credentials or network.

#### Acceptance Criteria

1. THE Alert_Engine SHALL create each Registered_Provider instance lazily, on first use.
2. THE Alert_Engine SHALL reuse the same instance of each Registered_Provider for every later request during the
   life of the process.
3. WHEN `services/alert_engine.py` is imported, THE Alert_Engine SHALL perform no network request and no
   Supabase access.
4. WHEN `python manage.py check` runs without Supabase credentials, THE project SHALL report no issues.

### Requirement 7: Parallel queries and global deadline

**User Story:** As a user, I want a fast answer even when one source is slow, so that one provider cannot block
the whole response.

#### Acceptance Criteria

1. THE Alert_Engine SHALL call `fetch_alerts` of all Consulted_Providers concurrently.
2. THE Alert_Engine SHALL wait for the Consulted_Providers no longer than the Global_Deadline.
3. THE Alert_Engine SHALL define the Global_Deadline as a named constant of 15 seconds.
4. IF a Consulted_Provider has not answered when the Global_Deadline expires, THEN THE Alert_Engine SHALL report
   that Provider with `ok` false and the `error` `"timeout"`.
5. WHEN the Global_Deadline expires, THE Alert_Engine SHALL return the results of the Providers that answered
   and SHALL NOT wait for the Providers that did not.
6. THE Alert_Engine SHALL report a timed-out Provider in `sources_status`, and SHALL NOT omit it.

### Requirement 8: Provider failures and partial results

**User Story:** As a user, I want to know when a source failed and still see the alerts that did arrive, so
that I am neither misled nor left without information.

#### Acceptance Criteria

1. WHEN a Provider returns a ProviderResult with `ok` true, THE Alert_Engine SHALL report its Source_Status with
   `ok` true and `error` null.
2. WHEN a Provider returns a ProviderResult with `ok` false, THE Alert_Engine SHALL report its Source_Status with
   `ok` false and the `error` of that ProviderResult.
3. WHEN a Provider returns a Partial_Result, THE Alert_Engine SHALL keep the Active_Alerts of that result and
   SHALL report the Provider with `ok` false.
4. IF a Provider raises an exception from `fetch_alerts`, THEN THE Alert_Engine SHALL convert it into a
   ProviderResult with `ok` false, no alerts and an `error` that describes the exception.
5. IF a Provider raises an exception from `fetch_alerts`, THEN THE Alert_Engine SHALL still return a response for
   the request.
6. IF a Provider returns an object that is not a ProviderResult, THEN THE Alert_Engine SHALL treat that Provider
   as failed with an `error` that states the result type was invalid.
7. IF every Consulted_Provider fails, THEN THE Risk_Endpoint SHALL respond with HTTP 200, `alerts` empty,
   every Provider_Status with `ok` false and `overall_level` 2.
8. IF a ProviderResult has an `alerts` attribute that is not a `list`, THEN THE Alert_Engine SHALL treat that
   Provider as failed with an `error` that states the result was invalid.

### Requirement 9: Alert validation and expiry

**User Story:** As the alert engine, I want to reject bad or outdated alerts, so that they never reach the user
and never count as calm.

#### Acceptance Criteria

1. IF an alert is a Malformed_Alert, THEN THE Alert_Engine SHALL discard that alert.
2. IF a Provider returns at least one Malformed_Alert, THEN THE Alert_Engine SHALL report that Provider with
   `ok` false and an `error` that states how many alerts were discarded and why.
3. IF a Provider returns a Malformed_Alert alongside Valid_Alerts, THEN THE Alert_Engine SHALL keep the
   Valid_Alerts.
4. IF a `level` is a `bool`, a non-integer number, a string, null, or outside 0 to 4, THEN THE Alert_Engine
   SHALL classify the alert as a Malformed_Alert.
5. IF a `hazard` is not in `VALID_HAZARD_SLUGS`, THEN THE Alert_Engine SHALL classify the alert as a
   Malformed_Alert.
6. IF a `kind` is not `"official"` or `"estimated"`, THEN THE Alert_Engine SHALL classify the alert as a
   Malformed_Alert.
7. IF an alert is an Expired_Alert, THEN THE Alert_Engine SHALL discard that alert without marking its Provider
   as failed.
8. IF an `ends_at` value cannot be parsed as an ISO 8601 UTC timestamp, THEN THE Alert_Engine SHALL treat the
   alert as not expired and SHALL keep it.
9. WHEN an alert has `ends_at` equal to null, THE Alert_Engine SHALL treat the alert as not expired.
10. THE Alert_Engine SHALL NOT modify the `official_recommendation` of any alert.
11. IF an alert is not an instance of HazardAlert, or its `id`, `source` or `starts_at` is not a `str`, THEN THE
    Alert_Engine SHALL classify the alert as a Malformed_Alert.
12. IF a `hazard` value is not a `str`, THEN THE Alert_Engine SHALL classify the alert as a Malformed_Alert
    without raising an exception.
13. IF an `ends_at` value is a `str` without a UTC offset or `Z` suffix, THEN THE Alert_Engine SHALL interpret it
    as UTC.
14. IF an `ends_at` value is not a `str` and not null, THEN THE Alert_Engine SHALL treat the alert as not expired
    and SHALL keep it.

### Requirement 10: Estimated-alert cap

**User Story:** As a maintainer, I want the engine to enforce the level-3 cap on estimated alerts, so that
level 4 stays reserved for official alerts even if a provider has a bug.

#### Acceptance Criteria

1. WHEN an Active_Alert has `kind` equal to `"estimated"`, THE Alert_Engine SHALL set its `level` to the result
   of `cap_estimated` applied to its `level`.
2. THE Alert_Engine SHALL leave the `level` of an Active_Alert with `kind` equal to `"official"` unchanged.
3. THE Alert_Engine SHALL NOT return an alert with `kind` equal to `"estimated"` and `level` greater than
   MAX_ESTIMATED_LEVEL.

### Requirement 11: Deduplication and ordering

**User Story:** As a user, I want each alert shown once and in a stable, useful order, so that the screen does
not flicker or repeat.

#### Acceptance Criteria

1. THE Dedupe function SHALL treat two alerts as duplicates when their `source` and `id` are equal.
2. WHEN two duplicates have different levels, THE Dedupe function SHALL keep the alert with the higher `level`.
3. WHEN two duplicates have the same level, THE Dedupe function SHALL keep one of them by a deterministic rule
   that does not depend on input order.
4. THE Dedupe function SHALL NOT remove an alert of `kind` `"estimated"` because an alert of `kind`
   `"official"` for the same hazard exists.
5. FOR ALL lists of alerts x, Dedupe applied to the result of Dedupe of x SHALL return the same list as Dedupe
   of x (idempotence).
6. THE Alert_Engine SHALL order the Final_Alerts by `level` descending, then `kind` with `"official"` before
   `"estimated"`, then `starts_at` ascending, then `id` ascending.
7. FOR ALL lists of alerts x and every permutation y of x, the Final_Alerts computed from y SHALL equal the
   Final_Alerts computed from x (determinism).
8. THE Dedupe function SHALL return a list whose length is less than or equal to the length of its input.

### Requirement 12: Overall level

**User Story:** As a user, I want one number that tells me how serious the situation is, and I want it never to
say "calm" because data was missing.

#### Acceptance Criteria

1. WHEN the Final_Alerts list contains an alert with `level` greater than MIN_LEVEL, THE Alert_Engine SHALL set
   the Overall_Level to the maximum `level` of the Final_Alerts.
2. WHEN the Final_Alerts list is empty and at least one Provider_Status exists and every Provider_Status has `ok` true, THE Alert_Engine SHALL set the Overall_Level to MIN_LEVEL (0).
3. IF the Final_Alerts list is empty and at least one Provider_Status has `ok` false, THEN THE Alert_Engine SHALL
   set the Overall_Level to UNKNOWN_LEVEL.
4. WHEN the Final_Alerts list contains an alert with `level` greater than MIN_LEVEL and some Provider_Status has `ok` false, THE Alert_Engine SHALL set
   the Overall_Level to the maximum `level` of the Final_Alerts.
5. THE Alert_Engine SHALL return an Overall_Level that is an `int` from 0 to 4, and not a `bool`.
6. THE Alert_Engine SHALL NOT use an Auxiliary_Status to decide whether the Overall_Level is 0.
7. FOR ALL sets of Final_Alerts, THE Overall_Level SHALL be greater than or equal to the level of every alert in
   the Final_Alerts.
8. IF no Provider was consulted, THEN THE Alert_Engine SHALL set the Overall_Level to UNKNOWN_LEVEL.
9. IF the maximum `level` of the Final_Alerts is MIN_LEVEL (0) and at least one Provider_Status has `ok` false,
   THEN THE Alert_Engine SHALL set the Overall_Level to UNKNOWN_LEVEL.
10. WHEN the maximum `level` of the Final_Alerts is MIN_LEVEL (0) and at least one Provider_Status exists and every Provider_Status has `ok` true, THE
    Alert_Engine SHALL set the Overall_Level to MIN_LEVEL.

### Requirement 13: Recommendations and emergency numbers

**User Story:** As a user, I want to know what to do and whom to call, so that I can act on the alert.

#### Acceptance Criteria

1. THE Risk_Endpoint SHALL look up recommendations only for the distinct `hazard` slugs present in the
   Final_Alerts, using `Recommendation_Repository.get_by_slug_and_country` with the resolved country code.
2. THE Risk_Endpoint SHALL set `recommendations` to an object keyed by hazard slug, where each value has the keys
   `before`, `during`, `after` and `source`.
3. WHEN `get_by_slug_and_country` returns no data for a slug, THE Risk_Endpoint SHALL omit that slug from
   `recommendations`.
4. WHEN the Final_Alerts list is empty, THE Risk_Endpoint SHALL return `recommendations` as an empty object.
5. THE Risk_Endpoint SHALL set `emergency_numbers` to the list returned by
   `Emergency_Repository.list_by_country` for the resolved country code, with each item having the keys `label`
   and `number`.
6. IF the recommendation lookup raises an exception, THEN THE Risk_Endpoint SHALL return `recommendations` as an
   empty object and SHALL add an Auxiliary_Status with `source` `"recommendations"`, `ok` false and an `error`
   that describes the failure.
7. IF the emergency-number lookup raises an exception, THEN THE Risk_Endpoint SHALL return `emergency_numbers` as
   an empty list and SHALL add an Auxiliary_Status with `source` `"emergency_numbers"`, `ok` false and an
   `error` that describes the failure.
8. IF Supabase is not configured when the Risk_Endpoint looks up recommendations or emergency numbers, THEN THE
   Risk_Endpoint SHALL respond with HTTP 200 and apply Acceptance Criteria 6 and 7.
9. THE Risk_Endpoint SHALL access recommendations and emergency numbers only through the repositories, and SHALL
   NOT call `supabase.table()` directly.
10. THE Risk_Endpoint SHALL NOT use the results of the recommendation or emergency-number lookups to change
    `alerts` or `overall_level`.

### Requirement 14: Response cache

**User Story:** As an operator, I want repeated requests for the same area answered from memory, so that sources
are not overloaded and the response is fast.

#### Acceptance Criteria

1. THE Alert_Engine SHALL store complete responses in the Response_Cache, keyed by Coordinate_Key.
2. WHEN a request arrives for a Coordinate_Key with a cached response that has not expired, THE Risk_Endpoint
   SHALL return the cached `sources_status`, `alerts`, `overall_level`, `recommendations`, `emergency_numbers`
   and `updated_at` without calling any Provider.
3. THE Alert_Engine SHALL expire a cached response in which every Provider_Status has `ok` true after 600
   seconds.
4. IF at least one Provider_Status has `ok` false, THEN THE Alert_Engine SHALL expire the cached response after
   60 seconds.
5. IF at least one Auxiliary_Status has `ok` false, THEN THE Alert_Engine SHALL expire the cached response after
   60 seconds.
6. WHEN a response is served from the Response_Cache, THE Risk_Endpoint SHALL return the `location.lat` and
   `location.lon` of the current request.
7. IF the Location_Resolver fails, THEN THE Risk_Endpoint SHALL NOT store anything in the Response_Cache.
8. THE Alert_Engine SHALL expose a function that clears the Response_Cache, so that tests are isolated.

### Requirement 15: Never raise

**User Story:** As the frontend, I want the endpoint to answer with JSON whatever the providers do, so that the
UI can always explain the state.

#### Acceptance Criteria

1. FOR ALL combinations of ProviderResults, including exceptions, timeouts, Malformed_Alerts, Partial_Results
   and empty results, THE Alert_Engine SHALL return a response without raising an exception.
2. FOR ALL such combinations, THE Alert_Engine SHALL return an Overall_Level that is an `int` from 0 to 4.
3. IF an unexpected exception occurs inside the Alert_Engine outside a Provider call, THEN THE Risk_Endpoint
   SHALL respond with HTTP 503 and the body `{"error": "Risk engine unavailable", "detail": <description>}`.
4. IF Supabase is unavailable while the Location_Resolver runs, THEN THE Risk_Endpoint SHALL NOT respond with an
   empty body.

### Requirement 16: Conventions and boundaries

**User Story:** As a maintainer, I want the new code to follow the project rules, so that it fits the codebase.

#### Acceptance Criteria

1. THE Alert_Engine and the Risk_Endpoint SHALL use Python type hints and `from __future__ import annotations`.
2. THE Alert_Engine SHALL NOT use the Django ORM, Django models or migrations.
3. THE Alert_Engine SHALL NOT import Django, Supabase, or any HTTP client.
4. THE Alert_Engine SHALL obtain every level conversion from `services/risk_scale.py` and SHALL NOT define its own
   scale.
5. THE Risk_Endpoint SHALL NOT change `docs/api-contract.md`, `services/risk_scale.py` or any module in
   `integrations/weather_providers/`.
6. THE Risk_Endpoint SHALL NOT contain a Supabase service key or any other secret in code.

### Requirement 17: Verification by tests

**User Story:** As a reviewer, I want automated tests for the engine and the endpoint, so that the invariants in
`hazards.md` are checked on every change.

#### Acceptance Criteria

1. THE test suite SHALL use fake providers, which are classes with `name`, `covers` and `fetch_alerts`, and SHALL
   NOT make network calls or read from Supabase.
2. THE test suite for the endpoint SHALL use `APIClient` with the engine, the Location_Resolver and the
   repositories patched, and SHALL NOT make HTTP calls.
3. THE test suite SHALL include a Hypothesis property asserting that, when the Final_Alerts list contains an alert with `level` greater than MIN_LEVEL, the Overall_Level equals the maximum `level` of the Final_Alerts.
4. THE test suite SHALL include a Hypothesis property asserting that, with no Final_Alerts, the Overall_Level is
   0 when every Provider_Status is `ok` true, and exactly 2 when at least one is `ok` false. The property is
   stated for non-empty lists of Provider_Status.
5. THE test suite SHALL include a Hypothesis property asserting that no alert of `kind` `"estimated"` in the
   output has a level above 3.
6. THE test suite SHALL include Hypothesis properties asserting that Dedupe is idempotent and that the output is
   identical for any permutation of the input.
7. THE test suite SHALL include a Hypothesis property asserting that, for any generated combination of
   ProviderResults (including exceptions, Malformed_Alerts, Partial_Results and `alerts` that is not a list), the engine does not raise and
   returns an `int` Overall_Level from 0 to 4.
8. THE test suite SHALL include a Hypothesis property asserting that every Consulted_Provider appears exactly once
   in `sources_status`.
9. THE test suite SHALL include example-based tests for: provider selection for PE, US, MX and another country;
   a Provider that raises; a timeout; a Partial_Result; an Expired_Alert; a Malformed_Alert; all Providers
   failing; failure of recommendations; failure of emergency numbers; the cache TTLs; and the 400 and 503
   responses.
10. THE test suite SHALL include example-based tests that a Partial_Result keeps its alerts and its Provider is
    reported with `ok` false.
11. THE test suite SHALL include a test that `services/alert_engine.py` imports without network or Supabase
    access.
12. WHEN the change is complete, THE full test suite, which has 359 tests before this change, SHALL pass with no
    test removed or weakened, and `python manage.py check` SHALL report no issues.
13. THE tests SHALL live in `tests/test_m4_alert_engine.py`.
14. THE test suite SHALL include an example-based test that, when no Provider is consulted, the Overall_Level is
    2.
15. THE test suite SHALL include an example-based test that, when the Final_Alerts contain only alerts of level 0
    and at least one Provider_Status has `ok` false, the Overall_Level is 2.
