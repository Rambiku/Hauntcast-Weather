# tests/test_m7_place_levels.py
"""M7 · The place-level rule shared with the browser.

Every case of tests/fixtures/place_level_cases.json runs here (the frontend runs the
same file), plus Hypothesis properties of the rule.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given, settings as hyp_settings, strategies as st

from integrations.weather_providers.base import HazardAlert
from services import alert_engine
from services.notification_service import (
    Reading,
    evaluate_reading,
    is_complete,
    reading_from_alerts_result,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "place_level_cases.json"
DATA = json.loads(FIXTURE.read_text(encoding="utf-8"))
CASES = DATA["cases"]


def reading_from_case(compact: dict) -> Reading:
    return Reading(
        ok=bool(compact["ok"]),
        overall_level=compact.get("overall_level"),
        alert_levels=tuple(compact.get("alert_levels", [])),
        sources=dict(compact.get("sources", {})),
        simulated=bool(compact.get("simulated", False)),
    )


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shared_case(case):
    decision = evaluate_reading(case["reference"], reading_from_case(case["reading"]))
    assert decision.action == case["action"]
    assert decision.reference == case["reference_after"]


def test_fixture_declares_the_auxiliary_sources_the_code_ignores():
    from services.notification_service import AUXILIARY_SOURCES

    assert set(DATA["relevant_sources_exclude"]) == set(AUXILIARY_SOURCES)


def test_fixture_covers_every_action():
    assert {c["action"] for c in CASES} == {"establish", "rise", "lower", "keep", "ignore"}


# ---------------------------------------------------------------------------
# reading_from_alerts_result
# ---------------------------------------------------------------------------
def make_alert(level: int, source: str = "senamhi") -> HazardAlert:
    return HazardAlert(
        id=f"{source}-{level}",
        source=source,
        kind="official",
        hazard="lluvia_intensa",
        level=level,
        title="t",
        description="d",
        starts_at=None,
        ends_at=None,
        area_name=None,
        source_url=None,
        official_recommendation=None,
    )


class TestReadingFromAlertsResult:
    def test_complete_result(self):
        result = alert_engine.AlertsResult(
            alerts=[make_alert(3)],
            sources_status=[
                alert_engine.SourceStatus("senamhi", True, None),
                alert_engine.SourceStatus("open_meteo", True, None),
            ],
            overall_level=3,
        )
        reading = reading_from_alerts_result(result)
        assert reading.ok and not reading.simulated
        assert reading.overall_level == 3 and reading.alert_levels == (3,)
        assert reading.sources == {"senamhi": True, "open_meteo": True}
        assert is_complete(reading)
        assert evaluate_reading(1, reading).action == "rise"

    def test_failed_source_makes_it_degraded_and_the_unknown_floor_is_not_a_rise(self):
        result = alert_engine.AlertsResult(
            alerts=[],
            sources_status=[
                alert_engine.SourceStatus("senamhi", False, "timeout"),
                alert_engine.SourceStatus("open_meteo", True, None),
            ],
            overall_level=2,  # the engine's "unknown never lowers risk" floor
        )
        reading = reading_from_alerts_result(result)
        assert not is_complete(reading)
        decision = evaluate_reading(0, reading)
        assert decision.action == "keep" and decision.reference == 0

    def test_a_source_reported_twice_is_ok_only_if_both_are_ok(self):
        result = alert_engine.AlertsResult(
            alerts=[],
            sources_status=[
                alert_engine.SourceStatus("open_meteo", True, None),
                alert_engine.SourceStatus("open_meteo", False, "malformed"),
            ],
            overall_level=2,
        )
        assert reading_from_alerts_result(result).sources == {"open_meteo": False}

    def test_no_sources_is_not_complete(self):
        result = alert_engine.AlertsResult(alerts=[], sources_status=[], overall_level=2)
        assert not is_complete(reading_from_alerts_result(result))


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------
levels = st.integers(min_value=0, max_value=4)
junk = st.one_of(st.none(), st.text(max_size=3), st.integers(min_value=-5, max_value=9), st.booleans(), st.floats(allow_nan=True))
source_names = st.sampled_from(["senamhi", "nws", "open_meteo", "usgs", "recommendations", "emergency_numbers"])

readings = st.builds(
    Reading,
    ok=st.booleans(),
    overall_level=st.one_of(levels, junk),
    alert_levels=st.lists(st.one_of(levels, junk), max_size=6).map(tuple),
    sources=st.dictionaries(source_names, st.booleans(), max_size=5),
    simulated=st.booleans(),
)
references = st.one_of(st.none(), levels)
SETTINGS = hyp_settings(max_examples=300, deadline=None)


def degraded_or_failed(reading: Reading) -> bool:
    return not is_complete(reading)


@given(references, readings)
@SETTINGS
def test_a_reference_never_decreases_through_a_degraded_or_failed_reading(reference, reading):
    if not degraded_or_failed(reading):
        return
    decision = evaluate_reading(reference, reading)
    if reference is not None:
        assert decision.reference is not None and decision.reference >= reference
        assert decision.action in ("rise", "keep", "ignore")


@given(references, readings)
@SETTINGS
def test_simulated_or_failed_readings_never_change_anything(reference, reading):
    if reading.ok and not reading.simulated:
        return
    decision = evaluate_reading(reference, reading)
    assert decision.action == "ignore" and decision.reference == reference


@given(references, readings)
@SETTINGS
def test_only_rise_can_notify_and_it_is_a_strict_increase(reference, reading):
    decision = evaluate_reading(reference, reading)
    if decision.action == "rise":
        assert reference is not None
        assert decision.reference is not None and decision.reference > reference
    else:
        # every other action leaves the reference at the value it had or at the reading's own level
        if decision.action in ("keep", "ignore"):
            assert decision.reference == reference
        if decision.action == "lower":
            assert reference is not None and decision.reference < reference


@given(references, readings)
@SETTINGS
def test_evaluate_reading_is_deterministic(reference, reading):
    assert evaluate_reading(reference, reading) == evaluate_reading(reference, reading)


@given(references, readings)
@SETTINGS
def test_value_is_a_valid_level_whenever_the_reference_changes(reference, reading):
    decision = evaluate_reading(reference, reading)
    if decision.action in ("establish", "rise", "lower"):
        assert isinstance(decision.reference, int) and not isinstance(decision.reference, bool)
        assert 0 <= decision.reference <= 4
        assert decision.value == decision.reference
    assert decision.reference is None or 0 <= decision.reference <= 4


@given(references, readings)
@SETTINGS
def test_a_lowering_requires_a_complete_reading(reference, reading):
    decision = evaluate_reading(reference, reading)
    if decision.action == "lower":
        assert is_complete(reading)


@given(levels, readings)
@SETTINGS
def test_auxiliary_sources_never_change_the_decision(reference, reading):
    without = Reading(
        ok=reading.ok,
        overall_level=reading.overall_level,
        alert_levels=reading.alert_levels,
        sources={k: v for k, v in reading.sources.items() if k not in ("recommendations", "emergency_numbers")},
        simulated=reading.simulated,
    )
    assert evaluate_reading(reference, reading) == evaluate_reading(reference, without)


def test_replaying_the_same_reading_after_a_rise_is_not_a_rise():
    reading = Reading(ok=True, overall_level=3, alert_levels=(3,), sources={"senamhi": True})
    first = evaluate_reading(1, reading)
    assert first.action == "rise"
    second = evaluate_reading(first.reference, reading)
    assert second.action == "keep" and second.reference == 3
