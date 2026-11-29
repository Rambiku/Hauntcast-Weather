# apps/locations/external.py
from __future__ import annotations

import time
import httpx
from typing import Any

NOMINATIM_URL = "https://nominatim.openstreetmap.org/reverse"
OPENMETEO_GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
USER_AGENT = "Hauntcast-Weather (github.com/Rambiku/Hauntcast-Weather)"
TIMEOUT = 10.0

_last_nominatim_call: float = 0.0  # module-level rate-limit guard


class ExternalServiceError(Exception):
    """Raised by reverse_geocode and search_cities on any external failure.

    Attributes:
        service: name of the failing service ("nominatim" or "open_meteo_geocoding")
        detail:  human-readable description of the failure
    """

    def __init__(self, service: str, detail: str) -> None:
        self.service = service
        self.detail = detail
        super().__init__(f"{service}: {detail}")

def reverse_geocode(lat: float, lon: float) -> dict[str, Any]:
    """Call Nominatim and return {country_code, region, city}.

    Rate-limits itself to at most 1 request per second (process-level).
    Raises ExternalServiceError on any failure.
    """
    global _last_nominatim_call
    wait = 1.0 - (time.monotonic() - _last_nominatim_call)
    if wait > 0:
        time.sleep(wait)

    try:
        resp = httpx.get(
            NOMINATIM_URL,
            params={
                "format": "json",
                "lat": lat,
                "lon": lon,
                "zoom": 10,
                "addressdetails": 1,
            },
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        _last_nominatim_call = time.monotonic()
        data = resp.json()
    except httpx.TimeoutException as exc:
        raise ExternalServiceError("nominatim", f"Request timed out: {exc}") from exc
    except httpx.HTTPStatusError as exc:
        raise ExternalServiceError(
            "nominatim", f"HTTP {exc.response.status_code}"
        ) from exc
    except Exception as exc:
        raise ExternalServiceError("nominatim", str(exc)) from exc

    address = data.get("address")
    country_code_raw = (address or {}).get("country_code")
    if not address or not country_code_raw:
        raise ExternalServiceError(
            "nominatim", "Nominatim returned unrecognised data"
        )

    country_code = country_code_raw.upper()
    region: str = (
        address.get("state")
        or address.get("region")
        or address.get("county")
        or ""
    )
    city: str = (
        address.get("city")
        or address.get("town")
        or address.get("village")
        or address.get("municipality")
        or ""
    )

    return {"country_code": country_code, "region": region, "city": city}

def search_cities(q: str) -> list[dict[str, Any]]:
    """Call Open-Meteo Geocoding and return up to 5 city dicts.

    Each dict has: {name, region, country_code, lat, lon}.
    Returns [] when the API finds no matches.
    Raises ExternalServiceError on any HTTP/network failure.
    """
    try:
        resp = httpx.get(
            OPENMETEO_GEOCODING_URL,
            params={"name": q, "count": 5, "language": "es"},
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
    except httpx.TimeoutException as exc:
        raise ExternalServiceError(
            "open_meteo_geocoding", f"Request timed out: {exc}"
        ) from exc
    except httpx.HTTPStatusError as exc:
        raise ExternalServiceError(
            "open_meteo_geocoding", f"HTTP {exc.response.status_code}"
        ) from exc
    except Exception as exc:
        raise ExternalServiceError("open_meteo_geocoding", str(exc)) from exc

    results_raw: list[dict[str, Any]] = data.get("results") or []
    return [
        {
            "name": r.get("name", ""),
            "region": r.get("admin1", ""),
            "country_code": (r.get("country_code") or "").upper(),
            "lat": r.get("latitude"),
            "lon": r.get("longitude"),
        }
        for r in results_raw
    ]
