# integrations/weather_providers/gdacs.py
"""GDACS (UN/EU Global Disaster Alert and Coordination System) provider.

Fetches the last 7 days of global disaster events and returns those within
500 km of the requested point as HazardAlert objects.  Kind is always
"official"; GDACS events are never estimated.

No new package dependencies: Haversine is implemented locally.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from math import asin, cos, radians, sin, sqrt
from typing import Any

import httpx

from integrations.weather_providers.base import HazardAlert, ProviderResult
from integrations.weather_providers.cache import TTLCache, round_coords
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


# ---------------------------------------------------------------------------
# Haversine distance (no extra dependencies)
# ---------------------------------------------------------------------------

def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return the great-circle distance in km between two points on Earth."""
    R = 6371.0
    phi1, phi2 = radians(lat1), radians(lat2)
    dphi = radians(lat2 - lat1)
    dlambda = radians(lon2 - lon1)
    a = sin(dphi / 2) ** 2 + cos(phi1) * cos(phi2) * sin(dlambda / 2) ** 2
    return R * 2 * asin(sqrt(max(0.0, min(1.0, a))))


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

    # Normalize: strip trailing Z and treat fractional seconds uniformly.
    # Python's %f handles up to 6 digits; strip excess digits beyond 6.
    import re as _re
    # Replace Z with +00:00 so %z parses it correctly
    s = value.replace("Z", "+00:00")
    # Truncate fractional seconds beyond 6 digits
    s = _re.sub(r"(\.\d{6})\d+", r"\1", s)

    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%f%z",   # with fractional seconds and timezone
        "%Y-%m-%dT%H:%M:%S%z",      # with timezone, no fractions
        "%Y-%m-%dT%H:%M:%S.%f",     # with fractional seconds, naive (assume UTC)
        "%Y-%m-%dT%H:%M:%S",        # naive (assume UTC)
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
    """Return an error string if the GDACS response is structurally invalid.

    A valid response is a dict with a ``features`` key (list or empty list).
    Returns None when the structure is acceptable.
    """
    if not isinstance(data, dict):
        return f"Expected a JSON object, got {type(data).__name__}"
    if "features" not in data:
        return "Response missing 'features' key"
    if not isinstance(data["features"], list):
        return f"'features' must be a list, got {type(data['features']).__name__}"
    return None


def parse_gdacs_response(
    data: dict[str, Any], lat: float, lon: float
) -> list[HazardAlert]:
    """Filter and convert GDACS features to HazardAlerts.

    Only includes events within ``_MAX_DISTANCE_KM`` of (lat, lon).
    Unknown event types and events with no parseable ``fromdate`` are silently
    skipped.  Raises ``ValueError`` if the response is structurally invalid;
    ``fetch_alerts`` catches this.
    """
    validation_error = _validate_gdacs_response(data)
    if validation_error:
        raise ValueError(validation_error)
    alerts: list[HazardAlert] = []
    features = data.get("features") or []

    for feature in features:
        props: dict[str, Any] = feature.get("properties") or {}
        geometry: dict[str, Any] = feature.get("geometry") or {}

        # Determine event position
        coords = geometry.get("coordinates")
        if not coords or len(coords) < 2:
            continue
        event_lon, event_lat = float(coords[0]), float(coords[1])

        # Distance filter
        dist_km = _haversine_km(lat, lon, event_lat, event_lon)
        if dist_km > _MAX_DISTANCE_KM:
            continue

        # Event type → slug
        eventtype: str = str(props.get("eventtype") or "").upper()
        slug = GDACS_TYPE_TO_SLUG.get(eventtype)
        if slug is None:
            continue

        # Alert level (official; never cap_estimated)
        alert_level_str: str = str(props.get("alertlevel") or "")
        level = GDACS_LEVEL.get(alert_level_str, UNKNOWN_LEVEL)

        # Timestamps: skip the event if fromdate cannot be resolved.
        # We never substitute the current time for a missing start date.
        starts_at = _to_utc_iso(props.get("fromdate"))
        if not starts_at:
            continue

        ends_at = _to_utc_iso(props.get("todate"))

        # Source URL
        url_obj = props.get("url") or {}
        if isinstance(url_obj, dict):
            source_url = url_obj.get("report") or "https://www.gdacs.org/"
        else:
            source_url = "https://www.gdacs.org/"

        event_id = props.get("eventid", "unknown")
        alerts.append(HazardAlert(
            id=f"gdacs-{eventtype}-{event_id}",
            hazard=slug,
            level=level,
            kind="official",
            source=_SOURCE,
            title=props.get("name") or eventtype,
            description=props.get("description") or "",
            official_recommendation=None,
            area_name=None,
            starts_at=starts_at,
            ends_at=ends_at,
            source_url=source_url,
        ))

    return alerts


# ---------------------------------------------------------------------------
# Provider class
# ---------------------------------------------------------------------------

class GDACSProvider:
    """Official global disaster alerts from GDACS (global coverage)."""

    name: str = _SOURCE

    def __init__(self) -> None:
        self._cache: TTLCache = TTLCache(ttl_seconds=900)

    def covers(self, country_code: str) -> bool:  # noqa: ARG002
        """GDACS is global; covers every country code."""
        return True

    def fetch_alerts(self, lat: float, lon: float) -> ProviderResult:
        """Fetch recent GDACS events within 500 km of the given point.

        Never raises; on any error returns ok=False with a description.
        Uses precise lat/lon for distance filtering; rounded coords only for
        the cache key.
        """
        try:
            lat_r, lon_r = round_coords(lat, lon)
            cache_key = f"gdacs:{lat_r}:{lon_r}"
            cached = self._cache.get(cache_key)
            if cached is not None:
                return cached

            now = _now_utc()
            from_date = (now - timedelta(days=7)).strftime("%Y-%m-%d")
            to_date = now.strftime("%Y-%m-%d")

            response = httpx.get(
                _BASE_URL,
                params={
                    "eventtype": "",
                    "fromDate": from_date,
                    "toDate": to_date,
                    "alertlevel": "",
                    "country": "",
                    "limit": 50,
                },
                timeout=_TIMEOUT,
            )
            response.raise_for_status()
            data: dict[str, Any] = response.json()
            alerts = parse_gdacs_response(data, lat, lon)
            result = ProviderResult(
                source=self.name, ok=True, alerts=alerts, error=None
            )
        except Exception as exc:  # noqa: BLE001
            return ProviderResult(
                source=self.name, ok=False, alerts=[], error=str(exc)
            )

        self._cache.set(cache_key, result)
        return result
