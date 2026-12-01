# integrations/weather_providers/cache.py
"""Minimal TTL in-process cache shared by all weather provider adapters."""
from __future__ import annotations

import time
from typing import Any


class TTLCache:
    """Thread-unsafe in-process cache with a fixed time-to-live.

    Not shared across server workers (process-level only). Thread safety is
    not needed because Django's development server is single-threaded and
    production deployments use separate worker processes.
    """

    def __init__(self, ttl_seconds: int = 900) -> None:
        self._ttl = ttl_seconds
        self._store: dict[str, dict[str, Any]] = {}

    def get(self, key: str) -> Any | None:
        """Return the cached value, or None if absent or expired."""
        entry = self._store.get(key)
        if entry is None:
            return None
        if (time.monotonic() - entry["ts"]) >= self._ttl:
            del self._store[key]
            return None
        return entry["value"]

    def set(self, key: str, value: Any) -> None:
        """Store value under key with the current monotonic timestamp."""
        self._store[key] = {"value": value, "ts": time.monotonic()}


def round_coords(
    lat: float, lon: float, precision: float = 0.05
) -> tuple[float, float]:
    """Round lat/lon to the nearest *precision* degree (default 0.05°).

    Used to group nearby coordinates into the same cache bucket.

    >>> round_coords(-16.409, -71.537)
    (-16.4, -71.55)
    """
    factor = 1.0 / precision
    return (
        round(round(lat * factor) / factor, 10),
        round(round(lon * factor) / factor, 10),
    )
