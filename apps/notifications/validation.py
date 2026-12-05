"""Input validation for the push endpoints.

Every error is a ``PushValidationError`` with a fixed message: user input and
exception text are never echoed back in a response.
"""
from __future__ import annotations

import ipaddress
import math
import re
from typing import Any, Iterable
from urllib.parse import urlsplit

MAX_ENDPOINT_LENGTH = 2048
MAX_PLACES = 10
MAX_NAME_LENGTH = 120
MAX_KEY_LENGTH = 200
LANGUAGES = ("en", "es")
DEFAULT_ENDPOINT_HOSTS = (
    "fcm.googleapis.com",
    "*.push.services.mozilla.com",
    "*.push.apple.com",
    "*.notify.windows.com",
)

_PLACE_KEY_RE = re.compile(r"^[A-Za-z0-9:._-]{1,80}$")
_COUNTRY_RE = re.compile(r"^[A-Z]{2}$")
_BASE64URL_RE = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")
_HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")
_FORBIDDEN_URL_CHARS_RE = re.compile(r"[\s\\\x00-\x1f\x7f]")


class PushValidationError(ValueError):
    """The request body is invalid. ``message`` is safe to send to the client."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def host_allowed(host: str, allowed: Iterable[str]) -> bool:
    """Match ``host`` against exact names and ``*.suffix`` wildcards (any depth)."""
    for entry in allowed:
        entry = entry.strip().lower()
        if entry.startswith("*."):
            suffix = entry[2:]
            if suffix and "." in suffix and host.endswith("." + suffix):
                return True
        elif entry and "*" not in entry and host == entry:
            return True
    return False


def validate_endpoint(endpoint: Any, allowed_hosts: Iterable[str]) -> str:
    """Return the endpoint when it is a safe push-service URL.

    The server will POST to this URL, so it must be ``https``, on the push-service
    allowlist, without credentials, IP literals or unusual ports.
    """
    if not isinstance(endpoint, str) or not endpoint:
        raise PushValidationError("subscription.endpoint is required")
    if len(endpoint) > MAX_ENDPOINT_LENGTH:
        raise PushValidationError("subscription.endpoint is too long")
    if _FORBIDDEN_URL_CHARS_RE.search(endpoint):
        raise PushValidationError("subscription.endpoint is not a valid URL")
    try:
        parts = urlsplit(endpoint)
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise PushValidationError("subscription.endpoint is not a valid URL") from None
    if parts.scheme != "https":
        raise PushValidationError("subscription.endpoint must use https")
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        raise PushValidationError("subscription.endpoint must not contain credentials")
    if not host or not _HOST_RE.match(host):
        raise PushValidationError("subscription.endpoint has an invalid host")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise PushValidationError("subscription.endpoint must not be an IP address")
    if port not in (None, 443):
        raise PushValidationError("subscription.endpoint has an unsupported port")
    if not host_allowed(host, allowed_hosts):
        raise PushValidationError("subscription.endpoint host is not an allowed push service")
    return endpoint


def _key_string(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_KEY_LENGTH or not _BASE64URL_RE.match(value):
        raise PushValidationError(f"subscription.keys.{name} is invalid")
    return value


def validate_subscription(body: Any, allowed_hosts: Iterable[str]) -> tuple[str, str, str]:
    """Return ``(endpoint, p256dh, auth)`` from ``{endpoint, keys: {p256dh, auth}}``."""
    if not isinstance(body, dict):
        raise PushValidationError("subscription is required")
    endpoint = validate_endpoint(body.get("endpoint"), allowed_hosts)
    keys = body.get("keys")
    if not isinstance(keys, dict):
        raise PushValidationError("subscription.keys is required")
    return endpoint, _key_string(keys.get("p256dh"), "p256dh"), _key_string(keys.get("auth"), "auth")


def validate_lang(value: Any, default: str | None = "en") -> str | None:
    if value is None:
        return default
    if value not in LANGUAGES:
        raise PushValidationError("lang must be 'en' or 'es'")
    return value


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def validate_places(places: Any) -> list[dict[str, Any]]:
    """Return clean places ``{key, name, region, country_code, lat, lon, level}``."""
    if places is None:
        return []
    if not isinstance(places, list):
        raise PushValidationError("places must be a list")
    if len(places) > MAX_PLACES:
        raise PushValidationError(f"at most {MAX_PLACES} places are allowed")
    clean: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, place in enumerate(places):
        label = f"places[{index}]"
        if not isinstance(place, dict):
            raise PushValidationError(f"{label} must be an object")
        key = place.get("key")
        if not isinstance(key, str) or not _PLACE_KEY_RE.match(key):
            raise PushValidationError(f"{label}.key is invalid")
        if key in seen:
            raise PushValidationError(f"{label}.key is duplicated")
        seen.add(key)
        name = place.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > MAX_NAME_LENGTH:
            raise PushValidationError(f"{label}.name is invalid")
        region = place.get("region")
        if region is not None and (not isinstance(region, str) or len(region) > MAX_NAME_LENGTH):
            raise PushValidationError(f"{label}.region is invalid")
        country = place.get("country_code")
        if not isinstance(country, str) or not _COUNTRY_RE.match(country):
            raise PushValidationError(f"{label}.country_code is invalid")
        lat, lon = _number(place.get("lat")), _number(place.get("lon"))
        if lat is None or lon is None or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise PushValidationError(f"{label} coordinates are invalid")
        level = place.get("level")
        if level is not None and (isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 4):
            raise PushValidationError(f"{label}.level must be null or an integer from 0 to 4")
        clean.append(
            {
                "key": key,
                "name": name.strip(),
                "region": region.strip() or None if isinstance(region, str) else None,
                "country_code": country,
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "level": level,
            }
        )
    return clean
