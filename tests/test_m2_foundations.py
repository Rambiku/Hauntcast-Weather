# tests/test_m2_foundations.py
"""Unit tests for M2 · Ubicación views using mocks (no live HTTP calls)."""
from __future__ import annotations

from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from apps.locations.cache import location_cache
from apps.locations.external import ExternalServiceError


@pytest.fixture(autouse=True)
def clear_cache():
    """Clear the location cache before each test to avoid cross-test pollution."""
    location_cache._store.clear()
    yield
    location_cache._store.clear()


@pytest.fixture()
def client():
    return APIClient()


# ── ResolveView parameter validation ──────────────────────────────────────────

class TestResolveValidation:

    def test_missing_lat(self, client):
        resp = client.get("/api/v1/locations/resolve", {"lon": "-71.537"})
        assert resp.status_code == 400
        assert resp.json()["error"] == "Missing or invalid parameter: lat"

    def test_invalid_lat(self, client):
        resp = client.get("/api/v1/locations/resolve", {"lat": "abc", "lon": "-71.537"})
        assert resp.status_code == 400
        assert resp.json()["error"] == "Missing or invalid parameter: lat"

    def test_missing_lon(self, client):
        resp = client.get("/api/v1/locations/resolve", {"lat": "-16.409"})
        assert resp.status_code == 400
        assert resp.json()["error"] == "Missing or invalid parameter: lon"

    def test_lat_out_of_range(self, client):
        resp = client.get("/api/v1/locations/resolve", {"lat": "91", "lon": "0"})
        assert resp.status_code == 400
        assert resp.json()["error"] == "Coordinates out of range"

    def test_lon_out_of_range(self, client):
        resp = client.get("/api/v1/locations/resolve", {"lat": "0", "lon": "181"})
        assert resp.status_code == 400
        assert resp.json()["error"] == "Coordinates out of range"


# ── ResolveView cache and Nominatim paths ─────────────────────────────────────

class TestResolveLogic:

    def test_cache_hit_skips_nominatim(self, client):
        """Pre-populate the cache; reverse_geocode must not be called."""
        from apps.locations.cache import round_coords
        r_lat, r_lon = round_coords(-16.409, -71.537)
        cached_data = {"lat": -16.409, "lon": -71.537, "country_code": "PE",
                       "region": "Arequipa", "city": "Arequipa"}
        location_cache.set(f"resolve:{r_lat}:{r_lon}", cached_data)

        with patch("apps.locations.views.reverse_geocode") as mock_rg:
            resp = client.get("/api/v1/locations/resolve", {"lat": "-16.409", "lon": "-71.537"})
            mock_rg.assert_not_called()

        assert resp.status_code == 200
        assert resp.json()["country_code"] == "PE"

    def test_cached_place_is_copied_with_the_request_coordinates(self, client):
        """A cell hit returns a copy carrying THIS request's lat/lon; the entry is untouched."""
        from apps.locations.cache import round_coords
        r_lat, r_lon = round_coords(-16.409, -71.537)
        cached_data = {"lat": -16.409, "lon": -71.537, "country_code": "PE",
                       "region": "Arequipa", "city": "Arequipa"}
        location_cache.set(f"resolve:{r_lat}:{r_lon}", cached_data)
        # -16.43 / -71.52 share the 0.1 degree cell with -16.409 / -71.537.
        with patch("apps.locations.views.reverse_geocode") as mock_rg:
            resp = client.get("/api/v1/locations/resolve", {"lat": "-16.43", "lon": "-71.52"})
            mock_rg.assert_not_called()
        assert resp.status_code == 200
        body = resp.json()
        assert (body["lat"], body["lon"]) == (-16.43, -71.52)
        assert body["city"] == "Arequipa"
        assert (cached_data["lat"], cached_data["lon"]) == (-16.409, -71.537)

    def test_supabase_lookup_uses_the_place_cell_centre(self, client):
        nominatim_data = {"country_code": "PE", "region": "Arequipa", "city": "Arequipa"}
        from apps.locations.cache import round_coords
        with patch("apps.locations.views._location_repo.find_by_rounded_coords",
                   return_value=None) as find, \
             patch("apps.locations.views._country_repo.find_by_iso_code", return_value=None), \
             patch("apps.locations.views.reverse_geocode", return_value=nominatim_data):
            client.get("/api/v1/locations/resolve", {"lat": "-16.409", "lon": "-71.537"})
        find.assert_called_once_with(*round_coords(-16.409, -71.537))

    def test_nominatim_path_returns_200(self, client):
        """Cache miss + Supabase miss → calls Nominatim → returns 200."""
        nominatim_data = {"country_code": "PE", "region": "Arequipa", "city": "Arequipa"}

        with patch("apps.locations.views._location_repo.find_by_rounded_coords", return_value=None), \
             patch("apps.locations.views._country_repo.find_by_iso_code", return_value=None), \
             patch("apps.locations.views.reverse_geocode", return_value=nominatim_data):
            resp = client.get("/api/v1/locations/resolve", {"lat": "-16.409", "lon": "-71.537"})

        assert resp.status_code == 200
        data = resp.json()
        assert data["country_code"] == "PE"
        assert data["city"] == "Arequipa"

    def test_nominatim_timeout_returns_503(self, client):
        with patch("apps.locations.views._location_repo.find_by_rounded_coords", return_value=None), \
             patch("apps.locations.views.reverse_geocode",
                   side_effect=ExternalServiceError("nominatim", "Request timed out")):
            resp = client.get("/api/v1/locations/resolve", {"lat": "-16.409", "lon": "-71.537"})

        assert resp.status_code == 503
        assert resp.json()["error"] == "Location service unavailable"
        assert "detail" in resp.json()

    def test_supabase_down_still_returns_200(self, client):
        """If Supabase read fails, Nominatim is called and 200 is returned."""
        nominatim_data = {"country_code": "PE", "region": "Arequipa", "city": "Arequipa"}

        with patch("apps.locations.views._location_repo.find_by_rounded_coords",
                   side_effect=Exception("Supabase unreachable")), \
             patch("apps.locations.views._country_repo.find_by_iso_code", return_value=None), \
             patch("apps.locations.views.reverse_geocode", return_value=nominatim_data):
            resp = client.get("/api/v1/locations/resolve", {"lat": "-16.409", "lon": "-71.537"})

        assert resp.status_code == 200
        assert resp.json()["country_code"] == "PE"


# ── SearchView ─────────────────────────────────────────────────────────────────

class TestSearchView:

    def test_missing_q(self, client):
        resp = client.get("/api/v1/locations/search")
        assert resp.status_code == 400
        assert resp.json()["error"] == "Missing required parameter: q"

    def test_q_too_short(self, client):
        resp = client.get("/api/v1/locations/search", {"q": "a"})
        assert resp.status_code == 400
        assert resp.json()["error"] == "Query too short: minimum 2 characters"

    def test_cache_hit_skips_open_meteo(self, client):
        cached_payload = {"results": [{"name": "Lima", "region": "Lima",
                                        "country_code": "PE", "lat": -12.0, "lon": -77.0}]}
        location_cache.set("search:lima", cached_payload)

        with patch("apps.locations.views.search_cities") as mock_sc:
            resp = client.get("/api/v1/locations/search", {"q": "Lima"})
            mock_sc.assert_not_called()

        assert resp.status_code == 200
        assert resp.json()["results"][0]["name"] == "Lima"

    def test_no_results_returns_empty_array(self, client):
        with patch("apps.locations.views.search_cities", return_value=[]):
            resp = client.get("/api/v1/locations/search", {"q": "xyzxyzxyz"})

        assert resp.status_code == 200
        assert resp.json() == {"results": []}

    def test_external_error_returns_503(self, client):
        with patch("apps.locations.views.search_cities",
                   side_effect=ExternalServiceError("open_meteo_geocoding", "timeout")):
            resp = client.get("/api/v1/locations/search", {"q": "lima"})

        assert resp.status_code == 503
        assert resp.json()["error"] == "City search unavailable"
        assert "detail" in resp.json()
