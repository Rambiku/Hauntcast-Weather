# Implementation Plan: M4 · Alert Engine and `/api/v1/risk`

## Overview

Implement the second and last piece of M4: the alert engine `services/alert_engine.py` and the endpoint
`GET /api/v1/risk?lat=&lon=`. The work starts with a behavior-preserving refactor of M2
(`resolve_location` extracted inside `apps/locations/views.py`), then builds the engine in small steps,
then the view and the route, and finally the tests, a real-data check and the log entry.

The code in tasks 1 to 3 is the exact code from `design.md`. Nothing is added outside the design.
`services/alert_engine.py` already exists as an empty file, so task 2.1 fills it. The engine imports no
Django, Supabase or HTTP client, and provider classes are imported lazily inside `_build_registry()`.
Persistence in Supabase is out of scope (see `requirements.md`).

## Tasks

- [x] 1. Refactor M2: extract `resolve_location` without changing behavior
  - [x] 1.1 Extract `resolve_location(lat, lon)` in `apps/locations/views.py`
    - Add the function in the same module, above `SupabaseConnectionView`, with the exact code from the design (Components and Interfaces → `apps/locations/views.py`)
    - Replace the body of `ResolveView.get` after validation with a call to `resolve_location`, keeping `@handle_supabase_unavailable`, the three validation checks and the `ExternalServiceError` → 503 conversion
    - Keep `reverse_geocode`, `search_cities`, `_location_repo` and `_country_repo` defined and imported in `apps.locations.views`, because `tests/test_m2_foundations.py` patches those dotted paths
    - Do not modify `tests/test_m2_foundations.py`, `SupabaseConnectionView` or `SearchView`
    - _Requirements: 3.1, 3.4, 4.1, 4.2, 4.3, 4.4_

  - [x] 1.2 Checkpoint - M2 still green before continuing
    - Run `python -m pytest tests/test_m2_foundations.py -q` and confirm it passes
    - Run `python manage.py check` and confirm no issues
    - Ensure all tests pass, ask the user if questions arise.
    - _Requirements: 4.3, 4.4, 6.4_

- [x] 2. Implement `services/alert_engine.py`
  - [x] 2.1 Add module header, constants, dataclasses, registry and provider selection
    - Write the module docstring, `from __future__ import annotations`, imports, `__all__`, `GLOBAL_DEADLINE_SECONDS = 15.0`, `RESPONSE_CACHE_TTL_OK = 600` and `RESPONSE_CACHE_TTL_DEGRADED = 60`
    - Define the `Provider` protocol, `SourceStatus` and `AlertsResult`
    - Define `_registry`, `_registry_lock`, `_build_registry` (provider imports only inside this function), `get_registry` (double-checked locking, `providers=` injection), `reset_registry` and `select_providers`
    - Import nothing from Django, Supabase or an HTTP client at module scope
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 6.1, 6.2, 6.3, 7.3, 16.1, 16.2, 16.3, 16.4_

  - [x] 2.2 Add `_safe_fetch` and `fetch_all` with the global deadline
    - Define `_safe_fetch` (exception, non-`ProviderResult` and non-list `alerts` become failed results; `error` normalized to `str | None`)
    - Define `fetch_all` with `deadline_seconds: float | None = None` read at call time, an explicit `ThreadPoolExecutor` never used as a context manager, `wait(timeout=...)`, `"timeout"` results for unfinished providers, and `shutdown(wait=False, cancel_futures=True)`
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.8, 15.1_

  - [x] 2.3 Add validation, expiry and the estimated-level cap
    - Define `_is_valid_level`, `_is_malformed` (strict, `isinstance(str)` check on `hazard` before the slug lookup), `validate_alerts`, `_parse_utc`, `drop_expired` and `apply_estimated_cap` (uses `dataclasses.replace` and `cap_estimated`)
    - Import `VALID_HAZARD_SLUGS` from `apps.weather.constants` and the level constants from `services.risk_scale`
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8, 9.9, 9.10, 9.11, 9.12, 9.13, 9.14, 10.1, 10.2, 10.3, 16.4_

  - [x] 2.4 Add deduplication, ordering and the overall level
    - Define `_total_key`, `_winner_key`, `dedupe`, `sort_alerts` and `compute_overall_level` exactly as in the design
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9, 12.10_

  - [x] 2.5 Add `compute_alerts` and the response cache
    - Define `compute_alerts` (injection of `providers`, `now` and `deadline_seconds`; only Provider_Status entries reach `compute_overall_level`; a failed provider with malformed alerts keeps both errors)
    - Define `_response_cache`, `_response_cache_key` (uses `round_coords` from `integrations.weather_providers.cache`), `get_cached_response`, `set_cached_response` and `clear_response_cache`
    - _Requirements: 1.5, 8.2, 8.3, 9.2, 12.6, 14.1, 14.2, 14.3, 14.4, 14.5, 14.8, 15.1, 15.2_

  - [x] 2.6 Checkpoint - Engine imports without `httpx`
    - Run `python -c "import sys, services.alert_engine; assert 'httpx' not in sys.modules"` and confirm it prints no error
    - Run `python manage.py check` and confirm no issues
    - Ensure all tests pass, ask the user if questions arise.
    - _Requirements: 6.3, 6.4, 16.3_

- [x] 3. Add the risk endpoint and its route
  - [x] 3.1 Create `apps/alerts/views.py` and `apps/alerts/urls.py`
    - Write `RiskView` with the exact code from the design: parameter validation (including `nan` and `inf`), `resolve_location` imported from `apps.locations.views`, response cache lookup with the current request's `lat` and `lon`, `compute_alerts`, recommendations only for the distinct slugs of the Final_Alerts, emergency numbers, auxiliary statuses on failure, assembly of the seven contract keys, and the last-resort 503 guard
    - Do not use `@handle_supabase_unavailable` on `RiskView`; do not call `supabase.table()` directly
    - Write `apps/alerts/urls.py` with `path("risk", RiskView.as_view(), name="risk")`
    - Do not modify `apps/alerts/repositories.py` or `docs/api-contract.md`
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.7, 1.8, 1.9, 2.1, 2.2, 2.3, 2.4, 2.5, 3.1, 3.2, 3.3, 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 13.7, 13.8, 13.9, 13.10, 14.6, 14.7, 15.3, 15.4, 16.1, 16.2, 16.5, 16.6_

  - [x] 3.2 Register the route in `config/urls.py`
    - Add `path("api/v1/", include("apps.alerts.urls"))` after the existing entries
    - _Requirements: 1.1_

- [x] 4. Checkpoint - Project starts and the current suite is green
  - Run `python manage.py check` and confirm no issues
  - Run `python -m pytest tests/ -q` and confirm the whole current suite passes (359 tests before this change)
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 4.3, 6.4, 17.12_

- [x] 5. Write `tests/test_m4_alert_engine.py`
  - [x] 5.1 Create the file with fakes, strategies and provider-selection tests
    - Start with `from __future__ import annotations` and type hints
    - Define `FakeProvider` (`name`, `covers_result`, `fetch_result`, `sleep_seconds`) and the Hypothesis strategies: valid alerts (small id and source spaces to force collisions), malformed alerts (bad level, `bool` level, bad hazard, list-valued hazard, bad kind, non-`HazardAlert` objects) and `ends_at` variants (none, with `Z`, without offset, not a `str`, unparseable)
    - Add example tests for provider selection for PE, US, MX and another country using fake providers that mirror the real `covers` rules, and a test that every consulted provider appears exactly once in `sources_status`
    - No network calls and no Supabase access
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 17.1, 17.9, 17.13_

  - [x] 5.2 Write example tests for the engine
    - Cover: a provider that raises; a Partial_Result keeps its alerts and its provider is reported `ok` false; an Expired_Alert is dropped without failing its provider; a Malformed_Alert is dropped and reported; all providers failing gives `alerts` empty and level 2; no provider consulted gives level 2; only level-0 alerts with a failed source gives level 2
    - Cover: `ends_at` without offset read as UTC; `ends_at` not a `str` kept; unhashable `hazard` is malformed; a non-`HazardAlert` object is malformed; `alerts` equal to `None` marks the provider failed; a failed provider with malformed alerts keeps both errors
    - Cover: the global deadline with `deadline_seconds=0.2` and a provider that sleeps 2 seconds (reported `"timeout"`, other providers' results kept); two alerts with the same `id` and different `source` give the same order for both input orders; the registry is built once under concurrent calls to `get_registry()`
    - _Requirements: 6.2, 7.4, 7.5, 7.6, 8.2, 8.3, 8.4, 8.7, 8.8, 9.1, 9.2, 9.7, 9.11, 9.12, 9.13, 9.14, 11.6, 11.7, 12.8, 12.9, 17.9, 17.10, 17.14, 17.15_

  - [x] 5.3 Write endpoint tests and the import test
    - Use `APIClient(SERVER_NAME="localhost")` and patch names in `apps.alerts.views` (`resolve_location`, `alert_engine.compute_alerts`, the cache functions, `_recommendation_repo`, `_emergency_repo`); call `clear_response_cache()` in a fixture
    - Cover: 400 for `lat`, `lon`, range and `nan`; 503 when the location cannot be resolved, with no provider queried and nothing cached; recommendations failure and emergency-numbers failure each give 200 with an auxiliary status; Supabase not configured gives 200; an unexpected exception gives 503 `Risk engine unavailable`; the seven response keys and the alert and status shapes
    - Cover the cache: a hit skips the engine; TTL 600 s when everything is ok and 60 s when a provider or auxiliary status failed; `location.lat` and `location.lon` are those of the current request on both the uncached and the cached response
    - Add `test_import_has_no_httpx`, running `python -c "import sys, services.alert_engine; assert 'httpx' not in sys.modules"` in a subprocess
    - _Requirements: 1.2, 1.3, 1.4, 1.5, 1.9, 2.1, 2.2, 2.3, 2.4, 2.5, 3.2, 3.3, 6.3, 13.6, 13.7, 13.8, 14.2, 14.3, 14.4, 14.5, 14.6, 14.7, 15.3, 17.2, 17.9, 17.11_

  - [x]* 5.4 Write property test for the overall level
    - **Property 1: Overall level reflects the final alert set, never fakes calm**
    - Label with `# Feature: m4-alert-engine, Property 1: ...` and use `@settings(max_examples=100)` at least
    - Status lists include the empty list
    - **Validates: Requirements 12.1, 12.2, 12.3, 12.4, 12.5, 12.7, 12.8, 12.9, 12.10, 17.3, 17.4**

  - [x]* 5.5 Write property test for the estimated cap
    - **Property 2: Estimated alerts never exceed the cap; official alerts are untouched**
    - Label with `# Feature: m4-alert-engine, Property 2: ...` and use `@settings(max_examples=100)` at least
    - **Validates: Requirements 10.1, 10.2, 10.3, 17.5**

  - [x]* 5.6 Write property tests for deduplication and ordering
    - **Property 3: Dedupe is idempotent and independent of input order**
    - Label with `# Feature: m4-alert-engine, Property 3: ...` and use `@settings(max_examples=100)` at least
    - Generator includes duplicates that differ only in `area_name`, `source_url` or `official_recommendation`, and alerts with the same `id` and different `source`; use `st.permutations`
    - **Validates: Requirements 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 17.6**

  - [x]* 5.7 Write property test for the engine never raising
    - **Property 4: The engine never raises and always returns a valid overall level**
    - Label with `# Feature: m4-alert-engine, Property 4: ...` and use `@settings(max_examples=100)` at least; use `deadline_seconds=0.2` so slow cases run fast
    - Provider sets may be empty; outcomes include exceptions, wrong result types, `alerts` that is not a list, malformed alerts and timeouts
    - **Validates: Requirements 15.1, 15.2, 8.4, 8.6, 8.7, 8.8, 9.11, 9.12, 9.13, 9.14, 17.7**

  - [x]* 5.8 Write property tests for validation and expiry
    - **Property 5: Validation and expiry keep exactly the Active_Alerts**
    - Label with `# Feature: m4-alert-engine, Property 5: ...` and use `@settings(max_examples=100)` at least
    - `now` is drawn both naive and aware
    - **Validates: Requirements 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8, 9.9, 9.11, 9.12, 9.13, 9.14**

  - [x]* 5.9 Write property test for `sources_status` coverage
    - **Property 6: Every consulted provider appears exactly once in `sources_status`**
    - Label with `# Feature: m4-alert-engine, Property 6: ...` and use `@settings(max_examples=100)` at least
    - `covers_result` drawn from true, false and an exception
    - **Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 17.8**

  - [x]* 5.10 Write property test for missing data never giving level 0
    - **Property 7: Missing data never produces level 0**
    - Label with `# Feature: m4-alert-engine, Property 7: ...` and use `@settings(max_examples=100)` at least
    - Runs through `compute_alerts` with no providers, or with level-0 alerts and at least one failed provider
    - **Validates: Requirements 12.8, 12.9, 17.14, 17.15**

- [x] 6. Final checkpoint - Full suite green
  - Run `python -m pytest tests/test_m4_alert_engine.py -v`
  - Run `python -m pytest tests/ -q` and confirm the whole suite passes with no test removed or weakened
  - Run `python manage.py check` and confirm no issues
  - If a Hypothesis property fails, do not weaken the test: report the counterexample and decide whether it is a bug in the code; note any real bug for the log in task 8
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 4.3, 6.4, 17.12_

- [x] 7. Verify against real data without a running server
  - Create a temporary script inside the project that uses `APIClient(SERVER_NAME="localhost")` against the real code, with no server process, for Arequipa (-16.409, -71.537), Miami (25.762, -80.192), Ciudad de México (19.433, -99.133) and Madrid (40.416, -3.703)
  - For each city print `overall_level`, every `sources_status` entry with `ok` and `error`, the number of alerts, and the elapsed time of the first call and of the second call (served from the cache; it must be well under 3 seconds)
  - Write the output to a file inside the project, read it, then delete both the script and the output file
  - If a real source is down, note it; that is the case `sources_status` exists for and not an engine failure
  - Do not start background processes and do not print or store secrets
  - _Requirements: 1.2, 7.2, 8.7, 14.2_

- [x] 8. Add a dated entry to `docs/bitacora-kiro.md`
  - Read the file first and append to the end; do not overwrite existing entries
  - Write the entry in Spanish, dated 29 de noviembre de 2026, under a heading for the spec `m4-alert-engine`
  - Record what Kiro did: the complete spec, the M2 refactor that did not break `tests/test_m2_foundations.py`, and the engine and endpoint
  - Record that the design review found code faults before implementation, fixed in requirements and design: datetimes without timezone, non-hashable `hazard`, a deadline that could not be patched because of a default argument, a duplicate tie-break that depended on input order, fake calm with zero providers or with only level-0 alerts, and the coordinates of the M2 cache
  - Record the result of the real-data check from task 7, including any source that was down
  - Record honestly whether the Hypothesis properties found a bug during implementation; if none did, say so
  - Record the decision not to persist alerts in Supabase and why: `weather_alerts` cannot store a full `HazardAlert`, and the schema belongs to M1
  - _Requirements: 17.12_

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP; only the Hypothesis property tests (5.4 to 5.10) are optional. All other tasks are required.
- Each task references specific requirements from `requirements.md` for traceability.
- On Windows, run `python` (not `python3`) for all commands.
- Do not run `git commit`, `git push` or open a PR; the team commits and pushes. Suggested branch: `m4/alert-engine`. Suggested commit message: `feat: add alert engine and /api/v1/risk endpoint`.
- Do not modify `docs/api-contract.md`, `services/risk_scale.py`, `tests/test_m2_foundations.py` or anything in `integrations/weather_providers/`.
- Use no Django ORM and no real keys; tests make no network calls and no Supabase access.
- Tasks 2.1 to 2.5 all write to `services/alert_engine.py`, and tasks 5.1 to 5.10 all write to `tests/test_m4_alert_engine.py`, so each runs in its own wave.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["2.1"] },
    { "id": 3, "tasks": ["2.2"] },
    { "id": 4, "tasks": ["2.3"] },
    { "id": 5, "tasks": ["2.4"] },
    { "id": 6, "tasks": ["2.5"] },
    { "id": 7, "tasks": ["2.6"] },
    { "id": 8, "tasks": ["3.1"] },
    { "id": 9, "tasks": ["3.2"] },
    { "id": 10, "tasks": ["4"] },
    { "id": 11, "tasks": ["5.1"] },
    { "id": 12, "tasks": ["5.2"] },
    { "id": 13, "tasks": ["5.3"] },
    { "id": 14, "tasks": ["5.4"] },
    { "id": 15, "tasks": ["5.5"] },
    { "id": 16, "tasks": ["5.6"] },
    { "id": 17, "tasks": ["5.7"] },
    { "id": 18, "tasks": ["5.8"] },
    { "id": 19, "tasks": ["5.9"] },
    { "id": 20, "tasks": ["5.10"] },
    { "id": 21, "tasks": ["6"] },
    { "id": 22, "tasks": ["7"] },
    { "id": 23, "tasks": ["8"] }
  ]
}
```
