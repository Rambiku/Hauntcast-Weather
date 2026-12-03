# integrations/weather_providers/open_meteo.py
"""Open-Meteo weather provider: global *estimated* hazard alerts and current weather.

Algorithm (see .kiro/specs/m5b-weather-home/design.md, section 5):

- One request with ``timeformat=unixtime`` returns ``current``, ``hourly`` and
  ``daily`` blocks. The parsed forecast is cached per 0.01 degree cell (the
  model grid is about 11 km, so the cell only avoids repeated calls for almost
  the same place; alerts are reported with ``scope="area"``).
- Every hourly sample is tied to its hour. Only samples whose interval is still
  in the future are evaluated. ``precipitation``, ``snowfall`` and
  ``wind_gusts_10m`` are "preceding hour" values (interval ``[T-1h, T]``); the
  other variables are instants (interval ``[T, T+1h)``).
- Rain and flood look 72 h ahead, every other hazard 24 h.
- Flood = maximum precipitation sum over 6 REAL consecutive hours. A window
  with a missing value or a time gap is skipped; missing values are never
  dropped and the rest summed.
- Thresholds are those of .kiro/specs/m3-providers/design.md (unchanged).
  Estimated levels are capped at 3 (``cap_estimated``).
"""
from __future__ import annotations

import dataclasses
import math
from datetime import datetime, timezone
from typing import Any, Callable

import httpx

from integrations.weather_providers.base import CurrentWeather, HazardAlert, ProviderResult
from integrations.weather_providers.cache import TTLCache
from integrations.weather_providers.geo import cell_key, haversine_km
from services.risk_scale import cap_estimated

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_BASE_URL = "https://api.open-meteo.com/v1/forecast"
_SOURCE = "open_meteo"
_TIMEOUT = httpx.Timeout(10.0)
_CELL_DEG = 0.01
_RESOLUTION_KM = 11.0
_CACHE_TTL_SECONDS = 900
_HOUR = 3600

_CURRENT_VARS = (
    "temperature_2m,apparent_temperature,relative_humidity_2m,"
    "weather_code,wind_speed_10m,wind_gusts_10m,is_day"
)
_HOURLY_VARS = (
    "precipitation,precipitation_probability,weather_code,wind_gusts_10m,"
    "temperature_2m,uv_index,snowfall,visibility"
)
_DAILY_VARS = "temperature_2m_max,temperature_2m_min"

# Hourly arrays that must be present for the response to be usable.
_REQUIRED_HOURLY_KEYS = (
    "precipitation", "weather_code", "wind_gusts_10m",
    "temperature_2m", "uv_index", "snowfall", "visibility",
)
_OPTIONAL_HOURLY_KEYS = ("precipitation_probability",)

_INTENSITY_BY_LEVEL = {1: "moderate", 2: "high", 3: "extreme"}


# ---------------------------------------------------------------------------
# Threshold helpers (unchanged from the M3 spec)
# ---------------------------------------------------------------------------

def _precip_level(mm_per_h: float) -> int:
    """Map precipitation (mm/h) to a raw Skull Scale level (0-3)."""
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
# Time and number helpers
# ---------------------------------------------------------------------------

def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso_ts(ts: int | float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_real(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _finite_or_none(value: object) -> float | None:
    """Return ``value`` as a finite float, or None for None/bool/other/nan/inf."""
    if not _is_real(value):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _fmt(value: float) -> str:
    """Compact number: at most 2 decimals, no trailing zeros."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _code_or_none(value: float | None) -> int | None:
    """A WMO code is an integral number; anything else counts as missing."""
    if value is None or not float(value).is_integer():
        return None
    return int(value)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

@dataclasses.dataclass
class _Forecast:
    """A structurally validated Open-Meteo response."""

    times: list[int]                              # UTC epoch seconds, strictly increasing
    series: dict[str, list[float | None]]         # hourly arrays aligned with ``times``
    current: Any                                  # raw ``current`` block (validated at use)
    daily: Any                                    # raw ``daily`` block (validated at use)
    grid_lat: float | None
    grid_lon: float | None


def _clean_series(name: str, raw: object, expected_len: int) -> list[float | None]:
    if not isinstance(raw, list):
        raise ValueError(f"hourly '{name}' is not a list")
    if len(raw) != expected_len:
        raise ValueError(f"hourly '{name}' has {len(raw)} values for {expected_len} hours")
    cleaned: list[float | None] = []
    for value in raw:
        if value is None:
            cleaned.append(None)
        elif _is_real(value):
            cleaned.append(_finite_or_none(value))  # nan/inf/overflow -> missing
        else:
            raise ValueError(f"hourly '{name}' contains a non-numeric value")
    return cleaned


def _parse_forecast(data: object) -> _Forecast:
    """Validate the structure of a response. Raises ValueError on any problem."""
    if not isinstance(data, dict):
        raise ValueError("Response is not a JSON object")
    hourly = data.get("hourly")
    if not isinstance(hourly, dict):
        raise ValueError("Response missing 'hourly' object")
    times = hourly.get("time")
    if not isinstance(times, list) or not times:
        raise ValueError("hourly 'time' is missing or empty")
    if not all(_is_int(t) for t in times):
        raise ValueError("hourly 'time' must contain integer unix timestamps")
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("hourly 'time' is not strictly increasing")
    missing = [k for k in _REQUIRED_HOURLY_KEYS if k not in hourly]
    if missing:
        raise ValueError(f"Response missing hourly variables: {', '.join(sorted(missing))}")

    series: dict[str, list[float | None]] = {}
    for key in _REQUIRED_HOURLY_KEYS:
        series[key] = _clean_series(key, hourly[key], len(times))
    for key in _OPTIONAL_HOURLY_KEYS:
        if key in hourly:
            series[key] = _clean_series(key, hourly[key], len(times))

    return _Forecast(
        times=list(times),
        series=series,
        current=data.get("current"),
        daily=data.get("daily"),
        grid_lat=_finite_or_none(data.get("latitude")),
        grid_lon=_finite_or_none(data.get("longitude")),
    )


# ---------------------------------------------------------------------------
# Sample windows
# ---------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class _Sample:
    idx: int                 # index in the response arrays
    t: int                   # hour stamp (epoch seconds)
    value: float | None


def _interval(t: int, preceding: bool) -> tuple[int, int]:
    """Time interval a sample describes: preceding-hour value or instant."""
    return (t - _HOUR, t) if preceding else (t, t + _HOUR)


def _window_samples(
    fc: _Forecast, var: str, preceding: bool, horizon_h: int, now_ts: int,
    coerce: Callable[[float | None], float | None] | None = None,
) -> list[_Sample]:
    """Samples whose interval ends after ``now`` and starts within the horizon."""
    values = fc.series[var]
    limit = now_ts + horizon_h * _HOUR
    out: list[_Sample] = []
    for idx, t in enumerate(fc.times):
        start, end = _interval(t, preceding)
        if end > now_ts and start < limit:
            value = values[idx]
            if coerce is not None:
                value = coerce(value)
            out.append(_Sample(idx, t, value))
    return out


def _consecutive(a: _Sample, b: _Sample) -> bool:
    return b.t - a.t == _HOUR


# ---------------------------------------------------------------------------
# Hazard evaluation
# ---------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class _HazardSpec:
    slug: str
    phenomenon: str
    var: str
    preceding: bool
    horizon_h: int
    level_fn: Callable[[float], int]
    worst: str                                   # "max" or "min": which end is dangerous
    metric: Callable[[float], str]               # short metric text used in the title
    detail: Callable[[float], str]               # sentence fragment used in the description
    coerce: Callable[[float | None], float | None] | None = None


def _code_spec(slug: str, phenomenon: str, level_fn: Callable[[int], int], noun: str) -> _HazardSpec:
    return _HazardSpec(
        slug=slug, phenomenon=phenomenon, var="weather_code", preceding=False, horizon_h=24,
        level_fn=lambda v: level_fn(int(v)), worst="max",
        metric=lambda v: f"WMO code {int(v)}",
        detail=lambda v: f"{noun} (WMO weather code {int(v)})",
        coerce=lambda v: None if _code_or_none(v) is None else float(_code_or_none(v)),
    )


_SPECS: tuple[_HazardSpec, ...] = (
    _HazardSpec(
        "lluvia_intensa", "Heavy rain", "precipitation", True, 72, _precip_level, "max",
        lambda v: f"{_fmt(v)} mm/h", lambda v: f"Hourly precipitation of {_fmt(v)} mm/h",
    ),
    _code_spec("tormenta_electrica", "Thunderstorm", _weather_code_thunderstorm_level,
               "Thunderstorm conditions"),
    _code_spec("granizo", "Hail", _weather_code_hail_level, "Hail possible"),
    _HazardSpec(
        "viento_fuerte", "Strong winds", "wind_gusts_10m", True, 24, _wind_level, "max",
        lambda v: f"gusts {_fmt(v)} km/h", lambda v: f"Wind gusts of {_fmt(v)} km/h",
    ),
    _HazardSpec(
        "helada", "Frost", "temperature_2m", False, 24, _frost_level, "min",
        lambda v: f"min {_fmt(v)} °C", lambda v: f"Air temperature of {_fmt(v)} °C",
    ),
    _HazardSpec(
        "ola_calor", "High temperatures", "temperature_2m", False, 24, _heat_level, "max",
        lambda v: f"max {_fmt(v)} °C", lambda v: f"Air temperature of {_fmt(v)} °C",
    ),
    _HazardSpec(
        "radiacion_uv", "UV radiation", "uv_index", False, 24, _uv_level, "max",
        lambda v: f"index {_fmt(v)}", lambda v: f"UV index of {_fmt(v)}",
    ),
    _HazardSpec(
        "nevada", "Snowfall", "snowfall", True, 24, _snow_level, "max",
        lambda v: f"{_fmt(v)} cm/h", lambda v: f"Snowfall of {_fmt(v)} cm/h",
    ),
    _HazardSpec(
        "niebla", "Dense fog", "visibility", False, 24, _fog_level, "min",
        lambda v: f"visibility {_fmt(v)} m", lambda v: f"Visibility of {_fmt(v)} m",
    ),
)


def _probability(fc: _Forecast, indices: list[int]) -> float | None:
    """Maximum source-supplied precipitation probability over ``indices``, else None."""
    values = fc.series.get("precipitation_probability")
    if values is None:
        return None
    usable = [values[i] for i in indices if values[i] is not None and 0 <= values[i] <= 100]
    return max(usable) if usable else None


def _build_alert(
    *, slug: str, phenomenon: str, level: int, metric: str, description: str,
    peak: tuple[int, int], run: tuple[int, int], peak_epoch: int,
    probability: float | None,
) -> HazardAlert:
    intensity = _INTENSITY_BY_LEVEL[level]
    return HazardAlert(
        id=f"{_SOURCE}-{slug}-{peak_epoch}",
        hazard=slug,
        level=level,
        kind="estimated",
        source=_SOURCE,
        title=f"{phenomenon}: {intensity.capitalize()} ({metric})",
        description=description,
        official_recommendation=None,
        area_name=None,
        starts_at=_iso_ts(run[0]),
        ends_at=_iso_ts(run[1]),
        source_url=_BASE_URL,
        peak_starts_at=_iso_ts(peak[0]),
        peak_ends_at=_iso_ts(peak[1]),
        probability_percent=probability,
        probability_basis="precipitation" if probability is not None else None,
        intensity=intensity,
        scope="area",
        resolution_km=_RESOLUTION_KM,
    )


def _evaluate_sample_hazard(
    fc: _Forecast, spec: _HazardSpec, now_ts: int
) -> tuple[HazardAlert | None, str | None]:
    """Evaluate one per-sample hazard. Returns (alert or None, issue or None)."""
    samples = _window_samples(fc, spec.var, spec.preceding, spec.horizon_h, now_ts, spec.coerce)
    if not any(s.value is not None for s in samples):
        return None, f"{spec.slug}: no usable '{spec.var}' values in the next {spec.horizon_h} h"

    levels: list[int | None] = [
        None if s.value is None else spec.level_fn(s.value) for s in samples
    ]

    def extremity(pos: int) -> tuple[int, float]:
        value = samples[pos].value
        assert value is not None
        return (levels[pos] or 0, value if spec.worst == "max" else -value)

    positions = [p for p, s in enumerate(samples) if s.value is not None]
    peak_pos = max(positions, key=lambda p: (extremity(p), -p))   # earliest on ties
    peak_level = cap_estimated(levels[peak_pos])
    if peak_level < 1:
        return None, None

    # Contiguous run of REAL consecutive hours with level >= 1 around the peak.
    lo = hi = peak_pos
    while lo > 0 and (levels[lo - 1] or 0) >= 1 and _consecutive(samples[lo - 1], samples[lo]):
        lo -= 1
    while (
        hi + 1 < len(samples)
        and (levels[hi + 1] or 0) >= 1
        and _consecutive(samples[hi], samples[hi + 1])
    ):
        hi += 1

    peak_sample = samples[peak_pos]
    peak_value = peak_sample.value
    assert peak_value is not None
    run_start = _interval(samples[lo].t, spec.preceding)[0]
    run_end = _interval(samples[hi].t, spec.preceding)[1]
    peak_iv = _interval(peak_sample.t, spec.preceding)

    description = (
        f"Forecast peak: {spec.detail(peak_value)}, between {_iso_ts(peak_iv[0])} and "
        f"{_iso_ts(peak_iv[1])} (modelled grid of about {_fmt(_RESOLUTION_KM)} km)."
    )
    if spec.slug == "ola_calor":
        hours = hi - lo + 1
        description += (
            f" Temperature stays at or above 36 °C for {hours} consecutive "
            f"hour{'s' if hours != 1 else ''} around the peak."
        )
    probability = (
        _probability(fc, [peak_sample.idx]) if spec.slug == "lluvia_intensa" else None
    )
    alert = _build_alert(
        slug=spec.slug, phenomenon=spec.phenomenon, level=peak_level,
        metric=spec.metric(peak_value), description=description,
        peak=peak_iv, run=(run_start, run_end), peak_epoch=peak_sample.t,
        probability=probability,
    )
    return alert, None


def _evaluate_flood(fc: _Forecast, now_ts: int) -> tuple[HazardAlert | None, str | None]:
    """Maximum 6-hour precipitation sum over real consecutive hours (72 h horizon)."""
    samples = _window_samples(fc, "precipitation", True, 72, now_ts)
    windows: dict[int, tuple[float, int]] = {}      # start position -> (sum, level)
    for p in range(len(samples) - 5):
        chunk = samples[p:p + 6]
        if any(s.value is None for s in chunk):
            continue
        if not all(_consecutive(a, b) for a, b in zip(chunk, chunk[1:])):
            continue
        total = round(sum(s.value for s in chunk if s.value is not None), 6)
        windows[p] = (total, _flood_level_from_sum(total))
    if not windows:
        return None, "inundacion: no complete 6-hour precipitation window in the next 72 h"

    peak_p = max(windows, key=lambda p: (windows[p][0], -p))
    peak_sum, raw_level = windows[peak_p]
    level = cap_estimated(raw_level)
    if level < 1:
        return None, None

    lo = hi = peak_p
    while windows.get(lo - 1, (0.0, 0))[1] >= 1:
        lo -= 1
    while windows.get(hi + 1, (0.0, 0))[1] >= 1:
        hi += 1

    peak_iv = (samples[peak_p].t - _HOUR, samples[peak_p + 5].t)
    run = (samples[lo].t - _HOUR, samples[hi + 5].t)
    probability = _probability(fc, [s.idx for s in samples[peak_p:peak_p + 6]])
    description = (
        f"Forecast peak: accumulated precipitation of {_fmt(peak_sum)} mm over 6 consecutive "
        f"hours, between {_iso_ts(peak_iv[0])} and {_iso_ts(peak_iv[1])} "
        f"(modelled grid of about {_fmt(_RESOLUTION_KM)} km)."
    )
    alert = _build_alert(
        slug="inundacion", phenomenon="Flood risk", level=level,
        metric=f"{_fmt(peak_sum)} mm/6h", description=description,
        peak=peak_iv, run=run, peak_epoch=samples[peak_p].t, probability=probability,
    )
    return alert, None


def _evaluate_forecast(fc: _Forecast, now_ts: int) -> tuple[list[HazardAlert], list[str]]:
    alerts: list[HazardAlert] = []
    issues: list[str] = []
    for spec in _SPECS:
        alert, issue = _evaluate_sample_hazard(fc, spec, now_ts)
        if alert is not None:
            alerts.append(alert)
        if issue is not None:
            issues.append(issue)
    flood, flood_issue = _evaluate_flood(fc, now_ts)
    if flood is not None:
        alerts.append(flood)
    if flood_issue is not None:
        issues.append(flood_issue)
    return alerts, issues


def parse_open_meteo_response(
    data: dict[str, Any], lat: float = 0.0, lon: float = 0.0,  # noqa: ARG001
    now: datetime | None = None,
) -> list[HazardAlert]:
    """Pure helper: alerts for a response dict (``timeformat=unixtime``).

    Raises ValueError if the response is structurally invalid. Variables with
    no usable value are simply skipped here; ``fetch_alerts`` reports them.
    """
    fc = _parse_forecast(data)
    now_ts = int((now or _now_utc()).timestamp())
    return _evaluate_forecast(fc, now_ts)[0]


# ---------------------------------------------------------------------------
# Current weather
# ---------------------------------------------------------------------------

def _build_current(fc: _Forecast, lat: float, lon: float, now_ts: int) -> CurrentWeather:
    cur = fc.current
    if not isinstance(cur, dict):
        return CurrentWeather(status="unavailable", source=_SOURCE,
                              error="Response has no 'current' block")
    temperature = _finite_or_none(cur.get("temperature_2m"))
    if temperature is None:
        return CurrentWeather(status="unavailable", source=_SOURCE,
                              error="Current temperature not provided by the source")

    observed = cur.get("time")
    is_day_raw = cur.get("is_day")
    code = _finite_or_none(cur.get("weather_code"))

    temp_max = temp_min = None
    daily = fc.daily
    if isinstance(daily, dict) and isinstance(daily.get("time"), list):
        days = daily["time"]
        maxes, mins = daily.get("temperature_2m_max"), daily.get("temperature_2m_min")
        for i, day_start in enumerate(days):
            if not _is_int(day_start):
                continue
            nxt = days[i + 1] if i + 1 < len(days) and _is_int(days[i + 1]) else day_start + 24 * _HOUR
            if day_start <= now_ts < nxt:
                if isinstance(maxes, list) and i < len(maxes):
                    temp_max = _finite_or_none(maxes[i])
                if isinstance(mins, list) and i < len(mins):
                    temp_min = _finite_or_none(mins[i])
                break

    grid_distance = None
    if fc.grid_lat is not None and fc.grid_lon is not None:
        grid_distance = round(haversine_km(lat, lon, fc.grid_lat, fc.grid_lon), 1)

    return CurrentWeather(
        status="ok",
        source=_SOURCE,
        observed_at=_iso_ts(observed) if _is_int(observed) else None,
        temperature_c=temperature,
        apparent_temperature_c=_finite_or_none(cur.get("apparent_temperature")),
        relative_humidity_pct=_finite_or_none(cur.get("relative_humidity_2m")),
        weather_code=_code_or_none(code),
        is_day=bool(is_day_raw) if is_day_raw in (0, 1) and not isinstance(is_day_raw, bool) else None,
        wind_speed_kmh=_finite_or_none(cur.get("wind_speed_10m")),
        wind_gusts_kmh=_finite_or_none(cur.get("wind_gusts_10m")),
        temp_max_c=temp_max,
        temp_min_c=temp_min,
        scope="area",
        resolution_km=_RESOLUTION_KM,
        grid_distance_km=grid_distance,
    )


# ---------------------------------------------------------------------------
# Provider class
# ---------------------------------------------------------------------------

class OpenMeteoProvider:
    """Estimated hazard alerts and current weather from Open-Meteo (global)."""

    name: str = _SOURCE

    def __init__(self) -> None:
        self._cache: TTLCache = TTLCache(ttl_seconds=_CACHE_TTL_SECONDS)

    def covers(self, country_code: str) -> bool:  # noqa: ARG002
        """Open-Meteo is global; covers every country."""
        return True

    @staticmethod
    def _cache_key(lat: float, lon: float) -> str:
        i, j = cell_key(lat, lon, _CELL_DEG)
        return f"{i}:{j}"

    def _forecast(self, lat: float, lon: float, refresh: bool) -> _Forecast:
        """Cached (per 0.01 degree cell) forecast. Raises on any failure.

        The HTTP query uses the precise coordinates of the first requester of
        the cell. Failures are never cached. ``refresh`` skips the cache read.
        """
        key = self._cache_key(lat, lon)
        if not refresh:
            cached = self._cache.get(key)
            if cached is not None:
                return cached
        response = httpx.get(
            _BASE_URL,
            params={
                "latitude": lat,
                "longitude": lon,
                "current": _CURRENT_VARS,
                "hourly": _HOURLY_VARS,
                "daily": _DAILY_VARS,
                "forecast_days": 4,
                "timezone": "auto",
                "timeformat": "unixtime",
            },
            timeout=_TIMEOUT,
        )
        response.raise_for_status()
        forecast = _parse_forecast(response.json())
        self._cache.set(key, forecast)
        return forecast

    def fetch_alerts(self, lat: float, lon: float, refresh: bool = False) -> ProviderResult:
        """Return estimated hazard alerts. Never raises."""
        try:
            forecast = self._forecast(lat, lon, refresh)
            alerts, issues = _evaluate_forecast(forecast, int(_now_utc().timestamp()))
            if issues:
                return ProviderResult(
                    source=self.name, ok=False, alerts=alerts,
                    error="Incomplete forecast data: " + "; ".join(issues),
                )
            return ProviderResult(source=self.name, ok=True, alerts=alerts, error=None)
        except Exception as exc:  # noqa: BLE001 - providers never raise
            return ProviderResult(source=self.name, ok=False, alerts=[], error=str(exc) or type(exc).__name__)

    def fetch_current_weather(
        self, lat: float, lon: float, refresh: bool = False
    ) -> CurrentWeather:
        """Current conditions from the same (cached) forecast. Never raises."""
        try:
            forecast = self._forecast(lat, lon, refresh)
            return _build_current(forecast, lat, lon, int(_now_utc().timestamp()))
        except Exception as exc:  # noqa: BLE001 - providers never raise
            return CurrentWeather(
                status="unavailable", source=self.name, error=str(exc) or type(exc).__name__
            )
