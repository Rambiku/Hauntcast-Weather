# tests/test_m3b_providers.py
"""M3b provider tests: SENAMHI, SMN, and GDACS.

All tests use saved fixtures or small synthetic payloads; no live HTTP calls
are made. ``unittest.mock.patch`` intercepts ``httpx.get`` and returns a fake
response built from the fixture JSON.
"""
from __future__ import annotations

import copy
import json
import math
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

EARTH_RADIUS_KM = 6371.0088


def _deg_for_km(km: float) -> float:
    """Degrees of latitude (or of longitude on the equator) spanning ``km``."""
    return math.degrees(km / EARTH_RADIUS_KM)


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

POINT = (-16.409, -71.537)


def _layers(l2=None, l3=None, l4=None, l5=None) -> list:
    """Four mocked layer responses in call order (2, 3, 4, 5); default = empty."""
    empty = {"features": []}
    return [
        _mock_response(x if x is not None else empty) for x in (l2, l3, l4, l5)
    ]


def _feature(**attrs) -> dict:
    return {"features": [{"attributes": attrs}]}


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
        """Layer 2 fixture has NIVEL=Nivel 3 -> slug huayco, level 3, kind official."""
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l2=_load_fixture("senamhi_layer2_arequipa.json"))):
            result = p.fetch_alerts(*POINT)
        assert result.ok is True
        huayco = [a for a in result.alerts if a.hazard == "huayco"]
        assert huayco, "Expected a huayco alert"
        assert huayco[0].level == 3
        assert huayco[0].kind == "official"
        assert huayco[0].source == "senamhi"
        assert huayco[0].scope == "point"
        assert huayco[0].distance_km is None

    # --- Layer 3: wildfire (estimated) --------------------------------------

    def test_layer3_wildfire_estimated_and_area_none(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l3=_load_fixture("senamhi_layer3_arequipa.json"))):
            result = p.fetch_alerts(*POINT)
        assert result.ok is True
        fire = [a for a in result.alerts if a.hazard == "incendio_forestal"][0]
        assert fire.kind == "estimated"
        assert fire.level == 3
        assert fire.area_name is None
        assert fire.scope == "point"
        assert fire.issued_precision == "date"

    # --- Layer 4: inundacion ------------------------------------------------

    def test_layer4_inundacion_level_from_color_text(self):
        """Layer 4 fixture has COLOR_TEXT=NARANJA (NIVEL=3 is NOT used) -> level 3."""
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l4=_load_fixture("senamhi_layer4_arequipa.json"))):
            result = p.fetch_alerts(*POINT)
        assert result.ok is True
        inundacion = [a for a in result.alerts if a.hazard == "inundacion"]
        assert inundacion, "Expected an inundacion alert"
        assert inundacion[0].level == 3
        assert inundacion[0].kind == "official"

    def test_layer4_maps_by_color_not_by_nivel(self):
        p = self._make_provider()
        l4 = _feature(COLOR_TEXT="AMARILLO", NIVEL=4, LATITUD=-16.4, LONGITUD=-71.5)
        with patch("httpx.get", side_effect=_layers(l4=l4)):
            result = p.fetch_alerts(*POINT)
        assert [a.level for a in result.alerts] == [2]

    def test_layer4_scope_regional_and_distance(self):
        from integrations.weather_providers.geo import haversine_km
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l4=_load_fixture("senamhi_layer4_arequipa.json"))):
            result = p.fetch_alerts(*POINT)
        alert = result.alerts[0]
        assert alert.scope == "regional"
        assert alert.distance_km == pytest.approx(
            haversine_km(*POINT, -16.45, -71.52), abs=0.06
        )
        assert 0 < alert.distance_km < 25

    def test_layer4_area_name_from_official_fields_only(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l4=_load_fixture("senamhi_layer4_arequipa.json"))):
            result = p.fetch_alerts(*POINT)
        assert result.alerts[0].area_name == (
            "CHILINA / RIO CHILI / AREQUIPA / AREQUIPA / CAYMA"
        )

    def test_layer4_without_coordinates_has_no_distance(self):
        p = self._make_provider()
        l4 = _feature(COLOR_TEXT="ROJO", NOM_CUENCA="RIO X")
        with patch("httpx.get", side_effect=_layers(l4=l4)):
            result = p.fetch_alerts(*POINT)
        assert result.ok is True
        assert result.alerts[0].distance_km is None
        assert result.alerts[0].area_name == "RIO X"

    def test_layer4_query_has_distance_and_units_others_do_not(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers()) as mock_get:
            p.fetch_alerts(*POINT)
        params_by_layer = {}
        for c in mock_get.call_args_list:
            layer = int(c.args[0].rstrip("/").split("/")[-2])
            params_by_layer[layer] = c.kwargs["params"]
        assert params_by_layer[4]["distance"] == 25000
        assert params_by_layer[4]["units"] == "esriSRUnit_Meter"
        for layer in (2, 3, 5):
            assert "distance" not in params_by_layer[layer]
            assert "units" not in params_by_layer[layer]

    # --- Layer 5: lluvia_intensa --------------------------------------------

    def test_layer5_lluvia_intensa_level_from_nivel(self):
        """Layer 5 fixture has NIVEL=Nivel 2 -> slug lluvia_intensa, level 2."""
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l5=_load_fixture("senamhi_layer5_arequipa.json"))):
            result = p.fetch_alerts(*POINT)
        assert result.ok is True
        lluvia = [a for a in result.alerts if a.hazard == "lluvia_intensa"]
        assert lluvia, "Expected a lluvia_intensa alert"
        assert lluvia[0].level == 2

    # --- RECOMENDAC -> official_recommendation -------------------------------

    def test_recomendac_becomes_official_recommendation(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l2=_load_fixture("senamhi_layer2_arequipa.json"))):
            result = p.fetch_alerts(*POINT)
        huayco = [a for a in result.alerts if a.hazard == "huayco"][0]
        assert huayco.official_recommendation is not None
        assert "SENAMHI" in huayco.official_recommendation

    # --- Time fields --------------------------------------------------------

    def test_issued_at_from_fecha_epoch_ms_has_date_precision(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l2=_load_fixture("senamhi_layer2_arequipa.json"))):
            result = p.fetch_alerts(*POINT)
        alert = result.alerts[0]
        assert alert.issued_at == "2026-12-02T00:00:00Z"
        assert alert.issued_precision == "date"

    def test_issued_at_from_fecha_hora_string_on_layer4(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l4=_load_fixture("senamhi_layer4_arequipa.json"))):
            result = p.fetch_alerts(*POINT)
        alert = result.alerts[0]
        assert alert.issued_at == "2026-12-02T00:00:00Z"
        assert alert.issued_precision == "date"

    def test_starts_and_ends_are_always_none(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(
            l2=_load_fixture("senamhi_layer2_arequipa.json"),
            l3=_load_fixture("senamhi_layer3_arequipa.json"),
            l4=_load_fixture("senamhi_layer4_arequipa.json"),
            l5=_load_fixture("senamhi_layer5_arequipa.json"),
        )):
            result = p.fetch_alerts(*POINT)
        assert len(result.alerts) == 4
        for alert in result.alerts:
            assert alert.starts_at is None
            assert alert.ends_at is None

    def test_missing_dates_give_none_issued_fields(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l2=_feature(NIVEL="Nivel 2"))):
            result = p.fetch_alerts(*POINT)
        assert result.ok is True
        alert = result.alerts[0]
        assert alert.issued_at is None
        assert alert.issued_precision is None
        assert alert.starts_at is None and alert.ends_at is None

    def test_unusable_dates_give_none(self):
        p = self._make_provider()
        l4 = _feature(COLOR_TEXT="ROJO", FECHA_HORA="not a date")
        with patch("httpx.get", side_effect=_layers(l2=_feature(NIVEL="Nivel 1", FECHA="x"), l4=l4)):
            result = p.fetch_alerts(*POINT)
        assert all(a.issued_at is None and a.issued_precision is None for a in result.alerts)

    def test_parse_fecha_hora_uses_fixed_english_months(self):
        from integrations.weather_providers.senamhi import parse_fecha_hora
        assert parse_fecha_hora("27-NOV-26") == "2026-11-27T00:00:00Z"
        assert parse_fecha_hora("01-jan-27") == "2027-01-01T00:00:00Z"
        assert parse_fecha_hora("15-DEC-2026") == "2026-12-15T00:00:00Z"
        for bad in ("27-XXX-26", "32-NOV-26", "30-FEB-26", "", "27/11/26", None, 5):
            assert parse_fecha_hora(bad) is None

    # --- Unknown / malformed levels: no alert, ok False ----------------------

    @pytest.mark.parametrize("bad", ["Nivel 9", "", "   ", "unknown", None, 3, "Nivel"])
    def test_unknown_nivel_on_layer2_makes_no_alert_and_flags_quality(self, bad):
        p = self._make_provider()
        l5 = _load_fixture("senamhi_layer5_arequipa.json")
        with patch("httpx.get", side_effect=_layers(l2=_feature(NIVEL=bad), l5=l5)):
            result = p.fetch_alerts(*POINT)
        assert result.ok is False
        assert "layer2" in result.error
        assert not [a for a in result.alerts if a.hazard == "huayco"]
        # The valid alert from another layer is kept.
        assert [a.hazard for a in result.alerts] == ["lluvia_intensa"]

    @pytest.mark.parametrize("bad", ["", "VERDE", None, "1", 3])
    def test_unknown_color_text_on_layer4_makes_no_alert(self, bad):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l4=_feature(COLOR_TEXT=bad, NIVEL=3))):
            result = p.fetch_alerts(*POINT)
        assert result.ok is False
        assert result.alerts == []
        assert "layer4" in result.error

    @pytest.mark.parametrize("bad", ["", "EXTREMO", None, 2])
    def test_unknown_rango_on_layer3_makes_no_alert(self, bad):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l3=_feature(RANGO=bad))):
            result = p.fetch_alerts(*POINT)
        assert result.ok is False
        assert result.alerts == []
        assert "layer3" in result.error

    def test_valid_and_invalid_features_in_same_layer_keep_valid(self):
        p = self._make_provider()
        l5 = {"features": [
            {"attributes": {"NIVEL": "Nivel 3", "DESCRIPCIO": "ok"}},
            {"attributes": {"NIVEL": "???"}},
        ]}
        with patch("httpx.get", side_effect=_layers(l5=l5)):
            result = p.fetch_alerts(*POINT)
        assert result.ok is False
        assert [a.level for a in result.alerts] == [3]
        assert "layer5" in result.error

    # --- Empty features -> ok=True, no alerts --------------------------------

    def test_empty_features_returns_ok_true_no_alerts(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers()):
            result = p.fetch_alerts(*POINT)
        assert result.ok is True
        assert result.alerts == []
        assert result.error is None

    # --- Malformed response handling ----------------------------------------

    def test_ok_false_when_layer_returns_list_instead_of_dict(self):
        p = self._make_provider()
        resp = _layers()
        resp[0] = _mock_response([])
        with patch("httpx.get", side_effect=resp):
            result = p.fetch_alerts(*POINT)
        assert result.ok is False
        assert result.error is not None
        assert "layer2" in result.error

    def test_ok_false_when_arcgis_returns_error_object(self):
        p = self._make_provider()
        resp = _layers()
        resp[0] = _mock_response({"error": {"code": 400, "message": "Invalid parameters"}})
        with patch("httpx.get", side_effect=resp):
            result = p.fetch_alerts(*POINT)
        assert result.ok is False
        assert "layer2" in result.error

    def test_ok_false_when_arcgis_response_is_missing_features(self):
        p = self._make_provider()
        resp = _layers()
        resp[0] = _mock_response({})
        with patch("httpx.get", side_effect=resp):
            result = p.fetch_alerts(*POINT)
        assert result.ok is False
        assert result.alerts == []
        assert "layer2" in result.error

    def test_ok_false_when_arcgis_features_is_not_a_list(self):
        p = self._make_provider()
        resp = _layers()
        resp[0] = _mock_response({"features": {}})
        with patch("httpx.get", side_effect=resp):
            result = p.fetch_alerts(*POINT)
        assert result.ok is False
        assert "layer2" in result.error

    def test_generated_senamhi_fallback_title_is_english(self):
        from integrations.weather_providers.senamhi import _parse_layer
        alerts = _parse_layer(2, {"features": [{"attributes": {"NIVEL": "Nivel 2"}}]})
        assert alerts[0].title == "Ravine activation alert"

    def test_partial_layer_failure_keeps_successful_alerts(self):
        import httpx as _httpx
        p = self._make_provider()
        layer5 = _load_fixture("senamhi_layer5_arequipa.json")
        responses = _layers(l5=layer5)
        responses[0] = _httpx.TimeoutException("layer2 timeout")
        with patch("httpx.get", side_effect=responses):
            result = p.fetch_alerts(*POINT)
        assert result.ok is False
        assert [a.hazard for a in result.alerts] == ["lluvia_intensa"]

    # --- Error handling -----------------------------------------------------

    def test_ok_false_on_timeout(self):
        import httpx as _httpx
        p = self._make_provider()
        with patch("httpx.get", side_effect=_httpx.TimeoutException("timed out")):
            result = p.fetch_alerts(*POINT)
        assert result.ok is False
        assert result.error is not None

    def test_ok_false_on_http_error(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({}, status_code=503)):
            result = p.fetch_alerts(*POINT)
        assert result.ok is False
        assert result.alerts == []

    # --- Cache behaviour ----------------------------------------------------

    def test_cache_hit_skips_http(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers()) as mock_get:
            p.fetch_alerts(*POINT)
            assert mock_get.call_count == 4
            result2 = p.fetch_alerts(*POINT)
            assert mock_get.call_count == 4
        assert result2.ok is True

    def test_cached_alerts_are_returned_on_hit(self):
        p = self._make_provider()
        l2 = _load_fixture("senamhi_layer2_arequipa.json")
        with patch("httpx.get", side_effect=_layers(l2=l2)):
            first = p.fetch_alerts(*POINT)
        with patch("httpx.get", side_effect=AssertionError("must not call")):
            second = p.fetch_alerts(*POINT)
        assert [a.id for a in second.alerts] == [a.id for a in first.alerts]

    def test_refresh_bypasses_cache(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers() + _layers()) as mock_get:
            p.fetch_alerts(*POINT)
            p.fetch_alerts(*POINT, refresh=True)
        assert mock_get.call_count == 8

    def test_cache_key_is_five_decimals_per_point(self):
        """Points 1e-5 apart (about 1 m) are different keys; identical points share."""
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers() + _layers() + _layers()) as mock_get:
            p.fetch_alerts(-16.40900, -71.53700)
            p.fetch_alerts(-16.409001, -71.537001)   # rounds to the same key
            assert mock_get.call_count == 4
            p.fetch_alerts(-16.40901, -71.53700)     # next 5-decimal key
            assert mock_get.call_count == 8

    def test_quality_issue_layer_is_not_cached_but_ok_layers_are(self):
        p = self._make_provider()
        l5 = _load_fixture("senamhi_layer5_arequipa.json")
        with patch("httpx.get", side_effect=_layers(l2=_feature(NIVEL="bad"), l5=l5)):
            first = p.fetch_alerts(*POINT)
        assert first.ok is False
        # Second call: only layer 2 is queried again (the others were cached).
        with patch("httpx.get", side_effect=[_mock_response(_load_fixture("senamhi_layer2_arequipa.json"))]) as mock_get:
            second = p.fetch_alerts(*POINT)
        assert mock_get.call_count == 1
        assert second.ok is True
        assert {a.hazard for a in second.alerts} == {"huayco", "lluvia_intensa"}

    def test_failed_layer_is_not_cached(self):
        import httpx as _httpx
        p = self._make_provider()
        responses = _layers()
        responses[2] = _httpx.TimeoutException("l4")
        with patch("httpx.get", side_effect=responses):
            assert p.fetch_alerts(*POINT).ok is False
        with patch("httpx.get", side_effect=[_mock_response({"features": []})]) as mock_get:
            assert p.fetch_alerts(*POINT).ok is True
        assert mock_get.call_count == 1

    # --- Precise coords in HTTP request ------------------------------------

    def test_precise_coords_used_in_http_request(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers()) as mock_get:
            p.fetch_alerts(*POINT)
        params = mock_get.call_args_list[0].kwargs["params"]
        assert params["geometry"] == "-71.537,-16.409"   # "lon,lat" order

    # --- area_name construction --------------------------------------------

    def test_area_name_built_from_dep_prov_dist(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l2=_load_fixture("senamhi_layer2_arequipa.json"))):
            result = p.fetch_alerts(*POINT)
        assert result.alerts[0].area_name == "AREQUIPA / AREQUIPA / CAYMA"

    def test_area_name_none_when_no_official_names(self):
        p = self._make_provider()
        with patch("httpx.get", side_effect=_layers(l5=_feature(NIVEL="Nivel 2"))):
            result = p.fetch_alerts(*POINT)
        assert result.alerts[0].area_name is None

    def test_area_name_skips_empty_parts(self):
        p = self._make_provider()
        l5 = _feature(NIVEL="Nivel 2", NOMBDEP="LIMA", NOMBPROV="", NOMBDIST="ATE")
        with patch("httpx.get", side_effect=_layers(l5=l5)):
            result = p.fetch_alerts(*POINT)
        assert result.alerts[0].area_name == "LIMA / ATE"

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

        @settings(max_examples=300)
        @given(nivel=st.one_of(st.none(), st.integers(), st.floats(), st.text(max_size=12)))
        def test_alert_exists_iff_nivel_is_valid_and_level_matches(self, nivel):
            """Layers 2/5: an alert appears only for a recognised NIVEL, never as a guess."""
            from integrations.weather_providers.senamhi import parse_layer
            from services.risk_scale import senamhi_level_strict
            alerts, issues = parse_layer(5, _feature(NIVEL=nivel))
            strict = senamhi_level_strict(nivel)
            if strict is None:
                assert alerts == [] and issues
            else:
                assert [a.level for a in alerts] == [strict] and not issues
                assert 1 <= alerts[0].level <= 4

        @settings(max_examples=200)
        @given(value=st.one_of(st.none(), st.integers(), st.floats(), st.text(max_size=20)))
        def test_date_parsers_never_raise(self, value):
            from integrations.weather_providers.senamhi import (
                _issued_from_epoch_ms, parse_fecha_hora,
            )
            for fn in (_issued_from_epoch_ms, parse_fecha_hora):
                out = fn(value)
                assert out is None or (isinstance(out, str) and out.endswith("Z"))


# ===========================================================================
# TestSMNProvider
# ===========================================================================

def _smn_row(
    n: int,
    *,
    lat: float = 20.67,
    lon: float = -103.35,
    nes: str = "Jalisco",
    nmun: str = "Guadalajara",
    ides: str = "14",
    idmun: str = "039",
    prec: object = "0",
    tmax: object = "25",
    tmin: object = "15",
    velvien: object = "10",
    probprec: object = "30",
    dh: object = "0",
    dloc: str | None = None,
) -> dict:
    return {
        "cc": "Despejado", "desciel": "Despejado", "dh": dh, "dirvienc": "N",
        "dirvieng": "0", "dloc": dloc or f"2026120{2 + n}T00", "ides": ides,
        "idmun": idmun, "lat": str(lat), "lon": str(lon), "ndia": str(n),
        "nes": nes, "nmun": nmun, "prec": prec, "probprec": probprec, "raf": "30",
        "tmax": tmax, "tmin": tmin, "velvien": velvien,
    }


def _smn_days(**per_day_overrides) -> list[dict]:
    """Four rows (ndia 0..3); a list override gives one value per day."""
    rows = []
    for n in range(4):
        kwargs = {
            k: (v[n] if isinstance(v, list) else v)
            for k, v in per_day_overrides.items()
        }
        rows.append(_smn_row(n, **kwargs))
    return rows


class TestSMNProvider:

    def _make_provider(self):
        from integrations.weather_providers.smn import SMNProvider
        p = SMNProvider()
        p._national_cache._store.clear()
        return p

    def _fetch(self, data, lat=20.67, lon=-103.35, **kwargs):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response(data)):
            return p.fetch_alerts(lat, lon, **kwargs)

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

    def test_lluvia_intensa_detected_with_earliest_worst_day(self):
        """Guadalajara rain by day: 12, 28, 28, 5 -> level 2 on the first 28 mm day (ndia 1)."""
        result = self._fetch(_load_fixture("smn_national.json"))
        assert result.ok is True
        lluvia = [a for a in result.alerts if a.hazard == "lluvia_intensa"]
        assert len(lluvia) == 1, "one alert per hazard"
        alert = lluvia[0]
        assert alert.level == 2
        assert alert.intensity == "high"
        assert alert.title == "Heavy rain: High (28.0 mm/day)"
        assert "forecast" in alert.description
        assert "2026-12-03" in alert.description        # ndia 1, not ndia 2
        assert alert.id.endswith("2026-12-03")

    def test_alert_metadata_for_municipality(self):
        result = self._fetch(_load_fixture("smn_national.json"))
        alert = result.alerts[0]
        assert alert.kind == "estimated"
        assert alert.scope == "municipality"
        assert alert.area_name == "Jalisco / Guadalajara"
        assert alert.distance_km == 0.0
        assert alert.official_recommendation is None
        assert alert.issued_at is None and alert.issued_precision is None
        assert alert.peak_starts_at is None and alert.peak_ends_at is None

    def test_probability_only_for_rain_from_probprec_of_chosen_day(self):
        result = self._fetch(_load_fixture("smn_national.json"))
        rain = result.alerts[0]
        assert rain.hazard == "lluvia_intensa"
        assert rain.probability_percent == 50.0   # probprec of ndia 1 in the fixture
        assert rain.probability_basis == "precipitation"

    def test_probability_not_set_for_other_hazards(self):
        rows = _smn_days(velvien="80", probprec="90")
        result = self._fetch(rows)
        wind = [a for a in result.alerts if a.hazard == "viento_fuerte"][0]
        assert wind.probability_percent is None
        assert wind.probability_basis is None

    def test_no_probability_when_probprec_missing_or_empty(self):
        for value in ("", None):
            rows = _smn_days(prec="30", probprec=value)
            result = self._fetch(rows)
            assert result.ok is True
            assert result.alerts[0].probability_percent is None
            assert result.alerts[0].probability_basis is None

    @pytest.mark.parametrize("bad", ["abc", "150", "-5", "nan"])
    def test_invalid_probprec_flags_quality_but_keeps_alert(self, bad):
        result = self._fetch(_smn_days(prec="30", probprec=bad))
        assert result.ok is False
        assert "probprec" in result.error
        assert result.alerts[0].hazard == "lluvia_intensa"
        assert result.alerts[0].probability_percent is None

    def test_times_converted_from_local_midnight_plus_dh(self):
        """Jalisco is UTC-6 in December: local 2026-12-03 00:00 -> 06:00Z, window 24 h."""
        result = self._fetch(_load_fixture("smn_national.json"))
        rain = result.alerts[0]
        assert rain.starts_at == "2026-12-03T06:00:00Z"
        assert rain.ends_at == "2026-12-04T06:00:00Z"

    def test_dh_hours_are_added_to_local_midnight(self):
        result = self._fetch(_smn_days(prec="30", dh="6"))
        assert result.alerts[0].starts_at == "2026-12-02T12:00:00Z"
        assert result.alerts[0].ends_at == "2026-12-03T12:00:00Z"

    @pytest.mark.parametrize("dh", ["", "abc", None, "-1", "99", "1.5", "nan"])
    def test_invalid_dh_gives_none_times_but_keeps_alert(self, dh):
        result = self._fetch(_smn_days(prec="30", dh=dh))
        assert result.ok is True
        alert = result.alerts[0]
        assert alert.starts_at is None and alert.ends_at is None
        assert alert.level == 2

    @pytest.mark.parametrize("dloc", ["", "bad", None, "2026-12-02", "20261340T00"])
    def test_invalid_dloc_gives_none_times(self, dloc):
        rows = _smn_days(prec="30")
        for r in rows:
            r["dloc"] = dloc
        result = self._fetch(rows)
        assert result.alerts[0].starts_at is None and result.alerts[0].ends_at is None

    def test_quintana_roo_uses_cancun_offset(self):
        rows = _smn_days(prec="30", nes="Quintana Roo", nmun="Benito Juarez",
                         ides="23", idmun="005", lat=21.16, lon=-86.85)
        result = self._fetch(rows, lat=21.16, lon=-86.85)
        assert result.alerts[0].starts_at == "2026-12-02T05:00:00Z"   # UTC-5

    def test_border_state_offset_is_none_when_zones_disagree(self):
        """Tamaulipas border towns follow US DST; in July the zones differ -> unknown."""
        rows = _smn_days(prec="30", nes="Tamaulipas", nmun="Reynosa", ides="28", idmun="032")
        for r in rows:
            r["dloc"] = "20260715T00"
        result = self._fetch(rows)
        assert result.alerts[0].starts_at is None
        # In December both zones agree, so the time is computed.
        rows = _smn_days(prec="30", nes="Tamaulipas", nmun="Reynosa", ides="28", idmun="032")
        assert self._fetch(rows).alerts[0].starts_at == "2026-12-02T06:00:00Z"

    def test_no_alerts_when_below_thresholds(self):
        result = self._fetch(_load_fixture("smn_national.json"), lat=19.43, lon=-99.13)
        assert result.ok is True
        assert result.alerts == []

    def test_kind_is_estimated_and_source_is_smn(self):
        result = self._fetch(_load_fixture("smn_national.json"))
        assert result.source == "smn"
        for alert in result.alerts:
            assert alert.kind == "estimated"
            assert alert.source == "smn"

    # --- Worst-day selection ------------------------------------------------

    def test_worst_day_is_selected_per_hazard(self):
        rows = _smn_days(prec=["30", "60", "30", "0"], velvien=["0", "0", "0", "75"])
        result = self._fetch(rows)
        by = {a.hazard: a for a in result.alerts}
        assert by["lluvia_intensa"].level == 3 and "2026-12-03" in by["lluvia_intensa"].description
        assert by["viento_fuerte"].level == 2 and "2026-12-05" in by["viento_fuerte"].description
        assert len(result.alerts) == 2

    def test_earliest_day_wins_ties(self):
        rows = _smn_days(prec=["0", "30", "30", "30"])
        alert = self._fetch(rows).alerts[0]
        assert "2026-12-03" in alert.description

    def test_day_zero_to_three_all_evaluated(self):
        for day in range(4):
            prec = ["0"] * 4
            prec[day] = "55"
            alert = self._fetch(_smn_days(prec=prec)).alerts[0]
            assert alert.level == 3
            assert f"2026-12-0{2 + day}" in alert.description

    def test_rows_with_other_ndia_are_ignored(self):
        rows = _smn_days(prec="0")
        rows.append(_smn_row(4, prec="90"))
        assert self._fetch(rows).alerts == []

    # --- Heat: wording and persistence --------------------------------------

    def test_heat_title_never_says_heat_wave_and_reports_persistence(self):
        result = self._fetch(_load_fixture("smn_national.json"), lat=20.97, lon=-89.62)
        assert result.ok is True
        heat = [a for a in result.alerts if a.hazard == "ola_calor"]
        assert len(heat) == 1
        assert heat[0].level == 2
        assert heat[0].title == "High temperatures: High (max 40.0 \u00b0C)"
        assert "heat wave" not in (heat[0].title + heat[0].description).lower()
        assert "3 consecutive days" in heat[0].description

    def test_heat_persistence_counts_only_contiguous_days(self):
        rows = _smn_days(tmax=["37", "30", "40", "37"])
        heat = self._fetch(rows).alerts[0]
        assert heat.level == 2
        assert "2026-12-04" in heat.description
        assert "2 consecutive days" in heat.description   # days 2-3; day 0 is cut off by day 1

    @pytest.mark.parametrize("level,intensity,word", [
        (1, "moderate", "Moderate"), (2, "high", "High"), (3, "extreme", "Extreme"),
    ])
    def test_intensity_matches_level_in_title(self, level, intensity, word):
        prec = {1: "10", 2: "25", 3: "50"}[level]
        alert = self._fetch(_smn_days(prec=prec)).alerts[0]
        assert alert.level == level
        assert alert.intensity == intensity
        assert alert.title.startswith(f"Heavy rain: {word} (")

    def test_a_level_two_alert_never_says_extreme(self):
        alert = self._fetch(_smn_days(prec="30")).alerts[0]
        assert "Extreme" not in alert.title

    # --- Wind uses velvien (not raf) ----------------------------------------

    def test_wind_thresholds_apply_to_velvien_not_gusts(self):
        rows = _smn_days(velvien="10")
        for r in rows:
            r["raf"] = "200"
        assert self._fetch(rows).alerts == []
        rows = _smn_days(velvien="100")
        alert = self._fetch(rows).alerts[0]
        assert alert.hazard == "viento_fuerte" and alert.level == 3

    # --- Distance (km) and coverage -----------------------------------------

    def test_far_municipality_has_no_local_coverage(self):
        result = self._fetch(_load_fixture("smn_national.json"), lat=25.0, lon=-100.0)
        assert result.ok is False
        assert result.alerts == []
        assert "No local coverage" in result.error

    def test_coverage_boundary_at_30_km(self):
        rows = _smn_days(prec="55", lat=0.0, lon=0.0)
        inside = self._fetch(rows, lat=_deg_for_km(29.9), lon=0.0)
        outside = self._fetch(rows, lat=_deg_for_km(30.1), lon=0.0)
        assert inside.ok is True and inside.alerts
        assert inside.alerts[0].distance_km == pytest.approx(29.9, abs=0.1)
        assert outside.ok is False and outside.alerts == []
        assert "No local coverage" in outside.error

    def test_limit_constant(self):
        from integrations.weather_providers.smn import SMN_MAX_DISTANCE_KM
        assert SMN_MAX_DISTANCE_KM == 30

    def test_nearest_is_chosen_by_km_not_by_degrees(self):
        """At 60 N one degree of longitude is about 55 km: the Euclidean-degree winner is wrong."""
        from integrations.weather_providers.smn import find_nearest_municipality
        a = _smn_row(0, lat=60.0, lon=0.8, ides="1", idmun="1", nmun="A")   # ~44 km
        b = _smn_row(0, lat=60.6, lon=0.0, ides="2", idmun="2", nmun="B")   # ~67 km
        rows, dist = find_nearest_municipality([b, a], 60.0, 0.0)
        assert rows[0]["nmun"] == "A"
        assert dist == pytest.approx(44.5, abs=1.0)

    def test_distance_km_reported_on_alert(self):
        from integrations.weather_providers.geo import haversine_km
        result = self._fetch(_load_fixture("smn_national.json"), lat=20.70, lon=-103.30)
        expected = haversine_km(20.70, -103.30, 20.67, -103.35)
        assert result.alerts[0].distance_km == pytest.approx(expected, abs=0.06)

    # --- Data quality: partial failures --------------------------------------

    def test_ok_false_when_smn_returns_empty_list(self):
        result = self._fetch([])
        assert result.ok is False
        assert result.alerts == []
        assert result.error is not None

    def test_invalid_field_is_partial_quality_issue_not_total_failure(self):
        """prec is unreadable but wind is valid: the wind alert is kept, ok=False."""
        rows = _smn_days(prec="n/a", velvien="80")
        result = self._fetch(rows)
        assert result.ok is False
        assert "prec" in result.error
        assert [a.hazard for a in result.alerts] == ["viento_fuerte"]

    def test_missing_field_is_quality_issue(self):
        rows = _smn_days(velvien="80")
        for r in rows:
            r.pop("prec")
        result = self._fetch(rows)
        assert result.ok is False
        assert "prec" in result.error
        assert [a.hazard for a in result.alerts] == ["viento_fuerte"]

    def test_one_bad_day_does_not_hide_other_days(self):
        rows = _smn_days(prec=["bad", "60", "0", "0"])
        result = self._fetch(rows)
        assert result.ok is False
        assert result.alerts[0].level == 3

    def test_non_finite_values_are_invalid(self):
        for bad in ("nan", "inf", "-inf"):
            result = self._fetch(_smn_days(tmax=bad))
            assert result.ok is False
            assert "tmax" in result.error

    def test_ok_false_when_no_municipality_has_coordinates(self):
        rows = _smn_days(lat="x")
        result = self._fetch(rows)
        assert result.ok is False
        assert result.alerts == []

    def test_ok_false_when_smn_returns_dict_instead_of_list(self):
        result = self._fetch({"error": "bad"})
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
        p = self._make_provider()
        fixture = _load_fixture("smn_national.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(20.67, -103.35)
            p.fetch_alerts(19.43, -99.13)
        assert mock_get.call_count == 1

    def test_refresh_downloads_again(self):
        p = self._make_provider()
        fixture = _load_fixture("smn_national.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(20.67, -103.35)
            p.fetch_alerts(20.67, -103.35, refresh=True)
        assert mock_get.call_count == 2

    def test_failed_download_is_not_cached(self):
        import httpx as _httpx
        p = self._make_provider()
        with patch("httpx.get", side_effect=_httpx.TimeoutException("t")):
            assert p.fetch_alerts(20.67, -103.35).ok is False
        with patch("httpx.get", return_value=_mock_response(_load_fixture("smn_national.json"))) as mock_get:
            assert p.fetch_alerts(20.67, -103.35).ok is True
        assert mock_get.call_count == 1

    def test_refresh_does_not_serve_stale_data_when_redownload_fails(self):
        import httpx as _httpx
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response(_load_fixture("smn_national.json"))):
            p.fetch_alerts(20.67, -103.35)
        with patch("httpx.get", side_effect=_httpx.TimeoutException("t")):
            result = p.fetch_alerts(20.67, -103.35, refresh=True)
        assert result.ok is False

    # --- Level helpers: boundaries ------------------------------------------

    @pytest.mark.parametrize("fn,cases", [
        ("_rain_level", [(9.99, 0), (10, 1), (24.99, 1), (25, 2), (49.99, 2), (50, 3)]),
        ("_wind_level", [(49.9, 0), (50, 1), (69.9, 1), (70, 2), (99.9, 2), (100, 3)]),
        ("_heat_level", [(35.9, 0), (36, 1), (38.9, 1), (39, 2), (41.9, 2), (42, 3)]),
        ("_frost_level", [(2.1, 0), (2, 1), (0.1, 1), (0, 2), (-4.9, 2), (-5, 3)]),
    ])
    def test_threshold_boundaries(self, fn, cases):
        import integrations.weather_providers.smn as smn
        for value, expected in cases:
            assert getattr(smn, fn)(value) == expected, (fn, value)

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

        @settings(max_examples=150, deadline=None)
        @given(
            vals=st.lists(
                st.tuples(
                    st.floats(min_value=-60, max_value=300, allow_nan=False),
                    st.floats(min_value=-60, max_value=70, allow_nan=False),
                    st.floats(min_value=-60, max_value=70, allow_nan=False),
                    st.floats(min_value=0, max_value=400, allow_nan=False),
                ),
                min_size=4, max_size=4,
            )
        )
        def test_built_alerts_are_estimated_capped_and_consistent(self, vals):
            from integrations.weather_providers.smn import build_alerts
            rows = [
                _smn_row(n, prec=str(p), tmax=str(tx), tmin=str(tn), velvien=str(v))
                for n, (p, tx, tn, v) in enumerate(vals)
            ]
            alerts, issues = build_alerts(rows, 1.0)
            assert not issues
            seen = set()
            for a in alerts:
                assert a.kind == "estimated"
                assert 1 <= a.level <= 3
                assert a.intensity == {1: "moderate", 2: "high", 3: "extreme"}[a.level]
                assert a.hazard in VALID_HAZARD_SLUGS
                assert a.hazard not in seen, "one alert per hazard"
                seen.add(a.hazard)
                assert a.title.split(": ")[1].startswith(a.intensity.capitalize())


# ===========================================================================
# TestGDACSProvider
# ===========================================================================

def _gdacs_feature(lat, lon, *, eventtype="TC", eventid=1, fromdate="2026-11-25T00:00:00",
                   alertlevel="Orange", country="Cuba") -> dict:
    return {
        "type": "Feature",
        "properties": {
            "eventtype": eventtype, "eventid": eventid, "alertlevel": alertlevel,
            "fromdate": fromdate, "todate": "2026-11-26T00:00:00", "name": f"Event {eventid}",
            "description": "d", "country": country,
        },
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
    }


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

    # --- TC within range -> ciclon_tropical --------------------------------

    def test_tc_within_range_produces_ciclon_tropical(self):
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(23.0, -82.0)
        assert result.ok is True
        tc = [a for a in result.alerts if a.hazard == "ciclon_tropical"]
        assert tc, "Expected a ciclon_tropical alert"
        assert tc[0].level == 2  # Orange -> 2
        assert tc[0].kind == "official"

    def test_distance_scope_and_area_name(self):
        from integrations.weather_providers.geo import haversine_km
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(23.0, -82.0)
        tc = result.alerts[0]
        assert tc.scope == "regional"
        assert tc.distance_km == pytest.approx(haversine_km(23.0, -82.0, 22.0, -82.5), abs=0.06)
        assert tc.area_name == "Cuba"
        assert tc.starts_at == "2026-11-25T00:00:00Z"
        assert tc.issued_at is None

    def test_country_list_is_cleaned(self):
        from integrations.weather_providers.gdacs import parse_gdacs_response
        data = {"features": [_gdacs_feature(0.0, 0.0, country="Aruba, , Brazil,  Peru")]}
        assert parse_gdacs_response(data, 0.0, 0.0)[0].area_name == "Aruba, Brazil, Peru"

    def test_missing_country_gives_no_area_name(self):
        from integrations.weather_providers.gdacs import parse_gdacs_response
        for value in (None, "", " , ", 5):
            data = {"features": [_gdacs_feature(0.0, 0.0, country=value)]}
            assert parse_gdacs_response(data, 0.0, 0.0)[0].area_name is None

    # --- Radius -------------------------------------------------------------

    def test_event_outside_500km_filtered_out(self):
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(23.0, -82.0)
        assert not [a for a in result.alerts if a.hazard == "volcan"]

    def test_radius_boundary_just_inside_and_outside_500_km(self):
        from integrations.weather_providers.gdacs import parse_gdacs_response
        data = {"features": [
            _gdacs_feature(_deg_for_km(499.9), 0.0, eventid=1),
            _gdacs_feature(_deg_for_km(500.1), 0.0, eventid=2),
        ]}
        alerts = parse_gdacs_response(data, 0.0, 0.0)
        assert [a.id for a in alerts] == ["gdacs-TC-1"]
        assert alerts[0].distance_km == pytest.approx(499.9, abs=0.1)

    # --- EQ within range -> sismo ------------------------------------------

    def test_eq_within_range_produces_sismo(self):
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        assert result.ok is True
        sismo = [a for a in result.alerts if a.hazard == "sismo"]
        assert sismo, "Expected a sismo alert"
        assert sismo[0].level == 1  # Green -> 1
        assert sismo[0].area_name == "Peru"

    def test_eq_only_eq_in_peru_result(self):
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

    def test_unknown_alert_level_maps_to_caution_not_lower(self):
        from integrations.weather_providers.gdacs import parse_gdacs_response
        data = {"features": [_gdacs_feature(0.0, 0.0, alertlevel="Purple")]}
        assert parse_gdacs_response(data, 0.0, 0.0)[0].level == 2

    def test_kind_is_official(self):
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)
        for alert in result.alerts:
            assert alert.kind == "official"

    # --- Timestamps ---------------------------------------------------------

    def test_fractional_second_timestamps_parsed_correctly(self):
        p = self._make_provider()
        fixture = _load_fixture("gdacs_fractional_ts.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(23.0, -82.0)
        import re
        utc_pattern = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        tc = [a for a in result.alerts if a.hazard == "ciclon_tropical"]
        assert tc, "TC with fractional timestamp must be included"
        assert utc_pattern.match(tc[0].starts_at)
        assert tc[0].starts_at == "2026-11-25T12:00:00Z"

    def test_event_with_missing_fromdate_is_skipped_and_flagged(self):
        """An in-range event without fromdate is dropped, and the source reports it."""
        p = self._make_provider()
        fixture = _load_fixture("gdacs_fractional_ts.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(23.0, -82.0)
        assert not [a for a in result.alerts if a.hazard == "inundacion"]
        assert len(result.alerts) == 1
        assert result.ok is False
        assert "start date" in result.error

    def test_missing_fromdate_out_of_range_is_not_an_issue(self):
        p = self._make_provider()
        fixture = _load_fixture("gdacs_fractional_ts.json")
        with patch("httpx.get", return_value=_mock_response(fixture)):
            result = p.fetch_alerts(-16.409, -71.537)   # Peru: both events are far away
        assert result.ok is True
        assert result.alerts == []

    # --- Malformed response handling ----------------------------------------

    def test_ok_false_when_response_is_list_not_dict(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response([])):
            result = p.fetch_alerts(23.0, -82.0)
        assert result.ok is False
        assert result.error is not None

    def test_ok_false_when_features_key_missing(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({"type": "FeatureCollection"})):
            result = p.fetch_alerts(23.0, -82.0)
        assert result.ok is False
        assert result.error is not None

    def test_ok_true_when_features_is_empty_list(self):
        p = self._make_provider()
        with patch("httpx.get", return_value=_mock_response({"features": []})):
            result = p.fetch_alerts(23.0, -82.0)
        assert result.ok is True
        assert result.alerts == []

    def test_event_without_usable_position_is_skipped(self):
        from integrations.weather_providers.gdacs import parse_gdacs_response
        feature = _gdacs_feature(0.0, 0.0)
        feature["geometry"] = {"type": "Point", "coordinates": ["x", None]}
        assert parse_gdacs_response({"features": [feature]}, 0.0, 0.0) == []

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

    # --- Cache behaviour: one global list -----------------------------------

    def test_cache_hit_skips_http(self):
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(23.0, -82.0)
            p.fetch_alerts(23.0, -82.0)
        mock_get.assert_called_once()

    def test_global_list_is_shared_across_places_with_per_request_distance(self):
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            cuba = p.fetch_alerts(23.0, -82.0)
            peru = p.fetch_alerts(-16.409, -71.537)
            cuba_close = p.fetch_alerts(22.2, -82.4)
        assert mock_get.call_count == 1
        assert {a.hazard for a in cuba.alerts} == {"ciclon_tropical"}
        assert {a.hazard for a in peru.alerts} == {"sismo"}
        assert cuba_close.alerts[0].distance_km < cuba.alerts[0].distance_km

    def test_refresh_bypasses_cache(self):
        p = self._make_provider()
        fixture = _load_fixture("gdacs_global.json")
        with patch("httpx.get", return_value=_mock_response(fixture)) as mock_get:
            p.fetch_alerts(23.0, -82.0)
            p.fetch_alerts(23.0, -82.0, refresh=True)
        assert mock_get.call_count == 2

    def test_failures_are_not_cached(self):
        import httpx as _httpx
        p = self._make_provider()
        with patch("httpx.get", side_effect=_httpx.TimeoutException("t")):
            assert p.fetch_alerts(23.0, -82.0).ok is False
        with patch("httpx.get", return_value=_mock_response({"features": []})) as mock_get:
            assert p.fetch_alerts(23.0, -82.0).ok is True
        assert mock_get.call_count == 1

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
            assert _haversine_km(lat1, lon1, lat2, lon2) >= 0.0

        @settings(max_examples=300)
        @given(
            lat1=st.floats(min_value=-90.0, max_value=90.0, allow_nan=False),
            lon1=st.floats(min_value=-180.0, max_value=180.0, allow_nan=False),
        )
        def test_haversine_same_point_is_zero(self, lat1, lon1):
            from integrations.weather_providers.gdacs import _haversine_km
            assert _haversine_km(lat1, lon1, lat1, lon1) < 0.001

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

        @settings(max_examples=100)
        @given(
            lat=st.floats(min_value=-80, max_value=80, allow_nan=False),
            lon=st.floats(min_value=-170, max_value=170, allow_nan=False),
            dlat=st.floats(min_value=-9, max_value=9, allow_nan=False),
            dlon=st.floats(min_value=-9, max_value=9, allow_nan=False),
        )
        def test_every_kept_event_is_within_500_km(self, lat, lon, dlat, dlon):
            from integrations.weather_providers.gdacs import parse_gdacs_response
            data = {"features": [_gdacs_feature(lat + dlat, lon + dlon)]}
            for alert in parse_gdacs_response(data, lat, lon):
                assert alert.distance_km is not None and alert.distance_km <= 500.05
                assert alert.scope == "regional"

        # --- _to_utc_iso unit tests (timestamp parsing) --------------------

        def test_fractional_z_timestamp(self):
            from integrations.weather_providers.gdacs import _to_utc_iso
            assert _to_utc_iso("2026-11-25T12:00:00.123456Z") == "2026-11-25T12:00:00Z"

        def test_fractional_offset_timestamp(self):
            from integrations.weather_providers.gdacs import _to_utc_iso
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
