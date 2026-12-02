"""Regression: supabase-py ``maybe_single().execute()`` returns None when no row matches."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

# Repositories are imported lazily inside each test: tests/test_m0_foundations.py
# re-imports core.supabase_client, and importing them at collection time would bind
# a stale get_client (and a stale SupabaseNotConfiguredError) for other test modules.


class _FakeClient:
    """Every chain method returns itself; ``execute()`` returns ``result``."""

    def __init__(self, result):
        self._result = result

    def __getattr__(self, name):
        if name in {"table", "select", "eq", "limit", "maybe_single"}:
            return lambda *a, **k: self
        raise AttributeError(name)

    def execute(self):
        return self._result


def _country_find():
    from apps.locations.repositories import CountryRepository
    return CountryRepository().find_by_iso_code("ZZ")


def _location_find():
    from apps.locations.repositories import LocationRepository
    return LocationRepository().find_by_rounded_coords(0.05, 0.05)


def _category_get():
    from apps.weather.repositories import HazardCategoryRepository
    return HazardCategoryRepository().get_by_slug("sismo")


def _generic_get():
    from core.supabase_repository import SupabaseRepository

    class _GenericRepo(SupabaseRepository):
        table_name = "anything"

    return _GenericRepo().get("abc")


def _reco_repo():
    from apps.recommendations.repositories import RecommendationRepository
    return RecommendationRepository()


ROW = {"id": "abc", "code": "x"}

# (module path of get_client, callable) for the methods that return the row itself.
ROW_CASES = [
    ("apps.locations.repositories.get_client", _country_find),
    ("apps.locations.repositories.get_client", _location_find),
    ("apps.weather.repositories.get_client", _category_get),
    ("core.supabase_repository.get_client", _generic_get),
]


@pytest.mark.parametrize("target,call", ROW_CASES)
def test_none_response_returns_none(target, call):
    with patch(target, return_value=_FakeClient(None)):
        assert call() is None


@pytest.mark.parametrize("target,call", ROW_CASES)
def test_response_with_data_returns_row(target, call):
    with patch(target, return_value=_FakeClient(SimpleNamespace(data=ROW))):
        assert call() == ROW


RECO = "apps.recommendations.repositories.get_client"


def test_get_by_slug_and_country_none_category_returns_none():
    with patch(RECO, return_value=_FakeClient(None)):
        assert _reco_repo().get_by_slug_and_country("sismo", "PE") is None


def test_list_by_hazard_none_category_returns_empty_list():
    with patch(RECO, return_value=_FakeClient(None)):
        assert _reco_repo().list_by_hazard("sismo") == []


class _CategoryThenRows(_FakeClient):
    """First execute() returns the category row; later ones return no rows."""

    def __init__(self):
        super().__init__(None)
        self._calls = 0

    def __getattr__(self, name):
        if name == "like":
            return lambda *a, **k: self
        return super().__getattr__(name)

    def execute(self):
        self._calls += 1
        if self._calls == 1:
            return SimpleNamespace(data={"id": "cat-1"})
        return SimpleNamespace(data=[])


def test_category_with_data_is_used_by_both_recommendation_methods():
    with patch(RECO, return_value=_CategoryThenRows()):
        assert _reco_repo().get_by_slug_and_country("sismo", "PE") is None
    with patch(RECO, return_value=_CategoryThenRows()):
        assert _reco_repo().list_by_hazard("sismo") == []
    # A category row reaches the second query (calls == 2), proving .data was read.
    client = _CategoryThenRows()
    with patch(RECO, return_value=client):
        _reco_repo().list_by_hazard("sismo")
    assert client._calls == 2
