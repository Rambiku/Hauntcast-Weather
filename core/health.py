"""Liveness probe for the hosting platform (Render health check)."""
from __future__ import annotations

from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe


@never_cache
@require_safe
def healthz(request) -> JsonResponse:
    """GET /healthz: answers 200 as long as Django itself is running.

    It deliberately touches no Supabase table and no weather provider, so an
    outage of an external service never makes the platform restart a healthy
    process. Dependency problems are reported by /api/v1/risk (sources_status).
    """
    return JsonResponse({"status": "ok"})