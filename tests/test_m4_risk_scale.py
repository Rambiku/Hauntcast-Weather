"""M4 risk scale: example-based tests for the source-to-Skull-Scale mappers.

Sections:
- TestSenamhiLevel / TestSenamhiRiverLevel / TestNwsLevel: documented mappings.
- TestFormatTolerance: whitespace and case are ignored.
- TestUnknownInput: invalid input maps to UNKNOWN_LEVEL as a plain int.
- TestRiverVsNivel: the river layer is mapped by color, never by NIVEL.
- TestFloors: lower bounds of each mapper.

No network, Supabase or Django client is used.
"""

from __future__ import annotations

import math

import pytest
from hypothesis import assume, given, settings, strategies as st

from services.risk_scale import (
    _NWS_SEVERITIES,
    _SENAMHI_LEVELS,
    _SENAMHI_RIVER_COLORS,
    _normalize,
    MAX_ESTIMATED_LEVEL,
    MAX_LEVEL,
    MIN_LEVEL,
    UNKNOWN_LEVEL,
    cap_estimated,
    nws_level,
    senamhi_level,
    senamhi_river_level,
)

UNKNOWN_INPUTS = [None, "", "Nivel 5", "nivel", "garbage", 3, 2.5, True, b"nivel 1", [], {}]

ALL_MAPPERS = [senamhi_level, senamhi_river_level, nws_level]


class TestSenamhiLevel:
    @pytest.mark.parametrize(
        ("nivel", "expected"),
        [("Nivel 1", 1), ("Nivel 2", 2), ("Nivel 3", 3), ("Nivel 4", 4)],
    )
    def test_documented_mapping(self, nivel: str, expected: int) -> None:
        assert senamhi_level(nivel) == expected


class TestSenamhiRiverLevel:
    @pytest.mark.parametrize(
        ("color", "expected"),
        [("AMARILLO", 2), ("NARANJA", 3), ("ROJO", 4)],
    )
    def test_documented_mapping(self, color: str, expected: int) -> None:
        assert senamhi_river_level(color) == expected


class TestNwsLevel:
    @pytest.mark.parametrize(
        ("severity", "expected"),
        [("Minor", 1), ("Moderate", 2), ("Severe", 3), ("Extreme", 4), ("Unknown", 2)],
    )
    def test_documented_mapping(self, severity: str, expected: int) -> None:
        assert nws_level(severity) == expected


class TestFormatTolerance:
    @pytest.mark.parametrize(
        ("func", "dirty", "clean"),
        [
            (senamhi_level, "  nivel 3 ", "Nivel 3"),
            (senamhi_level, "NIVEL 3", "Nivel 3"),
            (senamhi_river_level, "rojo\n", "ROJO"),
            (nws_level, " Severe ", "Severe"),
        ],
    )
    def test_dirty_equals_clean(self, func, dirty: str, clean: str) -> None:
        assert func(dirty) == func(clean)
        assert func(dirty) != UNKNOWN_LEVEL or func(clean) == UNKNOWN_LEVEL


class TestUnknownInput:
    @pytest.mark.parametrize("func", ALL_MAPPERS)
    @pytest.mark.parametrize("value", UNKNOWN_INPUTS)
    def test_returns_unknown_level_as_plain_int(self, func, value: object) -> None:
        result = func(value)
        assert result == UNKNOWN_LEVEL
        assert type(result) is int

    @pytest.mark.parametrize("func", ALL_MAPPERS)
    @pytest.mark.parametrize("value", UNKNOWN_INPUTS)
    def test_result_within_scale(self, func, value: object) -> None:
        assert MIN_LEVEL <= func(value) <= MAX_LEVEL


class TestRiverVsNivel:
    @pytest.mark.parametrize("value", ["1", "2", "Nivel 2"])
    def test_river_rejects_nivel_values(self, value: str) -> None:
        assert senamhi_river_level(value) == UNKNOWN_LEVEL

    def test_same_text_differs_between_layers(self) -> None:
        assert senamhi_river_level("Nivel 2") == UNKNOWN_LEVEL
        assert senamhi_level("Nivel 2") == 2


class TestFloors:
    @pytest.mark.parametrize("value", ["Nivel 1", "Nivel 2", "nope", None, 0])
    def test_senamhi_level_never_min(self, value: object) -> None:
        assert senamhi_level(value) != MIN_LEVEL

    @pytest.mark.parametrize("value", ["Minor", "Unknown", "nope", None, 0])
    def test_nws_level_never_min(self, value: object) -> None:
        assert nws_level(value) != MIN_LEVEL

    @pytest.mark.parametrize("value", ["AMARILLO", "NARANJA", "ROJO", "verde", None, "1"])
    def test_river_level_at_least_two(self, value: object) -> None:
        assert senamhi_river_level(value) >= 2


INT_CASES = [(3, 3), (4, 3), (10, 3), (2, 2), (0, 0), (-1, 0)]
FLOAT_CASES = [(3.0, 3), (4.0, 3), (-1.0, 0), (2.0, 2)]
CAP_UNKNOWN_INPUTS = [
    2.5,
    float("nan"),
    float("inf"),
    float("-inf"),
    True,
    False,
    None,
    "3",
    b"3",
    [],
    {},
]


class TestCapEstimated:
    def test_max_estimated_level_is_three(self) -> None:
        assert MAX_ESTIMATED_LEVEL == 3

    @pytest.mark.parametrize(("value", "expected"), INT_CASES)
    def test_integers(self, value: int, expected: int) -> None:
        assert cap_estimated(value) == expected

    @pytest.mark.parametrize(("value", "expected"), FLOAT_CASES)
    def test_whole_number_floats_behave_like_ints(self, value: float, expected: int) -> None:
        assert cap_estimated(value) == expected
        assert cap_estimated(value) == cap_estimated(int(value))

    @pytest.mark.parametrize("value", CAP_UNKNOWN_INPUTS)
    def test_unknown_input_returns_unknown_level(self, value: object) -> None:
        assert cap_estimated(value) == UNKNOWN_LEVEL

    @pytest.mark.parametrize(
        "value",
        [v for v, _ in INT_CASES] + [v for v, _ in FLOAT_CASES] + CAP_UNKNOWN_INPUTS,
    )
    def test_result_is_plain_int(self, value: object) -> None:
        assert type(cap_estimated(value)) is int

    def test_estimated_never_reaches_level_four(self) -> None:
        assert cap_estimated(4) <= MAX_ESTIMATED_LEVEL
        assert cap_estimated(1000) == MAX_ESTIMATED_LEVEL


# --- Property-based tests (Hypothesis) -------------------------------------

ANY_INPUT = st.one_of(
    st.text(),
    st.none(),
    st.integers(),
    st.floats(),
    st.booleans(),
    st.binary(),
    st.lists(st.text()),
    st.dictionaries(st.text(), st.text()),
)

ALL_FUNCS = [senamhi_level, senamhi_river_level, nws_level, cap_estimated]
TEXT_FUNCS_AND_TABLES = [
    (senamhi_level, _SENAMHI_LEVELS),
    (senamhi_river_level, _SENAMHI_RIVER_COLORS),
    (nws_level, _NWS_SEVERITIES),
]


# Feature: m4-risk-scale, Property 1: totality and range
@settings(max_examples=200)
@given(value=ANY_INPUT)
def test_property_totality_and_range(value: object) -> None:
    for func in ALL_FUNCS:
        result = func(value)
        assert type(result) is int
        assert MIN_LEVEL <= result <= MAX_LEVEL


# Feature: m4-risk-scale, Property 2: unknown input never lowers the risk
@settings(max_examples=200)
@given(value=ANY_INPUT)
def test_property_unknown_senamhi_level(value: object) -> None:
    assume(_normalize(value) not in _SENAMHI_LEVELS)
    assert senamhi_level(value) == UNKNOWN_LEVEL


# Feature: m4-risk-scale, Property 2: unknown input never lowers the risk
@settings(max_examples=200)
@given(value=ANY_INPUT)
def test_property_unknown_senamhi_river_level(value: object) -> None:
    assume(_normalize(value) not in _SENAMHI_RIVER_COLORS)
    assert senamhi_river_level(value) == UNKNOWN_LEVEL


# Feature: m4-risk-scale, Property 2: unknown input never lowers the risk
@settings(max_examples=200)
@given(value=ANY_INPUT)
def test_property_unknown_nws_level(value: object) -> None:
    assume(_normalize(value) not in _NWS_SEVERITIES)
    assert nws_level(value) == UNKNOWN_LEVEL


# Feature: m4-risk-scale, Property 3: format tolerance
@settings(max_examples=200)
@given(
    pair=st.sampled_from(TEXT_FUNCS_AND_TABLES),
    data=st.data(),
    left=st.text(alphabet=" \t"),
    right=st.text(alphabet=" \t"),
    transform=st.sampled_from([str.lower, str.upper, str.title, str.swapcase]),
)
def test_property_format_tolerance(pair, data, left: str, right: str, transform) -> None:
    func, table = pair
    key = data.draw(st.sampled_from(sorted(table)))
    dirty = left + transform(key) + right
    assert func(dirty) == table[key]


INTEGRAL = st.one_of(
    st.integers(min_value=-(10**6), max_value=10**6),
    st.integers(min_value=-(10**6), max_value=10**6).map(float),
)


# Feature: m4-risk-scale, Property 4: cap_estimated is bounded, idempotent, monotonic and float/int consistent
@settings(max_examples=200)
@given(x=INTEGRAL)
def test_property_cap_estimated_bounded(x: float) -> None:
    result = cap_estimated(x)
    assert MIN_LEVEL <= result <= MAX_ESTIMATED_LEVEL
    assert type(result) is int


# Feature: m4-risk-scale, Property 4: cap_estimated is bounded, idempotent, monotonic and float/int consistent
@settings(max_examples=200)
@given(x=INTEGRAL)
def test_property_cap_estimated_idempotent(x: float) -> None:
    assert cap_estimated(cap_estimated(x)) == cap_estimated(x)


# Feature: m4-risk-scale, Property 4: cap_estimated is bounded, idempotent, monotonic and float/int consistent
@settings(max_examples=200)
@given(x=INTEGRAL, y=INTEGRAL)
def test_property_cap_estimated_monotonic(x: float, y: float) -> None:
    assume(x <= y)
    assert cap_estimated(x) <= cap_estimated(y)


# Feature: m4-risk-scale, Property 4: cap_estimated is bounded, idempotent, monotonic and float/int consistent
@settings(max_examples=200)
@given(n=st.integers(min_value=-(10**6), max_value=10**6))
def test_property_cap_estimated_float_int_consistency(n: int) -> None:
    assert cap_estimated(float(n)) == cap_estimated(n)


# Feature: m4-risk-scale, Property 4: cap_estimated is bounded, idempotent, monotonic and float/int consistent
@settings(max_examples=200)
@given(f=st.floats(allow_nan=True, allow_infinity=True))
def test_property_cap_estimated_non_integral_floats_unknown(f: float) -> None:
    assume(not (math.isfinite(f) and f.is_integer()))
    assert cap_estimated(f) == UNKNOWN_LEVEL


# Feature: m4-risk-scale, Property 4: cap_estimated is bounded, idempotent, monotonic and float/int consistent
@settings(max_examples=200)
@given(n=st.integers(min_value=0, max_value=10**6))
def test_property_cap_estimated_never_reaches_four(n: int) -> None:
    assert cap_estimated(n) < MAX_LEVEL


NWS_ORDER = ["minor", "moderate", "severe", "extreme"]
SENAMHI_ORDER = ["nivel 1", "nivel 2", "nivel 3", "nivel 4"]
RIVER_ORDER = ["amarillo", "naranja", "rojo"]


# Feature: m4-risk-scale, Property 5: mapping tables are monotonic
def test_property_mapping_tables_monotonic() -> None:
    nws = [nws_level(label) for label in NWS_ORDER]
    senamhi = [senamhi_level(label) for label in SENAMHI_ORDER]
    river = [senamhi_river_level(label) for label in RIVER_ORDER]
    assert nws == sorted(nws)
    assert senamhi == sorted(senamhi)
    assert river == sorted(river)


# Feature: m4-risk-scale, Property 5: mapping tables are monotonic
@settings(max_examples=200)
@given(
    pair=st.tuples(st.sampled_from(NWS_ORDER), st.sampled_from(NWS_ORDER)).filter(
        lambda p: NWS_ORDER.index(p[0]) <= NWS_ORDER.index(p[1])
    )
)
def test_property_nws_monotonic_pairs(pair: tuple[str, str]) -> None:
    a, b = pair
    assert nws_level(a) <= nws_level(b)


# Feature: m4-risk-scale, Property 6: floors per function
@settings(max_examples=200)
@given(value=ANY_INPUT)
def test_property_senamhi_level_floor(value: object) -> None:
    assert senamhi_level(value) != MIN_LEVEL
    assert senamhi_level(value) >= 1


# Feature: m4-risk-scale, Property 6: floors per function
@settings(max_examples=200)
@given(value=ANY_INPUT)
def test_property_nws_level_floor(value: object) -> None:
    assert nws_level(value) != MIN_LEVEL
    assert nws_level(value) >= 1


# Feature: m4-risk-scale, Property 6: floors per function
@settings(max_examples=200)
@given(value=ANY_INPUT)
def test_property_senamhi_river_level_floor(value: object) -> None:
    assert senamhi_river_level(value) >= 2
