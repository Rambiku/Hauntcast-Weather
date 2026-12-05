# tests/test_m8_recommendations_i18n.py
"""M8 · Spanish recommendations: description_es is returned next to the English text.

Contract: ``before``/``during``/``after``/``source`` stay as they were and
``translations.es`` repeats the three phases with the same order and length. An
action without a Spanish text keeps its English text. No Supabase connection is used.
"""
from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from hypothesis import given, settings as hyp_settings, strategies as st
from rest_framework.test import APIRequestFactory

from apps.recommendations.repositories import (
    PHASES,
    TITLE_SEP,
    RecommendationRepository,
    group_recommendation_rows,
)

factory = APIRequestFactory()


def row(phase: str, text: str, es: str | None = None, country: str = "PE", source: str = "INDECI") -> dict:
    return {
        "title": f"{phase} {TITLE_SEP} {country} {TITLE_SEP} {source}",
        "description": text,
        "description_es": es,
    }


# ---------------------------------------------------------------------------
# group_recommendation_rows
# ---------------------------------------------------------------------------
class TestGrouping:
    def test_keeps_the_existing_fields_and_adds_translations(self):
        data = group_recommendation_rows(
            [
                row("Before", "Clear gutters.", "Limpia las canaletas."),
                row("During", "Stay indoors.", "Quédate en casa."),
                row("After", "Wait for the all-clear.", "Espera el aviso oficial."),
            ]
        )
        assert data["before"] == ["Clear gutters."]
        assert data["during"] == ["Stay indoors."]
        assert data["after"] == ["Wait for the all-clear."]
        assert data["source"] == "INDECI"
        assert data["translations"] == {
            "es": {
                "before": ["Limpia las canaletas."],
                "during": ["Quédate en casa."],
                "after": ["Espera el aviso oficial."],
            }
        }

    def test_english_text_and_source_are_never_replaced_by_the_translation(self):
        data = group_recommendation_rows([row("During", "Stay indoors.", "Quédate en casa.")])
        assert data["during"] == ["Stay indoors."]
        assert data["source"] == "INDECI"

    @pytest.mark.parametrize("missing", [None, "", "   ", "\n"])
    def test_missing_translation_falls_back_to_english_for_that_action_only(self, missing):
        data = group_recommendation_rows(
            [
                row("During", "Action A.", "Acción A."),
                row("During", "Action B.", missing),
                row("During", "Action C.", "Acción C."),
            ]
        )
        assert data["translations"]["es"]["during"] == ["Acción A.", "Action B.", "Acción C."]

    def test_rows_without_the_column_at_all_behave_as_untranslated(self):
        # PostgREST omits the key entirely when description_es was not selected.
        rows = [{"title": f"Before {TITLE_SEP} MX {TITLE_SEP} CENAPRED", "description": "Prepare a kit."}]
        data = group_recommendation_rows(rows)
        assert data["translations"]["es"]["before"] == ["Prepare a kit."]

    def test_every_phase_is_always_present_even_when_empty(self):
        data = group_recommendation_rows([row("Before", "Only before.", "Solo antes.")])
        assert data["during"] == [] and data["after"] == []
        assert data["translations"]["es"]["during"] == []
        assert set(data["translations"]["es"]) == set(PHASES)

    def test_action_and_translation_stay_aligned_by_position(self):
        rows = [row("Before", f"Action {i}.", f"Acción {i}." if i % 2 == 0 else None) for i in range(6)]
        data = group_recommendation_rows(rows)
        for en, es in zip(data["before"], data["translations"]["es"]["before"]):
            number = en.split()[1].rstrip(".")
            assert es in (en, f"Acción {number}.")

    def test_no_rows_returns_none(self):
        assert group_recommendation_rows([]) is None

    def test_unknown_phase_is_ignored(self):
        data = group_recommendation_rows([row("Sometime", "x", "y"), row("Before", "a", "b")])
        assert data["before"] == ["a"]
        assert data["translations"]["es"]["before"] == ["b"]

    @given(
        st.lists(
            st.tuples(
                st.sampled_from(["Before", "During", "After"]),
                st.text(min_size=1, max_size=30).filter(lambda s: s.strip()),
                st.one_of(st.none(), st.text(max_size=30)),
            ),
            min_size=1,
            max_size=20,
        )
    )
    @hyp_settings(max_examples=100, deadline=None)
    def test_translations_always_mirror_the_english_lists(self, items):
        data = group_recommendation_rows([row(p, en, es) for p, en, es in items])
        for phase in PHASES:
            en_list = data[phase]
            es_list = data["translations"]["es"][phase]
            assert len(en_list) == len(es_list)
            for en, es in zip(en_list, es_list):
                # never a hole: it is the (stripped) translation or the English text
                assert es == en or es.strip() != ""


# ---------------------------------------------------------------------------
# Repository (fake PostgREST client)
# ---------------------------------------------------------------------------
class FakeQuery:
    def __init__(self, client: "FakeClient", table: str):
        self.client, self.table_name = client, table
        self.columns = ""
        self.filters: dict[str, Any] = {}

    def select(self, columns: str):
        self.columns = columns
        return self

    def eq(self, column, value):
        self.filters[column] = value
        return self

    def like(self, column, pattern):
        self.filters[column] = pattern
        return self

    def maybe_single(self):
        return self

    def execute(self):
        self.client.calls.append((self.table_name, self.columns, dict(self.filters)))
        if self.table_name == "weather_categories":
            return MagicMock(data={"id": "cat-1"})
        if "description_es" in self.columns and self.client.es_column_error is not None:
            raise self.client.es_column_error
        rows = self.client.rows if "description_es" in self.columns else [
            {k: v for k, v in r.items() if k != "description_es"} for r in self.client.rows
        ]
        return MagicMock(data=rows)


class FakeClient:
    def __init__(self, rows, es_column_error: Exception | None = None):
        self.rows, self.es_column_error, self.calls = rows, es_column_error, []

    def table(self, name):
        return FakeQuery(self, name)


class TestRepository:
    ROWS = [
        row("Before", "Clear gutters.", "Limpia las canaletas."),
        row("During", "Stay indoors.", None),
    ]

    def test_selects_description_es_and_returns_translations(self):
        client = FakeClient(self.ROWS)
        with patch("apps.recommendations.repositories.get_client", return_value=client):
            data = RecommendationRepository().get_by_slug_and_country("lluvia_intensa", "PE")
        assert data["translations"]["es"]["before"] == ["Limpia las canaletas."]
        assert data["translations"]["es"]["during"] == ["Stay indoors."]
        table, columns, filters = client.calls[-1]
        assert table == "prevention_recommendations"
        assert columns == "title, description, description_es"
        assert filters["category_id"] == "cat-1"
        assert filters["title"] == f"% {TITLE_SEP} PE {TITLE_SEP} %"

    def test_serves_english_while_the_migration_is_not_applied(self):
        from postgrest.exceptions import APIError

        missing = APIError(
            {"code": "42703", "message": "column prevention_recommendations.description_es does not exist"}
        )
        client = FakeClient(self.ROWS, es_column_error=missing)
        with patch("apps.recommendations.repositories.get_client", return_value=client):
            data = RecommendationRepository().get_by_slug_and_country("lluvia_intensa", "PE")
        # Same English data as before the migration, translations.es repeats it.
        assert data["before"] == ["Clear gutters."]
        assert data["translations"]["es"]["before"] == ["Clear gutters."]
        assert [c[1] for c in client.calls if c[0] == "prevention_recommendations"] == [
            "title, description, description_es",
            "title, description",
        ]

    def test_other_database_errors_still_propagate(self):
        from postgrest.exceptions import APIError

        client = FakeClient(self.ROWS, es_column_error=APIError({"code": "42501", "message": "permission denied"}))
        with patch("apps.recommendations.repositories.get_client", return_value=client):
            with pytest.raises(APIError):
                RecommendationRepository().get_by_slug_and_country("lluvia_intensa", "PE")

    def test_unknown_country_returns_none(self):
        client = FakeClient([])
        with patch("apps.recommendations.repositories.get_client", return_value=client):
            assert RecommendationRepository().get_by_slug_and_country("lluvia_intensa", "ZZ") is None


# ---------------------------------------------------------------------------
# GET /api/v1/recommendations
# ---------------------------------------------------------------------------
class TestRecommendationsEndpoint:
    def _get(self, repo_value):
        from apps.recommendations.views import RecommendationDetailView

        with patch(
            "apps.recommendations.views.RecommendationRepository.get_by_slug_and_country",
            return_value=repo_value,
        ):
            return RecommendationDetailView.as_view()(
                factory.get("/api/v1/recommendations", {"hazard": "lluvia_intensa", "country": "PE"})
            )

    def test_response_has_existing_fields_plus_translations(self):
        resp = self._get(
            group_recommendation_rows(
                [row("Before", "Clear gutters.", "Limpia las canaletas."), row("During", "Stay indoors.", None)]
            )
        )
        assert resp.status_code == 200
        assert resp.data["before"] == ["Clear gutters."]
        assert resp.data["source"] == "INDECI"
        assert resp.data["translations"]["es"]["before"] == ["Limpia las canaletas."]
        assert resp.data["translations"]["es"]["during"] == ["Stay indoors."]

    def test_translations_are_present_even_if_the_repository_returned_only_english(self):
        resp = self._get({"before": ["A."], "during": ["B."], "after": ["C."], "source": "INDECI"})
        assert resp.data["translations"] == {"es": {"before": ["A."], "during": ["B."], "after": ["C."]}}


# ---------------------------------------------------------------------------
# GET /api/v1/risk carries the same shape (shared repository)
# ---------------------------------------------------------------------------
class TestRiskCarriesTranslations:
    def test_risk_recommendations_include_translations(self):
        from apps.alerts import views as alert_views
        from integrations.weather_providers.base import CurrentWeather, HazardAlert
        from services import alert_engine

        alert = HazardAlert(
            id="a1", hazard="lluvia_intensa", level=2, kind="estimated", source="open_meteo",
            title="t", description="d", official_recommendation=None, area_name=None,
            starts_at=None, ends_at=None, source_url=None,
        )
        result = alert_engine.AlertsResult(
            alerts=[alert],
            sources_status=[alert_engine.SourceStatus("open_meteo", True, None)],
            overall_level=2,
        )
        grouped = group_recommendation_rows(
            [row("During", "Stay indoors.", "Quédate en casa."), row("Before", "Clear gutters.", None)]
        )
        with patch.object(alert_views, "resolve_location", return_value={
            "lat": -16.4, "lon": -71.5, "country_code": "PE", "region": "Arequipa", "city": "Arequipa",
        }), patch.object(alert_views.alert_engine, "get_cached_response", return_value=None), patch.object(
            alert_views.alert_engine, "compute_alerts", return_value=result
        ), patch.object(alert_views.alert_engine, "set_cached_response"), patch.object(
            alert_views.alert_engine, "get_current_weather",
            return_value=CurrentWeather(status="unavailable", source="open_meteo"),
        ), patch.object(
            alert_views._recommendation_repo, "get_by_slug_and_country", return_value=grouped
        ), patch.object(alert_views._emergency_repo, "list_by_country", return_value=[]):
            resp = alert_views.RiskView.as_view()(
                factory.get("/api/v1/risk", {"lat": "-16.4", "lon": "-71.5"})
            )
        rec = resp.data["recommendations"]["lluvia_intensa"]
        assert rec["during"] == ["Stay indoors."]
        assert rec["translations"]["es"]["during"] == ["Quédate en casa."]
        assert rec["translations"]["es"]["before"] == ["Clear gutters."]  # missing -> English
