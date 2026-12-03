# apps/locations/views.py
from __future__ import annotations

import logging

from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from core.exceptions import handle_supabase_unavailable
from core.supabase_client import SupabaseNotConfiguredError, get_client

from .cache import location_cache, normalize_query, round_coords
from .external import ExternalServiceError, reverse_geocode, search_cities
from .repositories import CountryRepository, LocationRepository

logger = logging.getLogger(__name__)

# Module-level singletons — created once at import time.
_country_repo = CountryRepository()
_location_repo = LocationRepository()


def resolve_location(lat: float, lon: float) -> dict:
    """Resolve a coordinate pair to {lat, lon, country_code, region, city}.

    Shared by ResolveView (M2) and RiskView (M4) so both endpoints agree and
    so M4 does not duplicate the cache / Supabase / Nominatim logic
    (Requirement 4.1, 4.2). Order: in-memory cache -> Supabase read
    (non-critical) -> Nominatim -> Supabase write (non-critical) -> cache.

    Raises:
        ExternalServiceError: when Nominatim fails. Supabase failures are
            logged and swallowed; they never prevent a result here.
    """
    r_lat, r_lon = round_coords(lat, lon)   # centre of the PLACE_CELL_DEG cell
    cache_key = f"resolve:{r_lat}:{r_lon}"

    cached = location_cache.get(cache_key)
    if cached is not None:
        # Copy: the cached entry belongs to the cell; the answer belongs to this
        # request, so it carries this request's coordinates.
        return {**cached, "lat": lat, "lon": lon}

    try:
        row = _location_repo.find_by_rounded_coords(r_lat, r_lon)
    except Exception as exc:  # noqa: BLE001 - Supabase read is non-critical
        logger.warning("Supabase location read failed (non-critical): %s", exc)
        row = None

    if row is not None:
        country_code = (row.get("countries") or {}).get("iso_code", "")
        result = {
            "lat": lat,
            "lon": lon,
            "country_code": country_code,
            "region": row.get("region", ""),
            "city": row.get("name", ""),
        }
        location_cache.set(cache_key, result)
        return result

    geo = reverse_geocode(lat, lon)  # raises ExternalServiceError on failure

    result = {
        "lat": lat,
        "lon": lon,
        "country_code": geo["country_code"],
        "region": geo["region"],
        "city": geo["city"],
    }

    try:
        country_row = _country_repo.find_by_iso_code(geo["country_code"])
        if country_row:
            _location_repo.upsert_location(
                country_id=country_row["id"],
                name=geo["city"],
                region=geo["region"],
                latitude=r_lat,
                longitude=r_lon,
            )
        else:
            logger.warning(
                "Country %s not found in countries table; skipping location upsert.",
                geo["country_code"],
            )
    except Exception as exc:  # noqa: BLE001 - Supabase write is non-critical
        logger.warning("Supabase location write failed (non-critical): %s", exc)

    location_cache.set(cache_key, result)
    return result


class SupabaseConnectionView(APIView):
    """Test endpoint to verify Supabase connectivity (from M0, unchanged)."""

    @handle_supabase_unavailable
    def get(self, request):
        try:
            result = get_client().table("countries").select("*").limit(5).execute()
            return Response({
                "success": True,
                "message": "Conexión con Supabase exitosa",
                "data": result.data,
            })
        except SupabaseNotConfiguredError:
            raise
        except Exception as e:
            return Response(
                {"success": False, "error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class ResolveView(APIView):
    """GET /api/v1/locations/resolve?lat=&lon=

    Resolves a coordinate pair to country, region and city.
    Uses in-memory cache → Supabase → Nominatim (in that order).
    Supabase failures are non-critical: the response is still returned
    from Nominatim data if Supabase is unavailable.
    """

    @handle_supabase_unavailable
    def get(self, request: Request) -> Response:
        # 1. Parse and validate lat
        try:
            lat = float(request.query_params["lat"])
        except (KeyError, TypeError, ValueError):
            return Response(
                {"error": "Missing or invalid parameter: lat"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 2. Parse and validate lon
        try:
            lon = float(request.query_params["lon"])
        except (KeyError, TypeError, ValueError):
            return Response(
                {"error": "Missing or invalid parameter: lon"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 3. Range check
        if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
            return Response(
                {"error": "Coordinates out of range"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 4. Resolve (cache -> Supabase -> Nominatim)
        try:
            result = resolve_location(lat, lon)
        except ExternalServiceError as exc:
            return Response(
                {"error": "Location service unavailable", "detail": exc.detail},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(result)


class SearchView(APIView):
    """GET /api/v1/locations/search?q=

    Searches for cities by name using Open-Meteo Geocoding.
    Does not access Supabase.
    """

    def get(self, request: Request) -> Response:
        # 1. Validate q
        q = request.query_params.get("q")
        if q is None:
            return Response(
                {"error": "Missing required parameter: q"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(q.strip()) < 2:
            return Response(
                {"error": "Query too short: minimum 2 characters"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 2. Normalize and build cache key
        norm_q = normalize_query(q)
        cache_key = f"search:{norm_q}"

        # 3. In-memory cache hit
        cached = location_cache.get(cache_key)
        if cached is not None:
            return Response(cached)

        # 4. External call
        try:
            results = search_cities(norm_q)
        except ExternalServiceError as exc:
            return Response(
                {"error": "City search unavailable", "detail": exc.detail},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # 5. Cache and return
        payload = {"results": results}
        location_cache.set(cache_key, payload)
        return Response(payload)
