# tests/test_m8_deploy.py
"""M8 · Deployment hardening: health check, CORS and ALLOWED_HOSTS from the
environment, production security settings, and no leakage of Supabase details.

No network and no Supabase connection are used.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from django.test import Client
from django.urls import NoReverseMatch, reverse
from rest_framework.test import APIRequestFactory

ROOT = Path(__file__).resolve().parent.parent
factory = APIRequestFactory()

# Every variable settings.py reads. Cleared so each test starts from a known state.
_SETTINGS_ENV = (
    "DEBUG",
    "SECRET_KEY",
    "ALLOWED_HOSTS",
    "CORS_ALLOWED_ORIGINS",
    "RENDER_EXTERNAL_HOSTNAME",
    "RENDER",
    "SECURE_SSL_REDIRECT",
    "SECURE_HSTS_SECONDS",
    "SECURE_HSTS_INCLUDE_SUBDOMAINS",
    "SECURE_HSTS_PRELOAD",
    "LOG_LEVEL",
)


def load_settings(monkeypatch, **env: str):
    """Execute config/settings.py as a fresh module with the given environment."""
    for name in _SETTINGS_ENV:
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    # Never read the developer's real .env while testing the defaults.
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    spec = importlib.util.spec_from_file_location("settings_under_test", ROOT / "config" / "settings.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# /healthz
# ---------------------------------------------------------------------------
class TestHealthz:
    def test_route_is_not_under_the_api_prefix(self):
        assert reverse("healthz") == "/healthz"

    def test_returns_200_json_ok(self):
        resp = Client().get("/healthz")
        assert resp.status_code == 200
        assert json.loads(resp.content) == {"status": "ok"}

    def test_head_is_allowed_and_post_is_not(self):
        client = Client()
        assert client.head("/healthz").status_code == 200
        assert client.post("/healthz").status_code == 405

    def test_is_not_cached(self):
        assert "no-cache" in Client().get("/healthz")["Cache-Control"]

    def test_does_not_touch_supabase_or_providers(self):
        """An outage of an external service must never fail the platform health check."""
        with patch("core.supabase_client.get_client", side_effect=AssertionError("Supabase used")), patch(
            "services.alert_engine.compute_alerts", side_effect=AssertionError("providers used")
        ):
            assert Client().get("/healthz").status_code == 200

    def test_answers_200_even_when_https_redirect_is_on(self, settings):
        """Render probes over plain http: the probe must not be redirected."""
        settings.SECURE_SSL_REDIRECT = True
        settings.SECURE_REDIRECT_EXEMPT = [r"^healthz/?$"]
        client = Client()
        assert client.get("/healthz").status_code == 200
        redirected = client.get("/api/v1/hazards")
        assert redirected.status_code == 301
        assert redirected["Location"].startswith("https://")

    def test_https_behind_the_render_proxy_is_not_redirected(self, settings):
        settings.SECURE_SSL_REDIRECT = True
        settings.SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
        with patch(
            "apps.weather.views.HazardCategoryRepository.list_all", return_value=[]
        ):
            resp = Client().get("/api/v1/hazards", headers={"x-forwarded-proto": "https"})
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Environment-driven settings
# ---------------------------------------------------------------------------
class TestCorsSettings:
    def test_default_is_the_vite_dev_server(self, monkeypatch):
        s = load_settings(monkeypatch)
        assert s.CORS_ALLOWED_ORIGINS == ["http://localhost:5173"]

    def test_reads_comma_separated_origins(self, monkeypatch):
        s = load_settings(
            monkeypatch,
            CORS_ALLOWED_ORIGINS="https://hauntcast.vercel.app, http://localhost:5173 ,",
        )
        assert s.CORS_ALLOWED_ORIGINS == ["https://hauntcast.vercel.app", "http://localhost:5173"]

    def test_trailing_slash_is_removed_so_the_origin_matches_exactly(self, monkeypatch):
        s = load_settings(monkeypatch, CORS_ALLOWED_ORIGINS="https://hauntcast.vercel.app/")
        assert s.CORS_ALLOWED_ORIGINS == ["https://hauntcast.vercel.app"]

    def test_blank_value_falls_back_to_the_default(self, monkeypatch):
        s = load_settings(monkeypatch, CORS_ALLOWED_ORIGINS="  ,  ")
        assert s.CORS_ALLOWED_ORIGINS == ["http://localhost:5173"]

    def test_allows_only_the_configured_origin(self, settings):
        settings.CORS_ALLOWED_ORIGINS = ["https://hauntcast.vercel.app"]
        with patch("apps.weather.views.HazardCategoryRepository.list_all", return_value=[]):
            ok = Client().get("/api/v1/hazards", headers={"origin": "https://hauntcast.vercel.app"})
            other = Client().get("/api/v1/hazards", headers={"origin": "https://evil.example"})
        assert ok["Access-Control-Allow-Origin"] == "https://hauntcast.vercel.app"
        assert "Access-Control-Allow-Origin" not in other


class TestHostsAndDebug:
    def test_debug_defaults_to_false(self, monkeypatch):
        assert load_settings(monkeypatch).DEBUG is False

    @pytest.mark.parametrize("value, expected", [("True", True), ("1", True), ("false", False), ("", False)])
    def test_debug_parsing(self, monkeypatch, value, expected):
        assert load_settings(monkeypatch, DEBUG=value).DEBUG is expected

    def test_allowed_hosts_from_env(self, monkeypatch):
        s = load_settings(monkeypatch, ALLOWED_HOSTS="hauntcast-api.onrender.com, api.example.com")
        assert s.ALLOWED_HOSTS == ["hauntcast-api.onrender.com", "api.example.com"]

    def test_default_allowed_hosts_are_local_only(self, monkeypatch):
        assert load_settings(monkeypatch).ALLOWED_HOSTS == ["localhost", "127.0.0.1"]

    def test_render_hostname_is_trusted_once(self, monkeypatch):
        s = load_settings(
            monkeypatch,
            ALLOWED_HOSTS="hauntcast-api.onrender.com",
            RENDER_EXTERNAL_HOSTNAME="hauntcast-api.onrender.com",
        )
        assert s.ALLOWED_HOSTS == ["hauntcast-api.onrender.com"]
        s2 = load_settings(monkeypatch, RENDER_EXTERNAL_HOSTNAME="svc.onrender.com")
        assert s2.ALLOWED_HOSTS == ["localhost", "127.0.0.1", "svc.onrender.com"]


class TestProductionSecurity:
    def test_hardening_is_on_on_render(self, monkeypatch):
        s = load_settings(monkeypatch, DEBUG="False", RENDER="true")
        assert s.SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https")
        assert s.SECURE_SSL_REDIRECT is True
        assert s.SECURE_REDIRECT_EXEMPT == [r"^healthz/?$"]
        assert s.SECURE_HSTS_SECONDS == 31536000
        assert s.SESSION_COOKIE_SECURE is True and s.CSRF_COOKIE_SECURE is True

    def test_https_redirect_is_not_forced_on_a_local_server_without_debug(self, monkeypatch):
        """A developer whose .env has no DEBUG must still reach http://localhost:8000."""
        s = load_settings(monkeypatch)
        assert s.DEBUG is False
        assert s.SECURE_SSL_REDIRECT is False

    def test_https_redirect_can_be_forced_anywhere(self, monkeypatch):
        assert load_settings(monkeypatch, SECURE_SSL_REDIRECT="true").SECURE_SSL_REDIRECT is True
        assert load_settings(monkeypatch, RENDER="true", SECURE_SSL_REDIRECT="false").SECURE_SSL_REDIRECT is False

    def test_hardening_is_off_in_development(self, monkeypatch):
        s = load_settings(monkeypatch, DEBUG="True")
        assert not hasattr(s, "SECURE_SSL_REDIRECT")
        assert not hasattr(s, "SECURE_HSTS_SECONDS")

    def test_redirect_and_hsts_can_be_tuned_from_env(self, monkeypatch):
        s = load_settings(monkeypatch, SECURE_SSL_REDIRECT="false", SECURE_HSTS_SECONDS="3600")
        assert s.SECURE_SSL_REDIRECT is False
        assert s.SECURE_HSTS_SECONDS == 3600


# ---------------------------------------------------------------------------
# Deployment files
# ---------------------------------------------------------------------------
class TestDeploymentFiles:
    def test_gunicorn_is_pinned_in_requirements(self):
        lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        assert any(line.startswith("gunicorn==") for line in lines)

    def test_render_blueprint_uses_the_documented_commands(self):
        text = (ROOT / "render.yaml").read_text(encoding="utf-8")
        assert "buildCommand: pip install -r requirements.txt" in text
        assert "startCommand: gunicorn config.wsgi:application --bind 0.0.0.0:$PORT" in text
        assert "healthCheckPath: /healthz" in text
        assert "3.14.3" in text

    def test_python_version_file_matches_the_tested_interpreter(self):
        assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.14.3"

    def test_render_blueprint_never_contains_secret_values(self):
        text = (ROOT / "render.yaml").read_text(encoding="utf-8")
        for key in ("SUPABASE_KEY", "SUPABASE_URL", "CORS_ALLOWED_ORIGINS"):
            block = text.split(f"key: {key}", 1)[1].split("- key:", 1)[0]
            assert "sync: false" in block and "value:" not in block

    def test_frontend_env_example_documents_the_api_origin_without_secrets(self):
        text = (ROOT / "frontend" / ".env.example").read_text(encoding="utf-8")
        assert any(line.strip() == "VITE_API_BASE_URL=" for line in text.splitlines())
        assert "https://hauntcast-api.onrender.com" in text
        assert "sb_secret_" not in text.replace("sb_secret_...", "") and "eyJ" not in text

    def test_env_example_documents_every_production_variable(self):
        text = (ROOT / ".env.example").read_text(encoding="utf-8")
        for name in ("DEBUG", "SECRET_KEY", "ALLOWED_HOSTS", "SUPABASE_URL", "SUPABASE_KEY", "CORS_ALLOWED_ORIGINS"):
            assert f"{name}=" in text
        assert "http://localhost:5173" in text
        # Placeholders only: nothing that looks like a real key.
        assert "sb_secret_" not in text.replace("sb_secret_...", "")
        assert "eyJ" not in text


# ---------------------------------------------------------------------------
# Public diagnostic endpoint removed, error details not leaked
# ---------------------------------------------------------------------------
class TestNoDiagnosticEndpoint:
    def test_test_connection_route_is_gone(self):
        assert Client().get("/api/v1/locations/test-connection/").status_code == 404
        with pytest.raises(NoReverseMatch):
            reverse("test-connection")

    def test_view_class_no_longer_exists(self):
        import apps.locations.views as views

        assert not hasattr(views, "SupabaseConnectionView")


class TestErrorDetailsAreNotLeaked:
    def test_postgrest_error_detail_is_generic(self):
        from postgrest.exceptions import APIError
        from rest_framework.views import APIView

        from core.exceptions import handle_supabase_unavailable

        class Boom(APIView):
            @handle_supabase_unavailable
            def get(self, request):
                raise APIError({"message": 'relation "secret_table" denied for key sb_secret_x', "code": "42501"})

        resp = Boom.as_view()(factory.get("/boom"))
        assert resp.status_code == 503
        assert resp.data == {"error": "Data source unavailable", "detail": "Supabase request failed"}
        assert "secret" not in json.dumps(resp.data)

    def test_httpx_error_detail_is_generic(self):
        import httpx
        from rest_framework.views import APIView

        from core.exceptions import handle_supabase_unavailable

        class Boom(APIView):
            @handle_supabase_unavailable
            def get(self, request):
                raise httpx.ConnectError("https://project-ref.supabase.co refused")

        resp = Boom.as_view()(factory.get("/boom"))
        assert resp.status_code == 503
        assert "supabase.co" not in json.dumps(resp.data)

    def test_risk_last_resort_error_is_generic(self):
        from apps.alerts.views import RiskView

        with patch.object(RiskView, "_handle", side_effect=RuntimeError("password=hunter2 host=db.internal")):
            resp = RiskView.as_view()(factory.get("/api/v1/risk", {"lat": "-16.4", "lon": "-71.5"}))
        assert resp.status_code == 503
        assert resp.data == {"error": "Risk engine unavailable", "detail": "Unexpected error"}

    def test_risk_auxiliary_supabase_failures_are_generic_in_sources_status(self):
        from apps.alerts import views as alert_views
        from integrations.weather_providers.base import CurrentWeather
        from services import alert_engine

        empty = alert_engine.AlertsResult(alerts=[], sources_status=[], overall_level=0)
        boom = RuntimeError('column "description_es" of relation "prevention_recommendations" key sb_secret_x')
        with patch.object(alert_views, "resolve_location", return_value={
            "lat": -16.4, "lon": -71.5, "country_code": "PE", "region": "Arequipa", "city": "Arequipa",
        }), patch.object(alert_views.alert_engine, "get_cached_response", return_value=None), patch.object(
            alert_views.alert_engine, "compute_alerts", return_value=empty
        ), patch.object(alert_views.alert_engine, "set_cached_response"), patch.object(
            alert_views.alert_engine,
            "get_current_weather",
            return_value=CurrentWeather(status="unavailable", source="open_meteo"),
        ), patch.object(
            alert_views._emergency_repo, "list_by_country", side_effect=boom
        ):
            resp = alert_views.RiskView.as_view()(
                factory.get("/api/v1/risk", {"lat": "-16.4", "lon": "-71.5"})
            )
        assert resp.status_code == 200
        statuses = {s["source"]: s for s in resp.data["sources_status"]}
        assert statuses["emergency_numbers"] == {
            "source": "emergency_numbers", "ok": False, "error": "Data source unavailable",
        }
        assert "sb_secret" not in json.dumps(resp.data, default=str)
