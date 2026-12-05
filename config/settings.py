"""
Django settings for Hauntcast Weather.

Configuration comes from environment variables (see .env.example). In
development a local .env file is loaded; in production (Render) the variables
are set in the dashboard.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _env_list(name: str, default: list[str]) -> list[str]:
    """Comma-separated environment variable -> list (blanks dropped)."""
    items = [item.strip() for item in os.getenv(name, "").split(",") if item.strip()]
    return items or default


# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.getenv("SECRET_KEY", "")

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = _env_bool("DEBUG", False)

ALLOWED_HOSTS = _env_list("ALLOWED_HOSTS", ["localhost", "127.0.0.1"])
# Render injects the public hostname of the service; trust it automatically.
_render_host = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
if _render_host and _render_host not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(_render_host)

def _env_float(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, "").strip())
    except ValueError:
        return default
    return value if value >= 0 else default


# Application definition
INSTALLED_APPS = [
    "django.contrib.staticfiles",
    "rest_framework",
    "corsheaders",
    "apps.users",
    "apps.locations",
    "apps.weather",
    "apps.alerts",
    "apps.recommendations",
    "apps.notifications",
]

# CorsMiddleware MUST be first per django-cors-headers docs.
# Session, Auth and Messages middleware removed (those Django apps are not used).
MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# Browser origins allowed to call the API. Comma-separated, exact origins with
# scheme and no trailing slash. Production: the exact HTTPS origin of the Vercel
# deployment. The default keeps the Vite dev server working.
CORS_ALLOWED_ORIGINS = [
    origin.rstrip("/")
    for origin in _env_list("CORS_ALLOWED_ORIGINS", ["http://localhost:5173"])
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# No Django ORM: data lives in Supabase and is read through its REST API.
DATABASES = {}

# Internationalization
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = "static/"

# Django REST Framework
# Phase 1: all endpoints are public (no auth required).
# UNAUTHENTICATED_USER=None prevents DRF from attempting to load AnonymousUser
# when django.contrib.auth is not installed.
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
}

# HTTPS hardening (python manage.py check --deploy). Render terminates TLS in
# front of Gunicorn and forwards the original scheme in X-Forwarded-Proto.
# Everything here is off in development (DEBUG=True).
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    # The redirect needs a TLS-terminating proxy in front of Django, otherwise a local
    # http://localhost:8000 would redirect to an https URL nobody serves. Render sets
    # RENDER=true, so it is on there by default; elsewhere set SECURE_SSL_REDIRECT=True.
    SECURE_SSL_REDIRECT = _env_bool("SECURE_SSL_REDIRECT", _env_bool("RENDER", False))
    # Render's health check must get a plain 200 without being redirected.
    SECURE_REDIRECT_EXEMPT = [r"^healthz/?$"]
    # One year. Lower it (for example 3600) for the very first deploy if you want
    # to be able to back out of HTTPS quickly.
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
    # Off by default: on a shared host such as *.onrender.com there are no own
    # subdomains to protect and the domain cannot join the HSTS preload list.
    # Turn both on only for a custom apex domain you control.
    SECURE_HSTS_INCLUDE_SUBDOMAINS = _env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)
    SECURE_HSTS_PRELOAD = _env_bool("SECURE_HSTS_PRELOAD", False)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

# Logs go to stdout/stderr, which is where Render collects them. Exception
# details are logged here and never sent back to API clients.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"},
    },
    "root": {
        "handlers": ["console"],
        "level": os.getenv("LOG_LEVEL", "INFO").upper(),
    },
}

# M7 Web Push (risk-rise alerts). Without the three VAPID values the feature
# reports enabled=false and the rest of the app is unaffected. The private key,
# the dispatch token and the push subscriptions' keys are never logged or returned.
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "").strip()
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "").strip()
VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "").strip()
PUSH_DISPATCH_TOKEN = os.getenv("PUSH_DISPATCH_TOKEN", "").strip()
# Below Gunicorn's 30 s worker timeout.
PUSH_DISPATCH_BUDGET_SECONDS = _env_float("PUSH_DISPATCH_BUDGET_SECONDS", 20.0)
# Push services the server may call (exact hosts or *.suffix). Guards against SSRF.
PUSH_ENDPOINT_HOSTS = _env_list(
    "PUSH_ENDPOINT_HOSTS",
    [
        "fcm.googleapis.com",
        "*.push.services.mozilla.com",
        "*.push.apple.com",
        "*.notify.windows.com",
    ],
)
