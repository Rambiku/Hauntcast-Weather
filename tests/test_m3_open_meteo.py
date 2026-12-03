# tests/test_m3_open_meteo.py
"""Open-Meteo provider tests (M3 thresholds, M5b algorithm).

No live HTTP: ``httpx.get`` is patched with a saved response
(``tests/fixtures/open_meteo_arequipa.json``, ``timeformat=unixtime``) or with
small synthetic payloads built by ``make_payload``. The module clock
(``open_meteo._now_utc``) is patched so every test is reproducible.

Fixture timeline (UTC): hour ``h`` is ``ts(h)`` = 2026-11-25T05:00Z + h hours,
"now" is ``ts(5)`` = 10:00Z.
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from hypothesis import given, settings, strategies as st

from integrations.weather_providers import open_meteo as om
from integrations.weather_providers.base import CurrentWeather, HazardAlert, ProviderResult
from integrations.weather_providers.geo import cell_key, haversine_km

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "fixtures")
BASE_TS = int(datetime(2026, 11, 25, 5, 0, tzinfo=timezone.utc).timestamp())
NOW_H = 5
N_HOURS = 96


def ts(h: int) -> int:
    return BASE_TS + 3600 * h


def iso(h: int) -> str:
    return datetime.fromtimestamp(ts(h), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fake_now(h: float = NOW_H) -> datetime:
    return datetime.fromtimestamp(BASE_TS + 3600 * h, tz=timezone.utc)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def load_fixture() -> dict:
    with open(os.path.join(FIXTURES_DIR, "open_meteo_arequipa.json"), encoding="utf-8") as fh:
        return json.load(fh)


def make_payload(n: int = N_HOURS) -> dict:
    """A calm payload: every variable far below every threshold."""
    return {
        "latitude": -16.4,
        "longitude": -71.55,
        "current": {
            "time": ts(NOW_H), "temperature_2m": 20.0, "apparent_temperature": 19.0,
            "relative_humidity_2m": 40, "weather_code": 1, "wind_speed_10m": 8.0,
            "wind_gusts_10m": 12.0, "is_day": 1,
        },
        "hourly": {
            "time": [ts(h) for h in range(n)],
            "precipitation": [0.0] * n,
            "precipitation_probability": [5] * n,
            "weather_code": [1] * n,
            "wind_gusts_10m": [10.0] * n,
            "temperature_2m": [20.0] * n,
            "uv_index": [1.0] * n,
            "snowfall": [0.0] * n,
            "visibility": [20000.0] * n,
        },
        "daily": {
            "time": [ts(0), ts(24), ts(48), ts(72)],
            "temperature_2m_max": [24.0, 25.0, 23.0, 22.0],
            "temperature_2m_min": [8.0, 7.0, 9.0, 8.0],
        },
    }


def mock_response(data: object) -> MagicMock:
    resp = MagicMock()
    resp.json.return_value = data
    resp.raise_for_status.return_value = None
    return resp


class Env:
    """Patches the clock and httpx.get; exposes the mock for call assertions."""

    def __init__(self, data: object | Exception, now_h: float = NOW_H) -> None:
        self.data = data
        self.now_h = now_h
        self._stack: list = []

    def __enter__(self) -> "Env":
        side = self.data if isinstance(self.data, Exception) else None
        self.get = patch.object(
            om.httpx, "get",
            side_effect=side,
            return_value=None if side else mock_response(self.data),
        ).start()
        self._clock = patch.object(om, "_now_utc", side_effect=lambda: fake_now(self.now_h))
        self._clock.start()
        return self

    def __exit__(self, *exc: object) -> None:
        patch.stopall()


def run(data: object, now_h: float = NOW_H, lat: float = -16.4, lon: float = -71.55) -> ProviderResult:
    with Env(data, now_h):
        return om.OpenMeteoProvider().fetch_alerts(lat, lon)


def by_hazard(result: ProviderResult) -> dict[str, HazardAlert]:
    return {a.hazard: a for a in result.alerts}


def put(payload: dict, var: str, h: int, value: object) -> None:
    payload["hourly"][var][h] = value


# ---------------------------------------------------------------------------
# Fixture end to end
# ---------------------------------------------------------------------------

class TestFixture:
    def test_expected_alerts_levels_and_ids(self) -> None:
        result = run(load_fixture())
        assert result.ok is True and result.error is None
        alerts = by_hazard(result)
        assert {k: a.level for k, a in alerts.items()} == {
            "lluvia_intensa": 2, "inundacion": 1, "tormenta_electrica": 2, "granizo": 2,
            "viento_fuerte": 2, "helada": 2, "ola_calor": 3, "radiacion_uv": 2,
            "nevada": 1, "niebla": 2,
        }
        assert alerts["lluvia_intensa"].id == f"open_meteo-lluvia_intensa-{ts(33)}"
        assert alerts["ola_calor"].id == f"open_meteo-ola_calor-{ts(16)}"
        assert alerts["inundacion"].id == f"open_meteo-inundacion-{ts(30)}"

    def test_past_events_are_ignored(self) -> None:
        # the fixture has 40 mm/h at h2 and 120 km/h gusts at h3, both before now
        alerts = by_hazard(run(load_fixture()))
        assert alerts["lluvia_intensa"].level == 2   # not 3 from the past 40 mm/h
        assert alerts["viento_fuerte"].level == 2    # not 3 from the past 120 km/h

    def test_common_fields(self) -> None:
        for a in run(load_fixture()).alerts:
            assert a.kind == "estimated" and a.source == "open_meteo"
            assert 1 <= a.level <= 3
            assert a.scope == "area" and a.resolution_km == 11
            assert a.official_recommendation is None
            assert a.intensity == {1: "moderate", 2: "high", 3: "extreme"}[a.level]
            assert a.issued_at is None and a.distance_km is None
            assert a.starts_at <= a.peak_starts_at <= a.peak_ends_at <= a.ends_at
            assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", a.starts_at)

    def test_ids_are_deterministic_across_providers_and_calls(self) -> None:
        first = [a.id for a in run(load_fixture()).alerts]
        second = [a.id for a in run(load_fixture()).alerts]
        assert first == second and len(first) == len(set(first))

    def test_request_parameters(self) -> None:
        with Env(load_fixture()) as env:
            om.OpenMeteoProvider().fetch_alerts(-16.4093, -71.5371)
        (url,), kwargs = env.get.call_args
        assert url == "https://api.open-meteo.com/v1/forecast"
        params = kwargs["params"]
        assert params["latitude"] == -16.4093 and params["longitude"] == -71.5371
        assert params["timeformat"] == "unixtime" and params["timezone"] == "auto"
        assert params["forecast_days"] == 4
        assert params["current"] == (
            "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,"
            "wind_speed_10m,wind_gusts_10m,is_day"
        )
        assert params["hourly"] == (
            "precipitation,precipitation_probability,weather_code,wind_gusts_10m,"
            "temperature_2m,uv_index,snowfall,visibility"
        )
        assert params["daily"] == "temperature_2m_max,temperature_2m_min"
        assert kwargs["timeout"] is not None

    def test_calm_payload_has_no_alerts_and_is_ok(self) -> None:
        result = run(make_payload())
        assert result.ok is True and result.alerts == []


# ---------------------------------------------------------------------------
# Thresholds: below / at / above, and labels consistent with the level
# ---------------------------------------------------------------------------

# (slug, variable, phenomenon, [(threshold, level), ...], direction)
_THRESHOLDS = [
    ("lluvia_intensa", "precipitation", "Heavy rain", [(5, 1), (15, 2), (30, 3)], "up"),
    ("viento_fuerte", "wind_gusts_10m", "Strong winds", [(50, 1), (70, 2), (100, 3)], "up"),
    ("helada", "temperature_2m", "Frost", [(2, 1), (0, 2), (-5, 3)], "down"),
    ("ola_calor", "temperature_2m", "High temperatures", [(36, 1), (39, 2), (42, 3)], "up"),
    ("radiacion_uv", "uv_index", "UV radiation", [(6, 1), (8, 2), (11, 3)], "up"),
    ("nevada", "snowfall", "Snowfall", [(1, 1), (5, 2), (10, 3)], "up"),
    ("niebla", "visibility", "Dense fog", [(1000, 1), (500, 2), (100, 3)], "down"),
]
_CASES = [
    (slug, var, phen, thr, lvl, direction)
    for slug, var, phen, pairs, direction in _THRESHOLDS
    for thr, lvl in pairs
]
_WORD = {1: "Moderate", 2: "High", 3: "Extreme"}


def _single_sample_result(var: str, value: float) -> ProviderResult:
    payload = make_payload()
    put(payload, var, 10, value)
    return run(payload)


class TestThresholds:
    @pytest.mark.parametrize("slug,var,phen,threshold,level,direction", _CASES)
    def test_at_and_beyond_threshold_gives_level(self, slug, var, phen, threshold, level, direction):
        sign = 1 if direction == "up" else -1
        for value in (threshold, threshold + sign * 0.01):
            alert = by_hazard(_single_sample_result(var, value)).get(slug)
            assert alert is not None, (slug, value)
            assert alert.level == level
            assert alert.intensity == _WORD[level].lower()
            # label never contradicts the level (level 2 is never "Extreme")
            assert alert.title.startswith(f"{phen}: {_WORD[level]} (")
            tail = alert.title.split(": ", 1)[1]
            for other in _WORD.values():
                if other != _WORD[level]:
                    assert other not in tail

    @pytest.mark.parametrize("slug,var,phen,threshold,level,direction", _CASES)
    def test_just_below_threshold_gives_the_lower_level(self, slug, var, phen, threshold, level, direction):
        sign = 1 if direction == "up" else -1
        alert = by_hazard(_single_sample_result(var, threshold - sign * 0.01)).get(slug)
        if level == 1:
            assert alert is None
        else:
            assert alert is not None and alert.level == level - 1

    @pytest.mark.parametrize("code,storm,hail", [
        (95, 1, 0), (96, 2, 2), (97, 2, 0), (99, 3, 3), (61, 0, 0), (63, 0, 0), (3, 0, 0),
    ])
    def test_weather_codes(self, code: int, storm: int, hail: int) -> None:
        alerts = by_hazard(_single_sample_result("weather_code", code))
        assert (alerts["tormenta_electrica"].level if "tormenta_electrica" in alerts else 0) == storm
        assert (alerts["granizo"].level if "granizo" in alerts else 0) == hail
        if storm:
            assert alerts["tormenta_electrica"].title.endswith(f"(WMO code {code})")

    @pytest.mark.parametrize("total,level", [
        (49.99, 0), (50, 1), (50.01, 1), (99.99, 1), (100, 2), (100.01, 2),
        (199.99, 2), (200, 3), (200.01, 3), (600, 3),
    ])
    def test_flood_window_sum_boundaries(self, total: float, level: int) -> None:
        payload = make_payload()
        for h in range(10, 16):
            put(payload, "precipitation", h, total / 6)
        alert = by_hazard(run(payload)).get("inundacion")
        assert (alert.level if alert else 0) == level
        if alert:
            assert alert.title.startswith(f"Flood risk: {_WORD[level]} (")

    def test_estimated_level_is_capped_at_three(self) -> None:
        payload = make_payload()
        put(payload, "precipitation", 10, 500.0)
        put(payload, "temperature_2m", 11, 60.0)
        for a in run(payload).alerts:
            assert a.level <= 3

    def test_threshold_functions_are_unchanged(self) -> None:
        assert [om._precip_level(v) for v in (4.99, 5, 15, 30)] == [0, 1, 2, 3]
        assert [om._flood_level_from_sum(v) for v in (49, 50, 100, 200)] == [0, 1, 2, 3]
        assert [om._wind_level(v) for v in (49, 50, 70, 100)] == [0, 1, 2, 3]
        assert [om._frost_level(v) for v in (2.1, 2, 0, -5)] == [0, 1, 2, 3]
        assert [om._heat_level(v) for v in (35.9, 36, 39, 42)] == [0, 1, 2, 3]
        assert [om._uv_level(v) for v in (5.9, 6, 8, 11)] == [0, 1, 2, 3]
        assert [om._snow_level(v) for v in (0.9, 1, 5, 10)] == [0, 1, 2, 3]
        assert [om._fog_level(v) for v in (1001, 1000, 500, 100)] == [0, 1, 2, 3]


# ---------------------------------------------------------------------------
# Titles: heat wording, metrics, descriptions
# ---------------------------------------------------------------------------

class TestLabels:
    def test_heat_is_high_temperatures_never_heat_wave(self) -> None:
        alert = by_hazard(run(load_fixture()))["ola_calor"]
        assert alert.title == "High temperatures: Extreme (max 42.5 °C)"
        for a in run(load_fixture()).alerts:
            assert "heat wave" not in (a.title + a.description).lower()

    def test_heat_description_reports_consecutive_hours(self) -> None:
        alert = by_hazard(run(load_fixture()))["ola_calor"]
        # 37.0, 39.5, 42.5, 38.0 are >= 36 around the peak; 35.9 is not.
        assert "4 consecutive hours" in alert.description

    def test_heat_single_hour_persistence_is_singular(self) -> None:
        payload = make_payload()
        put(payload, "temperature_2m", 10, 37.0)
        alert = by_hazard(run(payload))["ola_calor"]
        assert "1 consecutive hour " in alert.description + " "
        assert "hours" not in alert.description.split("for 1")[1]

    def test_titles_carry_metrics(self) -> None:
        a = by_hazard(run(load_fixture()))
        assert a["lluvia_intensa"].title == "Heavy rain: High (22 mm/h)"
        assert a["inundacion"].title == "Flood risk: Moderate (61 mm/6h)"
        assert a["viento_fuerte"].title == "Strong winds: High (gusts 75 km/h)"
        assert a["helada"].title == "Frost: High (min -0.5 °C)"
        assert a["radiacion_uv"].title == "UV radiation: High (index 9)"
        assert a["nevada"].title == "Snowfall: Moderate (1.5 cm/h)"
        assert a["niebla"].title == "Dense fog: High (visibility 450 m)"
        assert a["tormenta_electrica"].title == "Thunderstorm: High (WMO code 96)"
        assert a["granizo"].title == "Hail: High (WMO code 96)"


# ---------------------------------------------------------------------------
# Windows: future only, horizons, instants vs preceding hours
# ---------------------------------------------------------------------------

class TestWindows:
    def test_preceding_hour_sample_ending_exactly_now_is_excluded(self) -> None:
        payload = make_payload()
        put(payload, "precipitation", 10, 40.0)        # interval [h9, h10]
        assert run(payload, now_h=10).alerts == []      # ended at now
        alert = by_hazard(run(payload, now_h=9.5))["lluvia_intensa"]   # still running
        assert alert.peak_starts_at == iso(9) and alert.peak_ends_at == iso(10)

    def test_instant_sample_of_the_current_hour_is_included(self) -> None:
        payload = make_payload()
        put(payload, "temperature_2m", 10, 40.0)        # interval [h10, h11)
        assert "ola_calor" in by_hazard(run(payload, now_h=10.5))
        assert "ola_calor" not in by_hazard(run(payload, now_h=11))

    def test_24h_horizon_for_non_rain_hazards(self) -> None:
        payload = make_payload()
        put(payload, "wind_gusts_10m", NOW_H + 24, 90.0)   # preceding: starts at now+23h
        assert "viento_fuerte" in by_hazard(run(payload))
        payload = make_payload()
        put(payload, "wind_gusts_10m", NOW_H + 26, 90.0)
        assert "viento_fuerte" not in by_hazard(run(payload))
        payload = make_payload()
        put(payload, "temperature_2m", NOW_H + 24, 40.0)   # instant starting at now+24h
        assert "ola_calor" not in by_hazard(run(payload))
        put(payload, "temperature_2m", NOW_H + 23, 40.0)
        assert "ola_calor" in by_hazard(run(payload))

    def test_72h_horizon_for_rain_and_flood(self) -> None:
        payload = make_payload()
        for h in range(NOW_H + 60, NOW_H + 66):
            put(payload, "precipitation", h, 20.0)
        found = by_hazard(run(payload))
        assert found["lluvia_intensa"].level == 2
        assert found["inundacion"].level == 2          # 120 mm in 6 h
        payload = make_payload()
        for h in range(NOW_H + 75, NOW_H + 81):
            put(payload, "precipitation", h, 20.0)
        assert by_hazard(run(payload)) == {}

    def test_time_shift_moves_the_window(self) -> None:
        payload = make_payload()
        put(payload, "precipitation", 40, 20.0)
        assert "lluvia_intensa" in by_hazard(run(payload, now_h=5))
        assert "lluvia_intensa" not in by_hazard(run(payload, now_h=45))


# ---------------------------------------------------------------------------
# Peak and run intervals
# ---------------------------------------------------------------------------

class TestIntervals:
    def test_rain_peak_is_the_preceding_hour_interval(self) -> None:
        payload = make_payload()
        for h, v in {20: 6.0, 21: 18.0, 22: 40.0, 23: 16.0, 24: 2.0}.items():
            put(payload, "precipitation", h, v)
        a = by_hazard(run(payload))["lluvia_intensa"]
        assert a.level == 3
        assert (a.peak_starts_at, a.peak_ends_at) == (iso(21), iso(22))
        # contiguous run of level >= 1: h20..h23 (h24 is 2 mm/h)
        assert (a.starts_at, a.ends_at) == (iso(19), iso(23))
        assert a.id == f"open_meteo-lluvia_intensa-{ts(22)}"

    def test_instant_peak_is_the_hour_that_starts_at_the_sample(self) -> None:
        payload = make_payload()
        for h, v in {10: 37.0, 11: 40.0, 12: 38.0}.items():
            put(payload, "temperature_2m", h, v)
        a = by_hazard(run(payload))["ola_calor"]
        assert (a.peak_starts_at, a.peak_ends_at) == (iso(11), iso(12))
        assert (a.starts_at, a.ends_at) == (iso(10), iso(13))

    def test_tie_for_the_peak_takes_the_earliest_hour(self) -> None:
        payload = make_payload()
        put(payload, "temperature_2m", 10, 40.0)
        put(payload, "temperature_2m", 14, 40.0)
        assert by_hazard(run(payload))["ola_calor"].peak_starts_at == iso(10)

    def test_min_hazards_pick_the_lowest_value(self) -> None:
        payload = make_payload()
        for h, v in {10: 1.0, 11: -1.0, 12: -6.0, 13: -2.0}.items():
            put(payload, "temperature_2m", h, v)
        a = by_hazard(run(payload))["helada"]
        assert a.level == 3 and a.peak_starts_at == iso(12)
        assert a.title == "Frost: Extreme (min -6 °C)"

    def test_run_does_not_cross_a_level_zero_hour(self) -> None:
        payload = make_payload()
        for h, v in {10: 38.0, 11: 20.0, 12: 40.0, 13: 37.0}.items():
            put(payload, "temperature_2m", h, v)
        a = by_hazard(run(payload))["ola_calor"]
        assert (a.starts_at, a.ends_at) == (iso(12), iso(14))

    def test_run_does_not_cross_a_missing_hour(self) -> None:
        payload = make_payload()
        for h, v in {10: 38.0, 11: None, 12: 40.0, 13: 37.0}.items():
            put(payload, "temperature_2m", h, v)
        a = by_hazard(run(payload))["ola_calor"]
        assert (a.starts_at, a.ends_at) == (iso(12), iso(14))
        assert "2 consecutive hours" in a.description

    def test_flood_peak_window_and_run(self) -> None:
        a = by_hazard(run(load_fixture()))["inundacion"]
        # peak window = h30..h35, 61 mm; its interval is [T30-1h, T35]
        assert (a.peak_starts_at, a.peak_ends_at) == (iso(29), iso(35))
        # windows starting h29..h32 are all >= 50 mm
        assert (a.starts_at, a.ends_at) == (iso(28), iso(37))


# ---------------------------------------------------------------------------
# Flood: only real consecutive hours
# ---------------------------------------------------------------------------

class TestFloodWindows:
    def test_missing_value_inside_window_is_not_summed_around(self) -> None:
        payload = make_payload()
        for h, v in zip(range(10, 16), [12.0, 12.0, None, 12.0, 12.0, 12.0]):
            put(payload, "precipitation", h, v)
        found = by_hazard(run(payload))
        assert "inundacion" not in found           # 60 mm if the None were dropped and summed
        assert found["lluvia_intensa"].level == 1   # per-hour rain still evaluated

    def test_time_gap_inside_window_skips_that_window(self) -> None:
        payload = make_payload()
        for h in range(10, 16):
            put(payload, "precipitation", h, 10.0)
        for values in payload["hourly"].values():
            del values[12]                           # hour 12 absent from the series
        # Ignoring the gap, the window h10,h11,h13,h14,h15,h16 would sum to 50 mm.
        assert "inundacion" not in by_hazard(run(payload))

    def test_gap_windows_skipped_but_a_clean_window_elsewhere_is_found(self) -> None:
        payload = make_payload()
        for h in list(range(10, 16)) + list(range(30, 36)):
            put(payload, "precipitation", h, 10.0)
        for values in payload["hourly"].values():
            del values[12]
        found = by_hazard(run(payload))
        assert found["inundacion"].level == 1        # 6 * 10 mm, h30..h35
        assert found["inundacion"].peak_starts_at == iso(29)

    def test_no_complete_window_marks_the_result_incomplete(self) -> None:
        payload = make_payload()
        put(payload, "precipitation", 10, None)
        for h in range(6, 96, 6):
            put(payload, "precipitation", h, None)    # a None in every 6-hour window
        result = run(payload)
        assert result.ok is False and "inundacion" in result.error

    def test_best_window_is_chosen(self) -> None:
        payload = make_payload()
        for h, v in zip(range(10, 18), [10, 10, 10, 10, 10, 40, 40, 40]):
            put(payload, "precipitation", h, float(v))
        a = by_hazard(run(payload))["inundacion"]
        # best 6-sample window: h12..h17 = 10+10+10+40+40+40 = 150
        assert a.level == 2 and a.title == "Flood risk: High (150 mm/6h)"


# ---------------------------------------------------------------------------
# Probability
# ---------------------------------------------------------------------------

class TestProbability:
    def test_rain_uses_the_peak_hour_and_flood_the_window_maximum(self) -> None:
        a = by_hazard(run(load_fixture()))
        assert a["lluvia_intensa"].probability_percent == 70.0     # h33, the peak
        assert a["lluvia_intensa"].probability_basis == "precipitation"
        assert a["inundacion"].probability_percent == 85.0         # max over h30..h35
        assert a["inundacion"].probability_basis == "precipitation"

    def test_other_hazards_never_get_a_probability(self) -> None:
        for a in run(load_fixture()).alerts:
            if a.hazard not in ("lluvia_intensa", "inundacion"):
                assert a.probability_percent is None and a.probability_basis is None

    def test_absent_null_or_invalid_probability_is_none(self) -> None:
        payload = make_payload()
        put(payload, "precipitation", 10, 20.0)
        for bad in (None, 101, -1, float("nan")):
            variant = copy.deepcopy(payload)
            put(variant, "precipitation_probability", 10, bad)
            a = by_hazard(run(variant))["lluvia_intensa"]
            assert a.probability_percent is None and a.probability_basis is None
        del payload["hourly"]["precipitation_probability"]
        a = by_hazard(run(payload))["lluvia_intensa"]
        assert a.probability_percent is None and a.probability_basis is None

    def test_zero_percent_is_a_real_value(self) -> None:
        payload = make_payload()
        put(payload, "precipitation", 10, 20.0)
        put(payload, "precipitation_probability", 10, 0)
        assert by_hazard(run(payload))["lluvia_intensa"].probability_percent == 0.0

    def test_probability_is_not_derived_from_the_level(self) -> None:
        payload = make_payload()
        put(payload, "precipitation", 10, 80.0)
        payload["hourly"]["precipitation_probability"] = [None] * N_HOURS
        a = by_hazard(run(payload))["lluvia_intensa"]
        assert a.level == 3 and a.probability_percent is None


# ---------------------------------------------------------------------------
# Missing, null and non-finite values
# ---------------------------------------------------------------------------

class TestMissingValues:
    def test_nan_and_inf_are_treated_as_missing(self) -> None:
        payload = make_payload()
        put(payload, "wind_gusts_10m", 10, float("nan"))
        put(payload, "wind_gusts_10m", 11, float("inf"))
        put(payload, "wind_gusts_10m", 12, 80.0)
        result = run(payload)
        assert result.ok is True
        assert by_hazard(result)["viento_fuerte"].level == 2

    def test_variable_without_usable_values_is_reported_incomplete_not_calm(self) -> None:
        payload = make_payload()
        payload["hourly"]["uv_index"] = [None] * N_HOURS
        put(payload, "temperature_2m", 10, 40.0)
        result = run(payload)
        assert result.ok is False
        assert "radiacion_uv" in result.error and "uv_index" in result.error
        assert "ola_calor" in by_hazard(result)      # other alerts are kept

    def test_all_nan_variable_is_incomplete(self) -> None:
        payload = make_payload()
        payload["hourly"]["visibility"] = [float("nan")] * N_HOURS
        result = run(payload)
        assert result.ok is False and "niebla" in result.error

    def test_values_only_in_the_past_count_as_no_usable_value(self) -> None:
        payload = make_payload()
        payload["hourly"]["snowfall"] = [0.5] * NOW_H + [None] * (N_HOURS - NOW_H)
        result = run(payload)
        assert result.ok is False and "nevada" in result.error

    def test_isolated_none_hours_do_not_fail_the_provider(self) -> None:
        payload = make_payload()
        put(payload, "temperature_2m", 10, None)
        put(payload, "temperature_2m", 11, 41.0)
        result = run(payload)
        assert result.ok is True and by_hazard(result)["ola_calor"].level == 2

    def test_non_integral_weather_code_is_missing(self) -> None:
        payload = make_payload()
        payload["hourly"]["weather_code"] = [95.5] * N_HOURS
        result = run(payload)
        assert result.ok is False and "tormenta_electrica" in result.error

    def test_integral_float_weather_code_is_accepted(self) -> None:
        payload = make_payload()
        put(payload, "weather_code", 10, 96.0)
        assert by_hazard(run(payload))["granizo"].level == 2


# ---------------------------------------------------------------------------
# Structural validation: the provider fails, caches nothing, never raises
# ---------------------------------------------------------------------------

def _mutations() -> list[tuple[str, object]]:
    def mutate(fn):
        payload = make_payload()
        fn(payload)
        return payload

    return [
        ("not a dict", [1, 2, 3]),
        ("none", None),
        ("no hourly", mutate(lambda p: p.pop("hourly"))),
        ("hourly not dict", mutate(lambda p: p.__setitem__("hourly", [])) ),
        ("no time", mutate(lambda p: p["hourly"].pop("time"))),
        ("time not list", mutate(lambda p: p["hourly"].__setitem__("time", "x"))),
        ("empty time", mutate(lambda p: p["hourly"].__setitem__("time", []))),
        ("iso time strings", mutate(lambda p: p["hourly"].__setitem__(
            "time", [f"2026-11-25T{h % 24:02d}:00" for h in range(N_HOURS)]))),
        ("float time", mutate(lambda p: p["hourly"].__setitem__(
            "time", [float(t) for t in p["hourly"]["time"]]))),
        ("bool time", mutate(lambda p: p["hourly"]["time"].__setitem__(3, True))),
        ("duplicate time", mutate(lambda p: p["hourly"]["time"].__setitem__(5, ts(4)))),
        ("decreasing time", mutate(lambda p: p["hourly"]["time"].reverse())),
        ("missing variable", mutate(lambda p: p["hourly"].pop("visibility"))),
        ("array not list", mutate(lambda p: p["hourly"].__setitem__("precipitation", "0"))),
        ("array too short", mutate(lambda p: p["hourly"]["precipitation"].pop())),
        ("array too long", mutate(lambda p: p["hourly"]["uv_index"].append(1.0))),
        ("string value", mutate(lambda p: p["hourly"]["precipitation"].__setitem__(10, "5"))),
        ("bool value", mutate(lambda p: p["hourly"]["wind_gusts_10m"].__setitem__(10, True))),
        ("list value", mutate(lambda p: p["hourly"]["snowfall"].__setitem__(10, [1]))),
        ("probability wrong length", mutate(lambda p: p["hourly"]["precipitation_probability"].pop())),
    ]


class TestStructuralFailures:
    @pytest.mark.parametrize("label,payload", _mutations(), ids=[m[0] for m in _mutations()])
    def test_structural_problem_fails_without_alerts(self, label: str, payload: object) -> None:
        put_alert = isinstance(payload, dict) and "hourly" in payload
        if put_alert and isinstance(payload["hourly"], dict) and payload["hourly"].get("temperature_2m"):
            try:
                payload["hourly"]["temperature_2m"][10] = 45.0   # would raise an alert if parsed
            except (IndexError, TypeError):
                pass
        result = run(payload)
        assert result.ok is False and result.alerts == []
        assert result.error

    def test_failures_are_not_cached(self) -> None:
        bad = make_payload()
        bad["hourly"]["time"] = []
        with Env(bad) as env:
            provider = om.OpenMeteoProvider()
            assert provider.fetch_alerts(-16.4, -71.55).ok is False
            assert provider.fetch_alerts(-16.4, -71.55).ok is False
            assert env.get.call_count == 2
            env.get.return_value = mock_response(make_payload())
            assert provider.fetch_alerts(-16.4, -71.55).ok is True
            assert env.get.call_count == 3

    def test_http_errors_and_exceptions_never_raise(self) -> None:
        import httpx

        for exc in (httpx.ConnectTimeout("t"), RuntimeError(""), ValueError("bad json")):
            result = run(exc)
            assert isinstance(result, ProviderResult)
            assert result.ok is False and result.alerts == [] and result.error
        with Env(make_payload()) as env:
            resp = mock_response(make_payload())
            resp.raise_for_status.side_effect = httpx.HTTPStatusError(
                "HTTP 500", request=MagicMock(), response=MagicMock()
            )
            env.get.return_value = resp
            assert om.OpenMeteoProvider().fetch_alerts(1.0, 1.0).ok is False

    def test_parse_helper_raises_value_error_only_for_structural_problems(self) -> None:
        with pytest.raises(ValueError):
            om.parse_open_meteo_response({"hourly": {}}, 0, 0)
        alerts = om.parse_open_meteo_response(load_fixture(), -16.4, -71.55, now=fake_now())
        assert alerts and all(isinstance(a, HazardAlert) for a in alerts)


# ---------------------------------------------------------------------------
# Cache: 0.01 degree cell, precise query, failures and refresh
# ---------------------------------------------------------------------------

class TestCache:
    def test_cells_split_at_a_boundary(self) -> None:
        assert cell_key(-16.4099, -71.55, 0.01) != cell_key(-16.4101, -71.55, 0.01)
        assert om.OpenMeteoProvider._cache_key(-16.4099, -71.55) != om.OpenMeteoProvider._cache_key(
            -16.4101, -71.55
        )
        assert om.OpenMeteoProvider._cache_key(-71.5501, -16.1) != om.OpenMeteoProvider._cache_key(
            -71.5499, -16.1
        )
        assert om.OpenMeteoProvider._cache_key(10.0, 20.0) == om.OpenMeteoProvider._cache_key(
            10.0049, 20.0049
        )

    def test_coordinates_across_a_boundary_are_fetched_separately(self) -> None:
        with Env(make_payload()) as env:
            provider = om.OpenMeteoProvider()
            provider.fetch_alerts(-16.4099, -71.55)
            provider.fetch_alerts(-16.4101, -71.55)
            assert env.get.call_count == 2

    def test_same_cell_shares_one_request_made_with_the_first_coordinates(self) -> None:
        with Env(make_payload()) as env:
            provider = om.OpenMeteoProvider()
            provider.fetch_alerts(-16.4012, -71.5512)
            provider.fetch_alerts(-16.4088, -71.5588)
            assert env.get.call_count == 1
            params = env.get.call_args.kwargs["params"]
            assert (params["latitude"], params["longitude"]) == (-16.4012, -71.5512)

    def test_points_003_degrees_apart_do_not_share(self) -> None:
        with Env(make_payload()) as env:
            provider = om.OpenMeteoProvider()
            provider.fetch_alerts(-16.40, -71.55)
            provider.fetch_alerts(-16.43, -71.55)
            assert env.get.call_count == 2

    def test_cached_forecast_is_re_evaluated_against_the_current_clock(self) -> None:
        payload = make_payload()
        put(payload, "precipitation", 10, 20.0)
        with Env(payload) as env:
            provider = om.OpenMeteoProvider()
            assert "lluvia_intensa" in by_hazard(provider.fetch_alerts(1.0, 1.0))
            env.now_h = 20            # the hour has passed; same cached data
            assert "lluvia_intensa" not in by_hazard(provider.fetch_alerts(1.0, 1.0))
            assert env.get.call_count == 1

    def test_refresh_bypasses_the_cache_and_repopulates_it(self) -> None:
        with Env(make_payload()) as env:
            provider = om.OpenMeteoProvider()
            provider.fetch_alerts(1.0, 1.0)
            provider.fetch_alerts(1.0, 1.0)
            assert env.get.call_count == 1
            provider.fetch_alerts(1.0, 1.0, refresh=True)
            assert env.get.call_count == 2
            provider.fetch_alerts(1.0, 1.0, refresh=True)
            assert env.get.call_count == 3
            provider.fetch_alerts(1.0, 1.0)
            assert env.get.call_count == 3
            provider.fetch_current_weather(1.0, 1.0, refresh=True)
            assert env.get.call_count == 4

    def test_signature_accepts_refresh(self) -> None:
        import inspect

        assert "refresh" in inspect.signature(om.OpenMeteoProvider.fetch_alerts).parameters
        assert "refresh" in inspect.signature(om.OpenMeteoProvider.fetch_current_weather).parameters

    def test_covers_every_country(self) -> None:
        provider = om.OpenMeteoProvider()
        assert provider.covers("PE") and provider.covers("ZZ") and provider.name == "open_meteo"


# ---------------------------------------------------------------------------
# Current weather
# ---------------------------------------------------------------------------

class TestCurrentWeather:
    def _current(self, data: object, lat: float = -16.4, lon: float = -71.55, now_h: float = NOW_H) -> CurrentWeather:
        with Env(data, now_h):
            return om.OpenMeteoProvider().fetch_current_weather(lat, lon)

    def test_fixture_values(self) -> None:
        cw = self._current(load_fixture())
        assert cw.status == "ok" and cw.source == "open_meteo" and cw.error is None
        assert cw.observed_at == iso(5)
        assert cw.temperature_c == 17.3 and cw.apparent_temperature_c == 15.9
        assert cw.relative_humidity_pct == 41 and cw.weather_code == 2
        assert cw.is_day is True
        assert cw.wind_speed_kmh == 12.4 and cw.wind_gusts_kmh == 21.6
        assert (cw.temp_max_c, cw.temp_min_c) == (24.1, 8.2)
        assert cw.scope == "area" and cw.resolution_km == 11
        assert cw.grid_distance_km == 0.0

    def test_daily_entry_containing_now_is_used(self) -> None:
        assert self._current(load_fixture(), now_h=30).temp_max_c == 25.0       # day 2
        assert self._current(load_fixture(), now_h=30).temp_min_c == 7.9
        assert self._current(load_fixture(), now_h=24 * 3 + 6).temp_max_c == 22.0
        assert self._current(load_fixture(), now_h=24 * 4 + 6).temp_max_c is None   # after the last day
        assert self._current(load_fixture(), now_h=-3).temp_min_c is None          # before the first

    def test_grid_distance_is_haversine_to_the_response_point(self) -> None:
        cw = self._current(load_fixture(), lat=-16.45, lon=-71.60)
        expected = round(haversine_km(-16.45, -71.60, -16.4, -71.55), 1)
        assert cw.grid_distance_km == expected and expected > 5

    def test_shares_the_cached_forecast(self) -> None:
        with Env(load_fixture()) as env:
            provider = om.OpenMeteoProvider()
            provider.fetch_alerts(-16.4, -71.55)
            cw = provider.fetch_current_weather(-16.4, -71.55)
            assert cw.status == "ok"
            assert env.get.call_count == 1
        with Env(load_fixture()) as env:
            provider = om.OpenMeteoProvider()
            provider.fetch_current_weather(-16.4, -71.55)
            provider.fetch_alerts(-16.4, -71.55)
            assert env.get.call_count == 1

    @pytest.mark.parametrize("mutation", [
        lambda p: p.pop("current"),
        lambda p: p.__setitem__("current", "oops"),
        lambda p: p["current"].pop("temperature_2m"),
        lambda p: p["current"].__setitem__("temperature_2m", None),
        lambda p: p["current"].__setitem__("temperature_2m", float("nan")),
        lambda p: p["current"].__setitem__("temperature_2m", "21"),
        lambda p: p["current"].__setitem__("temperature_2m", True),
    ])
    def test_unusable_current_block_is_unavailable_not_calm(self, mutation) -> None:
        payload = make_payload()
        mutation(payload)
        cw = self._current(payload)
        assert cw.status == "unavailable" and cw.error
        assert cw.temperature_c is None and cw.source == "open_meteo"
        # alerts from the same response are unaffected
        assert run(payload).ok is True

    def test_optional_fields_default_to_none(self) -> None:
        payload = make_payload()
        payload["current"] = {"temperature_2m": 12.0}
        del payload["daily"]
        cw = self._current(payload)
        assert cw.status == "ok" and cw.temperature_c == 12.0
        assert cw.observed_at is None and cw.weather_code is None and cw.is_day is None
        assert cw.wind_speed_kmh is None and cw.temp_max_c is None and cw.temp_min_c is None

    def test_failure_is_unavailable_with_error_and_never_raises(self) -> None:
        cw = self._current(RuntimeError("network down"))
        assert cw.status == "unavailable" and "network down" in cw.error
        bad = make_payload()
        bad["hourly"]["time"] = [3, 2, 1]
        cw = self._current(bad)
        assert cw.status == "unavailable" and cw.error

    def test_is_day_zero_is_night(self) -> None:
        payload = make_payload()
        payload["current"]["is_day"] = 0
        assert self._current(payload).is_day is False


# ---------------------------------------------------------------------------
# Property tests
# ---------------------------------------------------------------------------

_VALUE = st.one_of(
    st.none(),
    st.floats(min_value=-5, max_value=120, allow_nan=False, allow_infinity=False),
    st.just(float("nan")),
)


@settings(max_examples=60, deadline=None)
@given(
    rain=st.lists(_VALUE, min_size=N_HOURS, max_size=N_HOURS),
    drop=st.sets(st.integers(min_value=0, max_value=N_HOURS - 1), max_size=6),
    now_h=st.integers(min_value=0, max_value=40),
)
def test_property_rain_and_flood_match_a_brute_force_evaluation(rain, drop, now_h) -> None:
    payload = make_payload()
    payload["hourly"]["precipitation"] = list(rain)
    keep = [i for i in range(N_HOURS) if i not in drop]
    for key, values in payload["hourly"].items():
        payload["hourly"][key] = [values[i] for i in keep]
    times = payload["hourly"]["time"]
    values = [None if (v is None or math.isnan(v)) else v for v in payload["hourly"]["precipitation"]]

    now_ts = ts(now_h)
    limit = now_ts + 72 * 3600
    future = [(t, v) for t, v in zip(times, values) if t > now_ts and t - 3600 < limit]

    result = run(payload, now_h=now_h)
    assert isinstance(result, ProviderResult)
    found = by_hazard(result)

    usable = [v for _, v in future if v is not None]
    expected_rain = max((om._precip_level(v) for v in usable), default=0)
    assert (found["lluvia_intensa"].level if "lluvia_intensa" in found else 0) == min(expected_rain, 3)

    sums = []
    for i in range(len(future) - 5):
        chunk = future[i:i + 6]
        if any(v is None for _, v in chunk):
            continue
        if any(b[0] - a[0] != 3600 for a, b in zip(chunk, chunk[1:])):
            continue
        sums.append(round(sum(v for _, v in chunk), 6))
    expected_flood = max((om._flood_level_from_sum(s) for s in sums), default=0)
    assert (found["inundacion"].level if "inundacion" in found else 0) == expected_flood

    for a in result.alerts:
        assert a.kind == "estimated" and 1 <= a.level <= 3
        assert a.starts_at <= a.peak_starts_at <= a.peak_ends_at <= a.ends_at
        assert a.intensity == {1: "moderate", 2: "high", 3: "extreme"}[a.level]
        assert _WORD[a.level] in a.title.split(": ", 1)[1]
    ids = [a.id for a in result.alerts]
    assert len(ids) == len(set(ids))


@settings(max_examples=60, deadline=None)
@given(
    temps=st.lists(_VALUE, min_size=N_HOURS, max_size=N_HOURS),
    gusts=st.lists(_VALUE, min_size=N_HOURS, max_size=N_HOURS),
)
def test_property_provider_never_raises_and_titles_match_levels(temps, gusts) -> None:
    payload = make_payload()
    payload["hourly"]["temperature_2m"] = list(temps)
    payload["hourly"]["wind_gusts_10m"] = list(gusts)
    result = run(payload)
    assert result.ok in (True, False)
    for a in result.alerts:
        assert 1 <= a.level <= 3
        tail = a.title.split(": ", 1)[1]
        for word in _WORD.values():
            if word != _WORD[a.level]:
                assert word not in tail
        assert "heat wave" not in a.title.lower()
