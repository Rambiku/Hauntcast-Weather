# integrations/weather_providers/usgs.py
"""USGS Earthquake Hazards Program provider — official earthquake alerts (global).

Queries the FDSNWS event endpoint for earthquakes within 300 km of the
requested point, magnitude ≥ 4.5, over the last 24 hours.  USGS is a US
government agency so alerts are ``kind="official"``.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from integrations.weather_providers.base import HazardAlert, ProviderResult
from integrations.weather_providers.cache import TTLCache, round_coords
from services.risk_scale import cap_estimated

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_BASE_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
_TIMEOUT = httpx.Timeout(10.0)
_SOURCE = "usgs"
_SEARCH_RADIUS_KM = 300
_MIN_MAGNITUDE = 4.5


# ---------------------------------------------------------------------------
# Level mapping
# ---------------------------------------------------------------------------

def magnitude_to_level(mag: float) -> int:
    """Map earthquake magnitude to a raw Skull Scale level (before capping).

    The result is then passed through ``cap_estimated`` which enforces ≤ 3.

    | Magnitude | Raw level |
    |-----------|-----------|
    | 4.5–5.4   | 1         |
    | 5.5–6.4   | 2         |
    | 6.5–7.4   | 3         |
    | ≥ 7.5     | 3         |  (cap_estimated keeps this at 3)
    """
    if mag >= 6.5:
        return 3
    if mag >= 5.5:
        return 2
    if mag >= 4.5:
        return 1
    return 0  # below threshold — should not appear given minmagnitude filter


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def _epoch_ms_to_iso(epoch_ms: int | float | None) -> str | None:
    """Convert a USGS epoch-milliseconds timestamp to UTC ISO 8601, or None."""
    if epoch_ms is None:
        return None
    try:
        dt = datetime.fromtimestamp(epoch_ms / 1000.0, tz=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OSError, OverflowError, ValueError):
        return None


def parse_usgs_response(data: dict[str, Any]) -> list[HazardAlert]:
    """Parse a USGS GeoJSON FeatureCollection into HazardAlerts.

    This function is intentionally pure (no I/O) so it can be tested and
    targeted by Hypothesis independently of network calls.
    """
    alerts: list[HazardAlert] = []
    features = data.get("features") or []

    for feature in features:
        props: dict[str, Any] = feature.get("properties") or {}
        feature_id: str = str(feature.get("id") or "unknown")
        mag_raw = props.get("mag")
        if mag_raw is None:
            continue
        try:
            mag = float(mag_raw)
        except (TypeError, ValueError):
            continue

        raw_level = magnitude_to_level(mag)
        level = cap_estimated(raw_level)
        if level == 0:
            # Below detectable threshold after capping — skip.
            continue

        time_ms = props.get("time")
        starts_at = _epoch_ms_to_iso(time_ms)
        if not starts_at:
            # Skip alerts without a parseable timestamp.
            continue

        # Earthquakes are point events; set ends_at to starts_at + 1 h
        # so the UI can display a sensible expiry.
        try:
            dt = datetime.strptime(starts_at, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc
            )
            ends_at: str | None = (dt + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            ends_at = None

        place: str = props.get("place") or "Unknown location"
        title: str = f"M{mag:.1f} earthquake — {place}"
        description: str = f"Magnitude {mag:.1f} earthquake recorded near {place}."

        alerts.append(
            HazardAlert(
                id=f"usgs-{feature_id}",
                hazard="sismo",
                level=level,
                kind="official",
                source=_SOURCE,
                title=title,
                description=description,
                official_recommendation=None,
                area_name=place,
                starts_at=starts_at,
                ends_at=ends_at,
                source_url=_BASE_URL,
            )
        )

    return alerts


# ---------------------------------------------------------------------------
# Provider class
# ---------------------------------------------------------------------------

class USGSProvider:
    """Official earthquake alerts from USGS (global)."""

    name: str = _SOURCE

    def __init__(self) -> None:
        self._cache: TTLCache = TTLCache(ttl_seconds=900)

    def covers(self, country_code: str) -> bool:  # noqa: ARG002
        """USGS is global; covers every country."""
        return True

    def fetch_alerts(self, lat: float, lon: float) -> ProviderResult:
        """Fetch recent earthquakes near the given coordinates.

        Never raises; on any error returns ok=False with a description.
        Uses precise lat/lon for the HTTP request; rounded coords only for
        the cache key.
        """
        try:
            lat_r, lon_r = round_coords(lat, lon)
            cache_key = f"{lat_r}:{lon_r}"
            cached = self._cache.get(cache_key)
            if cached is not None:
                return cached

            now = datetime.now(timezone.utc)
            starttime = (now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
            endtime = now.strftime("%Y-%m-%dT%H:%M:%SZ")

            response = httpx.get(
                _BASE_URL,
                params={
                    "format": "geojson",
                    "latitude": lat,
                    "longitude": lon,
                    "maxradiuskm": _SEARCH_RADIUS_KM,
                    "minmagnitude": _MIN_MAGNITUDE,
                    "starttime": starttime,
                    "endtime": endtime,
                },
                timeout=_TIMEOUT,
            )
            response.raise_for_status()
            data: dict[str, Any] = response.json()
            alerts = parse_usgs_response(data)
            result = ProviderResult(
                source=self.name, ok=True, alerts=alerts, error=None
            )
        except Exception as exc:  # noqa: BLE001
            return ProviderResult(
                source=self.name, ok=False, alerts=[], error=str(exc)
            )

        self._cache.set(cache_key, result)
        return result
