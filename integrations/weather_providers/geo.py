# integrations/weather_providers/geo.py
"""Geographic helpers shared by providers, caches and the alert engine.

Pure standard-library code (no Django, no HTTP) so it can be imported anywhere.

Cache granularity is a deliberate, per-source choice (see
.kiro/specs/m5b-weather-home/design.md, "Spatial cells"). Two kinds of keys:

- ``cell_key``: groups nearby coordinates into a square cell of ``size_deg``
  degrees. Use it ONLY for data whose real resolution is coarser than the cell,
  and report the area scope in the alert (``scope="area"``, ``resolution_km``).
- ``point_key``: practically the exact point (default 5 decimals, about 1 m).
  Use it for sources that test the exact point (SENAMHI, NWS) so a cached
  answer is never reused for a different place.
"""
from __future__ import annotations

import math

EARTH_RADIUS_KM = 6371.0088
KM_PER_DEGREE_LAT = 111.32


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres between two WGS84 points."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return EARTH_RADIUS_KM * 2 * math.asin(math.sqrt(max(0.0, min(1.0, a))))


def cell_index(value: float, size_deg: float) -> int:
    """Index of the cell containing ``value``; cell ``i`` covers ``[i*size, (i+1)*size)``.

    ``value / size`` is rounded to 9 decimals before ``floor`` so binary
    floating-point error cannot push a coordinate that sits exactly on a
    boundary into the wrong cell (``0.3 / 0.1`` is ``2.9999999999999996``).
    """
    if size_deg <= 0:
        raise ValueError("size_deg must be positive")
    return math.floor(round(value / size_deg, 9))


def cell_key(lat: float, lon: float, size_deg: float) -> tuple[int, int]:
    """``(lat_index, lon_index)`` of the cell containing the point."""
    return cell_index(lat, size_deg), cell_index(lon, size_deg)


def cell_id(lat: float, lon: float, size_deg: float) -> str:
    """Stable string form of ``cell_key`` suitable for cache keys."""
    i, j = cell_key(lat, lon, size_deg)
    return f"{size_deg:g}:{i}:{j}"


def cell_center(lat: float, lon: float, size_deg: float) -> tuple[float, float]:
    """Centre of the cell containing the point (rounded to 6 decimals)."""
    i, j = cell_key(lat, lon, size_deg)
    return round((i + 0.5) * size_deg, 6), round((j + 0.5) * size_deg, 6)


def cell_extent_km(lat: float, size_deg: float) -> tuple[float, float]:
    """Approximate ``(north_south_km, east_west_km)`` extent of a cell at ``lat``."""
    ns = size_deg * KM_PER_DEGREE_LAT
    ew = size_deg * KM_PER_DEGREE_LAT * math.cos(math.radians(lat))
    return round(ns, 2), round(abs(ew), 2)


def point_key(lat: float, lon: float, decimals: int = 5) -> str:
    """Cache key for (almost) the exact point; ``-0.0`` is normalised to ``0.0``."""
    return f"{round(lat, decimals) + 0.0:.{decimals}f}:{round(lon, decimals) + 0.0:.{decimals}f}"
