# integrations/weather_providers/senamhi.py
"""SENAMHI provider - official hazard alerts for Peru via INDECI GeoSINPAD.

Queries four ArcGIS REST layers from the GeoSINPAD MapServer. Layers 2, 3 and 5
are polygon layers queried with a point-intersects filter. Layer 4 (river
levels) holds point features (stations), so it is queried with a 25 km search
distance and every alert reports its distance from the requested point.

Language note: ``title``, ``description`` and ``official_recommendation`` are
stored verbatim as returned by SENAMHI (Spanish). The language policy in
docs/api-contract.md exempts official source text from the English-only rule;
the frontend is responsible for displaying or translating it.

Layer mapping:
  2 -> huayco             senamhi_level_strict(NIVEL)            official
  3 -> incendio_forestal  fwi_level_strict(RANGO) + cap_estimated estimated
  4 -> inundacion         senamhi_river_level_strict(COLOR_TEXT) official
  5 -> lluvia_intensa     senamhi_level_strict(NIVEL)            official

Data-quality rule: a feature whose level field is empty, unknown or malformed
produces NO alert (never an invented "caution" alert). The layer is reported as
a quality issue (``ok=False`` with an error text) while valid alerts from the
same and other layers are kept.

Time rule: SENAMHI gives only the date of issue (``FECHA`` epoch ms at midnight
UTC, or ``FECHA_HORA`` such as ``27-NOV-26``). It is stored as ``issued_at``
with precision ``date``. ``starts_at`` and ``ends_at`` are always ``None``: the
source states no validity window and the query time is never used as one.
"""
from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime, timezone
from typing import Any

import httpx

from integrations.weather_providers.base import HazardAlert, ProviderResult
from integrations.weather_providers.cache import TTLCache
from integrations.weather_providers.geo import haversine_km, point_key
from services.risk_scale import (
    UNKNOWN_LEVEL,
    cap_estimated,
    senamhi_level_strict,
    senamhi_river_level_strict,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_BASE_URL = (
    "https://geosinpad.indeci.gob.pe/indeci/rest/services/"
    "Ent_Tecnico_Cientificas/SENAMHI/MapServer"
)
_TIMEOUT = httpx.Timeout(10.0)
_SOURCE = "senamhi"
_SOURCE_URL = "https://www.senamhi.gob.pe/"
_LAYERS = (2, 3, 4, 5)
_RIVER_SEARCH_RADIUS_M = 25000
_CACHE_TTL_SECONDS = 900
_KEY_DECIMALS = 5

# Fixed English month abbreviations (never locale dependent).
_MONTHS: dict[str, int] = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
    # Spanish spellings that differ from the English ones.
    "ENE": 1, "ABR": 4, "AGO": 8, "SET": 9, "DIC": 12,
}
_DATE_RE = re.compile(r"^\s*(\d{1,2})-([A-Za-z]{3})-(\d{2}|\d{4})\s*$")


# ---------------------------------------------------------------------------
# FWI level mapping (layer 3 - fire weather index)
# ---------------------------------------------------------------------------

_FWI_LEVELS: dict[str, int] = {
    "bajo": 1,
    "moderado": 2,
    "alto": 3,
    "muy alto": 3,
}


def fwi_level_strict(rango: object) -> int | None:
    """Map layer 3 ``RANGO`` to a raw level (1-3), or None if unknown/malformed."""
    if not isinstance(rango, str):
        return None
    return _FWI_LEVELS.get(rango.strip().casefold())


def fwi_level(rango: str | None) -> int:
    """Tolerant variant of :func:`fwi_level_strict`: unknown input -> UNKNOWN_LEVEL."""
    level = fwi_level_strict(rango)
    return UNKNOWN_LEVEL if level is None else level


# ---------------------------------------------------------------------------
# Timestamp helpers
# ---------------------------------------------------------------------------

def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _issued_from_epoch_ms(value: object) -> str | None:
    """``FECHA`` (epoch ms, midnight UTC) -> ISO string, or None if unusable."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        return _iso(datetime.fromtimestamp(value / 1000.0, tz=timezone.utc))
    except (OverflowError, OSError, ValueError):
        return None


def parse_fecha_hora(value: object) -> str | None:
    """``FECHA_HORA`` such as ``27-NOV-26`` -> ``2026-11-27T00:00:00Z`` (or None)."""
    if not isinstance(value, str):
        return None
    match = _DATE_RE.match(value)
    if not match:
        return None
    day, mon, year = match.groups()
    month = _MONTHS.get(mon.upper())
    if month is None:
        return None
    year_i = int(year)
    if len(year) == 2:
        year_i += 2000
    try:
        return _iso(datetime(year_i, month, int(day), tzinfo=timezone.utc))
    except ValueError:
        return None


def _issued_at(attrs: dict[str, Any]) -> str | None:
    return _issued_from_epoch_ms(attrs.get("FECHA")) or parse_fecha_hora(
        attrs.get("FECHA_HORA")
    )


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _make_id(layer_num: int, attrs: dict[str, Any]) -> str:
    """Build a stable alert id using an md5 of a canonical attribute string."""
    stable = f"layer{layer_num}:" + ":".join(
        f"{k}={v}" for k, v in sorted(attrs.items()) if v is not None
    )
    digest = hashlib.md5(stable.encode("utf-8")).hexdigest()[:12]  # noqa: S324
    return f"senamhi-layer{layer_num}-{digest}"


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _join_area(*parts: object) -> str | None:
    joined = " / ".join(p for p in (_text(x) for x in parts) if p)
    return joined or None


def _finite_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if math.isfinite(f) else None


# ---------------------------------------------------------------------------
# Per-layer parsing
# ---------------------------------------------------------------------------

def _validate_layer_response(data: Any) -> str | None:
    """Return an error string if an ArcGIS layer response is structurally invalid.

    A valid response is a dict. It may have an empty ``features`` list (no
    active alert for this layer), which is ok=True. Returns None when valid.
    """
    if not isinstance(data, dict):
        return f"Expected a JSON object, got {type(data).__name__}"
    if "error" in data:
        err = data["error"]
        code = err.get("code", "") if isinstance(err, dict) else err
        msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
        return f"ArcGIS error {code}: {msg}"
    if "features" not in data:
        return "ArcGIS response is missing 'features'"
    features = data["features"]
    if not isinstance(features, list):
        return f"ArcGIS 'features' must be a list, got {type(features).__name__}"
    for index, feature in enumerate(features):
        if not isinstance(feature, dict):
            return f"ArcGIS feature {index} must be an object"
        if not isinstance(feature.get("attributes"), dict):
            return f"ArcGIS feature {index} is missing an attributes object"
    return None


_LEVEL_FIELD = {2: "NIVEL", 3: "RANGO", 4: "COLOR_TEXT", 5: "NIVEL"}


def parse_layer(
    layer_num: int,
    data: Any,
    lat: float | None = None,
    lon: float | None = None,
) -> tuple[list[HazardAlert], list[str]]:
    """Parse one layer response into ``(alerts, quality_issues)``.

    Raises ``ValueError`` if the response is structurally invalid. A feature
    with an unreadable level field yields no alert and one quality issue.
    ``lat``/``lon`` (the queried point) are only used for layer 4's distance.
    """
    validation_error = _validate_layer_response(data)
    if validation_error:
        raise ValueError(validation_error)

    alerts: list[HazardAlert] = []
    bad_level = 0
    for feature in data.get("features") or []:
        attrs: dict[str, Any] = feature.get("attributes") or {}
        issued = _issued_at(attrs)
        issued_precision = "date" if issued else None
        common: dict[str, Any] = dict(
            kind="official",
            source=_SOURCE,
            starts_at=None,
            ends_at=None,
            source_url=_SOURCE_URL,
            issued_at=issued,
            issued_precision=issued_precision,
        )
        if layer_num in (2, 5):
            level = senamhi_level_strict(attrs.get("NIVEL"))
            if level is None:
                bad_level += 1
                continue
            slug, fallback = (
                ("huayco", "Ravine activation alert")
                if layer_num == 2
                else ("lluvia_intensa", "Heavy rain alert")
            )
            alerts.append(HazardAlert(
                id=_make_id(layer_num, attrs),
                hazard=slug,
                level=level,
                title=_text(attrs.get("DESCRIPCIO")) or fallback,
                description=_text(attrs.get("DESCRIPCIO")),
                official_recommendation=_text(attrs.get("RECOMENDAC")) or None,
                area_name=_join_area(
                    attrs.get("NOMBDEP"), attrs.get("NOMBPROV"), attrs.get("NOMBDIST")
                ),
                scope="point",
                **common,
            ))
        elif layer_num == 3:
            raw = fwi_level_strict(attrs.get("RANGO"))
            if raw is None:
                bad_level += 1
                continue
            common["kind"] = "estimated"
            alerts.append(HazardAlert(
                id=_make_id(layer_num, attrs),
                hazard="incendio_forestal",
                level=cap_estimated(raw),
                title=f"Wildfire risk ({_text(attrs.get('RANGO'))})",
                description=_text(attrs.get("INTENSIDAD")),
                official_recommendation=None,
                area_name=None,
                scope="point",
                **common,
            ))
        elif layer_num == 4:
            level = senamhi_river_level_strict(attrs.get("COLOR_TEXT"))
            if level is None:
                bad_level += 1
                continue
            distance_km: float | None = None
            f_lat = _finite_float(attrs.get("LATITUD"))
            f_lon = _finite_float(attrs.get("LONGITUD"))
            if (
                lat is not None and lon is not None
                and f_lat is not None and f_lon is not None
                and -90 <= f_lat <= 90 and -180 <= f_lon <= 180
            ):
                distance_km = round(haversine_km(lat, lon, f_lat, f_lon), 1)
            alerts.append(HazardAlert(
                id=_make_id(layer_num, attrs),
                hazard="inundacion",
                level=level,
                title=_text(attrs.get("TITULO")) or "River flood alert",
                description=_text(attrs.get("PELIGRO_NI")),
                official_recommendation=_text(attrs.get("RECOMENDAC")) or None,
                area_name=_join_area(
                    attrs.get("NOM_ESTACI"), attrs.get("NOM_CUENCA"),
                    attrs.get("NOMBDEP"), attrs.get("NOMBPROV"), attrs.get("NOMBDIST"),
                ),
                scope="regional",
                distance_km=distance_km,
                **common,
            ))

    issues: list[str] = []
    if bad_level:
        issues.append(
            f"{bad_level} feature(s) with an empty or unrecognized "
            f"{_LEVEL_FIELD.get(layer_num, 'level')} were ignored"
        )
    return alerts, issues


def _parse_layer(
    layer_num: int,
    data: Any,
    lat: float | None = None,
    lon: float | None = None,
) -> list[HazardAlert]:
    """Alerts-only variant of :func:`parse_layer`."""
    return parse_layer(layer_num, data, lat, lon)[0]


# ---------------------------------------------------------------------------
# Provider class
# ---------------------------------------------------------------------------

class SENAMHIProvider:
    """Official SENAMHI hazard alerts for Peru via INDECI GeoSINPAD ArcGIS."""

    name: str = _SOURCE

    def __init__(self) -> None:
        # One entry per (layer, exact point); only fully valid layers are stored.
        self._cache: TTLCache = TTLCache(ttl_seconds=_CACHE_TTL_SECONDS)

    def covers(self, country_code: str) -> bool:
        """SENAMHI covers only Peru."""
        return country_code == "PE"

    @staticmethod
    def _params(layer_num: int, lat: float, lon: float) -> dict[str, Any]:
        params: dict[str, Any] = {
            "geometryType": "esriGeometryPoint",
            "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": "*",
            "returnGeometry": "false",
            "f": "json",
            # ArcGIS uses x,y order: longitude first, then latitude
            "geometry": f"{lon},{lat}",
        }
        if layer_num == 4:
            # Station points never intersect a bare point: search a radius.
            params["distance"] = _RIVER_SEARCH_RADIUS_M
            params["units"] = "esriSRUnit_Meter"
        return params

    def fetch_alerts(
        self, lat: float, lon: float, refresh: bool = False
    ) -> ProviderResult:
        """Fetch alerts from the four SENAMHI layers for the given point.

        Never raises. If a layer fails, or returns features with unreadable
        levels, ``ok=False`` and ``error`` lists the problems; ``alerts`` still
        holds every valid alert collected. Only ok layers are cached, and
        ``refresh=True`` skips the cache read.
        """
        try:
            key = point_key(lat, lon, _KEY_DECIMALS)
            all_alerts: list[HazardAlert] = []
            errors: list[str] = []
            for layer_num in _LAYERS:
                cache_key = f"{layer_num}:{key}"
                if not refresh:
                    cached = self._cache.get(cache_key)
                    if cached is not None:
                        all_alerts.extend(cached)
                        continue
                try:
                    response = httpx.get(
                        f"{_BASE_URL}/{layer_num}/query",
                        params=self._params(layer_num, lat, lon),
                        timeout=_TIMEOUT,
                    )
                    response.raise_for_status()
                    alerts, issues = parse_layer(layer_num, response.json(), lat, lon)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"layer{layer_num}: {exc}")
                    continue
                all_alerts.extend(alerts)
                if issues:
                    errors.append(f"layer{layer_num}: " + "; ".join(issues))
                else:
                    self._cache.set(cache_key, alerts)
            return ProviderResult(
                source=self.name,
                ok=not errors,
                alerts=all_alerts,
                error="; ".join(errors) if errors else None,
            )
        except Exception as exc:  # noqa: BLE001
            return ProviderResult(source=self.name, ok=False, alerts=[], error=str(exc))
