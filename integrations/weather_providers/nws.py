# integrations/weather_providers/nws.py
"""National Weather Service (NWS) provider — official alerts for the United States.

Fetches active alerts from https://api.weather.gov and maps each alert's
``event`` field to a hazard slug and its ``severity`` field to a Skull Scale
level via ``services.risk_scale.nws_level``.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx

from integrations.weather_providers.base import HazardAlert, ProviderResult
from integrations.weather_providers.cache import TTLCache
from integrations.weather_providers.geo import point_key
from services.risk_scale import nws_level

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_BASE_URL = "https://api.weather.gov/alerts/active"
_TIMEOUT = httpx.Timeout(10.0)
_USER_AGENT = "Hauntcast-Weather (github.com/Rambiku/Hauntcast-Weather)"
_SOURCE = "nws"

# Maps the NWS ``event`` string to a hazard slug.  Events not present here
# are silently skipped so the provider never invents a slug.
NWS_EVENT_TO_SLUG: dict[str, str] = {
    "Flood Warning": "inundacion",
    "Flood Watch": "inundacion",
    "Flash Flood Warning": "inundacion",
    "Flash Flood Watch": "inundacion",
    "Tornado Warning": "tornado",
    "Tornado Watch": "tornado",
    "Severe Thunderstorm Warning": "tormenta_electrica",
    "Thunderstorm Warning": "tormenta_electrica",
    "Hurricane Warning": "ciclon_tropical",
    "Hurricane Watch": "ciclon_tropical",
    "Tropical Storm Warning": "ciclon_tropical",
    "Winter Storm Warning": "nevada",
    "Blizzard Warning": "nevada",
    "Extreme Cold Warning": "helada",
    "Wind Advisory": "viento_fuerte",
    "High Wind Warning": "viento_fuerte",
    "Excessive Heat Warning": "ola_calor",
    "Heat Advisory": "ola_calor",
    "Dense Fog Advisory": "niebla",
    "Dust Storm Warning": "polvo",
    "Tsunami Warning": "tsunami",
    "Tsunami Watch": "tsunami",
    "Earthquake Warning": "sismo",
    "Red Flag Warning": "incendio_forestal",
}


# ---------------------------------------------------------------------------
# Timestamp helpers
# ---------------------------------------------------------------------------

def _to_utc_iso(value: str | None) -> str | None:
    """Normalize a timestamp string to UTC ISO 8601 (``YYYY-MM-DDTHH:MM:SSZ``).

    NWS timestamps are ISO 8601 but may carry an explicit timezone offset
    (e.g. ``2026-11-25T07:00:00-05:00``). This function converts them to UTC.
    Returns ``None`` if the input is absent or unparseable.
    """
    if not value or not isinstance(value, str):
        return None
    # Strip a trailing 'Z' if already UTC, then try common formats.
    for fmt in (
        "%Y-%m-%dT%H:%M:%S%z",   # e.g. 2026-11-25T12:00:00+00:00 or -05:00
        "%Y-%m-%dT%H:%M:%SZ",    # already Z-suffixed
        "%Y-%m-%dT%H:%M:%S",     # naive — assume UTC
    ):
        try:
            dt = datetime.strptime(value.replace("Z", "+00:00") if fmt == "%Y-%m-%dT%H:%M:%SZ" else value, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt_utc = dt.astimezone(timezone.utc)
            return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def _build_id(props: dict[str, Any], event: str) -> str:
    """Build a stable alert id, falling back to a composite string."""
    nws_id = props.get("id")
    if nws_id:
        return str(nws_id)
    onset = props.get("onset") or props.get("effective") or "unknown"
    return f"nws-{event.lower().replace(' ', '_')}-{onset}"


def _validate_nws_response(data: Any) -> list[dict[str, Any]]:
    """Validate the GeoJSON response and return its feature list."""
    if not isinstance(data, dict):
        raise ValueError(f"NWS response must be a JSON object, got {type(data).__name__}")
    if "features" not in data:
        raise ValueError("NWS response is missing 'features'")
    features = data["features"]
    if not isinstance(features, list):
        raise ValueError("NWS response 'features' must be a list")
    for index, feature in enumerate(features):
        if not isinstance(feature, dict):
            raise ValueError(f"NWS feature {index} must be an object")
        if not isinstance(feature.get("properties"), dict):
            raise ValueError(f"NWS feature {index} is missing a properties object")
    return features


def parse_nws_response(data: dict[str, Any]) -> list[HazardAlert]:
    """Parse a GeoJSON features response from the NWS alerts endpoint.

    This function is intentionally pure (no I/O) so it can be tested and
    targeted by Hypothesis independently of network calls.

    An official alert is never dropped for missing timestamps (that would
    lower the risk): ``starts_at`` is onset, else effective, else ``None``;
    ``ends_at`` is ends, else expires, else ``None``; ``issued_at`` is ``sent``.
    """
    alerts: list[HazardAlert] = []
    features = _validate_nws_response(data)

    for feature in features:
        props: dict[str, Any] = feature.get("properties") or {}
        event: str = props.get("event") or ""
        slug = NWS_EVENT_TO_SLUG.get(event)
        if slug is None:
            # Unknown event type — skip rather than invent a slug.
            continue

        starts_at = _to_utc_iso(props.get("onset")) or _to_utc_iso(props.get("effective"))
        ends_at = _to_utc_iso(props.get("ends")) or _to_utc_iso(props.get("expires"))
        issued_at = _to_utc_iso(props.get("sent"))
        severity = props.get("severity") or "Unknown"
        level = nws_level(severity)

        alerts.append(
            HazardAlert(
                id=_build_id(props, event),
                hazard=slug,
                level=level,
                kind="official",
                source=_SOURCE,
                title=props.get("headline") or event,
                description=props.get("description") or "",
                official_recommendation=props.get("instruction"),
                area_name=props.get("areaDesc"),
                starts_at=starts_at,
                ends_at=ends_at,
                source_url=_BASE_URL,
                issued_at=issued_at,
                issued_precision="datetime" if issued_at else None,
                scope="point",
            )
        )

    return alerts


# ---------------------------------------------------------------------------
# Provider class
# ---------------------------------------------------------------------------

class NWSProvider:
    """Official weather alerts from the National Weather Service (US only)."""

    name: str = _SOURCE

    def __init__(self) -> None:
        self._cache: TTLCache = TTLCache(ttl_seconds=900)

    def covers(self, country_code: str) -> bool:
        """NWS covers only the United States."""
        return country_code == "US"

    def fetch_alerts(
        self, lat: float, lon: float, refresh: bool = False
    ) -> ProviderResult:
        """Fetch active NWS alerts for the given coordinates.

        Never raises; on any error returns ok=False with a description.
        Uses precise lat/lon for the HTTP request. The cache key is the point
        rounded to 4 decimals (about 11 m); only ok results are cached and
        ``refresh=True`` skips the cache read.
        """
        try:
            cache_key = point_key(lat, lon, 4)
            cached = None if refresh else self._cache.get(cache_key)
            if cached is not None:
                return cached

            response = httpx.get(
                _BASE_URL,
                params={"point": f"{lat},{lon}"},
                headers={"User-Agent": _USER_AGENT},
                timeout=_TIMEOUT,
            )
            response.raise_for_status()
            data: dict[str, Any] = response.json()
            alerts = parse_nws_response(data)
            result = ProviderResult(
                source=self.name, ok=True, alerts=alerts, error=None
            )
        except Exception as exc:  # noqa: BLE001
            return ProviderResult(
                source=self.name, ok=False, alerts=[], error=str(exc)
            )

        self._cache.set(cache_key, result)
        return result
