# tests/test_m2_properties.py
"""Property-based tests for M2 · Ubicación pure functions.

All properties use Hypothesis and run a minimum of 100 examples each.
"""
from __future__ import annotations

import time

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.locations.cache import (
    PLACE_CELL_DEG,
    LocationCache,
    TTL_SECONDS,
    normalize_query,
    round_coords,
)
from integrations.weather_providers.geo import cell_key


# Feature: m2-ubicacion, Property 1: round_coords returns the centre of the 0.1 degree place cell, within 0.05° and multiples of 0.05
@given(
    lat=st.floats(min_value=-90, max_value=90, allow_nan=False, allow_infinity=False),
    lon=st.floats(min_value=-180, max_value=180, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=200)
def test_round_coords_within_tolerance(lat: float, lon: float) -> None:
    r_lat, r_lon = round_coords(lat, lon)
    assert abs(r_lat - lat) <= PLACE_CELL_DEG / 2 + 1e-9
    assert abs(r_lon - lon) <= PLACE_CELL_DEG / 2 + 1e-9
    # Cell centre: an odd multiple of 0.05 within float tolerance
    assert abs((r_lat / PLACE_CELL_DEG - 0.5) - round(r_lat / PLACE_CELL_DEG - 0.5)) < 1e-6
    assert abs((r_lon / PLACE_CELL_DEG - 0.5) - round(r_lon / PLACE_CELL_DEG - 0.5)) < 1e-6
    # The centre belongs to the same cell as the input.
    assert cell_key(r_lat, r_lon, PLACE_CELL_DEG) == cell_key(lat, lon, PLACE_CELL_DEG)


# Feature: m2-ubicacion, Property 2: round_coords is idempotent
@given(
    lat=st.floats(min_value=-90, max_value=90, allow_nan=False, allow_infinity=False),
    lon=st.floats(min_value=-180, max_value=180, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=200)
def test_round_coords_idempotent(lat: float, lon: float) -> None:
    once = round_coords(lat, lon)
    twice = round_coords(*once)
    assert once == twice


# Feature: m2-ubicacion, Property 3: normalize_query is idempotent
@given(q=st.text())
@settings(max_examples=200)
def test_normalize_query_idempotent(q: str) -> None:
    assert normalize_query(normalize_query(q)) == normalize_query(q)


# Feature: m2-ubicacion, Property 4: normalize_query produces lowercase stripped output
@given(q=st.text())
@settings(max_examples=200)
def test_normalize_query_lowercase_stripped(q: str) -> None:
    result = normalize_query(q)
    assert result == q.strip().lower()


# Feature: m2-ubicacion, Property 5: cache expiry invariant
@given(age=st.floats(min_value=TTL_SECONDS + 1, max_value=10000, allow_nan=False, allow_infinity=False))
@settings(max_examples=100)
def test_cache_expired_entries_always_detected(age: float) -> None:
    cache = LocationCache()
    entry = {"value": {}, "ts": time.monotonic() - age}
    assert cache._is_expired(entry) is True


@given(age=st.floats(min_value=0, max_value=TTL_SECONDS / 2 - 1, allow_nan=False, allow_infinity=False))
@settings(max_examples=100)
def test_cache_fresh_entries_never_expired(age: float) -> None:
    cache = LocationCache()
    entry = {"value": {}, "ts": time.monotonic() - age}
    assert cache._is_expired(entry) is False


def test_place_cell_is_coarser_than_risk_cell() -> None:
    """Points 0.03 degrees apart share a place cell but not a risk cell key."""
    from integrations.weather_providers.geo import point_key

    assert PLACE_CELL_DEG == 0.1
    assert round_coords(-16.405, -71.537) == round_coords(-16.435, -71.537)
    assert point_key(-16.405, -71.537, 4) != point_key(-16.435, -71.537, 4)


def test_place_cells_split_at_the_boundary() -> None:
    """Either side of a 0.1 degree boundary maps to a different place cell."""
    assert round_coords(-16.4001, -71.5) != round_coords(-16.3999, -71.5)
