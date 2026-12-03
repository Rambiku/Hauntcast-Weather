# integrations/weather_providers/usgs.py
"""USGS Earthquake Hazards Program provider - official earthquake alerts (global).

Reports earthquakes of magnitude >= 4.5 within 300 km of the requested point
over the last 24 hours. USGS is a US government agency, so alerts are
``kind="official"``.

Caching: the raw response is cached per 0.25 degree cell for 15 minutes. The
request uses the first requester's exact point and a 340 km radius. Two points
in one cell are at most about 39 km apart, so 340 km covers the full 300 km of
every point in the cell. The exact distance filter (<= 300 km) is applied at
serve time, and ``distance_km`` is computed for each request's own point.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

import httpx

from integrations.weather_providers.base import HazardAlert, ProviderResult
from integrations.weather_providers.cache import TTLCache
from integrations.weather_providers.geo import cell_id, haversine_km
from services.risk_scale import cap_estimated

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_BASE_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
_TIMEOUT = httpx.Timeout(10.0)
_SOURCE = "usgs"
_SEARCH_RADIUS_KM = 300      # documented radius, applied exactly at serve time
_FETCH_RADIUS_KM = 340       # request radius: radius + max spread inside one cell
_CELL_DEG = 0.25
_MIN_MAGNITUDE = 4.5
_CACHE_TTL_SECONDS = 900


# ---------------------------------------------------------------------------
# Level mapping
# ---------------------------------------------------------------------------

def magnitude_to_level(mag: float) -> int:
    """Map earthquake magnitude to a raw Skull Scale level (before capping).

    The result is then passed through ``cap_estimated`` which enforces <= 3.

    | Magnitude | Raw level |
    |-----------|-----------|
    | 4.5-5.4   | 1         |
    | 5.5-6.4   | 2         |
    | 6.5-7.4   | 3         |
    | >= 7.5    | 3         |  (cap_estimated keeps this at 3)
    """
    if mag >= 6.5:
        return 3
    if mag >= 5.5:
        return 2
    if mag >= 4.5:
        return 1
    return 0  # below threshold; should not appear given the minmagnitude filter


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def _epoch_ms_to_iso(epoch_ms: int | float | None) -> str | None:
    """Convert a USGS epoch-milliseconds timestamp to UTC ISO 8601, or None."""
    if epoch_ms is None or isinstance(epoch_ms, bool):
        return None
    try:
        dt = datetime.fromtimestamp(epoch_ms / 1000.0, tz=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OSError, OverflowError, ValueError, TypeError):
        return None


def _event_position(feature: dict[str, Any]) -> tuple[float, float] | None:
    """``(lat, lon)`` from ``geometry.coordinates`` = ``[lon, lat, depth]``."""
    geometry = feature.get("geometry")
    coords = geometry.get("coordinates") if isinstance(geometry, dict) else None
    if not isinstance(coords, (list, tuple)) or len(coords) < 2:
        return None
    lon, lat = coords[0], coords[1]
    if isinstance(lon, bool) or isinstance(lat, bool):
        return None
    if not isinstance(lon, (int, float)) or not isinstance(lat, (int, float)):
        return None
    if not (math.isfinite(lon) and math.isfinite(lat)):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return float(lat), float(lon)


def parse_usgs_response(
    data: dict[str, Any], lat: float | None = None, lon: float | None = None
) -> list[HazardAlert]:
    """Parse a USGS GeoJSON FeatureCollection into HazardAlerts.

    Pure (no I/O). With ``lat``/``lon`` each alert gets ``distance_km`` and
    events farther than 300 km are dropped; an event without usable
    coordinates is kept (its distance unknown) because dropping it could
    lower the risk. Raises ``ValueError`` for a structurally invalid response.
    """
    if not isinstance(data, dict):
        raise ValueError(f"USGS response must be a JSON object, got {type(data).__name__}")
    features = data.get("features")
    if not isinstance(features, list):
        raise ValueError("USGS response is missing a 'features' list")

    alerts: list[HazardAlert] = []
    for feature in features:
        if not isinstance(feature, dict):
            continue
        props = feature.get("properties")
        props = props if isinstance(props, dict) else {}
        feature_id = str(feature.get("id") or "unknown")

        mag_raw = props.get("mag")
        if mag_raw is None or isinstance(mag_raw, bool):
            continue
        try:
            mag = float(mag_raw)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(mag):
            continue
        level = cap_estimated(magnitude_to_level(mag))
        if level == 0:
            continue

        starts_at = _epoch_ms_to_iso(props.get("time"))
        if not starts_at:
            continue

        distance_km: float | None = None
        position = _event_position(feature)
        if position is not None and lat is not None and lon is not None:
            exact = haversine_km(lat, lon, position[0], position[1])
            if exact > _SEARCH_RADIUS_KM:
                continue
            distance_km = round(exact, 1)

        place = props.get("place")
        place = place if isinstance(place, str) and place.strip() else "Unknown location"
        alerts.append(
            HazardAlert(
                id=f"usgs-{feature_id}",
                hazard="sismo",
                level=level,
                kind="official",
                source=_SOURCE,
                title=f"M{mag:.1f} earthquake \u2014 {place}",
                description=f"Magnitude {mag:.1f} earthquake recorded near {place}.",
                official_recommendation=None,
                area_name=place,
                starts_at=starts_at,
                ends_at=None,
                source_url=_BASE_URL,
                scope="regional",
                distance_km=distance_km,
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
        # Raw responses per 0.25 degree cell; only valid responses are stored.
        self._cache: TTLCache = TTLCache(ttl_seconds=_CACHE_TTL_SECONDS)

    def covers(self, country_code: str) -> bool:  # noqa: ARG002
        """USGS is global; covers every country."""
        return True

    def fetch_alerts(
        self, lat: float, lon: float, refresh: bool = False
    ) -> ProviderResult:
        """Fetch recent earthquakes within 300 km of the given coordinates.

        Never raises; on any error returns ok=False with a description.
        ``refresh=True`` skips the cache read.
        """
        try:
            cache_key = f"usgs:{cell_id(lat, lon, _CELL_DEG)}"
            data = None if refresh else self._cache.get(cache_key)
            if data is None:
                now = datetime.now(timezone.utc)
                response = httpx.get(
                    _BASE_URL,
                    params={
                        "format": "geojson",
                        "latitude": lat,
                        "longitude": lon,
                        "maxradiuskm": _FETCH_RADIUS_KM,
                        "minmagnitude": _MIN_MAGNITUDE,
                        "starttime": _iso(now.timestamp() - 24 * 3600),
                        "endtime": _iso(now.timestamp()),
                    },
                    timeout=_TIMEOUT,
                )
                response.raise_for_status()
                data = response.json()
                parse_usgs_response(data, lat, lon)  # validates; raises if invalid
                self._cache.set(cache_key, data)
            alerts = parse_usgs_response(data, lat, lon)
            return ProviderResult(source=self.name, ok=True, alerts=alerts, error=None)
        except Exception as exc:  # noqa: BLE001
            return ProviderResult(source=self.name, ok=False, alerts=[], error=str(exc))


def _iso(epoch_seconds: float) -> str:
    return datetime.fromtimestamp(epoch_seconds, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
