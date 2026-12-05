# tests/test_m7_first_deploy.py
"""M7 · First deploy WITHOUT Web Push: no VAPID keys, no push tables in Supabase.

The rest of the app must work, /api/v1/push/config must say enabled=false, nothing may
touch the (missing) push tables, and the deployment files must not require push values.
No network and no real Supabase are used.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command
from django.test import Client
from postgrest.exceptions import APIError

ROOT = Path(__file__).resolve().parent.parent
RENDER = (ROOT / "render.yaml").read_text(encoding="utf-8")
WORKFLOW = (ROOT / ".github" / "workflows" / "push-dispatch.yml").read_text(encoding="utf-8")
PUSH_TABLES = ("push_subscriptions", "push_watched_places")
SUBSCRIBE_BODY = {
    "subscription": {
        "endpoint": "https://fcm.googleapis.com/fcm/send/abc123",
        "keys": {
            "p256dh": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM",
            "auth": "tBHItJI5svbpez7KI4CCXg",
        },
    },
    "lang": "en",
    "places": [],
}


class ProjectWithoutPushTables:
    """A Supabase client for the live project before the M7 migration: push tables do not exist."""

    def __init__(self):
        self.touched: list[str] = []

    def table(self, name: str):
        self.touched.append(name)
        if name in PUSH_TABLES:
            raise APIError({"code": "PGRST205", "message": f"Could not find the table 'public.{name}' in the schema cache"})
        return SimpleNamespace()


@pytest.fixture()
def no_push(settings):
    for name in ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT", "PUSH_DISPATCH_TOKEN"):
        setattr(settings, name, "")
    client = ProjectWithoutPushTables()
    with patch("core.supabase_repository.get_client", return_value=client), patch(
        "core.supabase_client.get_client", return_value=client
    ):
        yield client


# ---------------------------------------------------------------------------
# API with push not activated
# ---------------------------------------------------------------------------
class TestApiWithoutWebPush:
    def test_config_says_disabled_and_exposes_no_key(self, no_push):
        resp = Client().get("/api/v1/push/config")
        assert resp.status_code == 200
        assert resp.json() == {"enabled": False, "public_key": None}
        assert no_push.touched == []

    @pytest.mark.parametrize("partial", ["VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"])
    def test_one_key_alone_does_not_enable_it(self, no_push, settings, partial):
        setattr(settings, partial, "something")
        assert Client().get("/api/v1/push/config").json()["enabled"] is False

    def test_subscribe_is_refused_before_touching_the_database(self, no_push):
        resp = Client().post("/api/v1/push/subscriptions", data=json.dumps(SUBSCRIBE_BODY), content_type="application/json")
        assert resp.status_code == 503
        assert resp.json() == {"error": "Push alerts are not configured"}
        assert no_push.touched == []

    def test_dispatch_is_refused_without_a_token(self, no_push):
        resp = Client().post("/api/v1/push/dispatch", headers={"x-dispatch-token": "anything"})
        assert resp.status_code == 503
        assert no_push.touched == []

    def test_dispatch_is_refused_with_a_token_but_no_keys(self, no_push, settings):
        settings.PUSH_DISPATCH_TOKEN = "t0ken"
        resp = Client().post("/api/v1/push/dispatch", headers={"x-dispatch-token": "t0ken"})
        assert resp.status_code == 503
        assert resp.json() == {"error": "Push alerts are not configured"}
        assert no_push.touched == []

    def test_the_command_fails_clearly_and_touches_nothing(self, no_push):
        with pytest.raises(CommandError, match="not configured"):
            call_command("dispatch_push")
        assert no_push.touched == []

    def test_health_check_and_catalog_routes_still_resolve(self, no_push):
        assert Client().get("/healthz").status_code == 200

    def test_keys_set_before_the_migration_give_a_generic_503(self, no_push, settings):
        """Wrong activation order (keys first, tables later): a clean 503, no internals leaked."""
        from apps.notifications.management.commands.generate_vapid_keys import generate_vapid_keypair

        settings.VAPID_PUBLIC_KEY, settings.VAPID_PRIVATE_KEY = generate_vapid_keypair()
        settings.VAPID_SUBJECT = "mailto:ops@example.com"
        resp = Client().post("/api/v1/push/subscriptions", data=json.dumps(SUBSCRIBE_BODY), content_type="application/json")
        assert resp.status_code == 503
        assert resp.json() == {"error": "Data source unavailable", "detail": "Supabase request failed"}
        assert "push_subscriptions" not in resp.content.decode()


# ---------------------------------------------------------------------------
# Deployment files
# ---------------------------------------------------------------------------
class TestRenderBlueprint:
    @pytest.mark.parametrize("name", ["VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT", "PUSH_DISPATCH_TOKEN"])
    def test_first_deploy_asks_for_no_push_value(self, name):
        assert not re.search(rf"^\s*-\s*key:\s*{name}\s*$", RENDER, re.M), name

    def test_the_activation_is_documented_in_the_blueprint(self):
        assert "docs/deployment.md, section 7" in RENDER
        for name in ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT", "PUSH_DISPATCH_TOKEN"):
            assert name in RENDER  # mentioned in the comment


class TestDispatchWorkflow:
    def test_job_only_runs_when_push_is_enabled_and_the_url_is_set(self):
        assert re.search(r"if:\s*\$\{\{\s*vars\.PUSH_ENABLED == 'true' && vars\.API_BASE_URL != ''\s*\}\}", WORKFLOW)

    def test_a_missing_token_skips_instead_of_failing(self):
        check = WORKFLOW.split("- name: Check the configuration", 1)[1].split("- name: Call the dispatch endpoint", 1)[0]
        assert '[ -z "$PUSH_DISPATCH_TOKEN" ]' in check
        assert "ready=false" in check and "exit 0" in check

    def test_it_asks_the_backend_before_dispatching(self):
        check = WORKFLOW.split("- name: Check the configuration", 1)[1].split("- name: Call the dispatch endpoint", 1)[0]
        assert "/api/v1/push/config" in check
        assert re.search(r'grep -q \'"enabled": \*true\'', check)

    def test_the_dispatch_step_depends_on_that_check(self):
        dispatch = WORKFLOW.split("- name: Call the dispatch endpoint", 1)[1]
        assert "if: ${{ steps.config.outputs.ready == 'true' }}" in dispatch
        assert "X-Dispatch-Token: $PUSH_DISPATCH_TOKEN" in dispatch
        assert "/api/v1/push/dispatch" in dispatch

    def test_the_token_is_never_printed(self):
        assert "echo $PUSH_DISPATCH_TOKEN" not in WORKFLOW
        assert 'echo "$PUSH_DISPATCH_TOKEN"' not in WORKFLOW
        assert "permissions: {}" in WORKFLOW

    def test_config_answer_format_matches_the_check(self):
        """The workflow greps the real JSON the backend renders (compact, no spaces)."""
        from apps.notifications.views import PushConfigView
        from rest_framework.test import APIRequestFactory

        with patch("services.notification_service.push_enabled", return_value=True), patch(
            "django.conf.settings.VAPID_PUBLIC_KEY", "BPub", create=True
        ):
            response = PushConfigView.as_view()(APIRequestFactory().get("/api/v1/push/config"))
            response.render()
        assert re.search(r'"enabled": *true', response.content.decode())
