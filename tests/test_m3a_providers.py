# tests/test_m3a_providers.py
"""M3a provider tests: NWS and USGS (Open-Meteo has its own file).

All tests use saved fixtures; no live HTTP calls are made.
``unittest.mock.patch`` intercepts ``httpx.get`` and returns a fake response
built from the fixture JSON.
"""
from __future__ import annotations

import copy
import json
import os
from unittest.mock import MagicMock, patch

import pytest
from hypothesis import given, settings, strategies as st

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "fixtures")

VALID_HAZARD_SLUGS = {
    "lluvia_intensa", "huayco", "inundacion", "tormenta_electrica", "granizo",
    "deslizamiento", "helada", "ola_calor", "radiacion_uv", "nevada", "friaje",
    "viento_fuerte", "ciclon_tropical", "tornado", "oleaje", "tsunami", "sismo",
    "incendio_forestal", "volcan", "niebla", "polvo", "calidad_aire", "sequia",
}


def _load_fixture(name: str) -> dict:
    path = os.path.join(FIXTURES_DIR, name)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _mock_response(data: dict, status_code: int = 200) -> MagicMock:
    """Build a fake ``httpx.Response``-like object."""
    mock = MagicMock()
    mock.status_code = status_code
    mock.json.return_value = data
    if status_code >= 400:
        from httpx import HTTPStatusError
        mock.raise_for_status.side_effect = HTTPStatusError(
            message=f"HTTP {status_code}",
            request=MagicMock(),
            response=MagicMock(),
        )
    else:
        mock.raise_for_status.return_value = None
    return mock


# ===========================================================================

class TestNWSProvider:

    def _make_provider(self):
        from integrations.weather_providers.nws import NWSProvider
        p = NWSProvider()
        p._cache._store.clear()
        return p

    # --- Coverage -----------------------------------------------------------

    def test_covers_only_us(self):
        p = self._make_provider()
        assert p.covers("US") is True

    def test_does_not_cover_pe(self):
        p = self._make_provider()
        assert p.covers("PE") is False

    def test_does_not_cover_mx(self):
        p = self._make_provider()
        assert p.covers("MX") is False

    # --- Success path -------------------------------------------------------

    def test_returns_official_kind(self):
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(25.77, -80.19)
        for alert in result.alerts:
            assert alert.kind == "official"

    def test_maps_flood_warning_to_inundacion(self):
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(25.77, -80.19)
        flood_alerts = [a for a in result.alerts if a.hazard == "inundacion"]
        assert flood_alerts, "Expected at least one inundacion alert"
        assert flood_alerts[0].level == 3  # severity=Severe → 3

    def test_maps_severity_to_skull_scale(self):
        """Flood Warning Severe → 3; Excessive Heat Warning Extreme → 4; High Wind Moderate → 2."""
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(25.77, -80.19)
        levels = {a.hazard: a.level for a in result.alerts}
        assert levels.get("inundacion") == 3
        assert levels.get("ola_calor") == 4
        assert levels.get("viento_fuerte") == 2

    def test_skips_unknown_event_types(self):
        """'Special Weather Statement' is not in NWS_EVENT_TO_SLUG → skipped."""
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(25.77, -80.19)
        assert len(result.alerts) == 3

    def test_ok_true_with_correct_fields(self):
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(25.77, -80.19)
        assert result.ok is True
        assert result.error is None
        assert result.source == "nws"

    def test_malformed_response_without_features_returns_error(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({})):
            result = p.fetch_alerts(25.77, -80.19)
        assert result.ok is False
        assert result.alerts == []
        assert "features" in result.error

    def test_malformed_response_with_non_list_features_returns_error(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({"features": {}})):
            result = p.fetch_alerts(25.77, -80.19)
        assert result.ok is False
        assert result.alerts == []
        assert "features" in result.error

    def test_valid_empty_features_returns_success(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({"features": []})):
            result = p.fetch_alerts(25.77, -80.19)
        assert result.ok is True
        assert result.alerts == []
        assert result.error is None

    # --- Timestamp handling (issue 5) --------------------------------------

    def test_starts_at_is_utc_iso8601(self):
        """Every alert must have starts_at in UTC ISO 8601 format."""
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(25.77, -80.19)
        import re
        utc_pattern = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        for alert in result.alerts:
            assert utc_pattern.match(alert.starts_at), (
                f"starts_at not UTC ISO 8601: {alert.starts_at!r}"
            )

    def test_offset_timestamp_converted_to_utc(self):
        """Timestamps with explicit timezone offsets must be converted to UTC Z."""
        from integrations.weather_providers.nws import _to_utc_iso
        # -05:00 offset → adds 5 hours → 17:00 UTC
        result = _to_utc_iso("2026-11-25T12:00:00-05:00")
        assert result == "2026-11-25T17:00:00Z"

    def test_z_timestamp_unchanged(self):
        from integrations.weather_providers.nws import _to_utc_iso
        result = _to_utc_iso("2026-11-25T12:00:00Z")
        assert result == "2026-11-25T12:00:00Z"

    def test_missing_timestamp_does_not_skip_alert(self):
        """An official alert with no onset/effective/ends/expires is kept, times None."""
        p = self._make_provider()
        fixture = copy.deepcopy(_load_fixture("nws_alerts_miami.json"))
        props = fixture["features"][0]["properties"]
        for key in ("onset", "effective", "ends", "expires"):
            props[key] = None
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(25.77, -80.19)
        flood = [a for a in result.alerts if a.hazard == "inundacion"]
        assert len(flood) == 1, "official alert must not be dropped"
        assert flood[0].level == 3
        assert flood[0].starts_at is None
        assert flood[0].ends_at is None
        assert len(result.alerts) == 3

    def test_starts_at_prefers_onset_then_effective(self):
        from integrations.weather_providers.nws import parse_nws_response
        fixture = copy.deepcopy(_load_fixture("nws_alerts_miami.json"))
        props = fixture["features"][0]["properties"]
        props["onset"] = "2026-11-25T14:00:00Z"
        props["effective"] = "2026-11-25T12:00:00Z"
        assert parse_nws_response(fixture)[0].starts_at == "2026-11-25T14:00:00Z"
        props["onset"] = None
        assert parse_nws_response(fixture)[0].starts_at == "2026-11-25T12:00:00Z"

    def test_ends_at_prefers_ends_then_expires(self):
        from integrations.weather_providers.nws import parse_nws_response
        fixture = copy.deepcopy(_load_fixture("nws_alerts_miami.json"))
        props = fixture["features"][0]["properties"]
        props["ends"] = "2026-11-26T03:00:00Z"
        props["expires"] = "2026-11-26T05:00:00Z"
        assert parse_nws_response(fixture)[0].ends_at == "2026-11-26T03:00:00Z"
        props["ends"] = None
        assert parse_nws_response(fixture)[0].ends_at == "2026-11-26T05:00:00Z"

    def test_issued_at_is_sent_with_datetime_precision(self):
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(25.77, -80.19)
        for alert in result.alerts:
            assert alert.issued_at == "2026-11-25T16:45:00Z"  # sent, -05:00 -> UTC
            assert alert.issued_precision == "datetime"

    def test_missing_sent_gives_no_issued_precision(self):
        from integrations.weather_providers.nws import parse_nws_response
        fixture = copy.deepcopy(_load_fixture("nws_alerts_miami.json"))
        fixture["features"][0]["properties"]["sent"] = None
        alert = parse_nws_response(fixture)[0]
        assert alert.issued_at is None
        assert alert.issued_precision is None

    def test_scope_point_and_area_name(self):
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(25.77, -80.19)
        for alert in result.alerts:
            assert alert.scope == "point"
            assert alert.distance_km is None
        flood = [a for a in result.alerts if a.hazard == "inundacion"][0]
        assert flood.area_name == "Miami-Dade; Broward"

    def test_starts_at_is_never_empty_string(self):
        """No alert may have an empty string for starts_at."""
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(25.77, -80.19)
        for alert in result.alerts:
            assert alert.starts_at != "", f"starts_at is empty for {alert.hazard}"

    # --- Precise coordinates sent to API (issue 1) -------------------------

    def test_precise_coords_used_in_http_request(self):
        """The 'point' parameter must use the original lat/lon, not rounded ones."""
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(25.77, -80.19)
        call_kwargs = mock_get.call_args
        params = call_kwargs.kwargs.get("params") or call_kwargs[1].get("params", {})
        assert params.get("point") == "25.77,-80.19"

    # --- Error handling -----------------------------------------------------

    def test_ok_false_on_timeout(self):
        import httpx as _httpx
        p = self._make_provider()
        with patch("httpx.get", side_effect=_httpx.TimeoutException("timeout")):
            result = p.fetch_alerts(25.77, -80.19)
        assert result.ok is False
        assert result.alerts == []
        assert result.error is not None

    def test_ok_false_on_http_error(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({}, status_code=503)):
            result = p.fetch_alerts(25.77, -80.19)
        assert result.ok is False
        assert result.alerts == []

    # --- Cache behaviour ----------------------------------------------------

    def test_cache_hit_skips_http(self):
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(25.77, -80.19)
            p.fetch_alerts(25.77, -80.19)
        mock_get.assert_called_once()

    # --- Cache key (4 decimals) and refresh ---------------------------------

    def test_cache_key_uses_four_decimals(self):
        """Same 4-decimal point shares the cache; a different 4th decimal does not."""
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(25.77001, -80.19001)
            p.fetch_alerts(25.77002, -80.19002)   # rounds to the same 4-decimal key
            assert mock_get.call_count == 1
            p.fetch_alerts(25.7701, -80.1900)     # different key
            assert mock_get.call_count == 2

    def test_nearby_points_across_rounding_boundary_use_different_keys(self):
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(25.77004, -80.19)   # rounds to 25.7700
            p.fetch_alerts(25.77006, -80.19)   # rounds to 25.7701
        assert mock_get.call_count == 2

    def test_refresh_bypasses_cache(self):
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(25.77, -80.19)
            p.fetch_alerts(25.77, -80.19, refresh=True)
        assert mock_get.call_count == 2

    def test_failures_are_not_cached(self):
        import httpx as _httpx
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", side_effect=_httpx.TimeoutException("t")):
            assert p.fetch_alerts(25.77, -80.19).ok is False
        with patch("httpx.get", return_value=_mock_response(fixture)):
            assert p.fetch_alerts(25.77, -80.19).ok is True

    # --- Instruction / recommendation field ---------------------------------

    def test_instruction_becomes_official_recommendation(self):
        p = self._make_provider()
        fixture = _load_fixture("nws_alerts_miami.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(25.77, -80.19)
        flood = [a for a in result.alerts if a.hazard == "inundacion"][0]
        assert flood.official_recommendation is not None
        assert "Turn Around" in flood.official_recommendation


# ===========================================================================
# TestUSGSProvider
# ===========================================================================

class TestUSGSProvider:

    def _make_provider(self):
        from integrations.weather_providers.usgs import USGSProvider
        p = USGSProvider()
        p._cache._store.clear()
        return p

    # --- Coverage -----------------------------------------------------------

    def test_covers_any_country(self):
        p = self._make_provider()
        for code in ("PE", "US", "MX", "JP", "ZZ", ""):
            assert p.covers(code) is True

    # --- Success path -------------------------------------------------------

    def test_maps_magnitude_to_level(self):
        """Fixture: M5.2 → level 1, M6.8 → level 3."""
        p = self._make_provider()
        fixture = _load_fixture("usgs_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is True
        assert len(result.alerts) == 2
        levels = sorted(a.level for a in result.alerts)
        assert levels == [1, 3]

    def test_slug_is_always_sismo(self):
        p = self._make_provider()
        fixture = _load_fixture("usgs_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        for alert in result.alerts:
            assert alert.hazard == "sismo"

    def test_kind_is_official(self):
        p = self._make_provider()
        fixture = _load_fixture("usgs_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        for alert in result.alerts:
            assert alert.kind == "official"

    def test_id_has_usgs_prefix(self):
        p = self._make_provider()
        fixture = _load_fixture("usgs_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        for alert in result.alerts:
            assert alert.id.startswith("usgs-")

    def test_ok_true_with_correct_source(self):
        p = self._make_provider()
        fixture = _load_fixture("usgs_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is True
        assert result.source == "usgs"

    def test_starts_at_is_utc_iso8601(self):
        """Every USGS alert must have starts_at in UTC ISO 8601 format."""
        import re
        p = self._make_provider()
        fixture = _load_fixture("usgs_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        utc_pattern = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        for alert in result.alerts:
            assert utc_pattern.match(alert.starts_at), (
                f"starts_at not UTC ISO 8601: {alert.starts_at!r}"
            )

    # --- Precise coordinates sent to API (issue 1) -------------------------

    def test_precise_coords_used_in_http_request(self):
        """The HTTP request must use the original lat/lon, not rounded ones."""
        p = self._make_provider()
        fixture = _load_fixture("usgs_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(-16.409, -71.537)
        call_kwargs = mock_get.call_args
        params = call_kwargs.kwargs.get("params") or call_kwargs[1].get("params", {})
        assert params.get("latitude") == -16.409
        assert params.get("longitude") == -71.537

    # --- Error handling -----------------------------------------------------

    def test_ok_false_on_timeout(self):
        import httpx as _httpx
        p = self._make_provider()
        with patch("httpx.get", side_effect=_httpx.TimeoutException("timeout")):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is False
        assert result.alerts == []
        assert result.error is not None

    def test_ok_false_on_http_error(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({}, status_code=500)):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is False

    # --- Cache behaviour ----------------------------------------------------

    def test_cache_hit_skips_http(self):
        p = self._make_provider()
        fixture = _load_fixture("usgs_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(-16.409, -71.537)
            p.fetch_alerts(-16.409, -71.537)
        mock_get.assert_called_once()

    # --- Distance, scope, times ---------------------------------------------

    @staticmethod
    def _quake(lat: float, lon: float, mag: float = 5.0, ident: str = "x1", time_ms: int = 1732492800000) -> dict:
        return {
            "type": "Feature",
            "id": ident,
            "properties": {"mag": mag, "place": "Somewhere", "time": time_ms},
            "geometry": {"type": "Point", "coordinates": [lon, lat, 10.0]},
        }

    @staticmethod
    def _deg_for_km(km: float) -> float:
        import math
        from integrations.weather_providers.geo import EARTH_RADIUS_KM
        return math.degrees(km / EARTH_RADIUS_KM)

    def test_distance_scope_and_times(self):
        from integrations.weather_providers.geo import haversine_km
        p = self._make_provider()
        fixture = _load_fixture("usgs_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        by_id = {a.id: a for a in result.alerts}
        near = by_id["usgs-us7000abc1"]
        assert near.scope == "regional"
        assert near.ends_at is None
        assert near.starts_at == "2024-11-25T00:00:00Z"   # event time, not query time
        assert near.issued_at is None
        expected = haversine_km(-16.409, -71.537, -16.57, -71.32)
        assert near.distance_km == pytest.approx(expected, abs=0.06)
        far = by_id["usgs-us7000abc2"]
        assert far.distance_km == pytest.approx(
            haversine_km(-16.409, -71.537, -16.78, -73.12), abs=0.06)

    def test_fetch_uses_340_km_radius(self):
        p = self._make_provider()
        fixture = _load_fixture("usgs_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(-16.409, -71.537)
        params = mock_get.call_args.kwargs["params"]
        assert params["maxradiuskm"] == 340

    def test_radius_boundary_just_inside_and_outside_300_km(self):
        from integrations.weather_providers.usgs import parse_usgs_response
        inside = self._quake(self._deg_for_km(299.9), 0.0, ident="in")
        outside = self._quake(self._deg_for_km(300.1), 0.0, ident="out")
        alerts = parse_usgs_response({"features": [inside, outside]}, 0.0, 0.0)
        assert [a.id for a in alerts] == ["usgs-in"]
        assert alerts[0].distance_km == pytest.approx(299.9, abs=0.1)

    def test_server_radius_340_is_filtered_to_300_at_serve_time(self):
        """The upstream query returns events up to 340 km; those beyond 300 km are dropped."""
        p = self._make_provider()
        data = {"features": [
            self._quake(self._deg_for_km(320.0), 0.0, ident="far"),
            self._quake(self._deg_for_km(100.0), 0.0, ident="near"),
        ]}
        with patch("httpx.get", return_value=_mock_response(data)):
            result = p.fetch_alerts(0.0, 0.0)
        assert result.ok is True
        assert [a.id for a in result.alerts] == ["usgs-near"]

    def test_event_without_position_is_kept_with_unknown_distance(self):
        from integrations.weather_providers.usgs import parse_usgs_response
        feature = self._quake(0.0, 0.0)
        feature["geometry"] = None
        alerts = parse_usgs_response({"features": [feature]}, 0.0, 0.0)
        assert len(alerts) == 1
        assert alerts[0].distance_km is None

    def test_malformed_features_returns_error(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({"features": {}})):
            result = p.fetch_alerts(0.0, 0.0)
        assert result.ok is False
        assert result.alerts == []

    # --- Cell cache (0.25 degrees) and refresh ------------------------------

    def test_same_cell_shares_cache_but_distance_is_per_request(self):
        p = self._make_provider()
        data = {"features": [self._quake(0.10, 0.0, ident="q")]}
        with patch("httpx.get", return_value=_mock_response(data)) as mock_get:
            a = p.fetch_alerts(0.01, 0.01)
            b = p.fetch_alerts(0.20, 0.20)   # same 0.25 cell as above
        assert mock_get.call_count == 1
        assert a.alerts[0].distance_km != b.alerts[0].distance_km

    def test_points_across_cell_boundary_use_different_cache_entries(self):
        p = self._make_provider()
        data = {"features": []}
        with patch("httpx.get", return_value=_mock_response(data)) as mock_get:
            p.fetch_alerts(0.2499, 10.0)
            p.fetch_alerts(0.2501, 10.0)
        assert mock_get.call_count == 2

    def test_refresh_bypasses_cache(self):
        p = self._make_provider()
        data = {"features": []}
        with patch("httpx.get", return_value=_mock_response(data)) as mock_get:
            p.fetch_alerts(0.1, 0.1)
            p.fetch_alerts(0.1, 0.1, refresh=True)
        assert mock_get.call_count == 2

    def test_failures_are_not_cached(self):
        import httpx as _httpx
        p = self._make_provider()
        with patch("httpx.get", side_effect=_httpx.TimeoutException("t")):
            assert p.fetch_alerts(0.1, 0.1).ok is False
        with patch("httpx.get", return_value=_mock_response({"features": []})) as mock_get:
            assert p.fetch_alerts(0.1, 0.1).ok is True
        assert mock_get.call_count == 1

    # --- Hypothesis property tests ------------------------------------------

    @settings(max_examples=100)
    @given(
        lat=st.floats(min_value=-80, max_value=80, allow_nan=False),
        lon=st.floats(min_value=-170, max_value=170, allow_nan=False),
        dlat=st.floats(min_value=-6, max_value=6, allow_nan=False),
        dlon=st.floats(min_value=-6, max_value=6, allow_nan=False),
    )
    def test_property_every_kept_alert_is_within_300_km(self, lat, lon, dlat, dlon):
        from integrations.weather_providers.usgs import parse_usgs_response
        feature = self._quake(lat + dlat, lon + dlon)
        for alert in parse_usgs_response({"features": [feature]}, lat, lon):
            assert alert.distance_km is not None
            assert alert.distance_km <= 300.05
            assert alert.ends_at is None

    class TestUSGSNormalizer:

        @settings(max_examples=300)
        @given(mag=st.floats(min_value=4.5, max_value=10.0, allow_nan=False))
        def test_level_in_range(self, mag):
            from integrations.weather_providers.usgs import magnitude_to_level
            from services.risk_scale import cap_estimated, MIN_LEVEL, MAX_ESTIMATED_LEVEL

            raw = magnitude_to_level(mag)
            capped = cap_estimated(raw)
            assert MIN_LEVEL <= capped <= MAX_ESTIMATED_LEVEL
            assert type(capped) is int

        @settings(max_examples=100)
        @given(mag=st.floats(min_value=7.5, max_value=10.0, allow_nan=False))
        def test_large_quake_capped_at_three(self, mag):
            from integrations.weather_providers.usgs import magnitude_to_level
            from services.risk_scale import cap_estimated, MAX_ESTIMATED_LEVEL

            capped = cap_estimated(magnitude_to_level(mag))
            assert capped == MAX_ESTIMATED_LEVEL

        @settings(max_examples=100)
        @given(mag=st.floats(min_value=4.5, max_value=5.4, allow_nan=False))
        def test_minor_quake_maps_to_level_one(self, mag):
            from integrations.weather_providers.usgs import magnitude_to_level

            assert magnitude_to_level(mag) == 1
