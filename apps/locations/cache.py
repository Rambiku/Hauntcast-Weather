# apps/locations/cache.py
from __future__ import annotations

import time
from typing import Any

from integrations.weather_providers.geo import cell_center

TTL_SECONDS: int = 900  # 15 minutes

# Granularity of the PLACE-NAME cache (and of the Supabase ``locations`` lookup).
# A place name (country, region, city) changes slowly, so a coarse 0.1 degree
# cell (about 11 km) is enough. Risk data uses much finer keys (see
# services/alert_engine.py and the providers); never reuse this cell for them.
#
# Known caveat: a cell can straddle a country or region border. The first
# lookup in a cell decides the place name (and country code) returned for the
# rest of the cell until the cache entry expires, so a point a few km on the
# other side of a border may get the neighbouring country's name. The returned
# place always carries the REQUEST's lat/lon, never the cell centre.
PLACE_CELL_DEG: float = 0.1


class LocationCache:
    """Process-level in-memory cache with a fixed TTL.

    Keys follow these conventions:
      resolve lookups: "resolve:{cell_centre_lat}:{cell_centre_lon}" (PLACE_CELL_DEG)
      search  lookups: "search:{normalized_q}"

    The singleton instance ``location_cache`` is used by both views.
    Not shared across server workers (process-level only).
    """

    def __init__(self) -> None:
        self._store: dict[str, dict[str, Any]] = {}

    def get(self, key: str) -> dict | None:
        """Return the cached value or None if absent or expired."""
        entry = self._store.get(key)
        if entry is None or self._is_expired(entry):
            return None
        return entry["value"]

    def set(self, key: str, value: dict) -> None:
        """Store value under key with the current monotonic timestamp."""
        self._store[key] = {"value": value, "ts": time.monotonic()}

    def _is_expired(self, entry: dict[str, Any]) -> bool:
        return (time.monotonic() - entry["ts"]) >= TTL_SECONDS


# Module-level singleton imported directly by views.
location_cache = LocationCache()


def round_coords(lat: float, lon: float) -> tuple[float, float]:
    """Centre of the ``PLACE_CELL_DEG`` cell that contains the point.

    Every coordinate of one cell maps to the same centre, so it is the key of
    the place-name cache and the value stored in / looked up from Supabase
    ``locations``. It is NOT used for risk data (see the module docstring).
    Property 1: abs(result - raw) <= PLACE_CELL_DEG / 2 for all valid inputs.
    Property 2: round_coords(*round_coords(lat, lon)) == round_coords(lat, lon).
    """
    return cell_center(lat, lon, PLACE_CELL_DEG)


def normalize_query(q: str) -> str:
    """Return lowercase, whitespace-stripped form of q.

    Property 3 (idempotence): normalize_query(normalize_query(q)) == normalize_query(q).
    Property 4: result is lowercase and has no leading/trailing whitespace.
    """
    return q.strip().lower()
