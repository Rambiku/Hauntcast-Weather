# Design Document — M4: Alert Engine

## Overview

This design covers the second and last piece of M4: `services/alert_engine.py` and the endpoint
`GET /api/v1/risk?lat=&lon=`, served by `apps/alerts/views.py` and `apps/alerts/urls.py`. M3's
providers, `services/risk_scale.py` (spec `m4-risk-scale`) and M2's location endpoints already exist
and are not modified by this spec.

Given a coordinate pair, the flow is: validate parameters, resolve the country/region/city, check an
in-memory response cache, ask every provider that covers that country for alerts (in parallel, under a
global deadline), validate and normalize what comes back, deduplicate and order the result, compute the
overall Skull Scale level, attach recommendations and emergency numbers, and return the exact shape
fixed by `docs/api-contract.md`.

The guiding rule is "never fake calm" (`product.md`): level 0 is returned only when every consulted
provider answered successfully and found nothing active. A provider that fails, times out, or returns
garbage never turns into a quiet map — it turns into `UNKNOWN_LEVEL` (2) when there are no other active
alerts, and into a visible `sources_status` entry either way.

Two design choices anchor the rest of the document, both confirmed by the user and taken as given:

- **No Supabase persistence of alerts.** `weather_alerts` cannot represent a full `HazardAlert` today
  (see requirements.md "Out of scope"). Caching is in-process only, in both the providers (already
  built, 900 s) and the engine/endpoint (this spec, 600 s / 60 s).
- **Open-Meteo and GDACS are always consulted**, in addition to the country-specific official source,
  because they are the only sources of two MVP hazards (`radiacion_uv`, `ciclon_tropical`) and the
  global fallback mandated by `tech.md`.

## Architecture

### Ownership boundary: engine vs. view

`services/alert_engine.py` owns only the *alerts* half of the response: provider selection, concurrent
fetch, validation, expiry, the estimated-level cap, deduplication, ordering and the overall level. It
has **no** dependency on Django, Supabase, or any HTTP client (Requirement 16.3), so it can be imported
and unit-tested in total isolation. The *response* cache (Requirement 14) also lives in this module,
because the cached object is the full `/api/v1/risk` payload — including recommendations and emergency
numbers — and `services/` is the natural home for a cache keyed by coordinates that both the engine and
the view need to agree on. The module stays Django-free: the cache is a plain dict keyed by strings.

`apps/alerts/views.py` owns everything *else*: parameter validation (byte-for-byte consistent with
`ResolveView`), calling the shared `resolve_location` helper from M2, checking the response cache before
and populating it after calling the engine, calling the two recommendation/emergency repositories, and
assembling the seven top-level keys of the contract. This mirrors the existing M2 convention where the
view is a thin orchestrator over pure helpers and repositories.

### Reusing M2 without touching its tests

The coordinate → `{country_code, region, city}` logic currently lives inline inside `ResolveView.get` in
`apps/locations/views.py`. `tests/test_m2_foundations.py` patches these exact dotted paths and must not
be modified:

- `apps.locations.views.reverse_geocode`
- `apps.locations.views._location_repo.find_by_rounded_coords`
- `apps.locations.views._country_repo.find_by_iso_code`
- `apps.locations.views.search_cities`
- `apps.locations.cache.location_cache` (used directly, not patched)

Moving this logic to a new module (e.g. `services/location_resolver.py`) would re-bind those names and
silently break every patch in that test file, because `unittest.mock.patch` patches the name in the
module where it is *looked up*, not where it is defined. The design instead extracts a same-module
function `resolve_location(lat, lon) -> dict` inside `apps/locations/views.py`, built from the exact
steps `ResolveView.get` already performs (cache → Supabase read → Nominatim → Supabase write → cache),
and has `ResolveView.get` call it after validation. All five patched names stay defined in
`apps.locations.views` exactly as today, so `test_m2_foundations.py` is unaffected (Requirement 4.3).
`apps/alerts/views.py` imports `resolve_location` from `apps.locations.views` — a deliberate
cross-app import, justified below in **Components and Interfaces**, rather than introducing a third
module that would have to re-export the same patchable names.

`ResolveView.get` itself keeps its `@handle_supabase_unavailable` decorator and its parameter validation
untouched; only the body after validation is replaced by a call to `resolve_location`, with the
`ExternalServiceError → 503` conversion also kept at that layer. Response codes and bodies for
`GET /api/v1/locations/resolve` are therefore unchanged (Requirement 4.4).

### Request flow — `GET /api/v1/risk`

```mermaid
flowchart TD
    A[GET /api/v1/risk?lat&lon] --> B[RiskView.get]
    B --> C{Validate lat/lon}
    C -- invalid --> D[400 Bad Request]
    C -- valid --> E[resolve_location lat, lon]
    E -- ExternalServiceError --> F[503 Location service unavailable]
    E -- ok --> G[round_coords to Coordinate_Key]
    G --> H{Response_Cache hit and fresh?}
    H -- hit --> I[Patch location.lat/lon to current request]
    I --> Z[200 response]
    H -- miss --> J["engine.compute_alerts(country_code, lat, lon)"]
    J --> J1[select_providers by country_code]
    J1 --> J2[fetch_alerts concurrently, Global_Deadline]
    J2 --> J3[validate_alerts: drop Malformed_Alerts]
    J3 --> J4["drop_expired(alerts, now)"]
    J4 --> J5[apply_estimated_cap]
    J5 --> J6[dedupe by source,id]
    J6 --> J7[sort_alerts]
    J7 --> J8[compute_overall_level]
    J8 --> K[RecommendationRepository per distinct hazard slug]
    K -- error --> K1[recommendations = {}, Auxiliary_Status ok=false]
    K --> L[EmergencyNumberRepository.list_by_country]
    L -- error --> L1[emergency_numbers = [], Auxiliary_Status ok=false]
    K1 --> M[Assemble 7-key response]
    L1 --> M
    K --> M
    L --> M
    M --> N[Store in Response_Cache if location resolved]
    N --> Z
```

### Sequence diagram — global deadline

```mermaid
sequenceDiagram
    participant V as RiskView
    participant E as alert_engine.fetch_all
    participant X as ThreadPoolExecutor
    participant P1 as Provider A (fast)
    participant P2 as Provider B (slow, sleeps 20s)

    V->>E: fetch_all(providers, lat, lon)
    E->>X: submit fetch_alerts for each provider
    X->>P1: fetch_alerts()
    X->>P2: fetch_alerts()
    P1-->>X: ProviderResult(ok=True)
    Note over E,X: futures.wait(timeout=GLOBAL_DEADLINE_SECONDS)
    E->>X: shutdown(wait=False, cancel_futures=True)
    Note over P2: still running past the 15s deadline;<br/>its own httpx timeout (10s per call) or<br/>cancellation ends it eventually, result discarded
    E-->>V: {A: ok=True alerts=[...], B: ok=False error="timeout"}
```

The executor is never used as a context manager. `ThreadPoolExecutor.__exit__` calls
`shutdown(wait=True)`, which would block until every submitted task finishes — defeating the deadline
for exactly the slow provider the deadline exists to protect against. Instead the design creates the
executor explicitly, submits every task, waits with an explicit `timeout`, and then calls
`shutdown(wait=False, cancel_futures=True)` so the call returns immediately. A thread that is already
past `future.result()` extraction keeps running in the background until it finishes (bounded in practice
by each provider's own 10 s `httpx` timeout) or until `cancel_futures` cancels it before it starts; its
result, if any, is simply never read.

### Module layout

```
apps/alerts/
  views.py   — RiskView (new)
  urls.py    — "risk" route (new)
  repositories.py — WeatherAlertRepository (unchanged, unused by this spec)
apps/locations/
  views.py   — ResolveView refactored to call resolve_location (new helper, same module)
services/
  alert_engine.py — provider registry, concurrent fetch, validation, dedupe, ordering,
                     overall level, response cache (new, currently empty)
config/
  urls.py    — + apps.alerts.urls include
```

## Components and Interfaces

### `apps/locations/views.py` — extracted `resolve_location`

Only the diff is shown; `SupabaseConnectionView` and `SearchView` are untouched.

```python
# apps/locations/views.py
from __future__ import annotations

import logging

from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from core.exceptions import handle_supabase_unavailable
from core.supabase_client import SupabaseNotConfiguredError, get_client

from .cache import location_cache, normalize_query, round_coords
from .external import ExternalServiceError, reverse_geocode, search_cities
from .repositories import CountryRepository, LocationRepository

logger = logging.getLogger(__name__)

# Module-level singletons — created once at import time.
_country_repo = CountryRepository()
_location_repo = LocationRepository()


def resolve_location(lat: float, lon: float) -> dict:
    """Resolve a coordinate pair to {lat, lon, country_code, region, city}.

    Shared by ResolveView (M2) and RiskView (M4) so both endpoints agree and
    so M4 does not duplicate the cache / Supabase / Nominatim logic
    (Requirement 4.1, 4.2). Order: in-memory cache -> Supabase read
    (non-critical) -> Nominatim -> Supabase write (non-critical) -> cache.

    Raises:
        ExternalServiceError: when Nominatim fails. Supabase failures are
            logged and swallowed; they never prevent a result here.
    """
    r_lat, r_lon = round_coords(lat, lon)
    cache_key = f"resolve:{r_lat}:{r_lon}"

    cached = location_cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        row = _location_repo.find_by_rounded_coords(r_lat, r_lon)
    except Exception as exc:  # noqa: BLE001 - Supabase read is non-critical
        logger.warning("Supabase location read failed (non-critical): %s", exc)
        row = None

    if row is not None:
        country_code = (row.get("countries") or {}).get("iso_code", "")
        result = {
            "lat": lat,
            "lon": lon,
            "country_code": country_code,
            "region": row.get("region", ""),
            "city": row.get("name", ""),
        }
        location_cache.set(cache_key, result)
        return result

    geo = reverse_geocode(lat, lon)  # raises ExternalServiceError on failure

    result = {
        "lat": lat,
        "lon": lon,
        "country_code": geo["country_code"],
        "region": geo["region"],
        "city": geo["city"],
    }

    try:
        country_row = _country_repo.find_by_iso_code(geo["country_code"])
        if country_row:
            _location_repo.upsert_location(
                country_id=country_row["id"],
                name=geo["city"],
                region=geo["region"],
                latitude=r_lat,
                longitude=r_lon,
            )
        else:
            logger.warning(
                "Country %s not found in countries table; skipping location upsert.",
                geo["country_code"],
            )
    except Exception as exc:  # noqa: BLE001 - Supabase write is non-critical
        logger.warning("Supabase location write failed (non-critical): %s", exc)

    location_cache.set(cache_key, result)
    return result


class SupabaseConnectionView(APIView):
    """Test endpoint to verify Supabase connectivity (from M0, unchanged)."""

    @handle_supabase_unavailable
    def get(self, request):
        try:
            result = get_client().table("countries").select("*").limit(5).execute()
            return Response({
                "success": True,
                "message": "Conexión con Supabase exitosa",
                "data": result.data,
            })
        except SupabaseNotConfiguredError:
            raise
        except Exception as e:
            return Response(
                {"success": False, "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class ResolveView(APIView):
    """GET /api/v1/locations/resolve?lat=&lon=

    Resolves a coordinate pair to country, region and city. Delegates to
    resolve_location(); validation and the ExternalServiceError -> 503
    conversion stay in the view, unchanged from before this spec.
    """

    @handle_supabase_unavailable
    def get(self, request: Request) -> Response:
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

        try:
            result = resolve_location(lat, lon)
        except ExternalServiceError as exc:
            return Response(
                {"error": "Location service unavailable", "detail": exc.detail},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(result)


class SearchView(APIView):
    """GET /api/v1/locations/search?q=  — unchanged from before this spec."""

    def get(self, request: Request) -> Response:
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

        norm_q = normalize_query(q)
        cache_key = f"search:{norm_q}"

        cached = location_cache.get(cache_key)
        if cached is not None:
            return Response(cached)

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

- `resolve_location` raises `ExternalServiceError` rather than returning an optional, so both call
  sites (`ResolveView` and `RiskView`) convert it to their own 503 body with one `try/except`, instead
  of re-checking a sentinel.
- The cross-app import (`apps.alerts.views` importing from `apps.locations.views`) is intentional and
  documented here rather than hidden: `structure.md` assigns `apps/locations` ownership of location
  logic, and the alternative — a third shared module — would have broken the exact patch targets
  `test_m2_foundations.py` depends on (Requirement 4.3), which outweighs the minor cross-app coupling.

### `services/alert_engine.py`

```python
# services/alert_engine.py
"""Provider selection, concurrent fetch, validation, dedupe, ordering and the
overall Skull Scale level for GET /api/v1/risk.

This module has NO Django, Supabase or HTTP-client dependency (Requirement
16.3): importing it performs no network access and no disk I/O beyond the
pure-Python standard library. Provider classes (which DO import httpx) are
imported lazily inside _build_registry(), never at module scope, so that
`import services.alert_engine` never imports `httpx`.
"""
from __future__ import annotations

import dataclasses
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

from apps.weather.constants import VALID_HAZARD_SLUGS
from integrations.weather_providers.base import HazardAlert, ProviderResult
from integrations.weather_providers.cache import round_coords
from services.risk_scale import MAX_LEVEL, MIN_LEVEL, UNKNOWN_LEVEL, cap_estimated

__all__ = [
    "GLOBAL_DEADLINE_SECONDS",
    "RESPONSE_CACHE_TTL_OK",
    "RESPONSE_CACHE_TTL_DEGRADED",
    "SourceStatus",
    "AlertsResult",
    "select_providers",
    "fetch_all",
    "validate_alerts",
    "drop_expired",
    "apply_estimated_cap",
    "dedupe",
    "sort_alerts",
    "compute_overall_level",
    "compute_alerts",
    "get_registry",
    "reset_registry",
    "get_cached_response",
    "set_cached_response",
    "clear_response_cache",
]

GLOBAL_DEADLINE_SECONDS: float = 15.0
RESPONSE_CACHE_TTL_OK: int = 600      # all provider + auxiliary statuses ok
RESPONSE_CACHE_TTL_DEGRADED: int = 60  # at least one status failed


class Provider(Protocol):
    """Structural type satisfied both by real providers and test fakes."""

    name: str

    def covers(self, country_code: str) -> bool: ...

    def fetch_alerts(self, lat: float, lon: float) -> ProviderResult: ...


@dataclasses.dataclass
class SourceStatus:
    source: str
    ok: bool
    error: str | None


@dataclasses.dataclass
class AlertsResult:
    """Output of compute_alerts: the "alerts half" of the /risk response."""

    alerts: list[HazardAlert]
    sources_status: list[SourceStatus]
    overall_level: int


# ---------------------------------------------------------------------------
# Provider registry (Requirement 6) — lazy, memoized, httpx-free at import time
# ---------------------------------------------------------------------------

_registry: dict[str, Provider] | None = None
_registry_lock = threading.Lock()


def _build_registry() -> dict[str, Provider]:
    """Import provider classes and construct one instance of each.

    Imports are local to this function (not at module scope) so that
    `import services.alert_engine` never imports httpx or any provider
    module. Called at most once per process; see get_registry().
    """
    from integrations.weather_providers.gdacs import GDACSProvider
    from integrations.weather_providers.nws import NWSProvider
    from integrations.weather_providers.open_meteo import OpenMeteoProvider
    from integrations.weather_providers.senamhi import SENAMHIProvider
    from integrations.weather_providers.smn import SMNProvider
    from integrations.weather_providers.usgs import USGSProvider

    providers: list[Provider] = [
        SENAMHIProvider(),
        NWSProvider(),
        SMNProvider(),
        OpenMeteoProvider(),
        USGSProvider(),
        GDACSProvider(),
    ]
    return {p.name: p for p in providers}


def get_registry(providers: dict[str, Provider] | None = None) -> dict[str, Provider]:
    """Return the memoized provider registry, building it on first call.

    Args:
        providers: when given, used verbatim instead of the real registry
            and NOT memoized. This is the injection point tests use to pass
            fake providers (Requirement 17.1) without touching module state.
    """
    global _registry
    if providers is not None:
        return providers
    if _registry is None:
        # Double-checked locking: Django's development server is multithreaded,
        # so two simultaneous first requests must not each build a registry
        # (that would discard one set of provider instances and their caches).
        with _registry_lock:
            if _registry is None:
                _registry = _build_registry()
    return _registry


def reset_registry() -> None:
    """Drop the memoized registry so the next get_registry() rebuilds it.

    Used by tests that need a clean provider cache between cases.
    """
    global _registry
    with _registry_lock:
        _registry = None


# ---------------------------------------------------------------------------
# Provider selection (Requirement 5)
# ---------------------------------------------------------------------------

def select_providers(
    country_code: str, registry: dict[str, Provider]
) -> tuple[list[Provider], list[SourceStatus]]:
    """Return (consulted providers, failed-at-selection statuses).

    A provider whose covers() raises is treated as consulted and failed
    (Requirement 5.8): it is NOT in the first list, but IS represented by a
    SourceStatus with ok=False in the second list, carried through to the
    final sources_status by fetch_all.
    """
    consulted: list[Provider] = []
    failed: list[SourceStatus] = []
    for provider in registry.values():
        try:
            if provider.covers(country_code):
                consulted.append(provider)
        except Exception as exc:  # noqa: BLE001 - provider code, must not propagate
            failed.append(
                SourceStatus(source=provider.name, ok=False, error=f"covers() raised: {exc}")
            )
    return consulted, failed


# ---------------------------------------------------------------------------
# Concurrent fetch with a global deadline (Requirement 7)
# ---------------------------------------------------------------------------

def _safe_fetch(provider: Provider, lat: float, lon: float) -> ProviderResult:
    """Call provider.fetch_alerts, converting any exception to a failed result.

    Satisfies Requirement 8.4: a provider must never be allowed to raise
    into the engine, regardless of what WeatherProvider.fetch_alerts promises.
    """
    try:
        result = provider.fetch_alerts(lat, lon)
    except Exception as exc:  # noqa: BLE001 - provider code, must not propagate
        return ProviderResult(source=provider.name, ok=False, alerts=[], error=str(exc))

    if not isinstance(result, ProviderResult):
        # Requirement 8.6: a non-ProviderResult return value is itself a failure.
        return ProviderResult(
            source=provider.name,
            ok=False,
            alerts=[],
            error=f"invalid result type: {type(result).__name__}",
        )
    if not isinstance(result.alerts, list):
        # Requirement 8.8: alerts=None, a tuple, a generator... all invalid.
        return ProviderResult(
            source=provider.name,
            ok=False,
            alerts=[],
            error="invalid result: alerts is not a list",
        )
    # Normalize error to str | None so SourceStatus always serializes cleanly.
    error = None if result.error is None else str(result.error)
    return ProviderResult(
        source=provider.name, ok=bool(result.ok), alerts=result.alerts, error=error
    )


def fetch_all(
    providers: list[Provider],
    lat: float,
    lon: float,
    deadline_seconds: float | None = None,
) -> dict[str, ProviderResult]:
    """Call fetch_alerts on every provider concurrently, bounded by a deadline.

    deadline_seconds=None means "use GLOBAL_DEADLINE_SECONDS", read at CALL
    time. A default of `= GLOBAL_DEADLINE_SECONDS` would be bound when the
    function is defined, so patching the constant in a test would have no
    effect (Requirement 7.3).

    Returns one ProviderResult per provider, keyed by provider.name. A
    provider that has not completed when the deadline expires is reported as
    ok=False, error="timeout" and its thread is abandoned (not awaited): the
    executor is NOT used as a context manager because __exit__ would call
    shutdown(wait=True) and block for the very provider the deadline exists
    to bound. See design.md "Sequence diagram - global deadline".
    """
    if not providers:
        return {}

    timeout = GLOBAL_DEADLINE_SECONDS if deadline_seconds is None else deadline_seconds
    executor = ThreadPoolExecutor(max_workers=len(providers))
    future_to_provider: dict[Future, Provider] = {
        executor.submit(_safe_fetch, provider, lat, lon): provider for provider in providers
    }

    done, not_done = wait(future_to_provider.keys(), timeout=timeout)

    results: dict[str, ProviderResult] = {}
    for future in done:
        provider = future_to_provider[future]
        results[provider.name] = future.result()

    for future in not_done:
        provider = future_to_provider[future]
        results[provider.name] = ProviderResult(
            source=provider.name, ok=False, alerts=[], error="timeout"
        )

    executor.shutdown(wait=False, cancel_futures=True)
    return results


# ---------------------------------------------------------------------------
# Validation (Requirement 9)
# ---------------------------------------------------------------------------

def _is_valid_level(level: Any) -> bool:
    if isinstance(level, bool):
        return False
    if not isinstance(level, int):
        return False
    return MIN_LEVEL <= level <= MAX_LEVEL


def _is_malformed(alert: object) -> bool:
    """Return True when alert is not a Valid_Alert (Requirement 9.4-9.6, 9.11, 9.12).

    Strict and never raises. `isinstance(alert, HazardAlert)` rejects any
    foreign object up front (9.11). `hazard` is checked with isinstance(str)
    BEFORE the `in VALID_HAZARD_SLUGS` test, because that test hashes the
    value and an unhashable one (a list) would raise TypeError (9.12).
    `kind` is compared against a tuple, which uses equality and does not
    require hashability. `id`, `source` and `starts_at` must be str because
    dedupe/sort_alerts compare them.
    """
    if not isinstance(alert, HazardAlert):
        return True
    return (
        not _is_valid_level(alert.level)
        or not isinstance(alert.hazard, str)
        or alert.hazard not in VALID_HAZARD_SLUGS
        or alert.kind not in ("official", "estimated")
        or not isinstance(alert.id, str)
        or not isinstance(alert.source, str)
        or not isinstance(alert.starts_at, str)
    )


def validate_alerts(
    alerts: list[object], source: str
) -> tuple[list[HazardAlert], SourceStatus | None]:
    """Split alerts into Valid_Alerts and report malformed ones.

    Returns (valid_alerts, status) where status is None when every alert was
    valid, or a SourceStatus(ok=False) describing how many were discarded and
    why when at least one Malformed_Alert was found (Requirement 9.2). Valid
    alerts are always kept even when some siblings are malformed (9.3).
    """
    valid: list[HazardAlert] = []
    malformed_count = 0
    for alert in alerts:
        if _is_malformed(alert):
            malformed_count += 1
        else:
            valid.append(alert)

    if malformed_count == 0:
        return valid, None

    status = SourceStatus(
        source=source,
        ok=False,
        error=f"discarded {malformed_count} malformed alert(s): invalid level, hazard or kind",
    )
    return valid, status


def _parse_utc(value: object) -> datetime | None:
    """Parse an ISO 8601 timestamp into an aware datetime, or return None.

    None covers "absent", "not a str" and "unparseable"; all three are
    treated as "not expired" by drop_expired (Requirement 9.8, 9.9, 9.14).
    A string without offset or Z is interpreted as UTC (9.13). Without that
    normalization, fromisoformat returns a naive datetime and comparing it
    with an aware `now` raises TypeError.
    """
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def drop_expired(alerts: list[HazardAlert], now: datetime) -> list[HazardAlert]:
    """Return alerts whose ends_at is null, unparseable, or not yet passed.

    `now` is a parameter (not datetime.now()) so callers and tests control
    time explicitly (Requirement 9.7-9.9, 9.13, 9.14). A naive `now` is
    treated as UTC so the comparison below can never mix naive and aware.
    """
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    kept: list[HazardAlert] = []
    for alert in alerts:
        ends_at = _parse_utc(getattr(alert, "ends_at", None))
        if ends_at is not None and ends_at < now:
            continue  # Expired_Alert: discarded, does not mark source failed
        kept.append(alert)
    return kept


def apply_estimated_cap(alerts: list[HazardAlert]) -> list[HazardAlert]:
    """Cap 'estimated' alerts to MAX_ESTIMATED_LEVEL; leave 'official' as-is.

    Requirement 10.1-10.3. Returns new HazardAlert instances (immutable
    update via dataclasses.replace) rather than mutating in place.
    """
    result: list[HazardAlert] = []
    for alert in alerts:
        if alert.kind == "estimated":
            result.append(dataclasses.replace(alert, level=cap_estimated(alert.level)))
        else:
            result.append(alert)
    return result


# ---------------------------------------------------------------------------
# Deduplication and ordering (Requirement 11)
# ---------------------------------------------------------------------------

def _total_key(alert: HazardAlert) -> tuple[str, ...]:
    """Tuple of repr() of EVERY dataclass field, in declaration order.

    Two alerts have equal _total_key if and only if every field is equal
    (repr is used so that None and str values, or any odd value, compare
    without a TypeError). It is therefore a total order key: if the keys tie,
    the alerts are identical and it does not matter which one is kept.
    """
    return tuple(repr(getattr(alert, f.name)) for f in dataclasses.fields(alert))


def _winner_key(alert: HazardAlert) -> tuple:
    """Pick the winner among duplicates: higher level, then official, then total key."""
    return (alert.level, alert.kind == "official", _total_key(alert))


def dedupe(alerts: list[HazardAlert]) -> list[HazardAlert]:
    """Remove duplicates keyed by (source, id); keep the higher level.

    Idempotent and independent of input order (Requirement 11.3, 11.5, 11.7):
    the winner is the maximum by _winner_key, never "whichever arrived first".
    Duplicates that differ only in area_name, source_url or
    official_recommendation are still separated by _total_key.
    """
    best: dict[tuple[str, str], HazardAlert] = {}
    for alert in alerts:
        key = (alert.source, alert.id)
        current = best.get(key)
        if current is None or _winner_key(alert) > _winner_key(current):
            best[key] = alert
    return list(best.values())


def sort_alerts(alerts: list[HazardAlert]) -> list[HazardAlert]:
    """Order by level desc, official first, starts_at, source, id, then total key.

    The key is total: after (source, id), which is unique after dedupe, the
    _total_key resolves any remaining tie, so the output does not depend on
    input order (Requirement 11.6, 11.7).
    """
    return sorted(
        alerts,
        key=lambda a: (-a.level, a.kind != "official", a.starts_at, a.source, a.id, _total_key(a)),
    )


# ---------------------------------------------------------------------------
# Overall level (Requirement 12)
# ---------------------------------------------------------------------------

def compute_overall_level(
    final_alerts: list[HazardAlert], provider_statuses: list[SourceStatus]
) -> int:
    """Overall Skull Scale level (Requirement 12.1-12.10).

    - max level when any alert has level > MIN_LEVEL (12.1, 12.4, 12.7);
    - UNKNOWN_LEVEL when the max is 0 (or there are no alerts) and either no
      provider was consulted or at least one Provider_Status failed
      (12.3, 12.8, 12.9);
    - MIN_LEVEL only with at least one status and all of them ok (12.2, 12.10).

    A level-0 alert cannot hide a failed source, and an empty status list
    never means calm. Auxiliary statuses (recommendations/emergency_numbers)
    are never passed in here (12.6); callers pass Provider_Status only.
    """
    top = max((a.level for a in final_alerts), default=MIN_LEVEL)
    if top > MIN_LEVEL:
        return top
    if not provider_statuses or any(not s.ok for s in provider_statuses):
        return UNKNOWN_LEVEL
    return MIN_LEVEL


# ---------------------------------------------------------------------------
# Orchestration: the "alerts half" of the response (Requirement 1, 5, 7-12)
# ---------------------------------------------------------------------------

def compute_alerts(
    country_code: str,
    lat: float,
    lon: float,
    providers: dict[str, Provider] | None = None,
    now: datetime | None = None,
    deadline_seconds: float | None = None,
) -> AlertsResult:
    """Run the full alerts pipeline for one request and return the result.

    Args:
        providers: injection point for fake providers in tests; defaults to
            the real memoized registry via get_registry().
        now: injection point for the expiry clock in tests; defaults to the
            current UTC time.
        deadline_seconds: injection point for the global deadline; None uses
            GLOBAL_DEADLINE_SECONDS (read at call time, so it is patchable).
    """
    registry = get_registry(providers)
    now = now or datetime.now(timezone.utc)

    consulted, selection_failures = select_providers(country_code, registry)
    raw_results = fetch_all(consulted, lat, lon, deadline_seconds)

    # Provider_Status only (including covers() failures); auxiliary statuses
    # are added later by the view and never reach compute_overall_level (12.6).
    statuses: list[SourceStatus] = list(selection_failures)
    all_valid: list[HazardAlert] = []

    for provider in consulted:
        result = raw_results[provider.name]
        valid, malformed_status = validate_alerts(result.alerts, provider.name)
        all_valid.extend(valid)

        if malformed_status is None:
            statuses.append(SourceStatus(source=provider.name, ok=result.ok, error=result.error))
        elif result.ok or result.error is None:
            statuses.append(malformed_status)
        else:
            # Provider already failed: keep its own error and append ours (8.2, 9.2).
            statuses.append(
                SourceStatus(
                    source=provider.name,
                    ok=False,
                    error=f"{result.error}; {malformed_status.error}",
                )
            )

    active = drop_expired(all_valid, now)
    capped = apply_estimated_cap(active)
    deduped = dedupe(capped)
    final_alerts = sort_alerts(deduped)
    overall_level = compute_overall_level(final_alerts, statuses)

    return AlertsResult(alerts=final_alerts, sources_status=statuses, overall_level=overall_level)


# ---------------------------------------------------------------------------
# Response cache (Requirement 14) — full /risk payloads, owned by the engine
# ---------------------------------------------------------------------------

_response_cache: dict[str, dict[str, Any]] = {}


def _response_cache_key(lat: float, lon: float) -> str:
    r_lat, r_lon = round_coords(lat, lon)
    return f"risk:{r_lat}:{r_lon}"


def get_cached_response(lat: float, lon: float) -> dict[str, Any] | None:
    """Return a cached /risk payload for this Coordinate_Key, or None.

    None is returned both on a true miss and on an expired entry; expired
    entries are evicted eagerly. Uses round_coords from
    integrations.weather_providers.cache (import-safe, no Django) rather
    than apps.locations.cache, to keep services/ free of an apps/ dependency.
    """
    key = _response_cache_key(lat, lon)
    entry = _response_cache.get(key)
    if entry is None:
        return None
    if time.monotonic() >= entry["expires_at"]:
        del _response_cache[key]
        return None
    return entry["value"]


def set_cached_response(lat: float, lon: float, value: dict[str, Any], degraded: bool) -> None:
    """Store value for this Coordinate_Key with the appropriate TTL.

    degraded=True (any provider or auxiliary status failed) uses the short
    60s TTL (Requirement 14.4-14.5); degraded=False uses the 600s TTL
    (14.3). Callers must NOT call this when location resolution failed
    (14.7) — RiskView enforces that by only calling this after a successful
    resolve_location().
    """
    ttl = RESPONSE_CACHE_TTL_DEGRADED if degraded else RESPONSE_CACHE_TTL_OK
    key = _response_cache_key(lat, lon)
    _response_cache[key] = {"value": value, "expires_at": time.monotonic() + ttl}


def clear_response_cache() -> None:
    """Drop every cached /risk response. Used by tests for isolation."""
    _response_cache.clear()
```

**Design decisions:**

- `_build_registry` is the *only* function in the module that imports a provider class, and it is
  never called at import time — only lazily from `get_registry()`, which the view calls on the first
  real request. This keeps `import services.alert_engine` free of `httpx` (verified by a dedicated
  test; see Testing Strategy).
- `get_registry(providers=...)` and the `providers=` / `now=` parameters of `compute_alerts` are the
  single injection seam tests use. There is no separate "test mode" flag; passing an explicit dict
  simply bypasses the memoized singleton for that call, matching the pattern already used by
  `round_coords` in `integrations/weather_providers/cache.py`.
- `dataclasses.replace` is used in `apply_estimated_cap` instead of mutating `alert.level` in place,
  consistent with `HazardAlert` being a plain, not-frozen dataclass whose fields other call sites may
  still be holding references to (e.g. the raw `ProviderResult.alerts` list returned by a provider's
  internal cache).
- `_winner_key` (which duplicate survives) and `sort_alerts`'s key (display order) are intentionally
  different tuples, but both end in `_total_key`, the `repr` of every dataclass field. That makes
  both keys total: two alerts tie only if they are identical in every field, so the result never
  depends on input order (Requirements 11.3, 11.7). An earlier draft claimed that "`id asc` already
  provides totality"; that is false, because two alerts from different sources can share an `id`,
  and two duplicates can differ only in `area_name`, `source_url` or `official_recommendation`.
- Validation is strict (`isinstance(alert, HazardAlert)`, `hazard` is a `str`, `id`/`source`/`starts_at`
  are `str`) and never raises. Since `validate_alerts` is the only way alerts enter the rest of the
  pipeline, `drop_expired`, `apply_estimated_cap` (`dataclasses.replace`), `dedupe`, `sort_alerts` and
  `dataclasses.asdict` in the view only ever see well-formed `HazardAlert` objects and cannot fail on
  odd input.
- `_parse_utc` and `drop_expired` normalize naive datetimes to UTC on both sides of the comparison,
  and a non-`str` `ends_at` is kept as "not expired". Mixing naive and aware datetimes would raise
  `TypeError`.
- `fetch_all` and `compute_alerts` take `deadline_seconds: float | None = None` and read
  `GLOBAL_DEADLINE_SECONDS` at call time, so tests can pass a short deadline or patch the constant.
- `compute_alerts` passes only Provider_Status entries (provider results and `covers()` failures) to
  `compute_overall_level`. When a provider reports `ok=False` and also returns malformed alerts, its
  status keeps the provider's own error and appends the validation error.

### `apps/alerts/views.py`

```python
# apps/alerts/views.py
from __future__ import annotations

import dataclasses
import logging
import math
from datetime import datetime, timezone

from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.locations.external import ExternalServiceError
from apps.locations.views import resolve_location
from apps.recommendations.repositories import EmergencyNumberRepository, RecommendationRepository
from services import alert_engine

logger = logging.getLogger(__name__)

_recommendation_repo = RecommendationRepository()
_emergency_repo = EmergencyNumberRepository()


class RiskView(APIView):
    """GET /api/v1/risk?lat=&lon=

    Orchestrates location resolution, the alert engine, and the two
    recommendation/emergency repositories into the exact shape fixed by
    docs/api-contract.md. Deliberately does NOT use
    @handle_supabase_unavailable: a Supabase outage while fetching
    recommendations or emergency numbers must degrade to an Auxiliary_Status,
    not a blanket 503 (Requirement 13.6-13.8), unlike ResolveView where
    Supabase sits on a path that legitimately has no fallback.
    """

    def get(self, request: Request) -> Response:
        # 1. Parameter validation — identical messages/order to ResolveView.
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

        if (
            math.isnan(lat) or math.isnan(lon) or math.isinf(lat) or math.isinf(lon)
            or not (-90 <= lat <= 90) or not (-180 <= lon <= 180)
        ):
            return Response(
                {"error": "Coordinates out of range"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            return self._handle(lat, lon)
        except Exception as exc:  # noqa: BLE001 - last-resort guard, Requirement 15.3
            logger.exception("Unexpected error computing risk for (%s, %s)", lat, lon)
            return Response(
                {"error": "Risk engine unavailable", "detail": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

    def _handle(self, lat: float, lon: float) -> Response:
        # 2. Location resolution — reused from M2, no HTTP self-call.
        try:
            location = resolve_location(lat, lon)
        except ExternalServiceError as exc:
            return Response(
                {"error": "Location service unavailable", "detail": exc.detail},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # 3. Response cache.
        cached = alert_engine.get_cached_response(lat, lon)
        if cached is not None:
            cached = dict(cached)
            cached["location"] = {**cached["location"], "lat": lat, "lon": lon}
            return Response(cached)

        # 4. Alert engine.
        alerts_result = alert_engine.compute_alerts(location["country_code"], lat, lon)

        # 5. Recommendations — only for distinct hazard slugs in Final_Alerts.
        recommendations: dict = {}
        aux_statuses: list[alert_engine.SourceStatus] = []
        try:
            slugs = sorted({a.hazard for a in alerts_result.alerts})
            for slug in slugs:
                data = _recommendation_repo.get_by_slug_and_country(
                    slug, location["country_code"]
                )
                if data is not None:
                    recommendations[slug] = data
        except Exception as exc:  # noqa: BLE001 - Requirement 13.6
            recommendations = {}
            aux_statuses.append(
                alert_engine.SourceStatus(
                    source="recommendations", ok=False, error=str(exc)
                )
            )

        # 6. Emergency numbers.
        emergency_numbers: list = []
        try:
            emergency_numbers = _emergency_repo.list_by_country(location["country_code"])
        except Exception as exc:  # noqa: BLE001 - Requirement 13.7
            emergency_numbers = []
            aux_statuses.append(
                alert_engine.SourceStatus(
                    source="emergency_numbers", ok=False, error=str(exc)
                )
            )

        # 7. Assemble the 7-key contract response.
        all_statuses = alerts_result.sources_status + aux_statuses
        response_body = {
            "location": {
                # lat/lon of THIS request: resolve_location returns the dict cached
                # by M2 for the 0.05° cell, holding the first request's coordinates (14.6).
                "lat": lat,
                "lon": lon,
                "country_code": location["country_code"],
                "region": location["region"],
                "city": location["city"],
            },
            "overall_level": alerts_result.overall_level,
            "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sources_status": [dataclasses.asdict(s) for s in all_statuses],
            "alerts": [dataclasses.asdict(a) for a in alerts_result.alerts],
            "recommendations": recommendations,
            "emergency_numbers": emergency_numbers,
        }

        # 8. Store in cache (never when location resolution failed — it
        #    already returned above in that case, so reaching here implies
        #    a successful resolution; Requirement 14.7).
        degraded = any(not s.ok for s in all_statuses)
        alert_engine.set_cached_response(lat, lon, response_body, degraded=degraded)

        return Response(response_body)
```

**Design decisions:**

- Parameter validation duplicates `ResolveView`'s three checks (lat, lon, range) rather than factoring
  them into a shared helper. Requirement 16.5 forbids changing `services/risk_scale.py` or the provider
  modules, but says nothing against a small validation helper; it is kept duplicated here deliberately
  because Requirement 4 only requires `resolve_location` (the *location logic*) to be shared, and
  duplicating ~10 lines of validation avoids a second cross-cutting dependency between `apps.alerts`
  and `apps.locations` beyond `resolve_location` itself.
- `nan`/`inf` are checked explicitly before the range comparison because `float("nan") <= 90` is
  `False` either way in Python, which already satisfies Requirement 2.5 — the explicit `math.isnan` /
  `math.isinf` check is kept anyway to make the intent self-documenting rather than relying on IEEE 754
  comparison semantics an future reader might not expect.
- Recommendation lookups are sequential, not threaded. With the response cache hot (the common case
  after the first request per area), this code path is skipped entirely; on a cold cache there are at
  most ~23 distinct hazard slugs, each a single indexed Supabase query, well inside the README's "under
  3 s with cache" target which is about the *cached* path. Threading here would add complexity
  (another `ThreadPoolExecutor`, another partial-failure story) for a cold-path optimization that is not
  required by any acceptance criterion; sequential code is kept for now and flagged as an easy future
  optimization if profiling shows otherwise.
- `cached["location"]` is rebuilt with the current request's `lat`/`lon` (Requirement 14.6) by copying
  the dict rather than mutating the cached object in place, so a second concurrent cache hit never sees
  a half-updated value from another thread.

### `apps/alerts/urls.py` (new)

```python
# apps/alerts/urls.py
from django.urls import path

from .views import RiskView

urlpatterns = [
    path("risk", RiskView.as_view(), name="risk"),
]
```

### `config/urls.py` (modified)

```python
"""URL configuration for Hauntcast Weather."""
from django.urls import include, path

urlpatterns = [
    path("api/v1/locations/", include("apps.locations.urls")),
    path("api/v1/", include("apps.weather.urls")),
    path("api/v1/", include("apps.recommendations.urls")),
    path("api/v1/", include("apps.alerts.urls")),
]
```

## Data Models

No new Supabase table is introduced (persistence is explicitly out of scope — see Overview). The
engine operates on the existing `HazardAlert` / `ProviderResult` dataclasses from
`integrations/weather_providers/base.py` (unchanged) and introduces two new in-process dataclasses,
both local to `services/alert_engine.py`:

```python
@dataclasses.dataclass
class SourceStatus:
    source: str
    ok: bool
    error: str | None

@dataclasses.dataclass
class AlertsResult:
    alerts: list[HazardAlert]
    sources_status: list[SourceStatus]
    overall_level: int
```

`SourceStatus` serializes via `dataclasses.asdict` directly into the `sources_status` array of the
contract (`source`, `ok`, `error` — Requirement 1.5). `AlertsResult` is an internal engine-to-view
handoff object, never serialized itself; the view reads its three fields individually when assembling
the response.

### Response shape (unchanged, from `docs/api-contract.md`)

```json
{
  "location": {"lat": -16.409, "lon": -71.537, "country_code": "PE", "region": "Arequipa", "city": "Arequipa"},
  "overall_level": 3,
  "updated_at": "2026-11-21T14:00:00Z",
  "sources_status": [{"source": "senamhi", "ok": true, "error": null}],
  "alerts": [{"id": "...", "hazard": "huayco", "level": 3, "kind": "official", "source": "senamhi",
              "title": "...", "description": "...", "official_recommendation": "...",
              "area_name": "...", "starts_at": "...", "ends_at": "...", "source_url": "..."}],
  "recommendations": {"huayco": {"before": ["..."], "during": ["..."], "after": ["..."], "source": "INDECI"}},
  "emergency_numbers": [{"label": "Fire Department (Bomberos)", "number": "116"}]
}
```

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a
system — essentially, a formal statement about what the system should do. Properties serve as the
bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Overall level reflects the final alert set, never fakes calm

*For any* list of Final_Alerts (levels 0 to 4) and *for any* list of Provider_Status values (possibly
empty): if some alert has `level > 0`, `compute_overall_level` returns the maximum `level`, regardless
of failed statuses; otherwise it returns `UNKNOWN_LEVEL` (2) when the status list is empty or at least
one status has `ok=False`, and `MIN_LEVEL` (0) when there is at least one status and all have `ok=True`.
The result is an `int` from 0 to 4 and is greater than or equal to every alert's level.

**Validates: Requirements 12.1, 12.2, 12.3, 12.4, 12.5, 12.7, 12.8, 12.9, 12.10, 17.3, 17.4**

### Property 2: Estimated alerts never exceed the cap; official alerts are untouched

*For any* list of Valid_Alerts, after `apply_estimated_cap`: every alert with `kind == "estimated"` has
`level <= MAX_ESTIMATED_LEVEL`, and every alert with `kind == "official"` has the same `level` it had
before the call.

**Validates: Requirements 10.1, 10.2, 10.3**

### Property 3: Dedupe is idempotent and independent of input order

*For any* list of Valid_Alerts `x`: `dedupe(dedupe(x))` returns the same list (as a set of
`(source, id)` keys with the same chosen alert per key) as `dedupe(x)`, and its length is at most
`len(x)`. *For any* list `x` and *for any* permutation `y` of `x`: `sort_alerts(dedupe(y))` equals
`sort_alerts(dedupe(x))`. The generator must produce (a) duplicates `(source, id)` that differ only in
`area_name`, `source_url` or `official_recommendation`, and (b) alerts with the same `id` and different
`source`, so that every tie-break path is exercised.

**Validates: Requirements 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 17.6**

### Property 4: The engine never raises and always returns a valid overall level

*For any* combination of per-provider behaviors drawn from {a valid `ProviderResult` with any mix of
valid/malformed/expired alerts, a raised exception, an object that is not a `ProviderResult`, a
`ProviderResult` whose `alerts` is `None` or not a list, or a fetch that exceeds the deadline}, and
*for any* alert drawn from {valid, level 0, level outside 0 to 4 or `bool`, an object that is not a
`HazardAlert`, `hazard` unhashable (a list) or not a `str`, `ends_at` without offset, `ends_at` not a
`str`, `ends_at` unparseable}, including an empty set of providers, `compute_alerts` does not raise, and
its `overall_level` is a plain `int` (not `bool`) in `[0, 4]`.

**Validates: Requirements 15.1, 15.2, 8.4, 8.6, 8.7, 8.8, 9.11, 9.12, 9.13, 9.14, 17.7**

### Property 5: Validation and expiry keep exactly the Active_Alerts

*For any* list of arbitrary objects, `validate_alerts` never raises, returns exactly those that are
`HazardAlert` instances with `level` an `int` (not `bool`) from 0 to 4, `hazard` a `str` in
`VALID_HAZARD_SLUGS`, `kind` `"official"` or `"estimated"`, and `id`, `source` and `starts_at` `str`,
unchanged, and reports a failed `SourceStatus` if and only if at least one input was malformed.
*For any* list of Valid_Alerts and *for any* reference time `now` (naive or aware), `drop_expired`
never raises and keeps exactly the alerts whose `ends_at` is `None`, not a `str`, unparseable, or a
timestamp `>= now` (a string without offset or `Z` is read as UTC), and drops the rest.

**Validates: Requirements 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8, 9.9, 9.11, 9.12, 9.13, 9.14**

### Property 6: Every consulted provider appears exactly once in `sources_status`

*For any* set of registered providers whose `covers()` behavior for a given country code is drawn from
{True, False, raises}, and *for any* outcome of `fetch_alerts` for the providers that cover it, the
`sources_status` produced by `compute_alerts` contains exactly one entry per provider whose `covers()`
returned `True` or raised, and no entry for a provider whose `covers()` returned `False`.

**Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8**

### Property 7: Missing data never produces level 0

*For any* run of `compute_alerts` where no provider is consulted, or where every final alert has level 0
and at least one Provider_Status has `ok=False`, `overall_level` is exactly `UNKNOWN_LEVEL` (2), never 0.

**Validates: Requirements 12.8, 12.9, 17.14, 17.15**

**Property reflection note:** Requirements 12.1–12.4 collapse into a single Property 1 instead of four
separate properties, since they are mutually exclusive branches of one function. Requirements 11.5 and
11.7 are kept as two clauses of one Property 3 (idempotence and permutation-invariance) rather than two
properties, because both exercise the same `dedupe` + `sort_alerts` pipeline with the same alert
generator and splitting them would duplicate the generator without adding traceability value. Property
7 is the engine-level consequence of Property 1's fallback branches and is kept separate because it
runs through `compute_alerts` (selection, failures, validation) instead of calling
`compute_overall_level` directly. Property
4 intentionally overlaps with Property 5 at the edges (both touch malformed alerts) but is not
redundant: Property 4 is a broad "nothing crashes, the type is right" smoke net over the entire
pipeline including concurrency and timeouts, while Property 5 pins the exact set-equality contract of
the validation/expiry step in isolation, which Property 4 does not assert.

## Error Handling

| Input / condition | Response |
|---|---|
| `lat` absent or not a float | 400 `{"error": "Missing or invalid parameter: lat"}` |
| `lon` absent or not a float | 400 `{"error": "Missing or invalid parameter: lon"}` |
| Both `lat` and `lon` invalid | 400, `lat` error reported (Requirement 2.4) |
| `lat`/`lon` out of range, or `nan`/`inf` | 400 `{"error": "Coordinates out of range"}` |
| `resolve_location` raises `ExternalServiceError` | 503 `{"error": "Location service unavailable", "detail": "..."}`; no provider is queried |
| A provider's `covers()` raises | That provider is reported `ok=False` in `sources_status`; `fetch_alerts` is never called for it |
| A provider's `fetch_alerts` raises | Converted to `ProviderResult(ok=False, alerts=[], error=str(exc))`; other providers unaffected |
| A provider returns a non-`ProviderResult` object | Treated as failed, `error` states the invalid type; other providers unaffected |
| A provider exceeds `GLOBAL_DEADLINE_SECONDS` | Reported `ok=False`, `error="timeout"`; its thread is abandoned, not awaited |
| A `ProviderResult` has `ok=False` but non-empty `alerts` (Partial_Result) | Those alerts are validated/kept normally; the provider's status stays `ok=False` |
| An alert fails validation (bad `level`/`hazard`/`kind`) | Discarded; the owning provider's status becomes `ok=False` with a count + reason; sibling valid alerts are kept |
| An alert's `ends_at` is in the past (parseable) | Discarded silently; provider status unaffected |
| An alert's `ends_at` is absent or unparseable | Kept, treated as not expired |
| An alert's `ends_at` is a `str` without offset or `Z` | Interpreted as UTC, then compared with `now`; no `TypeError` (9.13) |
| An alert's `ends_at` is not a `str` and not `None` | Kept, treated as not expired (9.14) |
| An alert's `hazard` is unhashable (a list) or not a `str` | Malformed; discarded and reported; no `TypeError` (9.12) |
| An element of `alerts` is not a `HazardAlert` | Malformed; discarded and reported (9.11) |
| A `ProviderResult.alerts` is not a `list` (e.g. `None`) | Provider reported `ok=False`, `error="invalid result: alerts is not a list"` (8.8) |
| Provider has `ok=False` and also returns malformed alerts | Status `ok=False` with the provider's error followed by the validation error |
| Only level-0 alerts and a source failed | `overall_level = 2` (12.9) |
| No provider consulted | `overall_level = 2` (12.8) |
| Every consulted provider fails | 200, `alerts: []`, every provider status `ok=False`, `overall_level = 2` |
| `RecommendationRepository.get_by_slug_and_country` raises (incl. `SupabaseNotConfiguredError`) | `recommendations = {}`; `sources_status` gains `{"source": "recommendations", "ok": false, "error": "..."}`; still 200 |
| `EmergencyNumberRepository.list_by_country` raises (incl. `SupabaseNotConfiguredError`) | `emergency_numbers = []`; `sources_status` gains `{"source": "emergency_numbers", "ok": false, "error": "..."}`; still 200 |
| Supabase env vars absent entirely | Same as the two rows above — caught by the generic `except Exception`, not a special case |
| Unexpected exception anywhere else in `RiskView._handle` | 503 `{"error": "Risk engine unavailable", "detail": "..."}` |
| Response cache hit | 200 with cached `sources_status`/`alerts`/`overall_level`/`recommendations`/`emergency_numbers`/`updated_at`, but current request's `location.lat`/`location.lon` |

## Testing Strategy

Tests live in `tests/test_m4_alert_engine.py`, use `pytest` + `Hypothesis`, type hints and
`from __future__ import annotations`, and make no network or Supabase calls (Requirement 17.1, 17.2).

### Fake providers

```python
@dataclasses.dataclass
class FakeProvider:
    name: str
    covers_result: bool | Exception = True
    fetch_result: ProviderResult | Exception | None = None
    sleep_seconds: float = 0.0

    def covers(self, country_code: str) -> bool:
        if isinstance(self.covers_result, Exception):
            raise self.covers_result
        return self.covers_result

    def fetch_alerts(self, lat: float, lon: float) -> ProviderResult:
        if self.sleep_seconds:
            time.sleep(self.sleep_seconds)
        if isinstance(self.fetch_result, Exception):
            raise self.fetch_result
        return self.fetch_result
```

Engine tests call `compute_alerts(country_code, lat, lon, providers={p.name: p for p in fakes})`,
never touching `get_registry()`'s memoized real registry.

### Property-based tests (Hypothesis, ≥100 iterations each)

| Test | Property | Strategy sketch |
|---|---|---|
| `test_overall_level_matches_max_or_fallback` | Property 1 | `st.lists(valid_alert_strategy(levels=0..4))`, `st.lists(st.booleans().map(lambda ok: SourceStatus("x", ok, None)))` including the empty list |
| `test_estimated_cap_and_official_untouched` | Property 2 | `valid_alert_strategy()` with `kind` and `level` (0-10, out of normal range too) drawn independently |
| `test_dedupe_idempotent_and_permutation_invariant` | Property 3 | `st.lists(valid_alert_strategy(small_id_space=True))` to force collisions; alerts built with `st.builds` varying only `area_name`/`source_url`/`official_recommendation`, and a small `source` set with a shared `id` set; plus `st.permutations(alerts)` |
| `test_engine_never_raises` | Property 4 | `st.sampled_from([...])` over fetch outcome kinds (ok, raises, bad type, `alerts=None`, `alerts` not a list, malformed alert, slow) combined via `st.lists` (possibly empty) into provider sets; alert generator includes non-`HazardAlert` objects, list-valued `hazard`, level 0, `ends_at` without offset and not `str`; `deadline_seconds=0.2` so slow cases run fast |
| `test_validate_and_expire_keep_active_alerts` | Property 5 | `st.one_of(valid_alert_strategy(), malformed_alert_strategy(), st.none(), st.text())`; `now` via `st.datetimes()` with and without `timezones=...`; `ends_at` from `st.one_of(st.none(), iso_with_z, iso_without_offset, st.integers(), st.text())` |
| `test_sources_status_exactly_once_per_consulted_provider` | Property 6 | `st.lists` of `FakeProvider` with `covers_result` in `{True, False, ValueError(...)}` |
| `test_missing_data_never_level_zero` | Property 7 | Provider sets that are empty or whose providers fail, plus level-0 alerts with at least one `ok=False` |

Tag format, e.g.:
```python
# Feature: m4-alert-engine, Property 1: Overall level reflects the final alert set, never fakes calm
```

### Example / unit tests

| Test | Covers |
|---|---|
| `test_provider_selection_pe` / `_us` / `_mx` / `_other` | Requirement 5.2-5.5 |
| `test_provider_raises_is_reported_failed` | Requirement 8.4 |
| `test_global_deadline_times_out_slow_provider` | Requirement 7.3-7.6; passes `deadline_seconds=0.2` to `compute_alerts` (patching `GLOBAL_DEADLINE_SECONDS` also works now, since it is read at call time) with one `FakeProvider(sleep_seconds=2)`; never waits the real 15 s |
| `test_ends_at_without_offset_is_utc` | Requirement 9.13 |
| `test_ends_at_not_str_is_kept` | Requirement 9.14 |
| `test_unhashable_hazard_is_malformed` | Requirement 9.12 |
| `test_non_hazard_alert_object_is_malformed` | Requirement 9.11 |
| `test_alerts_not_a_list_marks_provider_failed` | Requirement 8.8 |
| `test_failed_provider_with_malformed_alerts_keeps_both_errors` | Requirements 8.2, 9.2 |
| `test_level_zero_alert_with_failed_source_is_level_2` | Requirements 12.9, 17.15 |
| `test_no_providers_consulted_is_level_2` | Requirements 12.8, 17.14 |
| `test_two_estimated_alerts_same_id_different_source_order_is_stable` | Requirements 11.6, 11.7; two estimated alerts with the same `id` and different `source`, in both input orders, give the same output |
| `test_registry_built_once_under_concurrency` | Requirement 6.2; several threads call `get_registry()` after `reset_registry()` with `_build_registry` patched to count calls; the count is 1 |
| `test_partial_result_keeps_alerts_marks_failed` | Requirement 8.3, 17.10 |
| `test_expired_alert_dropped_silently` | Requirement 9.7 |
| `test_malformed_alert_dropped_and_reported` | Requirement 9.1-9.2 |
| `test_all_providers_fail_returns_200_level_2` | Requirement 8.7 |
| `test_import_has_no_httpx` | Requirement 6.3 — see below |
| `test_risk_view_location_uses_request_coordinates` | Requirement 14.6; `resolve_location` is patched to return `lat`/`lon` different from the request, and both the uncached and the cached response must show the request's `lat`/`lon` |
| `test_risk_view_cache_hit_skips_engine` | Requirement 14.2 |
| `test_risk_view_cache_ttl_ok_vs_degraded` | Requirement 14.3-14.5 — patch `time.monotonic` or the TTL constants |
| `test_risk_view_400_lat` / `_lon` / `_range` / `_nan` | Requirement 2.1-2.5 |
| `test_risk_view_location_failure_503_no_provider_called` | Requirement 3.2-3.3 |
| `test_risk_view_recommendations_failure_degrades` | Requirement 13.6 |
| `test_risk_view_emergency_numbers_failure_degrades` | Requirement 13.7 |
| `test_risk_view_supabase_not_configured_degrades_not_503` | Requirement 13.8 |
| `test_risk_view_unexpected_exception_503` | Requirement 15.3 |
| `test_m2_foundations_suite_unaffected` | Requirement 4.3 — run the existing file unmodified as part of this spec's CI gate |

`test_import_has_no_httpx` runs the import in a subprocess (`python -c "import sys, services.alert_engine; assert 'httpx' not in sys.modules"`) rather than checking `sys.modules` in-process, since the current `pytest` session may have already imported `httpx` via other test modules, which would produce a false failure if checked in-process.

View tests use `APIClient(SERVER_NAME="localhost")` and patch, in the `apps.alerts.views` module:
`resolve_location`, `alert_engine.compute_alerts`, `alert_engine.get_cached_response` /
`set_cached_response`, `_recommendation_repo.get_by_slug_and_country`, and
`_emergency_repo.list_by_country` — mirroring how `test_m2_foundations.py` patches names inside
`apps.locations.views`.

### Manual verification

Per the README performance goal ("responde en menos de 3 s con caché"), after implementation run the
dev server (`python manage.py runserver`, started manually by the developer — not from an agent
background task) and issue each of these twice; the second call (served from the response cache) must
return in well under 3 s:

| Country | City | Coordinates |
|---|---|---|
| PE | Arequipa | `lat=-16.409&lon=-71.537` |
| US | Miami | `lat=25.762&lon=-80.192` |
| MX | Ciudad de México | `lat=19.433&lon=-99.133` |
| ES (other) | Madrid | `lat=40.416&lon=-3.703` |

```powershell
Measure-Command { Invoke-RestMethod "http://localhost:8000/api/v1/risk?lat=-16.409&lon=-71.537" }
```

This step requires real network access to SENAMHI/NWS/SMN/Open-Meteo/USGS/GDACS and is not part of the
automated `pytest` suite.

## Notes for the frontend (M5)

- `overall_level == 2` with an empty `alerts` array is a real, distinct state ("we don't know") from
  `overall_level == 0` with an empty array ("confirmed calm"). The frontend must check `sources_status`
  for any `ok: false` entry and show a "some sources unavailable" indicator whenever that happens,
  never collapsing it visually into the calm (level 0) state.
- `sources_status` can contain two entries whose `source` is not a weather provider name:
  `"recommendations"` and `"emergency_numbers"`. These never affect `overall_level` or `alerts`; they
  only explain why `recommendations`/`emergency_numbers` came back empty.
- An alert can appear with `kind: "official"` or `"estimated"` even while its *source's*
  `sources_status` entry has `ok: false` (a Partial_Result): the UI should still render that alert
  normally, the failed status only means "there may be more we couldn't fetch," not "distrust what you
  see."
- When an alert has `official_recommendation` set, the product principle "official advice first"
  (`product.md`) means the frontend should render that text before the `recommendations[hazard]` block
  built from `prevention_recommendations`, not instead of it.
- This response shape is `docs/api-contract.md`, unchanged by this spec. Any future change to it needs
  a PR approved by both teammates, per `structure.md`.

> **M5b update.** See .kiro/specs/m5b-weather-home/design.md: alerts use the documented priority order, the response cache key has 4 decimals, and `refresh` bypasses response and provider caches.
