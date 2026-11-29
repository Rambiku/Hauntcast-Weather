# apps/locations/urls.py
from django.urls import path

from .views import ResolveView, SearchView, SupabaseConnectionView

urlpatterns = [
    path("test-connection/", SupabaseConnectionView.as_view()),
    path("resolve", ResolveView.as_view(), name="location-resolve"),
    path("search", SearchView.as_view(), name="location-search"),
]
