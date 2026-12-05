"""Web Push endpoints under /api/v1/push/ (design M7 section 3.2).

Nothing here echoes exception text, tokens, push keys or the VAPID private key.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
from typing import Any

from django.conf import settings
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.notifications.repositories import PushSubscriptionRepository, PushWatchedPlaceRepository
from apps.notifications.validation import (
    DEFAULT_ENDPOINT_HOSTS,
    PushValidationError,
    validate_lang,
    validate_places,
    validate_subscription,
)
from core.exceptions import handle_supabase_unavailable
from core.supabase_client import SupabaseNotConfiguredError
from services import notification_service

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 64 * 1024
MAX_USER_AGENT_LENGTH = 255
NOT_CONFIGURED = {"error": "Push alerts are not configured"}

_subscriptions = PushSubscriptionRepository()
_places = PushWatchedPlaceRepository()


def _error(message: str, code: int) -> Response:
    return Response({"error": message}, status=code)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _allowed_hosts() -> list[str]:
    return list(getattr(settings, "PUSH_ENDPOINT_HOSTS", None) or DEFAULT_ENDPOINT_HOSTS)


def _json_body(request: Request) -> dict[str, Any]:
    """Parse the JSON object body ourselves so parser errors never reach the client."""
    raw = request.body
    if len(raw) > MAX_BODY_BYTES:
        raise PushValidationError("Request body is too large")
    try:
        body = json.loads(raw.decode("utf-8")) if raw else None
    except (ValueError, UnicodeDecodeError):
        raise PushValidationError("Request body must be valid JSON") from None
    if not isinstance(body, dict):
        raise PushValidationError("Request body must be a JSON object")
    return body


def _bearer_token(request: Request) -> str | None:
    header = request.META.get("HTTP_AUTHORIZATION", "")
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return None
    return token


def _token_matches(subscription: dict[str, Any], token: str | None) -> bool:
    if not token:
        return False
    return _same(_hash_token(token), str(subscription.get("token_hash") or ""))


class PushConfigView(APIView):
    """GET /api/v1/push/config -> ``{"enabled": bool, "public_key": str | null}``."""

    def get(self, request: Request) -> Response:
        enabled = notification_service.push_enabled()
        return Response(
            {
                "enabled": enabled,
                "public_key": str(settings.VAPID_PUBLIC_KEY).strip() if enabled else None,
            }
        )


class PushSubscriptionsView(APIView):
    """POST /api/v1/push/subscriptions: create (201) or renew (200) a subscription."""

    @handle_supabase_unavailable
    def post(self, request: Request) -> Response:
        if not notification_service.push_enabled():
            return _error(NOT_CONFIGURED["error"], status.HTTP_503_SERVICE_UNAVAILABLE)
        try:
            body = _json_body(request)
            endpoint, p256dh, auth = validate_subscription(body.get("subscription"), _allowed_hosts())
            lang = validate_lang(body.get("lang"))
            places = validate_places(body.get("places"))
        except PushValidationError as exc:
            return _error(exc.message, status.HTTP_400_BAD_REQUEST)

        user_agent = request.META.get("HTTP_USER_AGENT", "")[:MAX_USER_AGENT_LENGTH] or None
        token = secrets.token_urlsafe(32)
        token_hash = _hash_token(token)

        existing = _subscriptions.get_by_endpoint(endpoint)
        if existing is None:
            created = _subscriptions.insert(
                {
                    "endpoint": endpoint,
                    "p256dh": p256dh,
                    "auth": auth,
                    "token_hash": token_hash,
                    "lang": lang,
                    "user_agent": user_agent,
                }
            )
            subscription_id, http_status = created["id"], status.HTTP_201_CREATED
        else:
            if not _same(str(existing.get("auth") or ""), auth):
                return _error("This endpoint is registered with other credentials", status.HTTP_403_FORBIDDEN)
            _subscriptions.update_token_and_keys(existing["id"], token_hash, p256dh, auth, lang, user_agent)
            subscription_id, http_status = existing["id"], status.HTTP_200_OK

        count = _places.replace_places(subscription_id, places)
        return Response({"id": str(subscription_id), "token": token, "places": count}, status=http_status)


class _ManagedSubscriptionView(APIView):
    """Loads the subscription from the URL and checks the bearer token."""

    def _authorize(self, request: Request, subscription_id: Any) -> tuple[dict[str, Any] | None, Response | None]:
        subscription = _subscriptions.get_by_id(str(subscription_id))
        if subscription is None:
            return None, _error("Subscription not found", status.HTTP_404_NOT_FOUND)
        if not _token_matches(subscription, _bearer_token(request)):
            return None, _error("Invalid or missing token", status.HTTP_401_UNAUTHORIZED)
        return subscription, None


class PushPlacesView(_ManagedSubscriptionView):
    """PUT /api/v1/push/subscriptions/<uuid>/places: replace the watched places."""

    @handle_supabase_unavailable
    def put(self, request: Request, subscription_id: Any) -> Response:
        subscription, failure = self._authorize(request, subscription_id)
        if failure is not None:
            return failure
        try:
            body = _json_body(request)
            lang = validate_lang(body.get("lang"), default=None)
            places = validate_places(body.get("places"))
        except PushValidationError as exc:
            return _error(exc.message, status.HTTP_400_BAD_REQUEST)
        if lang is not None and lang != subscription.get("lang"):
            _subscriptions.update_lang(str(subscription_id), lang)
        count = _places.replace_places(str(subscription_id), places)
        return Response({"places": count})


class PushSubscriptionDetailView(_ManagedSubscriptionView):
    """DELETE /api/v1/push/subscriptions/<uuid>: turn alerts off for this device."""

    @handle_supabase_unavailable
    def delete(self, request: Request, subscription_id: Any) -> Response:
        _, failure = self._authorize(request, subscription_id)
        if failure is not None:
            return failure
        _subscriptions.delete(str(subscription_id))
        return Response(status=status.HTTP_204_NO_CONTENT)


class PushDispatchView(APIView):
    """POST /api/v1/push/dispatch: one dispatch run, called by a scheduler."""

    @handle_supabase_unavailable
    def post(self, request: Request) -> Response:
        expected = str(getattr(settings, "PUSH_DISPATCH_TOKEN", "") or "").strip()
        if not expected:
            return _error("Push dispatch is not configured", status.HTTP_503_SERVICE_UNAVAILABLE)
        supplied = request.META.get("HTTP_X_DISPATCH_TOKEN", "")
        if not _same(supplied, expected):
            return _error("Invalid or missing dispatch token", status.HTTP_401_UNAUTHORIZED)
        try:
            summary = notification_service.dispatch()
        except notification_service.PushNotConfiguredError:
            return _error(NOT_CONFIGURED["error"], status.HTTP_503_SERVICE_UNAVAILABLE)
        except SupabaseNotConfiguredError:
            raise  # translated into the generic 503 by the decorator
        return Response(summary.as_dict())
