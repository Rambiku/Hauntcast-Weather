# integrations/weather_providers/gdacs.py
"""GDACS (UN/EU Global Disaster Alert and Coordination System) provider.

Fetches the last 7 days of global disaster events and returns those within
500 km of the requested point as HazardAlert objects. Kind is always
"official"; GDACS events are never estimated.

Caching: one global event list is cached for 15 minutes (it does not depend on
the requested point). The exact distance filter (<= 500 km) and
``distance_km`` are computed for each request's own point.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from integrations.weather_providers.base import HazardAlert, ProviderResult
from integrations.weather_providers.cache import TTLCache
from integrations.weather_providers.geo import haversine_km
from services.risk_scale import UNKNOWN_LEVEL

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_BASE_URL = (
    "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
)
_TIMEOUT = httpx.Timeout(10.0)
_SOURCE = "gdacs"
_MAX_DISTANCE_KM = 500.0
_CACHE_KEY = "gdacs:global"
_CACHE_TTL_SECONDS = 900

GDACS_TYPE_TO_SLUG: dict[str, str] = {
    "TC": "ciclon_tropical",
    "FL": "inundacion",
    "EQ": "sismo",
    "VO": "volcan",
    "DR": "sequia",
    "WF": "incendio_forestal",
}

GDACS_LEVEL: dict[str, int] = {
    "Green": 1,
    "Orange": 2,
    "Red": 3,
}

# Kept for callers/tests that import the old private name.
_haversine_km = haversine_km


# ---------------------------------------------------------------------------
# Timestamp helpers
# ---------------------------------------------------------------------------

def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _to_utc_iso(value: str | None) -> str | None:
    """Normalize a GDACS timestamp (ISO 8601) to ``YYYY-MM-DDTHH:MM:SSZ``.

    Handles:
    - Naive datetime strings (assumed UTC): ``2026-11-25T12:00:00``
    - Z-suffixed strings: ``2026-11-25T12:00:00Z``
    - Offset-aware strings: ``2026-11-25T12:00:00+00:00``
    - Fractional seconds (any precision): ``2026-11-25T12:00:00.123456Z``

    Returns None if the input is absent or cannot be parsed.
    """
    if not value or not isinstance(value, str):
        return None
    s = value.replace("Z", "+00:00")
    s = re.sub(r"(\.\d{6})\d+", r"\1", s)  # %f accepts at most 6 digits
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%f%z",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
    ):
        try:
            dt = datetime.strptime(s, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def _validate_gdacs_response(data: Any) -> str | None:
    """Return an error string if the GDACS response is structurally invalid."""
    if not isinstance(data, dict):
        return f"Expected a JSON object, got {type(data).__name__}"
    if "features" not in data:
        return "Response missing 'features' key"
    if not isinstance(data["features"], list):
        return f"'features' must be a list, got {type(data['features']).__name__}"
    return None


def _position(feature: dict[str, Any]) -> tuple[float, float] | None:
    """``(lat, lon)`` from a GeoJSON Point, or None when unusable."""
    geometry = feature.get("geometry")
    coords = geometry.get("coordinates") if isinstance(geometry, dict) else None
    if not isinstance(coords, (list, tuple)) or len(coords) < 2:
        return None
    lon, lat = coords[0], coords[1]
    for v in (lon, lat):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return float(lat), float(lon)


def _country(value: object) -> str | None:
    """Official ``country`` field, with empty list items (``", ,"``) removed."""
    if not isinstance(value, str):
        return None
    parts = [p.strip() for p in value.split(",") if p.strip()]
    return ", ".join(parts) or None


def parse_gdacs(
    data: Any, lat: float, lon: float
) -> tuple[list[HazardAlert], list[str]]:
    """Filter and convert GDACS features: ``(alerts, quality_issues)``.

    Only events within 500 km of (lat, lon) are included. Unknown event types
    and events without a usable position are skipped. An in-range event
    without a valid ``fromdate`` is skipped too, but reported as a quality
    issue so the source is not shown as fully healthy. Raises ``ValueError`` if
    the response is structurally invalid.
    """
    validation_error = _validate_gdacs_response(data)
    if validation_error:
        raise ValueError(validation_error)

    alerts: list[HazardAlert] = []
    dropped_in_range = 0
    for feature in data["features"]:
        if not isinstance(feature, dict):
            continue
        props = feature.get("properties")
        props = props if isinstance(props, dict) else {}

        position = _position(feature)
        if position is None:
            continue
        dist_km = haversine_km(lat, lon, position[0], position[1])
        if dist_km > _MAX_DISTANCE_KM:
            continue

        eventtype = str(props.get("eventtype") or "").upper()
        slug = GDACS_TYPE_TO_SLUG.get(eventtype)
        if slug is None:
            continue

        # Official level (never capped). Unknown values never lower the risk.
        level = GDACS_LEVEL.get(str(props.get("alertlevel") or ""), UNKNOWN_LEVEL)

        # Never substitute the current time for a missing start date.
        starts_at = _to_utc_iso(props.get("fromdate"))
        if not starts_at:
            dropped_in_range += 1
            continue
        ends_at = _to_utc_iso(props.get("todate"))

        url_obj = props.get("url")
        report = url_obj.get("report") if isinstance(url_obj, dict) else None
        source_url = report if isinstance(report, str) and report else "https://www.gdacs.org/"

        alerts.append(HazardAlert(
            id=f"gdacs-{eventtype}-{props.get('eventid', 'unknown')}",
            hazard=slug,
            level=level,
            kind="official",
            source=_SOURCE,
            title=props.get("name") or eventtype,
            description=props.get("description") or "",
            official_recommendation=None,
            area_name=_country(props.get("country")),
            starts_at=starts_at,
            ends_at=ends_at,
            source_url=source_url,
            scope="regional",
            distance_km=round(dist_km, 1),
        ))

    issues: list[str] = []
    if dropped_in_range:
        issues.append(
            f"{dropped_in_range} nearby event(s) without a valid start date were ignored"
        )
    return alerts, issues


def parse_gdacs_response(
    data: dict[str, Any], lat: float, lon: float
) -> list[HazardAlert]:
    """Alerts-only variant of :func:`parse_gdacs`."""
    return parse_gdacs(data, lat, lon)[0]


# ---------------------------------------------------------------------------
# Provider class
# ---------------------------------------------------------------------------

class GDACSProvider:
    """Official global disaster alerts from GDACS (global coverage)."""

    name: str = _SOURCE

    def __init__(self) -> None:
        self._cache: TTLCache = TTLCache(ttl_seconds=_CACHE_TTL_SECONDS)

    def covers(self, country_code: str) -> bool:  # noqa: ARG002
        """GDACS is global; covers every country code."""
        return True

    def fetch_alerts(
        self, lat: float, lon: float, refresh: bool = False
    ) -> ProviderResult:
        """Fetch recent GDACS events within 500 km of the given point.

        Never raises; on any error returns ok=False with a description.
        ``refresh=True`` skips the cache read.
        """
        try:
            data = None if refresh else self._cache.get(_CACHE_KEY)
            if data is None:
                now = _now_utc()
                response = httpx.get(
                    _BASE_URL,
                    params={
                        "eventtype": "",
                        "fromDate": (now - timedelta(days=7)).strftime("%Y-%m-%d"),
                        "toDate": now.strftime("%Y-%m-%d"),
                        "alertlevel": "",
                        "country": "",
                        "limit": 50,
                    },
                    timeout=_TIMEOUT,
                )
                response.raise_for_status()
                data = response.json()
                error = _validate_gdacs_response(data)
                if error:
                    raise ValueError(error)
                self._cache.set(_CACHE_KEY, data)
            alerts, issues = parse_gdacs(data, lat, lon)
            if issues:
                return ProviderResult(
                    source=self.name, ok=False, alerts=alerts,
                    error="GDACS data quality: " + "; ".join(issues),
                )
            return ProviderResult(source=self.name, ok=True, alerts=alerts, error=None)
        except Exception as exc:  # noqa: BLE001
            return ProviderResult(source=self.name, ok=False, alerts=[], error=str(exc))
