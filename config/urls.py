"""URL configuration for Hauntcast Weather."""
from django.urls import include, path

from core.health import healthz

urlpatterns = [
    path("healthz", healthz, name="healthz"),
    path("api/v1/locations/", include("apps.locations.urls")),
    path("api/v1/", include("apps.weather.urls")),
    path("api/v1/", include("apps.recommendations.urls")),
    path("api/v1/", include("apps.alerts.urls")),
    path("api/v1/push/", include("apps.notifications.urls")),
]