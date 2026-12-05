# apps/recommendations/repositories.py
from __future__ import annotations

import logging
from typing import Any

from core.supabase_client import get_client
from core.supabase_repository import SupabaseRepository

logger = logging.getLogger(__name__)

# Separator of the title convention "<Phase> · <country_code> · <source>"
# (U+00B7 MIDDLE DOT, written as an escape so editors cannot mangle it).
TITLE_SEP = "\u00b7"

PHASES = ("before", "during", "after")

# PostgreSQL error code "undefined_column", returned by PostgREST while the
# description_es migration has not been applied yet.
_UNDEFINED_COLUMN = "42703"


def _is_missing_es_column(exc: Exception) -> bool:
    """True when ``exc`` is PostgREST complaining that description_es does not exist."""
    code = getattr(exc, "code", None)
    message = str(getattr(exc, "message", "") or exc)
    return code == _UNDEFINED_COLUMN or "description_es" in message


def group_recommendation_rows(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Group prevention_recommendations rows into the API shape.

    Returns ``{before, during, after, source, translations}`` or None when there
    are no rows. ``translations.es`` has the same three phases and the SAME
    order and length as the English lists, so the action at position ``i`` in
    ``before`` is translated by the item at position ``i`` in
    ``translations.es.before``. An action with no Spanish text (NULL or blank
    ``description_es``) keeps its English text there, so the client never has to
    handle holes.
    """
    if not rows:
        return None

    english: dict[str, list[str]] = {phase: [] for phase in PHASES}
    spanish: dict[str, list[str]] = {phase: [] for phase in PHASES}
    source = ""

    for row in rows:
        title: str = row.get("title") or ""
        description: str = row.get("description") or ""
        # "Before · PE · INDECI" -> ["Before", "PE", "INDECI"]
        parts = [p.strip() for p in title.split(TITLE_SEP)]
        if len(parts) == 3 and not source:
            source = parts[2]
        phase = parts[0].lower() if parts else ""
        if phase not in english:
            continue
        translated = (row.get("description_es") or "").strip()
        english[phase].append(description)
        spanish[phase].append(translated or description)

    return {
        "before": english["before"],
        "during": english["during"],
        "after": english["after"],
        "source": source,
        "translations": {"es": spanish},
    }


class RecommendationRepository(SupabaseRepository):
    """Read access to the prevention_recommendations table.

    Relevant schema columns (supabase/schema.sql):
        id              uuid PK (generated)
        category_id     uuid FK -> weather_categories.id
        severity        varchar(20) CHECK IN (INFO, LOW, MODERATE, HIGH, CRITICAL)
        title           varchar(200)  format: "<Phase> · <country_code> · <source>"
        description     text          action text in English (original, never edited)
        description_es  text NULL     Spanish translation of the same action
        created_at      timestamptz

    The seed stores one row per action. ``title`` encodes phase, country and
    source: ``"Before · PE · INDECI"``. ``get_by_slug_and_country`` resolves the
    category UUID, fetches matching rows filtered by country token in ``title``,
    and groups them into ``{before, during, after, source, translations}``.
    This method is the single place that builds that shape, shared by
    GET /api/v1/recommendations and GET /api/v1/risk.
    """

    table_name = "prevention_recommendations"

    def get_by_slug_and_country(
        self, hazard_slug: str, country_code: str
    ) -> dict[str, Any] | None:
        """Return grouped before/during/after lists for a hazard+country pair.

        Resolves category UUID from weather_categories.code = hazard_slug,
        fetches rows whose title matches ``"% · <country_code> · %"``, groups
        them by phase prefix and returns
        ``{before, during, after, source, translations}``, or None when no rows
        exist.

        Args:
            hazard_slug:  one of the 23 canonical slugs.
            country_code: ISO 3166-1 alpha-2 in uppercase (e.g. "PE").

        Raises:
            SupabaseNotConfiguredError: propagated from get_client().
        """
        client = get_client()

        # Step 1: resolve category UUID from slug.
        cat_response = (
            client.table("weather_categories")
            .select("id")
            .eq("code", hazard_slug)
            .maybe_single()
            .execute()
        )
        # supabase-py returns None (not a response) when no row matches.
        cat = cat_response.data if cat_response is not None else None
        if not cat:
            return None
        category_id = cat["id"]

        # Step 2: fetch rows for this category filtered by country token in title.
        rows = self._fetch_rows(client, category_id, country_code)
        return group_recommendation_rows(rows)

    def _fetch_rows(self, client, category_id: str, country_code: str) -> list[dict[str, Any]]:
        pattern = f"% {TITLE_SEP} {country_code} {TITLE_SEP} %"

        def query(columns: str) -> list[dict[str, Any]]:
            return (
                client.table(self.table_name)
                .select(columns)
                .eq("category_id", category_id)
                .like("title", pattern)
                .execute()
                .data
                or []
            )

        try:
            return query("title, description, description_es")
        except Exception as exc:  # noqa: BLE001
            if not _is_missing_es_column(exc):
                raise
            # The migration that adds description_es is not applied yet: keep
            # serving English (translations.es then repeats the English text).
            logger.warning("description_es column missing; serving English only: %s", exc)
            return query("title, description")

    def list_by_hazard(self, hazard_slug: str) -> list[dict[str, Any]]:
        """Return all raw rows for a hazard (all countries, all phases).

        Used by M4 to build the recommendations block in /api/v1/risk.

        Raises:
            SupabaseNotConfiguredError: propagated from get_client().
        """
        client = get_client()
        cat_response = (
            client.table("weather_categories")
            .select("id")
            .eq("code", hazard_slug)
            .maybe_single()
            .execute()
        )
        # supabase-py returns None (not a response) when no row matches.
        cat = cat_response.data if cat_response is not None else None
        if not cat:
            return []
        return (
            client.table(self.table_name)
            .select("title, description, severity")
            .eq("category_id", cat["id"])
            .execute()
            .data
            or []
        )


class EmergencyNumberRepository(SupabaseRepository):
    """Read access to the emergency_numbers table.

    Relevant schema columns (supabase/schema.sql):
        country_code  text PK (part)  CHECK ~ '^[A-Z]{2}$'
        label         text
        number        text PK (part)
        source_name   text
        source_url    text
        verified_at   date
    """

    table_name = "emergency_numbers"

    def list_by_country(self, country_code: str) -> list[dict[str, Any]]:
        """Return label and number for every emergency number in a country.

        Args:
            country_code: ISO 3166-1 alpha-2 in uppercase (e.g. "PE").

        Raises:
            SupabaseNotConfiguredError: propagated from get_client().
        """
        return (
            get_client()
            .table(self.table_name)
            .select("label, number")
            .eq("country_code", country_code)
            .execute()
            .data
            or []
        )