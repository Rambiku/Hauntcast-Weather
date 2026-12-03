# integrations/weather_providers/smn.py
"""SMN (Servicio Meteorologico Nacional / Conagua) provider - estimated daily
hazard alerts for Mexico.

Downloads the nationwide daily forecast at most once per hour (gzip-compressed
JSON, about 2463 municipalities x 4 days; every value is a string) and picks
the municipality nearest to the requested point by great-circle distance. A
municipality farther than ``SMN_MAX_DISTANCE_KM`` means "no local coverage".

All four forecast days (``ndia`` 0..3) are evaluated. For each hazard the day
with the highest level is kept (the earliest day on a tie). All levels are
capped at 3 (estimated alerts). Titles and descriptions generated here are in
English.

Time rule: the daily forecast gives a local date (``dloc``) and an hour offset
(``dh``). ``starts_at`` is that local time converted to UTC and ``ends_at`` is
24 hours later. If the local UTC offset cannot be determined reliably (state
with ambiguous border-DST rules, missing tz database, invalid ``dh``) both are
``None``. There is no peak time: the data is daily.
"""
from __future__ import annotations

import gzip
import json
import math
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

import httpx

from integrations.weather_providers.base import HazardAlert, ProviderResult
from integrations.weather_providers.cache import TTLCache
from integrations.weather_providers.geo import haversine_km
from services.risk_scale import cap_estimated

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_NATIONAL_URL = "https://smn.conagua.gob.mx/tools/GUI/webservices/?method=1"
_TIMEOUT = httpx.Timeout(10.0)
_SOURCE = "smn"
_SOURCE_URL = "https://smn.conagua.gob.mx/"
_NATIONAL_KEY = "smn:national"
_NATIONAL_TTL_SECONDS = 3600
_FORECAST_DAYS = (0, 1, 2, 3)

#: Farther than this from the nearest municipality centre = no local coverage.
SMN_MAX_DISTANCE_KM = 30.0

_INTENSITY = {1: "moderate", 2: "high", 3: "extreme"}


# ---------------------------------------------------------------------------
# Level helpers (thresholds from the M3 spec)
# ---------------------------------------------------------------------------

def _rain_level(prec: float) -> int:
    if prec >= 50:
        return 3
    if prec >= 25:
        return 2
    if prec >= 10:
        return 1
    return 0


def _wind_level(velvien: float) -> int:
    if velvien >= 100:
        return 3
    if velvien >= 70:
        return 2
    if velvien >= 50:
        return 1
    return 0


def _heat_level(tmax: float) -> int:
    if tmax >= 42:
        return 3
    if tmax >= 39:
        return 2
    if tmax >= 36:
        return 1
    return 0


def _frost_level(tmin: float) -> int:
    if tmin <= -5:
        return 3
    if tmin <= 0:
        return 2
    if tmin <= 2:
        return 1
    return 0


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def _num(value: object) -> float | None:
    """Parse a string/number into a finite float, else None (bool excluded)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f = float(value)
    elif isinstance(value, str):
        try:
            f = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return f if math.isfinite(f) else None


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _fold(text: object) -> str:
    s = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in s if not unicodedata.combining(c)).strip().casefold()


# Candidate IANA zones per state. When several zones are listed (states with
# border municipalities that follow US daylight saving time) the offset is only
# trusted if all of them agree at that moment.
_DEFAULT_ZONES = ("America/Mexico_City",)
_STATE_ZONES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("quintana roo", ("America/Cancun",)),
    ("sonora", ("America/Hermosillo",)),
    ("baja california sur", ("America/Mazatlan",)),
    ("baja california", ("America/Tijuana",)),
    ("sinaloa", ("America/Mazatlan",)),
    ("nayarit", ("America/Mazatlan",)),
    ("chihuahua", ("America/Chihuahua", "America/Ciudad_Juarez", "America/Ojinaga")),
    ("coahuila", ("America/Mexico_City", "America/Matamoros")),
    ("nuevo leon", ("America/Mexico_City", "America/Matamoros")),
    ("tamaulipas", ("America/Mexico_City", "America/Matamoros")),
)


def _zones_for_state(state: object) -> tuple[str, ...]:
    name = _fold(state)
    for prefix, zones in _STATE_ZONES:
        if name.startswith(prefix):
            return zones
    return _DEFAULT_ZONES


def _window_utc(dloc: object, dh: object, state: object) -> tuple[str | None, str | None]:
    """``(starts_at, ends_at)`` in UTC from the local date ``dloc`` and hour ``dh``.

    ``dloc`` looks like ``20261202T00``; only the date part is used. Returns
    ``(None, None)`` whenever any input is invalid or the offset is ambiguous.
    """
    try:
        if not isinstance(dloc, str) or len(dloc) < 8 or not dloc[:8].isdigit():
            return None, None
        hours = _num(dh)
        if hours is None or hours != int(hours) or not 0 <= hours <= 24:
            return None, None
        local_date = datetime(int(dloc[:4]), int(dloc[4:6]), int(dloc[6:8]))
        starts: set[datetime] = set()
        for zone in _zones_for_state(state):
            local = (local_date.replace(tzinfo=ZoneInfo(zone))
                     + timedelta(hours=int(hours)))
            starts.add(local.astimezone(timezone.utc))
        if len(starts) != 1:
            return None, None
        start = starts.pop()
        return _iso(start), _iso(start + timedelta(hours=24))
    except Exception:  # noqa: BLE001 - includes missing tz database
        return None, None


def _local_date_text(dloc: object) -> str | None:
    if isinstance(dloc, str) and len(dloc) >= 8 and dloc[:8].isdigit():
        return f"{dloc[:4]}-{dloc[4:6]}-{dloc[6:8]}"
    return None


def _decode_body(response: Any) -> Any:
    """Decode the SMN body: raw gzip or plain JSON, UTF-8 with Latin-1 fallback.

    SMN serves gzip bytes without a ``Content-Encoding`` header, so httpx does
    not decompress them.
    """
    raw = response.content
    if not isinstance(raw, (bytes, bytearray)):
        return response.json()
    raw = bytes(raw)
    if raw.startswith(b"\x1f\x8b"):
        raw = gzip.decompress(raw)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return json.loads(text)


def _municipality_key(row: dict[str, Any]) -> tuple[str, str, str, str]:
    """Identity of a municipality: its ids when present, else its names."""
    ides, idmun = str(row.get("ides", "")).strip(), str(row.get("idmun", "")).strip()
    if ides and idmun:
        return ides, idmun, "", ""
    return "", "", str(row.get("nes", "")).strip(), str(row.get("nmun", "")).strip()


def find_nearest_municipality(
    data: list[dict[str, Any]], lat: float, lon: float
) -> tuple[list[dict[str, Any]], float]:
    """Return ``(rows of the nearest municipality, distance in km)``.

    ``data`` has one row per municipality and forecast day; the rows of the
    nearest municipality are returned ordered by ``ndia`` (rows with an invalid
    ``ndia`` are dropped). Raises ``ValueError`` if no row has usable coordinates.
    """
    best_key: tuple[str, str, str, str] | None = None
    best_dist = math.inf
    seen: dict[tuple[str, str, str, str], float] = {}
    for row in data:
        key = _municipality_key(row)
        if key in seen:
            continue
        mlat, mlon = _num(row.get("lat")), _num(row.get("lon"))
        if mlat is None or mlon is None or not -90 <= mlat <= 90 or not -180 <= mlon <= 180:
            continue
        dist = haversine_km(lat, lon, mlat, mlon)
        seen[key] = dist
        if dist < best_dist:
            best_dist, best_key = dist, key
    if best_key is None:
        raise ValueError("SMN response contains no municipality with valid coordinates")
    rows: list[tuple[int, dict[str, Any]]] = []
    for row in data:
        if _municipality_key(row) != best_key:
            continue
        ndia = _num(row.get("ndia"))
        if ndia is not None and ndia == int(ndia) and int(ndia) in _FORECAST_DAYS:
            rows.append((int(ndia), row))
    rows.sort(key=lambda item: item[0])
    return [r for _, r in rows], best_dist


# ---------------------------------------------------------------------------
# Hazard evaluation
# ---------------------------------------------------------------------------

# slug, phenomenon, source field, level function, metric text, unit text
_HAZARDS: tuple[tuple[str, str, str, Callable[[float], int], Callable[[float], str]], ...] = (
    ("lluvia_intensa", "Heavy rain", "prec", _rain_level, lambda v: f"{v:.1f} mm/day"),
    ("viento_fuerte", "Strong wind", "velvien", _wind_level, lambda v: f"{v:.0f} km/h"),
    ("ola_calor", "High temperatures", "tmax", _heat_level, lambda v: f"max {v:.1f} \u00b0C"),
    ("helada", "Frost", "tmin", _frost_level, lambda v: f"min {v:.1f} \u00b0C"),
)


def _description(slug: str, value: float, when: str | None, run: int | None) -> str:
    on = f" on {when}" if when else ""
    if slug == "lluvia_intensa":
        return f"Daily precipitation of {value:.1f} mm is forecast{on}."
    if slug == "viento_fuerte":
        return f"Wind speed of {value:.0f} km/h is forecast{on}."
    if slug == "ola_calor":
        persistence = ""
        if run:
            persistence = (
                f" Temperatures of 36 \u00b0C or higher are forecast for {run} "
                f"consecutive day{'s' if run != 1 else ''}."
            )
        return f"Maximum temperature of {value:.1f} \u00b0C is forecast{on}." + persistence
    return f"Minimum temperature of {value:.1f} \u00b0C is forecast{on}."


def build_alerts(
    rows: list[dict[str, Any]], distance_km: float
) -> tuple[list[HazardAlert], list[str]]:
    """Evaluate the forecast days of one municipality: ``(alerts, quality_issues)``."""
    issues: list[str] = []
    if not rows:
        return [], ["nearest municipality has no usable forecast days"]

    first = rows[0]
    area = " / ".join(
        p for p in (str(first.get("nes", "")).strip(), str(first.get("nmun", "")).strip()) if p
    ) or None

    alerts: list[HazardAlert] = []
    for slug, phenomenon, field, level_fn, metric in _HAZARDS:
        per_day: list[tuple[dict[str, Any], float | None]] = [
            (row, _num(row.get(field))) for row in rows
        ]
        bad_days = [str(row.get("ndia")) for row, v in per_day if v is None]
        if bad_days:
            issues.append(f"invalid '{field}' on forecast day(s) {', '.join(bad_days)}")
        best_idx: int | None = None
        best_level = 0
        for i, (_, value) in enumerate(per_day):
            if value is None:
                continue
            level = cap_estimated(level_fn(value))
            if level > best_level:  # strict: earliest day wins ties
                best_idx, best_level = i, level
        if best_idx is None:
            continue
        row, value = per_day[best_idx]
        if value is None:  # unreachable: best_idx only points at parsed values
            continue

        run: int | None = None
        if slug == "ola_calor":
            run = 1
            j = best_idx - 1
            while j >= 0 and per_day[j][1] is not None and level_fn(per_day[j][1]) > 0:
                run, j = run + 1, j - 1
            j = best_idx + 1
            while j < len(per_day) and per_day[j][1] is not None and level_fn(per_day[j][1]) > 0:
                run, j = run + 1, j + 1

        probability: float | None = None
        if slug == "lluvia_intensa":
            raw_prob = row.get("probprec")
            if raw_prob is not None and str(raw_prob).strip() != "":
                p = _num(raw_prob)
                if p is None or not 0 <= p <= 100:
                    issues.append(
                        f"invalid 'probprec' on forecast day {row.get('ndia')}"
                    )
                else:
                    probability = p

        starts_at, ends_at = _window_utc(row.get("dloc"), row.get("dh"), row.get("nes"))
        local_date = _local_date_text(row.get("dloc"))
        alerts.append(HazardAlert(
            id=(
                f"smn-{slug}-{row.get('ides', '')}-{row.get('idmun', '')}-"
                f"{local_date or row.get('ndia')}"
            ),
            hazard=slug,
            level=best_level,
            kind="estimated",
            source=_SOURCE,
            title=f"{phenomenon}: {_INTENSITY[best_level].capitalize()} ({metric(value)})",
            description=_description(slug, value, local_date, run),
            official_recommendation=None,
            area_name=area,
            starts_at=starts_at,
            ends_at=ends_at,
            source_url=_SOURCE_URL,
            probability_percent=probability,
            probability_basis="precipitation" if probability is not None else None,
            intensity=_INTENSITY[best_level],
            scope="municipality",
            distance_km=round(distance_km, 1),
        ))
    return alerts, issues


def parse_smn_response(
    data: list[dict[str, Any]], lat: float, lon: float
) -> ProviderResult:
    """Build the provider result for a point from the national dataset (pure)."""
    rows, distance = find_nearest_municipality(data, lat, lon)
    if distance > SMN_MAX_DISTANCE_KM:
        return ProviderResult(
            source=_SOURCE, ok=False, alerts=[],
            error=(
                f"No local coverage: the nearest SMN municipality is "
                f"{distance:.1f} km away (limit {SMN_MAX_DISTANCE_KM:.0f} km)"
            ),
        )
    alerts, issues = build_alerts(rows, distance)
    if issues:
        return ProviderResult(
            source=_SOURCE, ok=False, alerts=alerts,
            error="SMN data quality: " + "; ".join(issues),
        )
    return ProviderResult(source=_SOURCE, ok=True, alerts=alerts, error=None)


# ---------------------------------------------------------------------------
# Provider class
# ---------------------------------------------------------------------------

class SMNProvider:
    """Estimated daily hazard alerts from SMN / Conagua (Mexico only)."""

    name: str = _SOURCE

    def __init__(self) -> None:
        # National dataset cache: 1-hour TTL. Results are cheap to recompute.
        self._national_cache: TTLCache = TTLCache(ttl_seconds=_NATIONAL_TTL_SECONDS)

    def covers(self, country_code: str) -> bool:
        """SMN covers only Mexico."""
        return country_code == "MX"

    def _get_national_data(self, refresh: bool = False) -> list[dict[str, Any]]:
        """Return the national dataset, downloading it when missing or ``refresh``.

        Raises ``ValueError`` if the response is not a non-empty list of objects.
        """
        if not refresh:
            cached = self._national_cache.get(_NATIONAL_KEY)
            if cached is not None:
                return cached  # type: ignore[return-value]
        response = httpx.get(_NATIONAL_URL, timeout=_TIMEOUT)
        response.raise_for_status()
        data = _decode_body(response)
        if not isinstance(data, list) or not data:
            raise ValueError(
                "SMN national response must be a non-empty JSON list of municipalities"
            )
        if any(not isinstance(item, dict) for item in data):
            raise ValueError("SMN national response contains a non-object municipality")
        self._national_cache.set(_NATIONAL_KEY, data)
        return data

    def fetch_alerts(
        self, lat: float, lon: float, refresh: bool = False
    ) -> ProviderResult:
        """Fetch estimated SMN hazard alerts for the given coordinates. Never raises."""
        try:
            return parse_smn_response(self._get_national_data(refresh), lat, lon)
        except Exception as exc:  # noqa: BLE001
            return ProviderResult(source=self.name, ok=False, alerts=[], error=str(exc))
