# integrations/weather_providers/senamhi.py
"""SENAMHI provider — official hazard alerts for Peru via INDECI GeoSINPAD.

Queries four ArcGIS REST layers from the GeoSINPAD MapServer.  Each layer is
queried with a point-intersects spatial filter; features that spatially overlap
the requested point are returned as HazardAlert objects.

Language note: ``title``, ``description`` and ``official_recommendation`` are
stored verbatim as returned by SENAMHI (Spanish).  The language policy in
docs/api-contract.md explicitly exempts official source text from the
English-only rule; the frontend is responsible for displaying or translating
it as appropriate.

Layer mapping:
  2 → huayco          senamhi_level(NIVEL)                official
  3 → incendio_forestal  fwi_level(RANGO) + cap_estimated  estimated
  4 → inundacion      senamhi_river_level(COLOR_TEXT)      official
  5 → lluvia_intensa  senamhi_level(NIVEL)                 official
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from integrations.weather_providers.base import HazardAlert, ProviderResult
from integrations.weather_providers.cache import TTLCache
from integrations.weather_providers.geo import point_key
from services.risk_scale import (
    UNKNOWN_LEVEL,
    cap_estimated,
    senamhi_level,
    senamhi_river_level,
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


# ---------------------------------------------------------------------------
# FWI level mapping (layer 3 — fire weather index)
# ---------------------------------------------------------------------------

def fwi_level(rango: str | None) -> int:
    """Map the SENAMHI layer 3 ``RANGO`` field to a raw level (1–3).

    "bajo" → 1, "moderado" → 2, "alto" → 3, "muy alto" → 3.
    Unknown or missing input → UNKNOWN_LEVEL.
    """
    mapping: dict[str, int] = {
        "bajo": 1,
        "moderado": 2,
        "alto": 3,
        "muy alto": 3,
    }
    return mapping.get((rango or "").strip().lower(), UNKNOWN_LEVEL)


# ---------------------------------------------------------------------------
# Timestamp helpers
# ---------------------------------------------------------------------------

def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Alert ID helper
# ---------------------------------------------------------------------------

def _make_id(layer_num: int, attrs: dict[str, Any]) -> str:
    """Build a stable alert id using an md5 of a canonical attribute string."""
    stable = f"layer{layer_num}:" + ":".join(
        f"{k}={v}" for k, v in sorted(attrs.items()) if v is not None
    )
    digest = hashlib.md5(stable.encode("utf-8")).hexdigest()[:12]  # noqa: S324
    return f"senamhi-layer{layer_num}-{digest}"


# ---------------------------------------------------------------------------
# Per-layer parsing
# ---------------------------------------------------------------------------

def _validate_layer_response(data: Any) -> str | None:
    """Return an error string if an ArcGIS layer response is structurally invalid.

    A valid response is a dict. It may have an empty ``features`` list (no
    active alert for this layer), which is ok=True.  Returns None when valid.
    """
    if not isinstance(data, dict):
        return f"Expected a JSON object, got {type(data).__name__}"
    # ArcGIS error responses include an 'error' key instead of 'features'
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


def _parse_layer(
    layer_num: int, data: dict[str, Any]
) -> list[HazardAlert]:
    """Parse ArcGIS JSON for a single SENAMHI layer into HazardAlerts.

    Raises ``ValueError`` if the response is structurally invalid.
    """
    validation_error = _validate_layer_response(data)
    if validation_error:
        raise ValueError(validation_error)
    features = data.get("features") or []
    now = _now_utc()
    starts_at = _iso(now)
    ends_at = _iso(now + timedelta(hours=24))
    alerts: list[HazardAlert] = []

    for feature in features:
        attrs: dict[str, Any] = feature.get("attributes") or {}

        if layer_num == 2:
            # Debris flows — senamhi_level(NIVEL)
            level = senamhi_level(attrs.get("NIVEL"))
            if level == 0:
                continue
            dep = attrs.get("NOMBDEP") or ""
            prov = attrs.get("NOMBPROV") or ""
            dist = attrs.get("NOMBDIST") or ""
            area = f"{dep} / {prov} / {dist}" if any([dep, prov, dist]) else None
            alerts.append(HazardAlert(
                id=_make_id(layer_num, attrs),
                hazard="huayco",
                level=level,
                kind="official",
                source=_SOURCE,
                title=attrs.get("DESCRIPCIO") or "Ravine activation alert",
                description=attrs.get("DESCRIPCIO") or "",
                official_recommendation=attrs.get("RECOMENDAC") or None,
                area_name=area or None,
                starts_at=starts_at,
                ends_at=ends_at,
                source_url=_SOURCE_URL,
            ))

        elif layer_num == 3:
            # Wildfire risk index — fwi_level(RANGO) → cap_estimated
            raw = fwi_level(attrs.get("RANGO"))
            level = cap_estimated(raw)
            if level == 0:
                continue
            alerts.append(HazardAlert(
                id=_make_id(layer_num, attrs),
                hazard="incendio_forestal",
                level=level,
                kind="estimated",
                source=_SOURCE,
                title=f"Wildfire risk ({attrs.get('RANGO', '')})",
                description=attrs.get("INTENSIDAD") or "",
                official_recommendation=None,
                area_name=None,
                starts_at=starts_at,
                ends_at=ends_at,
                source_url=_SOURCE_URL,
            ))

        elif layer_num == 4:
            # River levels — senamhi_river_level(COLOR_TEXT), never NIVEL
            level = senamhi_river_level(attrs.get("COLOR_TEXT"))
            if level == 0:
                continue
            alerts.append(HazardAlert(
                id=_make_id(layer_num, attrs),
                hazard="inundacion",
                level=level,
                kind="official",
                source=_SOURCE,
                title=attrs.get("TITULO") or "River flood alert",
                description=attrs.get("PELIGRO_NI") or "",
                official_recommendation=attrs.get("RECOMENDAC") or None,
                area_name=attrs.get("NOM_CUENCA") or None,
                starts_at=starts_at,
                ends_at=ends_at,
                source_url=_SOURCE_URL,
            ))

        elif layer_num == 5:
            # Heavy rain — senamhi_level(NIVEL)
            level = senamhi_level(attrs.get("NIVEL"))
            if level == 0:
                continue
            dep = attrs.get("NOMBDEP") or ""
            prov = attrs.get("NOMBPROV") or ""
            dist = attrs.get("NOMBDIST") or ""
            area = f"{dep} / {prov} / {dist}" if any([dep, prov, dist]) else None
            alerts.append(HazardAlert(
                id=_make_id(layer_num, attrs),
                hazard="lluvia_intensa",
                level=level,
                kind="official",
                source=_SOURCE,
                title=attrs.get("DESCRIPCIO") or "Heavy rain alert",
                description=attrs.get("DESCRIPCIO") or "",
                official_recommendation=attrs.get("RECOMENDAC") or None,
                area_name=area or None,
                starts_at=starts_at,
                ends_at=ends_at,
                source_url=_SOURCE_URL,
            ))

    return alerts


# ---------------------------------------------------------------------------
# Provider class
# ---------------------------------------------------------------------------

class SENAMHIProvider:
    """Official SENAMHI hazard alerts for Peru via INDECI GeoSINPAD ArcGIS."""

    name: str = _SOURCE

    def __init__(self) -> None:
        self._cache: TTLCache = TTLCache(ttl_seconds=900)

    def covers(self, country_code: str) -> bool:
        """SENAMHI covers only Peru."""
        return country_code == "PE"

    def fetch_alerts(\n        self, lat: float, lon: float, refresh: bool = False\n    ) -> ProviderResult:
        """Fetch alerts from all four SENAMHI layers for the given point.

        Never raises; on any error returns a ProviderResult with a description.

        Partial-failure semantics (differs from other providers):
        - If one or more layers fail, ``ok=False`` and ``error`` lists the
          failing layers.
        - ``alerts`` still contains any alerts successfully collected from the
          layers that did respond, so the alert engine can use partial data
          rather than discarding everything.
        - Only when ALL layers succeed is ``ok=True``.

        A layer that returns ``features: []`` (no active alert) is a success;
        it contributes zero alerts without setting ``ok=False``.
        Uses precise lat/lon for every HTTP request; rounded coords are used
        only for the cache key.
        """
        try:
            lat_r, lon_r = round_coords(lat, lon)
            cache_key = f"senamhi:{lat_r}:{lon_r}"
            cached = self._cache.get(cache_key)
            if cached is not None:
                return cached

            all_alerts: list[HazardAlert] = []
            errors: list[str] = []

            common_params = {
                "geometryType": "esriGeometryPoint",
                "inSR": "4326",
                "spatialRel": "esriSpatialRelIntersects",
                "outFields": "*",
                "returnGeometry": "false",
                "f": "json",
                # ArcGIS uses x,y order: longitude first, then latitude
                "geometry": f"{lon},{lat}",
            }

            for layer_num in (2, 3, 4, 5):
                try:
                    url = f"{_BASE_URL}/{layer_num}/query"
                    response = httpx.get(url, params=common_params, timeout=_TIMEOUT)
                    response.raise_for_status()
                    data: dict[str, Any] = response.json()
                    alerts = _parse_layer(layer_num, data)
                    all_alerts.extend(alerts)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"layer{layer_num}: {exc}")

            ok = len(errors) == 0
            error = "; ".join(errors) if errors else None
            result = ProviderResult(
                source=self.name,
                ok=ok,
                alerts=all_alerts,
                error=error,
            )
        except Exception as exc:  # noqa: BLE001
            return ProviderResult(
                source=self.name, ok=False, alerts=[], error=str(exc)
            )

        self._cache.set(cache_key, result)
        return result
