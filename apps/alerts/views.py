from __future__ import annotations

import dataclasses
import logging
import math
from datetime import datetime, timezone

from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.locations.external import ExternalServiceError
from apps.locations.views import resolve_location
from apps.recommendations.repositories import EmergencyNumberRepository, RecommendationRepository
from services import alert_engine

logger = logging.getLogger(__name__)

_recommendation_repo = RecommendationRepository()
_emergency_repo = EmergencyNumberRepository()


class RiskView(APIView):
    """GET /api/v1/risk?lat=&lon=

    Optional ``refresh=true|false`` (default false): ``true`` skips the response
    cache and every provider cache (the user pressed "update location").

    Orchestrates location resolution, the alert engine and the
    recommendation/emergency repositories into the shape fixed by
    docs/api-contract.md. ``alerts`` are already sorted by priority
    (``alerts[0]`` is the featured one); every alert carries the nullable
    fields ``issued_at, issued_precision, peak_starts_at, peak_ends_at,
    probability_percent, probability_basis, intensity, scope, resolution_km,
    distance_km`` and ``starts_at`` may be null. ``updated_at`` is the time
    this response was generated, not a phenomenon time. Deliberately does NOT use
    @handle_supabase_unavailable: a Supabase failure while fetching
    recommendations or emergency numbers degrades to an auxiliary status
    instead of a blanket 503.
    """

    def get(self, request: Request) -> Response:
        try:
            lat = float(request.query_params["lat"])
        except (KeyError, TypeError, ValueError):
            return Response(
                {"error": "Missing or invalid parameter: lat"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            lon = float(request.query_params["lon"])
        except (KeyError, TypeError, ValueError):
            return Response(
                {"error": "Missing or invalid parameter: lon"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if (
            math.isnan(lat) or math.isnan(lon) or math.isinf(lat) or math.isinf(lon)
            or not (-90 <= lat <= 90) or not (-180 <= lon <= 180)
        ):
            return Response(
                {"error": "Coordinates out of range"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        refresh_param = request.query_params.get("refresh")
        if refresh_param is None:
            refresh = False
        elif refresh_param.strip().lower() in ("true", "false"):
            refresh = refresh_param.strip().lower() == "true"
        else:
            return Response(
                {"error": "Invalid parameter: refresh (use true or false)"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            return self._handle(lat, lon, refresh)
        except Exception as exc:  # noqa: BLE001 - last-resort guard
            logger.exception("Unexpected error computing risk for (%s, %s)", lat, lon)
            return Response(
                {"error": "Risk engine unavailable", "detail": "Unexpected error"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

    def _handle(self, lat: float, lon: float, refresh: bool = False) -> Response:
        try:
            location = resolve_location(lat, lon)
        except ExternalServiceError as exc:
            return Response(
                {"error": "Location service unavailable", "detail": exc.detail},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        cached = alert_engine.get_cached_response(lat, lon, refresh=refresh)
        if cached is not None:
            cached = dict(cached)
            cached["location"] = {**cached["location"], "lat": lat, "lon": lon}
            return Response(cached)

        alerts_result = alert_engine.compute_alerts(
            location["country_code"], lat, lon, refresh=refresh
        )
        # Open-Meteo shares one cached forecast between alerts and current
        # weather: compute_alerts(refresh=True) has just re-fetched it, so the
        # current-weather lookup reads that fresh entry instead of a second call.
        current_weather = alert_engine.get_current_weather(lat, lon)

        recommendations: dict = {}
        aux_statuses: list[alert_engine.SourceStatus] = []
        try:
            slugs = sorted({a.hazard for a in alerts_result.alerts})
            for slug in slugs:
                data = _recommendation_repo.get_by_slug_and_country(
                    slug, location["country_code"]
                )
                if data is not None:
                    recommendations[slug] = data
        except Exception as exc:  # noqa: BLE001
            logger.error("Recommendations lookup failed: %s", exc)
            recommendations = {}
            aux_statuses.append(
                alert_engine.SourceStatus(
                    source="recommendations", ok=False, error="Data source unavailable"
                )
            )

        emergency_numbers: list = []
        try:
            emergency_numbers = _emergency_repo.list_by_country(location["country_code"])
        except Exception as exc:  # noqa: BLE001
            logger.error("Emergency numbers lookup failed: %s", exc)
            emergency_numbers = []
            aux_statuses.append(
                alert_engine.SourceStatus(
                    source="emergency_numbers", ok=False, error="Data source unavailable"
                )
            )

        all_statuses = alerts_result.sources_status + aux_statuses
        response_body = {
            "location": {
                # lat/lon of THIS request, not those held by the resolver's cache.
                "lat": lat,
                "lon": lon,
                "country_code": location["country_code"],
                "region": location["region"],
                "city": location["city"],
            },
            "overall_level": alerts_result.overall_level,
            "current_weather": dataclasses.asdict(current_weather),
            "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sources_status": [dataclasses.asdict(s) for s in all_statuses],
            "alerts": [dataclasses.asdict(a) for a in alerts_result.alerts],
            "recommendations": recommendations,
            "emergency_numbers": emergency_numbers,
        }

        degraded = any(not s.ok for s in all_statuses)
        alert_engine.set_cached_response(lat, lon, response_body, degraded=degraded)

        return Response(response_body)
