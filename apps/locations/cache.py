# apps/locations/cache.py
from __future__ import annotations

import time
from typing import Any

TTL_SECONDS: int = 900  # 15 minutes


class LocationCache:
    """Process-level in-memory cache with a fixed TTL.

    Keys follow these conventions:
      resolve lookups: "resolve:{rounded_lat}:{rounded_lon}"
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
    """Round lat/lon to the nearest 0.05 degree.

    Property 1: abs(result - raw) <= 0.025 for all valid inputs.
    Property 2: round_coords(*round_coords(lat, lon)) == round_coords(lat, lon).
    """
    factor = 20.0  # 1 / 0.05
    return (
        round(round(lat * factor) / factor, 10),
        round(round(lon * factor) / factor, 10),
    )


def normalize_query(q: str) -> str:
    """Return lowercase, whitespace-stripped form of q.

    Property 3 (idempotence): normalize_query(normalize_query(q)) == normalize_query(q).
    Property 4: result is lowercase and has no leading/trailing whitespace.
    """
    return q.strip().lower()
