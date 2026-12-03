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
import inspect
import math
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

from apps.weather.constants import VALID_HAZARD_SLUGS
from integrations.weather_providers.base import CurrentWeather, HazardAlert, ProviderResult
from integrations.weather_providers.geo import point_key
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
    "get_current_weather",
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

    def fetch_alerts(self, lat: float, lon: float, refresh: bool = False) -> ProviderResult: ...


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

def _accepts_refresh(func: Callable[..., Any]) -> bool:
    """True when ``func`` can be called with a ``refresh`` keyword argument."""
    try:
        params = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return False
    return "refresh" in params or any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()
    )


def _safe_fetch(
    provider: Provider, lat: float, lon: float, refresh: bool = False
) -> ProviderResult:
    """Call provider.fetch_alerts, converting any exception to a failed result.

    Satisfies Requirement 8.4: a provider must never be allowed to raise
    into the engine, regardless of what WeatherProvider.fetch_alerts promises.
    """
    try:
        if refresh and _accepts_refresh(provider.fetch_alerts):
            result = provider.fetch_alerts(lat, lon, refresh=True)
        else:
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
    refresh: bool = False,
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
    to bound.
    """
    if not providers:
        return {}

    timeout = GLOBAL_DEADLINE_SECONDS if deadline_seconds is None else deadline_seconds
    executor = ThreadPoolExecutor(max_workers=len(providers))
    future_to_provider: dict[Future, Provider] = {
        executor.submit(_safe_fetch, provider, lat, lon, refresh): provider for provider in providers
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
    require hashability. `id` and `source` must be str because
    dedupe/sort_alerts compare them. `starts_at` is None ("not stated by the
    source") or a str.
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
        or not (alert.starts_at is None or isinstance(alert.starts_at, str))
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


def _known_probability(alert: HazardAlert) -> float | None:
    """The source-supplied probability when it is a valid 0-100 number, else None."""
    p = getattr(alert, "probability_percent", None)
    if isinstance(p, bool) or not isinstance(p, (int, float)):
        return None
    if not math.isfinite(p) or not 0 <= p <= 100:
        return None
    return float(p)


def _proximity(alert: HazardAlert, now: datetime) -> tuple[int, float]:
    """Temporal proximity rank: active now (0), upcoming by seconds to start (1), unknown (2).

    Active means ``starts_at <= now`` and (no ``ends_at`` or ``now < ends_at``).
    An alert without a parseable ``starts_at`` is unknown and sorts last.
    """
    starts = _parse_utc(getattr(alert, "starts_at", None))
    if starts is None:
        return (2, 0.0)
    if starts > now:
        return (1, (starts - now).total_seconds())
    ends = _parse_utc(getattr(alert, "ends_at", None))
    if ends is None or now < ends:
        return (0, 0.0)
    return (2, 0.0)  # started and already ended: no useful proximity


def _priority_key(alert: HazardAlert, now: datetime) -> tuple:
    probability = _known_probability(alert)
    starts_at = alert.starts_at if isinstance(alert.starts_at, str) else None
    return (
        -alert.level,
        alert.kind != "official",
        (0, -probability) if probability is not None else (1, 0.0),
        _proximity(alert, now),
        (starts_at is None, starts_at or ""),
        alert.source,
        alert.id,
        _total_key(alert),
    )


def sort_alerts(alerts: list[HazardAlert], now: datetime | None = None) -> list[HazardAlert]:
    """Order alerts by the M5b priority rule (design section 2).

    1. higher level first; 2. official before estimated; 3. known
    ``probability_percent`` before unknown, higher first (never derived from
    the level); 4. temporal proximity (active now, then soonest upcoming,
    unknown last); 5. ``starts_at`` (None last), source, id and the total key.

    ``now`` is a parameter so the order is reproducible; it defaults to the
    current UTC time. The key is total, so the output does not depend on the
    input order. ``alerts[0]`` is the featured alert shown by the frontend.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return sorted(alerts, key=lambda a: _priority_key(a, now))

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
    refresh: bool = False,
) -> AlertsResult:
    """Run the full alerts pipeline for one request and return the result.

    Args:
        providers: injection point for fake providers in tests; defaults to
            the real memoized registry via get_registry().
        now: injection point for the expiry clock in tests; defaults to the
            current UTC time.
        deadline_seconds: injection point for the global deadline; None uses
            GLOBAL_DEADLINE_SECONDS (read at call time, so it is patchable).
        refresh: when True, providers whose ``fetch_alerts`` accepts a
            ``refresh`` argument are asked to bypass their own caches.
    """
    registry = get_registry(providers)
    now = now or datetime.now(timezone.utc)

    consulted, selection_failures = select_providers(country_code, registry)
    raw_results = fetch_all(consulted, lat, lon, deadline_seconds, refresh)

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
    final_alerts = sort_alerts(deduped, now)
    overall_level = compute_overall_level(final_alerts, statuses)

    return AlertsResult(alerts=final_alerts, sources_status=statuses, overall_level=overall_level)


# ---------------------------------------------------------------------------
# Current weather (M5b)
# ---------------------------------------------------------------------------

def get_current_weather(
    lat: float,
    lon: float,
    providers: dict[str, Provider] | None = None,
    refresh: bool = False,
) -> CurrentWeather:
    """Current weather from the first provider that answers with status "ok".

    Providers are tried in registry order (a local official source would go
    first; today only Open-Meteo implements ``fetch_current_weather``). Never
    raises. When nobody answers, the result has ``status="unavailable"`` and an
    ``error``: a failed lookup is explicit and never looks like calm weather.
    A weather failure has no effect on the overall risk level.
    """
    errors: list[str] = []
    last_source = "none"
    try:
        registry = get_registry(providers)
        candidates = [
            p for p in registry.values() if callable(getattr(p, "fetch_current_weather", None))
        ]
    except Exception as exc:  # noqa: BLE001
        return CurrentWeather(status="unavailable", source=last_source, error=str(exc))

    for provider in candidates:
        name = str(getattr(provider, "name", "unknown"))
        last_source = name
        try:
            func = provider.fetch_current_weather  # type: ignore[attr-defined]
            if refresh and _accepts_refresh(func):
                result = func(lat, lon, refresh=True)
            else:
                result = func(lat, lon)
        except Exception as exc:  # noqa: BLE001 - provider code, must not propagate
            errors.append(f"{name}: {exc}")
            continue
        if not isinstance(result, CurrentWeather):
            errors.append(f"{name}: invalid result type {type(result).__name__}")
            continue
        if result.status == "ok":
            return result
        errors.append(f"{name}: {result.error or 'unavailable'}")

    if not candidates:
        errors.append("no current-weather source available")
    return CurrentWeather(status="unavailable", source=last_source, error="; ".join(errors))


# ---------------------------------------------------------------------------
# Response cache (Requirement 14) — full /risk payloads, owned by the engine
# ---------------------------------------------------------------------------

_response_cache: dict[str, dict[str, Any]] = {}


def _response_cache_key(lat: float, lon: float) -> str:
    """Key for (almost) the exact point: 4 decimals, about 11 m.

    The assembled response contains point-level alerts, so it is never reused
    for another coordinate (M5b R8.2). Place names use a coarser, separate cell.
    """
    return f"risk:{point_key(lat, lon, 4)}"


def get_cached_response(
    lat: float, lon: float, refresh: bool = False
) -> dict[str, Any] | None:
    """Return a cached /risk payload for this Coordinate_Key, or None.

    ``refresh=True`` skips the read (the caller then stores the new response).

    None is returned both on a true miss and on an expired entry; expired
    entries are evicted eagerly. Uses point_key from
    integrations.weather_providers.geo (import-safe, no Django) to keep
    services/ free of an apps/ dependency.
    """
    if refresh:
        return None
    key = _response_cache_key(lat, lon)
    entry = _response_cache.get(key)
    if entry is None:
        return None
    if time.monotonic() >= entry["expires_at"]:
        _response_cache.pop(key, None)
        return None
    return entry["value"]


def set_cached_response(lat: float, lon: float, value: dict[str, Any], degraded: bool) -> None:
    """Store value for this Coordinate_Key with the appropriate TTL.

    degraded=True (any provider or auxiliary status failed) uses the short
    60s TTL (Requirement 14.4-14.5); degraded=False uses the 600s TTL
    (14.3). Callers must NOT call this when location resolution failed
    (14.7).
    """
    ttl = RESPONSE_CACHE_TTL_DEGRADED if degraded else RESPONSE_CACHE_TTL_OK
    key = _response_cache_key(lat, lon)
    _response_cache[key] = {"value": value, "expires_at": time.monotonic() + ttl}


def clear_response_cache() -> None:
    """Drop every cached /risk response. Used by tests for isolation."""
    _response_cache.clear()
