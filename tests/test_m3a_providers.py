# tests/test_m3a_providers.py
"""M3a provider tests: Open-Meteo, NWS, and USGS.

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


# ---------------------------------------------------------------------------
# Minimal safe Open-Meteo payload (all values below every threshold)
# ---------------------------------------------------------------------------

_SAFE_HOURLY: dict = {
    "time": [f"2026-11-25T{h:02d}:00" for h in range(24)],
    "precipitation": [0.0] * 24,
    "weather_code": [1] * 24,
    "wind_gusts_10m": [10.0] * 24,
    "temperature_2m": [22.0] * 24,
    "uv_index": [3.0] * 24,
    "snowfall": [0.0] * 24,
    "visibility": [30000.0] * 24,
}
_SAFE_OPEN_METEO: dict = {
    "latitude": -16.4, "longitude": -71.55,
    "hourly_units": {}, "hourly": _SAFE_HOURLY,
}

# WMO codes that must NOT be classified as thunderstorm or hail:
# 61 = slight rain, 63 = moderate rain — both are higher numbers than 95
# but are not storm codes.
_MIXED_WMO_HOURLY: dict = {
    **_SAFE_HOURLY,
    "weather_code": [
        61, 61, 63, 63, 61, 61,   # rain codes — no storm/hail
        1, 1, 1, 1, 1, 1,
        1, 1, 1, 1, 1, 1,
        1, 1, 1, 1, 1, 1,
    ],
}
_MIXED_WMO_OPEN_METEO: dict = {
    "latitude": -16.4, "longitude": -71.55,
    "hourly_units": {}, "hourly": _MIXED_WMO_HOURLY,
}


# ===========================================================================
# TestOpenMeteoProvider
# ===========================================================================

class TestOpenMeteoProvider:

    def _make_provider(self):
        """Return a fresh provider with an empty cache."""
        from integrations.weather_providers.open_meteo import OpenMeteoProvider
        p = OpenMeteoProvider()
        p._cache._store.clear()
        return p

    # --- Coverage -----------------------------------------------------------

    def test_covers_any_country(self):
        p = self._make_provider()
        for code in ("PE", "US", "MX", "DE", "ZZ", ""):
            assert p.covers(code) is True

    # --- Basic success path -------------------------------------------------

    def test_returns_ok_true_on_success(self):
        p = self._make_provider()
        fixture = _load_fixture("open_meteo_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is True
        assert result.error is None
        assert isinstance(result.alerts, list)

    # --- Specific hazards from fixture --------------------------------------

    def test_lluvia_intensa_level_from_precipitation(self):
        """Fixture has max precipitation 20.1 mm/h → level 2 (≥15, <30)."""
        p = self._make_provider()
        fixture = _load_fixture("open_meteo_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        lluvia = [a for a in result.alerts if a.hazard == "lluvia_intensa"]
        assert lluvia, "Expected a lluvia_intensa alert"
        assert lluvia[0].level == 2
        assert lluvia[0].kind == "estimated"
        assert lluvia[0].source == "open_meteo"

    def test_radiacion_uv_detected(self):
        """Fixture has max UV index 11.2 → level 3 (≥11)."""
        p = self._make_provider()
        fixture = _load_fixture("open_meteo_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        uv = [a for a in result.alerts if a.hazard == "radiacion_uv"]
        assert uv, "Expected a radiacion_uv alert"
        assert uv[0].level == 3

    def test_ola_calor_detected(self):
        """Fixture has max temp 40.1 °C → level 2 (≥39, <42)."""
        p = self._make_provider()
        fixture = _load_fixture("open_meteo_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        heat = [a for a in result.alerts if a.hazard == "ola_calor"]
        assert heat, "Expected an ola_calor alert"
        assert heat[0].level == 2

    def test_viento_fuerte_detected(self):
        """Fixture has max gust 60.1 km/h → level 1 (≥50, <70)."""
        p = self._make_provider()
        fixture = _load_fixture("open_meteo_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        wind = [a for a in result.alerts if a.hazard == "viento_fuerte"]
        assert wind, "Expected a viento_fuerte alert"
        assert wind[0].level == 1

    def test_no_alerts_when_all_values_below_thresholds(self):
        """Safe fixture → ok=True, empty alerts list."""
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response(_SAFE_OPEN_METEO)):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is True
        assert result.error is None
        assert result.alerts == []

    # --- WMO code correctness (issue 4) ------------------------------------

    def test_mixed_wmo_codes_no_storm_or_hail(self):
        """Codes 61 and 63 (rain) are numerically > 95 in some sequences but
        must NOT produce thunderstorm or hail alerts."""
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response(_MIXED_WMO_OPEN_METEO)):
            result = p.fetch_alerts(-16.409, -71.537)
        slugs = {a.hazard for a in result.alerts}
        assert "tormenta_electrica" not in slugs
        assert "granizo" not in slugs

    def test_wmo_code_95_produces_storm_level_1(self):
        """Single code 95 → tormenta_electrica level 1."""
        p = self._make_provider()
        payload = copy.deepcopy(_SAFE_OPEN_METEO)
        payload["hourly"]["weather_code"] = [95] + [1] * 23
        with patch("httpx.get", return_value=_mock_response(payload)):
            result = p.fetch_alerts(-16.409, -71.537)
        storm = [a for a in result.alerts if a.hazard == "tormenta_electrica"]
        assert storm, "Expected a tormenta_electrica alert"
        assert storm[0].level == 1

    def test_wmo_code_99_produces_storm_level_3(self):
        """Single code 99 → tormenta_electrica level 3."""
        p = self._make_provider()
        payload = copy.deepcopy(_SAFE_OPEN_METEO)
        payload["hourly"]["weather_code"] = [99] + [1] * 23
        with patch("httpx.get", return_value=_mock_response(payload)):
            result = p.fetch_alerts(-16.409, -71.537)
        storm = [a for a in result.alerts if a.hazard == "tormenta_electrica"]
        assert storm, "Expected a tormenta_electrica alert"
        assert storm[0].level == 3

    def test_wmo_code_99_alongside_63_still_produces_storm(self):
        """Code 99 mixed with higher non-storm codes must still fire at level 3."""
        p = self._make_provider()
        payload = copy.deepcopy(_SAFE_OPEN_METEO)
        # 63 > 99 numerically but is not a storm code; 99 must still win
        payload["hourly"]["weather_code"] = [63, 63, 99] + [1] * 21
        with patch("httpx.get", return_value=_mock_response(payload)):
            result = p.fetch_alerts(-16.409, -71.537)
        storm = [a for a in result.alerts if a.hazard == "tormenta_electrica"]
        assert storm, "Expected a tormenta_electrica alert"
        assert storm[0].level == 3

    # --- Response validation (issue 3) -------------------------------------

    def test_ok_false_when_hourly_missing(self):
        """Response without 'hourly' key → ok=False."""
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({"latitude": -16.4})):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is False
        assert result.alerts == []
        assert result.error is not None

    def test_ok_false_when_required_variable_missing(self):
        """Response with 'hourly' but missing 'uv_index' → ok=False."""
        p = self._make_provider()
        incomplete = copy.deepcopy(_SAFE_OPEN_METEO)
        del incomplete["hourly"]["uv_index"]
        with patch("httpx.get", return_value=_mock_response(incomplete)):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is False
        assert "uv_index" in (result.error or "")

    def test_valid_response_with_no_hazards_returns_ok_true(self):
        """A structurally valid response below all thresholds must return ok=True."""
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response(_SAFE_OPEN_METEO)):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is True
        assert result.alerts == []

    # --- Precise coordinates sent to API (issue 1) -------------------------

    def test_precise_coords_used_in_http_request(self):
        """The HTTP request must use the original lat/lon, not rounded ones."""
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response(_SAFE_OPEN_METEO)) as mock_get:
            p.fetch_alerts(-16.409, -71.537)
        call_kwargs = mock_get.call_args
        params = call_kwargs[1].get("params") or call_kwargs[0][1] if call_kwargs[0] else {}
        # params may be passed as keyword argument
        if not params and call_kwargs.kwargs:
            params = call_kwargs.kwargs.get("params", {})
        assert params.get("latitude") == -16.409
        assert params.get("longitude") == -71.537

    # --- Error handling -----------------------------------------------------

    def test_ok_false_on_network_error(self):
        import httpx as _httpx
        p = self._make_provider()
        with patch("httpx.get", side_effect=_httpx.TimeoutException("timed out")):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is False
        assert result.alerts == []
        assert result.error is not None

    def test_ok_false_on_http_error(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({}, status_code=500)):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is False
        assert result.alerts == []

    # --- Cache behaviour ----------------------------------------------------

    def test_cache_hit_skips_http(self):
        """Second call with same coordinates must not invoke httpx.get."""
        p = self._make_provider()
        fixture = _load_fixture("open_meteo_arequipa.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(-16.409, -71.537)
            p.fetch_alerts(-16.409, -71.537)
        mock_get.assert_called_once()

    def test_nearby_coords_share_cache_bucket(self):
        """Coordinates that round to the same bucket must reuse the cache."""
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response(_SAFE_OPEN_METEO)) as mock_get:
            p.fetch_alerts(-16.40, -71.55)   # already on grid
            p.fetch_alerts(-16.41, -71.56)   # rounds to same bucket
        mock_get.assert_called_once()

    # --- Hypothesis property tests ------------------------------------------

    class TestOpenMeteoNormalizer:

        @settings(max_examples=200)
        @given(
            precip=st.floats(min_value=0.0, max_value=200.0, allow_nan=False),
            wind=st.floats(min_value=0.0, max_value=300.0, allow_nan=False),
            uv=st.floats(min_value=0.0, max_value=20.0, allow_nan=False),
            snow=st.floats(min_value=0.0, max_value=50.0, allow_nan=False),
            temp=st.floats(min_value=-30.0, max_value=55.0, allow_nan=False),
            visibility=st.floats(min_value=0.0, max_value=50000.0, allow_nan=False),
        )
        def test_all_levels_in_range(
            self, precip, wind, uv, snow, temp, visibility
        ):
            from integrations.weather_providers.open_meteo import (
                _precip_level, _wind_level, _uv_level,
                _snow_level, _frost_level, _heat_level, _fog_level,
            )
            from services.risk_scale import cap_estimated, MIN_LEVEL, MAX_ESTIMATED_LEVEL

            for fn, val in [
                (_precip_level, precip),
                (_wind_level, wind),
                (_uv_level, uv),
                (_snow_level, snow),
                (_frost_level, temp),
                (_heat_level, temp),
                (_fog_level, visibility),
            ]:
                raw = fn(val)
                capped = cap_estimated(raw)
                assert MIN_LEVEL <= capped <= MAX_ESTIMATED_LEVEL
                assert type(capped) is int

        @settings(max_examples=200)
        @given(alerts=st.just(None))
        def test_slugs_are_valid(self, alerts):
            from integrations.weather_providers.open_meteo import parse_open_meteo_response
            fixture = _load_fixture("open_meteo_arequipa.json")
            result_alerts = parse_open_meteo_response(fixture, -16.409, -71.537)
            for alert in result_alerts:
                assert alert.hazard in VALID_HAZARD_SLUGS
                assert 0 <= alert.level <= 3
                assert alert.kind == "estimated"


# ===========================================================================
# TestNWSProvider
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

    def test_missing_timestamp_skips_alert(self):
        """An alert with no onset and no effective must be skipped."""
        p = self._make_provider()
        fixture = copy.deepcopy(_load_fixture("nws_alerts_miami.json"))
        # Remove timestamps from the first feature
        fixture["features"][0]["properties"]["onset"] = None
        fixture["features"][0]["properties"]["effective"] = None
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(25.77, -80.19)
        # First alert (Flood Warning) must be absent; others remain
        flood = [a for a in result.alerts if a.hazard == "inundacion"]
        assert not flood, "Alert with missing timestamp should have been skipped"
        assert len(result.alerts) == 2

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

    # --- Hypothesis property tests ------------------------------------------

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
