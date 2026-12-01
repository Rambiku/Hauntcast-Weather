# integrations/weather_providers/open_meteo.py
"""Open-Meteo weather provider — global estimated-level hazard alerts.

Fetches hourly forecast data for the next 24 hours and maps the worst
observed value for each variable to a Skull Scale level.  All levels go
through ``cap_estimated`` and are therefore capped at 3.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from integrations.weather_providers.base import HazardAlert, ProviderResult
from integrations.weather_providers.cache import TTLCache, round_coords
from services.risk_scale import cap_estimated

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_BASE_URL = "https://api.open-meteo.com/v1/forecast"
_HOURLY_VARS = (
    "precipitation,weather_code,wind_gusts_10m,"
    "temperature_2m,uv_index,snowfall,visibility"
)
_REQUIRED_HOURLY_KEYS = {
    "precipitation", "weather_code", "wind_gusts_10m",
    "temperature_2m", "uv_index", "snowfall", "visibility",
}
_TIMEOUT = httpx.Timeout(10.0)
_SOURCE = "open_meteo"


# ---------------------------------------------------------------------------
# Threshold helpers
# ---------------------------------------------------------------------------

def _precip_level(mm_per_h: float) -> int:
    """Map precipitation (mm/h) to a raw Skull Scale level (1–3)."""
    if mm_per_h >= 30:
        return 3
    if mm_per_h >= 15:
        return 2
    if mm_per_h >= 5:
        return 1
    return 0


def _weather_code_thunderstorm_level(code: int) -> int:
    """Map a single WMO weather code to its thunderstorm level (0 = none)."""
    if code == 99:
        return 3
    if code in (96, 97):
        return 2
    if code == 95:
        return 1
    return 0


def _weather_code_hail_level(code: int) -> int:
    """Map a single WMO weather code to its hail level (0 = none)."""
    if code == 99:
        return 3
    if code == 96:
        return 2
    return 0


def _wind_level(km_per_h: float) -> int:
    if km_per_h >= 100:
        return 3
    if km_per_h >= 70:
        return 2
    if km_per_h >= 50:
        return 1
    return 0


def _frost_level(celsius: float) -> int:
    if celsius <= -5:
        return 3
    if celsius <= 0:
        return 2
    if celsius <= 2:
        return 1
    return 0


def _heat_level(celsius: float) -> int:
    if celsius >= 42:
        return 3
    if celsius >= 39:
        return 2
    if celsius >= 36:
        return 1
    return 0


def _uv_level(uv: float) -> int:
    if uv >= 11:
        return 3
    if uv >= 8:
        return 2
    if uv >= 6:
        return 1
    return 0


def _snow_level(cm_per_h: float) -> int:
    if cm_per_h >= 10:
        return 3
    if cm_per_h >= 5:
        return 2
    if cm_per_h >= 1:
        return 1
    return 0


def _fog_level(meters: float) -> int:
    if meters <= 100:
        return 3
    if meters <= 500:
        return 2
    if meters <= 1000:
        return 1
    return 0


def _flood_level_from_sum(mm_6h: float) -> int:
    """Map a 6-hour precipitation sum (mm) to a flood level."""
    if mm_6h >= 200:
        return 3
    if mm_6h >= 100:
        return 2
    if mm_6h >= 50:
        return 1
    return 0


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def _safe_values(hourly: dict[str, Any], key: str) -> list[float]:
    """Return a list of numeric values from hourly[key], skipping None."""
    raw = hourly.get(key, []) or []
    return [v for v in raw if isinstance(v, (int, float)) and v is not None]


def _six_hour_sums(values: list[float]) -> list[float]:
    """Slide a 6-hour window over hourly values and return window sums."""
    sums: list[float] = []
    for i in range(len(values) - 5):
        sums.append(sum(values[i : i + 6]))
    return sums


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _make_alert(
    slug: str,
    level: int,
    title: str,
    description: str,
    starts_at: str,
    ends_at: str,
) -> HazardAlert:
    return HazardAlert(
        id=f"{_SOURCE}-{slug}-{uuid.uuid4().hex[:8]}",
        hazard=slug,
        level=level,
        kind="estimated",
        source=_SOURCE,
        title=title,
        description=description,
        official_recommendation=None,
        area_name=None,
        starts_at=starts_at,
        ends_at=ends_at,
        source_url=_BASE_URL,
    )


def _validate_response(data: dict[str, Any]) -> str | None:
    """Return an error string if the response is missing required keys, else None."""
    if not isinstance(data, dict):
        return "Response is not a JSON object"
    hourly = data.get("hourly")
    if not isinstance(hourly, dict):
        return "Response missing 'hourly' object"
    missing = _REQUIRED_HOURLY_KEYS - hourly.keys()
    if missing:
        return f"Response missing hourly variables: {', '.join(sorted(missing))}"
    return None


def parse_open_meteo_response(
    data: dict[str, Any], lat: float, lon: float
) -> list[HazardAlert]:
    """Parse an Open-Meteo hourly JSON response into HazardAlerts.

    This function is intentionally pure (no I/O) so it can be tested and
    targeted by Hypothesis independently of network calls.

    Raises ValueError if the response is structurally invalid; the caller
    (fetch_alerts) wraps this in its exception handler.
    """
    validation_error = _validate_response(data)
    if validation_error:
        raise ValueError(validation_error)

    hourly = data["hourly"]
    now = _now_utc()
    starts_at = _iso(now)
    ends_at = _iso(now + timedelta(hours=24))

    alerts: list[HazardAlert] = []

    def _emit(slug: str, raw_level: int, title: str, desc: str) -> None:
        level = cap_estimated(raw_level)
        if level > 0:
            alerts.append(_make_alert(slug, level, title, desc, starts_at, ends_at))

    # --- lluvia_intensa (precipitation mm/h) --------------------------------
    precip_vals = _safe_values(hourly, "precipitation")
    if precip_vals:
        worst = max(precip_vals)
        _emit(
            "lluvia_intensa",
            _precip_level(worst),
            f"Heavy rain ({worst:.1f} mm/h)",
            f"Maximum hourly precipitation of {worst:.1f} mm/h expected in the next 24 hours.",
        )

    # --- tormenta_electrica / granizo (weather_code) ------------------------
    # Each code is evaluated independently; we take the worst level across
    # all codes in the 24-h window rather than using the numerically highest
    # code (e.g. code 63 > 61 numerically, but neither is a thunderstorm).
    code_vals_raw = hourly.get("weather_code", []) or []
    int_codes = [
        int(v)
        for v in code_vals_raw
        if isinstance(v, (int, float)) and v is not None
    ]
    if int_codes:
        worst_storm_lvl = max(_weather_code_thunderstorm_level(c) for c in int_codes)
        worst_hail_lvl = max(_weather_code_hail_level(c) for c in int_codes)

        # Report which code drove the worst level (for the alert title/desc).
        storm_driver = max(
            (c for c in int_codes if _weather_code_thunderstorm_level(c) == worst_storm_lvl),
            default=int_codes[0],
        )
        hail_driver = max(
            (c for c in int_codes if _weather_code_hail_level(c) == worst_hail_lvl),
            default=int_codes[0],
        )

        _emit(
            "tormenta_electrica",
            worst_storm_lvl,
            f"Thunderstorm (WMO code {storm_driver})",
            f"Thunderstorm conditions (WMO code {storm_driver}) expected.",
        )
        _emit(
            "granizo",
            worst_hail_lvl,
            f"Hail risk (WMO code {hail_driver})",
            f"Hail possible (WMO code {hail_driver}).",
        )

    # --- viento_fuerte (wind_gusts_10m km/h) --------------------------------
    wind_vals = _safe_values(hourly, "wind_gusts_10m")
    if wind_vals:
        worst = max(wind_vals)
        _emit(
            "viento_fuerte",
            _wind_level(worst),
            f"Strong winds (gusts {worst:.0f} km/h)",
            f"Wind gusts up to {worst:.0f} km/h expected in the next 24 hours.",
        )

    # --- helada / ola_calor (temperature_2m °C) -----------------------------
    temp_vals = _safe_values(hourly, "temperature_2m")
    if temp_vals:
        min_temp = min(temp_vals)
        max_temp = max(temp_vals)
        _emit(
            "helada",
            _frost_level(min_temp),
            f"Frost risk (min {min_temp:.1f} °C)",
            f"Minimum temperature of {min_temp:.1f} °C expected.",
        )
        _emit(
            "ola_calor",
            _heat_level(max_temp),
            f"Heat wave (max {max_temp:.1f} °C)",
            f"Maximum temperature of {max_temp:.1f} °C expected.",
        )

    # --- radiacion_uv (uv_index) --------------------------------------------
    uv_vals = _safe_values(hourly, "uv_index")
    if uv_vals:
        worst = max(uv_vals)
        _emit(
            "radiacion_uv",
            _uv_level(worst),
            f"Extreme UV radiation (index {worst:.1f})",
            f"UV index reaching {worst:.1f} expected.",
        )

    # --- nevada (snowfall cm/h) ---------------------------------------------
    snow_vals = _safe_values(hourly, "snowfall")
    if snow_vals:
        worst = max(snow_vals)
        _emit(
            "nevada",
            _snow_level(worst),
            f"Snowfall ({worst:.1f} cm/h)",
            f"Snowfall up to {worst:.1f} cm/h expected.",
        )

    # --- niebla (visibility m) ----------------------------------------------
    vis_vals = _safe_values(hourly, "visibility")
    if vis_vals:
        worst = min(vis_vals)  # lower is worse
        _emit(
            "niebla",
            _fog_level(worst),
            f"Dense fog (visibility {worst:.0f} m)",
            f"Visibility dropping to {worst:.0f} m expected.",
        )

    # --- inundacion (6-h precipitation sum mm) ------------------------------
    if precip_vals:
        sums = _six_hour_sums(precip_vals)
        if sums:
            worst_sum = max(sums)
            _emit(
                "inundacion",
                _flood_level_from_sum(worst_sum),
                f"Flood risk ({worst_sum:.0f} mm/6h)",
                f"Accumulated precipitation of {worst_sum:.0f} mm over 6 hours expected.",
            )

    return alerts


# ---------------------------------------------------------------------------
# Provider class
# ---------------------------------------------------------------------------

class OpenMeteoProvider:
    """Estimated-level weather alerts from Open-Meteo (global)."""

    name: str = _SOURCE

    def __init__(self) -> None:
        self._cache: TTLCache = TTLCache(ttl_seconds=900)

    def covers(self, country_code: str) -> bool:  # noqa: ARG002
        """Open-Meteo is global; covers every country."""
        return True

    def fetch_alerts(self, lat: float, lon: float) -> ProviderResult:
        """Fetch hourly forecast and return estimated hazard alerts.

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

            response = httpx.get(
                _BASE_URL,
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "hourly": _HOURLY_VARS,
                    "forecast_days": 1,
                    "timezone": "UTC",
                },
                timeout=_TIMEOUT,
            )
            response.raise_for_status()
            data: dict[str, Any] = response.json()

            validation_error = _validate_response(data)
            if validation_error:
                result = ProviderResult(
                    source=self.name, ok=False, alerts=[], error=validation_error
                )
                self._cache.set(cache_key, result)
                return result

            alerts = parse_open_meteo_response(data, lat, lon)
            result = ProviderResult(
                source=self.name, ok=True, alerts=alerts, error=None
            )
        except Exception as exc:  # noqa: BLE001
            return ProviderResult(
                source=self.name, ok=False, alerts=[], error=str(exc)
            )

        self._cache.set(cache_key, result)
        return result
