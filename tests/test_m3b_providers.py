# tests/test_m3b_providers.py
"""M3b provider tests: SENAMHI, SMN, and GDACS.

All tests use saved fixtures; no live HTTP calls are made.
``unittest.mock.patch`` intercepts ``httpx.get`` and returns a fake response
built from the fixture JSON.
"""
from __future__ import annotations

import json
import os
from unittest.mock import MagicMock, call, patch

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


def _load_fixture(name: str) -> dict | list:
    path = os.path.join(FIXTURES_DIR, name)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _mock_response(data: dict | list, status_code: int = 200) -> MagicMock:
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
# TestSENAMHIProvider
# ===========================================================================

class TestSENAMHIProvider:

    def _make_provider(self):
        from integrations.weather_providers.senamhi import SENAMHIProvider
        p = SENAMHIProvider()
        p._cache._store.clear()
        return p

    # --- Coverage -----------------------------------------------------------

    def test_covers_only_peru(self):
        p = self._make_provider()
        assert p.covers("PE") is True

    def test_does_not_cover_us(self):
        p = self._make_provider()
        assert p.covers("US") is False

    def test_does_not_cover_mx(self):
        p = self._make_provider()
        assert p.covers("MX") is False

    # --- Layer 2: huayco ----------------------------------------------------

    def test_layer2_huayco_level_from_nivel(self):
        """Layer 2 fixture has NIVEL=Nivel 3 → slug huayco, level 3, kind official."""
        p = self._make_provider()
        layer2 = _load_fixture("senamhi_layer2_arequipa.json")
        empty = _load_fixture("senamhi_empty.json")
        with patch("httpx.get") as mock_get:
            mock_get.side_effect = [
                _mock_response(layer2),   # layer 2
                _mock_response(empty),    # layer 3
                _mock_response(empty),    # layer 4
                _mock_response(empty),    # layer 5
            ]
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is True
        huayco = [a for a in result.alerts if a.hazard == "huayco"]
        assert huayco, "Expected a huayco alert"
        assert huayco[0].level == 3
        assert huayco[0].kind == "official"
        assert huayco[0].source == "senamhi"

    # --- Layer 4: inundacion ------------------------------------------------

    def test_layer4_inundacion_level_from_color_text(self):
        """Layer 4 fixture has COLOR_TEXT=NARANJA → slug inundacion, level 3."""
        p = self._make_provider()
        empty = _load_fixture("senamhi_empty.json")
        layer4 = _load_fixture("senamhi_layer4_arequipa.json")
        with patch("httpx.get") as mock_get:
            mock_get.side_effect = [
                _mock_response(empty),    # layer 2
                _mock_response(empty),    # layer 3
                _mock_response(layer4),   # layer 4
                _mock_response(empty),    # layer 5
            ]
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is True
        inundacion = [a for a in result.alerts if a.hazard == "inundacion"]
        assert inundacion, "Expected an inundacion alert"
        assert inundacion[0].level == 3
        assert inundacion[0].kind == "official"

    # --- Layer 5: lluvia_intensa --------------------------------------------

    def test_layer5_lluvia_intensa_level_from_nivel(self):
        """Layer 5 fixture has NIVEL=Nivel 2 → slug lluvia_intensa, level 2."""
        p = self._make_provider()
        empty = _load_fixture("senamhi_empty.json")
        layer5 = _load_fixture("senamhi_layer5_arequipa.json")
        with patch("httpx.get") as mock_get:
            mock_get.side_effect = [
                _mock_response(empty),    # layer 2
                _mock_response(empty),    # layer 3
                _mock_response(empty),    # layer 4
                _mock_response(layer5),   # layer 5
            ]
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is True
        lluvia = [a for a in result.alerts if a.hazard == "lluvia_intensa"]
        assert lluvia, "Expected a lluvia_intensa alert"
        assert lluvia[0].level == 2

    # --- RECOMENDAC → official_recommendation --------------------------------

    def test_recomendac_becomes_official_recommendation(self):
        """Layer 2 fixture RECOMENDAC field must be stored as official_recommendation."""
        p = self._make_provider()
        layer2 = _load_fixture("senamhi_layer2_arequipa.json")
        empty = _load_fixture("senamhi_empty.json")
        with patch("httpx.get") as mock_get:
            mock_get.side_effect = [
                _mock_response(layer2),
                _mock_response(empty),
                _mock_response(empty),
                _mock_response(empty),
            ]
            result = p.fetch_alerts(-16.409, -71.537)
        huayco = [a for a in result.alerts if a.hazard == "huayco"][0]
        assert huayco.official_recommendation is not None
        assert "SENAMHI" in huayco.official_recommendation

    # --- Empty features → ok=True, no alerts --------------------------------

    def test_empty_features_returns_ok_true_no_alerts(self):
        """All layers returning empty features → ok=True, alerts=[]."""
        p = self._make_provider()
        empty = _load_fixture("senamhi_empty.json")
        with patch("httpx.get") as mock_get:
            mock_get.side_effect = [
                _mock_response(empty),
                _mock_response(empty),
                _mock_response(empty),
                _mock_response(empty),
            ]
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is True
        assert result.alerts == []
        assert result.error is None

    # --- Malformed response handling (issue 1) ------------------------------

    def test_ok_false_when_layer_returns_list_instead_of_dict(self):
        """ArcGIS returns a list instead of a dict → ok=False for that layer."""
        p = self._make_provider()
        empty = _load_fixture("senamhi_empty.json")
        with patch("httpx.get") as mock_get:
            mock_get.side_effect = [
                _mock_response([]),        # layer 2: list, not dict → error
                _mock_response(empty),
                _mock_response(empty),
                _mock_response(empty),
            ]
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is False
        assert result.error is not None
        assert "layer2" in result.error

    def test_ok_false_when_arcgis_returns_error_object(self):
        """ArcGIS error response (dict with 'error' key) → ok=False."""
        p = self._make_provider()
        empty = _load_fixture("senamhi_empty.json")
        arcgis_error = {"error": {"code": 400, "message": "Invalid parameters"}}
        with patch("httpx.get") as mock_get:
            mock_get.side_effect = [
                _mock_response(arcgis_error),  # layer 2 fails
                _mock_response(empty),
                _mock_response(empty),
                _mock_response(empty),
            ]
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is False
        assert "layer2" in result.error

    def test_ok_false_when_arcgis_response_is_missing_features(self):
        p = self._make_provider()
        empty = _load_fixture("senamhi_empty.json")
        with patch("httpx.get") as mock_get:
            mock_get.side_effect = [
                _mock_response({}),
                _mock_response(empty),
                _mock_response(empty),
                _mock_response(empty),
            ]
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is False
        assert result.alerts == []
        assert "layer2" in result.error

    def test_ok_false_when_arcgis_features_is_not_a_list(self):
        p = self._make_provider()
        empty = _load_fixture("senamhi_empty.json")
        with patch("httpx.get") as mock_get:
            mock_get.side_effect = [
                _mock_response({"features": {}}),
                _mock_response(empty),
                _mock_response(empty),
                _mock_response(empty),
            ]
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is False
        assert "layer2" in result.error

    def test_generated_senamhi_fallback_title_is_english(self):
        from integrations.weather_providers.senamhi import _parse_layer
        alerts = _parse_layer(2, {"features": [{"attributes": {"NIVEL": "Nivel 2"}}]})
        assert alerts[0].title == "Ravine activation alert"

    def test_partial_layer_failure_keeps_successful_alerts(self):
        """Layer 2 timeout + layer 5 success → ok=False but layer 5 alerts kept."""
        import httpx as _httpx
        p = self._make_provider()
        empty = _load_fixture("senamhi_empty.json")
        layer5 = _load_fixture("senamhi_layer5_arequipa.json")
        with patch("httpx.get") as mock_get:
            mock_get.side_effect = [
                _httpx.TimeoutException("layer2 timeout"),
                _mock_response(empty),
                _mock_response(empty),
                _mock_response(layer5),
            ]
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is False
        lluvia = [a for a in result.alerts if a.hazard == "lluvia_intensa"]
        assert lluvia, "Layer 5 alerts must be kept even when layer 2 fails"

    # --- Error handling -----------------------------------------------------

    def test_ok_false_on_timeout(self):
        import httpx as _httpx
        p = self._make_provider()
        with patch("httpx.get", side_effect=_httpx.TimeoutException("timed out")):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is False
        assert result.error is not None

    def test_ok_false_on_http_error(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({}, status_code=503)):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is False
        assert result.alerts == []

    # --- Cache behaviour ----------------------------------------------------

    def test_cache_hit_skips_http(self):
        """Second call with same coordinates must not invoke httpx.get."""
        p = self._make_provider()
        empty = _load_fixture("senamhi_empty.json")
        with patch("httpx.get") as mock_get:
            mock_get.side_effect = [
                _mock_response(empty),
                _mock_response(empty),
                _mock_response(empty),
                _mock_response(empty),
            ]
            p.fetch_alerts(-16.409, -71.537)
            # Second call — should be served from cache
            mock_get.side_effect = None
            mock_get.return_value = None
            result2 = p.fetch_alerts(-16.409, -71.537)
        # 4 calls for the first fetch, 0 for the second
        assert mock_get.call_count == 4
        assert result2.ok is True

    # --- Precise coords in HTTP request ------------------------------------

    def test_precise_coords_used_in_http_request(self):
        """The geometry parameter must use precise lon,lat (not rounded values)."""
        p = self._make_provider()
        empty = _load_fixture("senamhi_empty.json")
        with patch("httpx.get") as mock_get:
            mock_get.side_effect = [
                _mock_response(empty),
                _mock_response(empty),
                _mock_response(empty),
                _mock_response(empty),
            ]
            p.fetch_alerts(-16.409, -71.537)
        # Check the first call's params
        first_call = mock_get.call_args_list[0]
        params = first_call.kwargs.get("params") or first_call[1].get("params", {})
        geometry = params.get("geometry", "")
        # Must be "lon,lat" order: -71.537,-16.409
        assert geometry == "-71.537,-16.409"

    # --- area_name construction --------------------------------------------

    def test_area_name_built_from_dep_prov_dist(self):
        """Layer 2 → area_name must be 'AREQUIPA / AREQUIPA / CAYMA'."""
        p = self._make_provider()
        layer2 = _load_fixture("senamhi_layer2_arequipa.json")
        empty = _load_fixture("senamhi_empty.json")
        with patch("httpx.get") as mock_get:
            mock_get.side_effect = [
                _mock_response(layer2),
                _mock_response(empty),
                _mock_response(empty),
                _mock_response(empty),
            ]
            result = p.fetch_alerts(-16.409, -71.537)
        huayco = [a for a in result.alerts if a.hazard == "huayco"][0]
        assert huayco.area_name == "AREQUIPA / AREQUIPA / CAYMA"

    # --- Hypothesis property tests ------------------------------------------

    class TestSENAMHINormalizer:

        @settings(max_examples=200)
        @given(nivel=st.sampled_from(
            ["Nivel 1", "Nivel 2", "Nivel 3", "Nivel 4",
             "nivel 1", "NIVEL 2", "  Nivel 3  ",
             "unknown", "", "foo", "5", None]
        ))
        def test_senamhi_level_always_in_range(self, nivel):
            from services.risk_scale import senamhi_level, MIN_LEVEL, MAX_LEVEL
            level = senamhi_level(nivel)
            assert MIN_LEVEL <= level <= MAX_LEVEL
            assert type(level) is int

        @settings(max_examples=200)
        @given(color=st.sampled_from(
            ["AMARILLO", "NARANJA", "ROJO",
             "amarillo", "naranja", "rojo",
             "unknown", "", None, "verde", "1"]
        ))
        def test_senamhi_river_level_always_in_range(self, color):
            from services.risk_scale import senamhi_river_level, MIN_LEVEL, MAX_LEVEL
            level = senamhi_river_level(color)
            assert MIN_LEVEL <= level <= MAX_LEVEL
            assert type(level) is int

        @settings(max_examples=200)
        @given(rango=st.sampled_from(
            ["BAJO", "MODERADO", "ALTO", "MUY ALTO",
             "bajo", "moderado", "alto", "muy alto",
             "unknown", "", None, "extremo"]
        ))
        def test_fwi_level_always_in_range(self, rango):
            from integrations.weather_providers.senamhi import fwi_level
            from services.risk_scale import cap_estimated, MIN_LEVEL, MAX_ESTIMATED_LEVEL
            raw = fwi_level(rango)
            level = cap_estimated(raw)
            assert MIN_LEVEL <= level <= MAX_ESTIMATED_LEVEL
            assert type(level) is int


# ===========================================================================
# TestSMNProvider
# ===========================================================================

class TestSMNProvider:

    def _make_provider(self):
        from integrations.weather_providers.smn import SMNProvider
        p = SMNProvider()
        p._cache._store.clear()
        p._national_cache._store.clear()
        return p

    # --- Coverage -----------------------------------------------------------

    def test_covers_only_mexico(self):
        p = self._make_provider()
        assert p.covers("MX") is True

    def test_does_not_cover_pe(self):
        p = self._make_provider()
        assert p.covers("PE") is False

    def test_does_not_cover_us(self):
        p = self._make_provider()
        assert p.covers("US") is False

    # --- Hazard detection from fixture -------------------------------------

    def test_lluvia_intensa_detected(self):
        """Coords near Guadalajara + prec=28.0 mm/day → lluvia_intensa level 2 (≥25)."""
        p = self._make_provider()
        fixture = _load_fixture("smn_national.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            # 20.67, -103.35 is Guadalajara — exact match
            result = p.fetch_alerts(20.67, -103.35)
        assert result.ok is True
        lluvia = [a for a in result.alerts if a.hazard == "lluvia_intensa"]
        assert lluvia, "Expected a lluvia_intensa alert"
        assert lluvia[0].level == 2
        assert lluvia[0].title.startswith("Heavy rain")
        assert "forecast" in lluvia[0].description

    def test_ok_false_when_smn_returns_empty_list(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response([])):
            result = p.fetch_alerts(20.67, -103.35)
        assert result.ok is False
        assert result.alerts == []
        assert result.error is not None

    def test_ok_false_when_nearest_municipality_measurement_is_missing(self):
        p = self._make_provider()
        fixture = _load_fixture("smn_national.json")
        fixture[0].pop("prec")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(20.67, -103.35)
        assert result.ok is False
        assert result.alerts == []
        assert "prec" in result.error

    def test_no_alerts_when_below_thresholds(self):
        """Coords near CDMX: prec=2.0, tmax=24.0, tmin=15.0, velvien=20.0 → no alerts."""
        p = self._make_provider()
        fixture = _load_fixture("smn_national.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(19.43, -99.13)
        assert result.ok is True
        assert result.alerts == []

    def test_kind_is_estimated(self):
        """SMN alerts must have kind='estimated'."""
        p = self._make_provider()
        fixture = _load_fixture("smn_national.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(20.67, -103.35)
        for alert in result.alerts:
            assert alert.kind == "estimated"

    def test_source_is_smn(self):
        p = self._make_provider()
        fixture = _load_fixture("smn_national.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(20.67, -103.35)
        assert result.source == "smn"
        for alert in result.alerts:
            assert alert.source == "smn"

    # --- Malformed response handling (issue 1) ------------------------------

    def test_ok_false_when_smn_returns_dict_instead_of_list(self):
        """SMN response must be a list; a dict → ok=False."""
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({"error": "bad"})):
            result = p.fetch_alerts(20.67, -103.35)
        assert result.ok is False
        assert result.error is not None

    def test_ok_false_on_timeout(self):
        import httpx as _httpx
        p = self._make_provider()
        with patch("httpx.get", side_effect=_httpx.TimeoutException("timeout")):
            result = p.fetch_alerts(20.67, -103.35)
        assert result.ok is False
        assert result.alerts == []
        assert result.error is not None

    def test_ok_false_on_http_error(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({}, status_code=500)):
            result = p.fetch_alerts(20.67, -103.35)
        assert result.ok is False
        assert result.alerts == []

    # --- National cache behaviour -------------------------------------------

    def test_national_cache_used_on_second_call(self):
        """The second call to a different point must not re-download national data."""
        p = self._make_provider()
        fixture = _load_fixture("smn_national.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(20.67, -103.35)
            # Different point (new per-point cache miss) but same national data
            p.fetch_alerts(19.43, -99.13)
        # National data is downloaded once; per-point calls both use it.
        # httpx.get should only be called once total (national download).
        assert mock_get.call_count == 1

    # --- Hypothesis property tests ------------------------------------------

    class TestSMNNormalizer:

        @settings(max_examples=200)
        @given(prec=st.floats(min_value=0.0, max_value=200.0, allow_nan=False))
        def test_rain_level_in_range(self, prec):
            from integrations.weather_providers.smn import _rain_level
            from services.risk_scale import cap_estimated, MIN_LEVEL, MAX_ESTIMATED_LEVEL
            level = cap_estimated(_rain_level(prec))
            assert MIN_LEVEL <= level <= MAX_ESTIMATED_LEVEL
            assert type(level) is int

        @settings(max_examples=200)
        @given(vel=st.floats(min_value=0.0, max_value=300.0, allow_nan=False))
        def test_wind_level_in_range(self, vel):
            from integrations.weather_providers.smn import _wind_level
            from services.risk_scale import cap_estimated, MIN_LEVEL, MAX_ESTIMATED_LEVEL
            level = cap_estimated(_wind_level(vel))
            assert MIN_LEVEL <= level <= MAX_ESTIMATED_LEVEL

        @settings(max_examples=200)
        @given(tmax=st.floats(min_value=20.0, max_value=55.0, allow_nan=False))
        def test_heat_level_in_range(self, tmax):
            from integrations.weather_providers.smn import _heat_level
            from services.risk_scale import cap_estimated, MIN_LEVEL, MAX_ESTIMATED_LEVEL
            level = cap_estimated(_heat_level(tmax))
            assert MIN_LEVEL <= level <= MAX_ESTIMATED_LEVEL

        @settings(max_examples=200)
        @given(tmin=st.floats(min_value=-30.0, max_value=10.0, allow_nan=False))
        def test_frost_level_in_range(self, tmin):
            from integrations.weather_providers.smn import _frost_level
            from services.risk_scale import cap_estimated, MIN_LEVEL, MAX_ESTIMATED_LEVEL
            level = cap_estimated(_frost_level(tmin))
            assert MIN_LEVEL <= level <= MAX_ESTIMATED_LEVEL

        @settings(max_examples=100)
        @given(prec=st.just(28.0))
        def test_lluvia_level2_at_28mm(self, prec):
            from integrations.weather_providers.smn import _rain_level
            assert _rain_level(prec) == 2


# ===========================================================================
# TestGDACSProvider
# ===========================================================================

class TestGDACSProvider:

    def _make_provider(self):
        from integrations.weather_providers.gdacs import GDACSProvider
        p = GDACSProvider()
        p._cache._store.clear()
        return p

    # --- Coverage -----------------------------------------------------------

    def test_covers_any_country(self):
        p = self._make_provider()
        for code in ("PE", "US", "MX", "JP", "ZZ", ""):
            assert p.covers(code) is True

    # --- TC within range → ciclon_tropical ---------------------------------

    def test_tc_within_range_produces_ciclon_tropical(self):
        """Caribbean point (23.0, -82.0): TC MARCO at (-82.5, 22.0) is ~122 km away."""
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(23.0, -82.0)
        assert result.ok is True
        tc = [a for a in result.alerts if a.hazard == "ciclon_tropical"]
        assert tc, "Expected a ciclon_tropical alert"
        assert tc[0].level == 2  # Orange → 2
        assert tc[0].kind == "official"

    # --- Event outside 500 km filtered out ---------------------------------

    def test_event_outside_500km_filtered_out(self):
        """Volcano Popocatépetl is 1778 km from Caribbean point → must not appear."""
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(23.0, -82.0)
        volcan = [a for a in result.alerts if a.hazard == "volcan"]
        assert not volcan, "VO 1778 km away must be filtered out"

    # --- EQ within range → sismo -------------------------------------------

    def test_eq_within_range_produces_sismo(self):
        """Peru point (-16.409, -71.537): EQ near Arequipa is ~57 km away."""
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is True
        sismo = [a for a in result.alerts if a.hazard == "sismo"]
        assert sismo, "Expected a sismo alert"
        assert sismo[0].level == 1  # Green → 1

    def test_eq_only_eq_in_peru_result(self):
        """TC and VO are both > 4000 km from Peru point → only EQ included."""
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        slugs = {a.hazard for a in result.alerts}
        assert "ciclon_tropical" not in slugs
        assert "volcan" not in slugs
        assert "sismo" in slugs

    # --- Alert level mapping -----------------------------------------------

    def test_level_orange_maps_to_2(self):
        from integrations.weather_providers.gdacs import GDACS_LEVEL
        assert GDACS_LEVEL["Orange"] == 2

    def test_level_red_maps_to_3(self):
        from integrations.weather_providers.gdacs import GDACS_LEVEL
        assert GDACS_LEVEL["Red"] == 3

    def test_level_green_maps_to_1(self):
        from integrations.weather_providers.gdacs import GDACS_LEVEL
        assert GDACS_LEVEL["Green"] == 1

    def test_kind_is_official(self):
        """All GDACS alerts must have kind='official'."""
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        for alert in result.alerts:
            assert alert.kind == "official"

    # --- Timestamps (issue 2) -----------------------------------------------

    def test_fractional_second_timestamps_parsed_correctly(self):
        """Timestamps with fractional seconds must be parsed and converted to UTC Z."""
        p = self._make_provider()
        fixture = _load_fixture("gdacs_fractional_ts.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(23.0, -82.0)
        import re
        utc_pattern = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        tc = [a for a in result.alerts if a.hazard == "ciclon_tropical"]
        assert tc, "TC with fractional timestamp must be included"
        assert utc_pattern.match(tc[0].starts_at), (
            f"starts_at not UTC ISO 8601 without fractions: {tc[0].starts_at!r}"
        )
        assert tc[0].starts_at == "2026-11-25T12:00:00Z"

    def test_event_with_missing_fromdate_is_skipped(self):
        """Event with fromdate=null must be skipped, not substituted with current time."""
        p = self._make_provider()
        fixture = _load_fixture("gdacs_fractional_ts.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(23.0, -82.0)
        # fixture has 2 features near this point: TC (has fromdate) and FL (fromdate=null)
        flood = [a for a in result.alerts if a.hazard == "inundacion"]
        assert not flood, "FL event with missing fromdate must be skipped"
        # Only TC should be in results
        assert len(result.alerts) == 1

    # --- Malformed response handling (issue 1) ------------------------------

    def test_ok_false_when_response_is_list_not_dict(self):
        """GDACS returns a list instead of FeatureCollection → ok=False."""
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response([])):
            result = p.fetch_alerts(23.0, -82.0)
        assert result.ok is False
        assert result.error is not None

    def test_ok_false_when_features_key_missing(self):
        """GDACS response without 'features' key → ok=False."""
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({"type": "FeatureCollection"})):
            result = p.fetch_alerts(23.0, -82.0)
        assert result.ok is False
        assert result.error is not None

    def test_ok_true_when_features_is_empty_list(self):
        """A valid FeatureCollection with no events → ok=True, alerts=[]."""
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({"features": []})):
            result = p.fetch_alerts(23.0, -82.0)
        assert result.ok is True
        assert result.alerts == []

    # --- Error handling -----------------------------------------------------

    def test_ok_false_on_timeout(self):
        import httpx as _httpx
        p = self._make_provider()
        with patch("httpx.get", side_effect=_httpx.TimeoutException("timeout")):
            result = p.fetch_alerts(23.0, -82.0)
        assert result.ok is False
        assert result.alerts == []
        assert result.error is not None

    def test_ok_false_on_http_error(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({}, status_code=503)):
            result = p.fetch_alerts(23.0, -82.0)
        assert result.ok is False
        assert result.alerts == []

    # --- Cache behaviour ----------------------------------------------------

    def test_cache_hit_skips_http(self):
        """Second call with same coordinates must not invoke httpx.get."""
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(23.0, -82.0)
            p.fetch_alerts(23.0, -82.0)
        mock_get.assert_called_once()

    # --- Hypothesis property tests ------------------------------------------

    class TestGDACSNormalizer:

        @settings(max_examples=300)
        @given(
            lat1=st.floats(min_value=-90.0, max_value=90.0, allow_nan=False),
            lon1=st.floats(min_value=-180.0, max_value=180.0, allow_nan=False),
            lat2=st.floats(min_value=-90.0, max_value=90.0, allow_nan=False),
            lon2=st.floats(min_value=-180.0, max_value=180.0, allow_nan=False),
        )
        def test_haversine_always_nonnegative(self, lat1, lon1, lat2, lon2):
            from integrations.weather_providers.gdacs import _haversine_km
            dist = _haversine_km(lat1, lon1, lat2, lon2)
            assert dist >= 0.0

        @settings(max_examples=300)
        @given(
            lat1=st.floats(min_value=-90.0, max_value=90.0, allow_nan=False),
            lon1=st.floats(min_value=-180.0, max_value=180.0, allow_nan=False),
        )
        def test_haversine_same_point_is_zero(self, lat1, lon1):
            from integrations.weather_providers.gdacs import _haversine_km
            dist = _haversine_km(lat1, lon1, lat1, lon1)
            assert dist < 0.001  # floating-point zero

        @settings(max_examples=200)
        @given(alertlevel=st.sampled_from(
            ["Green", "Orange", "Red", "green", "ORANGE", "unknown", "", None, "Yellow"]
        ))
        def test_gdacs_level_always_in_range(self, alertlevel):
            from integrations.weather_providers.gdacs import GDACS_LEVEL
            from services.risk_scale import UNKNOWN_LEVEL, MIN_LEVEL, MAX_LEVEL
            level = GDACS_LEVEL.get(str(alertlevel) if alertlevel else "", UNKNOWN_LEVEL)
            assert MIN_LEVEL <= level <= MAX_LEVEL
            assert type(level) is int

        # --- _to_utc_iso unit tests (timestamp parsing) --------------------

        def test_fractional_z_timestamp(self):
            from integrations.weather_providers.gdacs import _to_utc_iso
            assert _to_utc_iso("2026-11-25T12:00:00.123456Z") == "2026-11-25T12:00:00Z"

        def test_fractional_offset_timestamp(self):
            from integrations.weather_providers.gdacs import _to_utc_iso
            # +00:00 with fractions
            assert _to_utc_iso("2026-11-25T12:00:00.000000+00:00") == "2026-11-25T12:00:00Z"

        def test_naive_timestamp_treated_as_utc(self):
            from integrations.weather_providers.gdacs import _to_utc_iso
            assert _to_utc_iso("2026-11-25T12:00:00") == "2026-11-25T12:00:00Z"

        def test_none_returns_none(self):
            from integrations.weather_providers.gdacs import _to_utc_iso
            assert _to_utc_iso(None) is None

        def test_empty_string_returns_none(self):
            from integrations.weather_providers.gdacs import _to_utc_iso
            assert _to_utc_iso("") is None

        def test_garbage_returns_none(self):
            from integrations.weather_providers.gdacs import _to_utc_iso
            assert _to_utc_iso("not a date") is None
