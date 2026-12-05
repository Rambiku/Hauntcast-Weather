"""Run one Web Push dispatch and print its summary as JSON.

    python manage.py dispatch_push

Exit code 0 when the run completed (even if some pushes failed); non-zero when
push or Supabase is not configured. Schedule it every ~15 minutes (Render cron,
GitHub Actions calling POST /api/v1/push/dispatch, or pg_cron).
"""
from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from core.supabase_client import SupabaseNotConfiguredError
from services import notification_service


class Command(BaseCommand):
    help = "Check the watched places and send one push per confirmed risk rise."

    def handle(self, *args, **options) -> None:
        try:
            summary = notification_service.dispatch()
        except notification_service.PushNotConfiguredError:
            raise CommandError("Push alerts are not configured (VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY, VAPID_SUBJECT).") from None
        except SupabaseNotConfiguredError:
            raise CommandError("Supabase is not configured (SUPABASE_URL, SUPABASE_KEY).") from None
        self.stdout.write(json.dumps(summary.as_dict()))
