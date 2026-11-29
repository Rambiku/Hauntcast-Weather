# tests/test_m2_properties.py
"""Property-based tests for M2 · Ubicación pure functions.

All properties use Hypothesis and run a minimum of 100 examples each.
"""
from __future__ import annotations

import time

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.locations.cache import LocationCache, TTL_SECONDS, normalize_query, round_coords


# Feature: m2-ubicacion, Property 1: round_coords produces values within 0.025° and multiples of 0.05
@given(
    lat=st.floats(min_value=-90, max_value=90, allow_nan=False, allow_infinity=False),
    lon=st.floats(min_value=-180, max_value=180, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=200)
def test_round_coords_within_tolerance(lat: float, lon: float) -> None:
    r_lat, r_lon = round_coords(lat, lon)
    assert abs(r_lat - lat) <= 0.025 + 1e-9
    assert abs(r_lon - lon) <= 0.025 + 1e-9
    # Multiple of 0.05 within float tolerance
    assert abs((r_lat * 20) - round(r_lat * 20)) < 1e-6
    assert abs((r_lon * 20) - round(r_lon * 20)) < 1e-6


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
