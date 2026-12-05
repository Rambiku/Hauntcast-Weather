# tests/test_m0_foundations.py
"""Unit tests for M0 - Foundations.

Tests verify settings correctness, the lazy Supabase singleton,
and the 503 behavior when credentials are absent.
"""
from __future__ import annotations

import importlib
import sys

import pytest

MODULE = "core.supabase_client"


@pytest.fixture()
def restore_supabase_client_module():
    """Let a test import a FRESH copy of core.supabase_client without leaking it.

    Other modules (core.exceptions, the repositories, the views) bind names from the
    module object that was loaded first, for example SupabaseNotConfiguredError. If a
    test left a second copy behind in sys.modules, later imports would get a different
    class with the same name and ``except SupabaseNotConfiguredError`` would stop
    matching, which turned the public 503 into an unhandled error in a full-suite run.
    The original module object is put back in sys.modules and on the ``core`` package.
    """
    import core

    original = importlib.import_module(MODULE)
    try:
        yield original
    finally:
        sys.modules[MODULE] = original
        core.supabase_client = original


class TestSupabaseClientImport:
    """15.1 - Importing core.supabase_client without env vars must not raise."""

    def test_import_without_credentials_does_not_raise(self, monkeypatch, restore_supabase_client_module):
        """Importing the module is safe even when SUPABASE_URL and SUPABASE_KEY are absent."""
        monkeypatch.delenv("SUPABASE_URL", raising=False)
        monkeypatch.delenv("SUPABASE_KEY", raising=False)

        # Force a fresh import (this is what the test is about).
        sys.modules.pop(MODULE, None)

        fresh = importlib.import_module(MODULE)  # must not raise

        assert fresh is not restore_supabase_client_module  # it really was a new copy
        assert fresh._client is None  # nothing is created at import time

    def test_fresh_import_does_not_replace_the_shared_module(self, monkeypatch, restore_supabase_client_module):
        """Whatever a test imports, the module the rest of the suite uses stays the same object."""
        monkeypatch.delenv("SUPABASE_URL", raising=False)
        monkeypatch.delenv("SUPABASE_KEY", raising=False)
        sys.modules.pop(MODULE, None)
        importlib.import_module(MODULE)

    def test_the_shared_module_survives_the_previous_tests(self):
        """Runs after the two tests above (same file, definition order)."""
        import core
        import core.exceptions as exceptions
        import core.supabase_client as client

        assert sys.modules[MODULE] is client is core.supabase_client
        # One class, seen by the decorator that turns it into the public 503.
        assert exceptions.SupabaseNotConfiguredError is client.SupabaseNotConfiguredError

    def test_503_still_works_after_a_fresh_import(self, monkeypatch, restore_supabase_client_module):
        """The public answer for missing credentials is HTTP 503 even right after the import test."""
        from rest_framework.test import APIRequestFactory

        from apps.recommendations.views import RecommendationDetailView

        original = restore_supabase_client_module

        sys.modules.pop(MODULE, None)
        importlib.import_module(MODULE)  # a stray fresh copy, as the old test used to leave
        sys.modules[MODULE] = original  # what the fixture guarantees on exit

        # Importing the module runs load_dotenv, which puts the developer's real credentials back
        # into the environment: remove them AFTER the import so nothing reaches the network.
        monkeypatch.delenv("SUPABASE_URL", raising=False)
        monkeypatch.delenv("SUPABASE_KEY", raising=False)
        monkeypatch.setattr(original, "_client", None)

        resp = RecommendationDetailView.as_view()(
            APIRequestFactory().get("/api/v1/recommendations", {"hazard": "huayco", "country": "PE"})
        )
        assert resp.status_code == 503
        assert resp.data["error"] == "Data source unavailable"