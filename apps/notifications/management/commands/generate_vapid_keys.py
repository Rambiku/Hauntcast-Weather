"""Print a new VAPID key pair for Web Push.

    python manage.py generate_vapid_keys

Copy the two lines into the backend environment (never commit them). The public
key is also served by GET /api/v1/push/config for the browser's
``applicationServerKey``. Both values are URL-safe base64 without padding:
the public key is the 65-byte uncompressed P-256 point, the private key is the
raw 32-byte scalar (the form ``pywebpush.webpush(vapid_private_key=...)`` accepts).
"""
from __future__ import annotations

import base64

from django.core.management.base import BaseCommand


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def generate_vapid_keypair() -> tuple[str, str]:
    """Return ``(public_key, private_key)`` as URL-safe base64 strings."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_numbers().private_value.to_bytes(32, "big")
    public = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return _b64url(public), _b64url(private)


class Command(BaseCommand):
    help = "Generate a VAPID key pair for Web Push (prints VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY)."

    def handle(self, *args, **options) -> None:
        public, private = generate_vapid_keypair()
        self.stdout.write(f"VAPID_PUBLIC_KEY={public}")
        self.stdout.write(f"VAPID_PRIVATE_KEY={private}")
        self.stderr.write("Keep VAPID_PRIVATE_KEY secret. Also set VAPID_SUBJECT (mailto: or https:).")
