# tests/test_geo.py
"""Spatial helpers: haversine, cell keys (including boundaries) and point keys."""
from __future__ import annotations

import math

import pytest
from hypothesis import assume, given, settings, strategies as st

from integrations.weather_providers.geo import (
    cell_center,
    cell_extent_km,
    cell_id,
    cell_index,
    cell_key,
    haversine_km,
    point_key,
)
from services.risk_scale import senamhi_level_strict, senamhi_river_level_strict

LAT = st.floats(min_value=-89.9, max_value=89.9, allow_nan=False)
LON = st.floats(min_value=-179.9, max_value=179.9, allow_nan=False)
SIZE = st.sampled_from([0.01, 0.05, 0.1, 0.25, 1.0])


class TestHaversine:
    def test_zero_for_same_point(self):
        assert haversine_km(-16.4, -71.5, -16.4, -71.5) == pytest.approx(0.0, abs=1e-9)

    def test_one_degree_of_latitude_is_about_111_km(self):
        assert haversine_km(0, 0, 1, 0) == pytest.approx(111.19, abs=0.2)

    def test_known_distance_lima_arequipa(self):
        # Lima to Arequipa is roughly 760 km in a straight line.
        assert 740 < haversine_km(-12.046, -77.043, -16.409, -71.537) < 780

    @settings(max_examples=200)
    @given(LAT, LON, LAT, LON)
    def test_symmetric_and_non_negative(self, a, b, c, d):
        forward = haversine_km(a, b, c, d)
        assert forward >= 0
        assert forward == pytest.approx(haversine_km(c, d, a, b), abs=1e-6)


class TestCells:
    def test_boundary_belongs_to_the_upper_cell(self):
        # Cell i covers [i*size, (i+1)*size): the boundary value starts a new cell.
        assert cell_index(0.1, 0.1) == 1
        assert cell_index(0.0999999, 0.1) == 0

    @pytest.mark.parametrize("boundary", [0.1, 0.2, 0.3, 0.7, 1.1])
    def test_float_error_does_not_misplace_exact_boundaries(self, boundary):
        # 0.3 / 0.1 == 2.9999999999999996 in binary floating point.
        index = cell_index(boundary, 0.1)
        assert index == round(boundary / 0.1)
        assert cell_index(boundary - 1e-7, 0.1) == index - 1

    def test_negative_coordinates_use_floor_not_truncation(self):
        assert cell_index(-0.01, 0.1) == -1
        assert cell_index(-0.1, 0.1) == -1
        assert cell_index(-0.1000001, 0.1) == -2

    def test_two_points_on_opposite_sides_of_a_boundary_get_different_keys(self):
        # The 0.01-degree boundary here is lat -16.41: these points are ~2 m apart.
        south_side = cell_key(-16.41001, -71.5, 0.01)
        north_side = cell_key(-16.40999, -71.5, 0.01)
        assert south_side != north_side
        assert south_side[0] == north_side[0] - 1
        assert haversine_km(-16.41001, -71.5, -16.40999, -71.5) < 0.01

    def test_longitude_boundary_also_splits_cells(self):
        assert cell_key(-16.4, -71.54001, 0.01) != cell_key(-16.4, -71.53999, 0.01)

    def test_two_points_inside_one_cell_share_a_key(self):
        assert cell_key(-16.4012, -71.5333, 0.01) == cell_key(-16.4088, -71.5399, 0.01)

    def test_rejects_non_positive_size(self):
        with pytest.raises(ValueError):
            cell_index(1.0, 0)

    @settings(max_examples=300)
    @given(LAT, LON, SIZE)
    def test_centre_is_in_the_same_cell_and_idempotent(self, lat, lon, size):
        c_lat, c_lon = cell_center(lat, lon, size)
        assert cell_key(c_lat, c_lon, size) == cell_key(lat, lon, size)
        assert cell_center(c_lat, c_lon, size) == (c_lat, c_lon)

    @settings(max_examples=300)
    @given(LAT, LON, SIZE)
    def test_point_is_within_half_a_cell_of_its_centre(self, lat, lon, size):
        c_lat, c_lon = cell_center(lat, lon, size)
        assert abs(c_lat - lat) <= size / 2 + 1e-6
        assert abs(c_lon - lon) <= size / 2 + 1e-6

    @settings(max_examples=200)
    @given(LAT, LON, SIZE, st.floats(0.0, 0.999), st.floats(0.0, 0.999))
    def test_points_in_one_cell_are_less_than_one_cell_apart(self, lat, lon, size, fx, fy):
        # Build a second point inside the same cell by moving within its bounds.
        i, j = cell_key(lat, lon, size)
        other_lat = (i + fx) * size
        other_lon = (j + fy) * size
        assume(cell_key(other_lat, other_lon, size) == (i, j))
        assert abs(lat - other_lat) < size + 1e-9
        assert abs(lon - other_lon) < size + 1e-9

    def test_cell_id_is_stable_text(self):
        assert cell_id(-16.409, -71.537, 0.01) == cell_id(-16.4091, -71.5371, 0.01)
        assert cell_id(-16.409, -71.537, 0.01) != cell_id(-16.409, -71.537, 0.1)

    def test_extent_shrinks_east_west_towards_the_poles(self):
        ns_eq, ew_eq = cell_extent_km(0.0, 0.1)
        ns_arq, ew_arq = cell_extent_km(-16.4, 0.1)
        assert ns_eq == pytest.approx(11.13, abs=0.05)
        assert ew_eq == pytest.approx(11.13, abs=0.05)
        assert ew_arq < ew_eq and ns_arq == ns_eq

    def test_arequipa_old_05_degree_cell_is_several_kilometres_per_axis(self):
        # Documents the problem this spec fixes: 0.05 degrees is more than 5 km.
        ns, ew = cell_extent_km(-16.4, 0.05)
        assert ns > 5 and ew > 5


class TestPointKey:
    def test_negative_zero_is_normalised(self):
        assert point_key(-0.0, 0.0) == point_key(0.0, 0.0)

    def test_distinguishes_points_one_metre_apart_at_five_decimals(self):
        assert point_key(-16.40900, -71.53700) != point_key(-16.40901, -71.53700)

    def test_same_point_same_key(self):
        assert point_key(-16.409, -71.537) == point_key(-16.4090000001, -71.5370000001)

    def test_four_decimals_groups_points_a_few_metres_apart(self):
        assert point_key(-16.40900, -71.5370, 4) == point_key(-16.40904, -71.5370, 4)


class TestStrictSenamhiLevels:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [("Nivel 1", 1), ("nivel 2", 2), (" NIVEL 3 ", 3), ("Nivel 4", 4)],
    )
    def test_known_values(self, value, expected):
        assert senamhi_level_strict(value) == expected

    @pytest.mark.parametrize("value", [None, "", "Nivel 5", "nivel", 2, 2.5, True, b"nivel 1", [], {}])
    def test_unknown_is_none_not_a_caution_level(self, value):
        assert senamhi_level_strict(value) is None

    @pytest.mark.parametrize(("value", "expected"), [("AMARILLO", 2), ("naranja", 3), ("Rojo", 4)])
    def test_river_known_values(self, value, expected):
        assert senamhi_river_level_strict(value) == expected

    @pytest.mark.parametrize("value", [None, "", "VERDE", "1", "Nivel 2", 3])
    def test_river_unknown_is_none(self, value):
        assert senamhi_river_level_strict(value) is None

    @settings(max_examples=200)
    @given(st.one_of(st.text(), st.none(), st.integers(), st.floats(), st.booleans()))
    def test_strict_result_is_none_or_a_valid_level(self, value):
        for fn in (senamhi_level_strict, senamhi_river_level_strict):
            result = fn(value)
            assert result is None or (isinstance(result, int) and 1 <= result <= 4)
