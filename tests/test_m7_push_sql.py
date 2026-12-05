# tests/test_m7_push_sql.py
"""M7 · The push tables migration and its mirror in supabase/schema.sql.

A PostgreSQL server is not used: the SQL text is parsed. What this proves is that the
files say the right things (RLS on, no policies, privileges revoked, constraints,
indexes, same columns in both files); the real execution is checked in Supabase.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MIGRATION = ROOT / "supabase" / "migrations" / "20261205000000_add_push_alerts.sql"
SCHEMA = ROOT / "supabase" / "schema.sql"
TABLES = ("push_subscriptions", "push_watched_places")

SUBSCRIPTION_COLUMNS = [
    "id", "endpoint", "p256dh", "auth", "token_hash", "lang", "user_agent",
    "created_at", "updated_at", "last_success_at", "failure_count",
]
PLACE_COLUMNS = [
    "id", "subscription_id", "place_key", "name", "region", "country_code", "latitude",
    "longitude", "last_level", "last_checked_at", "last_notified_at", "created_at",
]


def code_only(text: str) -> str:
    """The SQL without ``--`` comments (a comment must not satisfy or break a check)."""
    return "\n".join(line.split("--", 1)[0] if "--" in line else line for line in text.splitlines())


MIGRATION_SQL = code_only(MIGRATION.read_text(encoding="utf-8"))
SCHEMA_SQL = code_only(SCHEMA.read_text(encoding="utf-8"))


def table_body(sql: str, table: str) -> str:
    match = re.search(rf"CREATE TABLE (?:IF NOT EXISTS )?public\.{table} \((.*?)\n\);", sql, re.S)
    assert match, f"CREATE TABLE for {table} not found"
    return match.group(1)


def column_names(body: str) -> list[str]:
    names = []
    for line in body.splitlines():
        line = line.strip()
        if not line or line.startswith("CONSTRAINT") or line.startswith("REFERENCES"):
            continue
        names.append(line.split()[0])
    return names


@pytest.mark.parametrize("sql", [MIGRATION_SQL, SCHEMA_SQL], ids=["migration", "schema"])
class TestBothFiles:
    def test_columns(self, sql):
        assert column_names(table_body(sql, "push_subscriptions")) == SUBSCRIPTION_COLUMNS
        assert column_names(table_body(sql, "push_watched_places")) == PLACE_COLUMNS

    def test_row_level_security_is_enabled_on_both_tables(self, sql):
        for table in TABLES:
            assert re.search(rf"ALTER TABLE public\.{table} ENABLE ROW LEVEL SECURITY;", sql), table

    def test_there_are_no_policies(self, sql):
        assert not re.search(r"CREATE\s+POLICY", sql, re.I)
        assert not re.search(r"ALTER\s+POLICY", sql, re.I)

    def test_public_roles_are_revoked(self, sql):
        for table in TABLES:
            assert re.search(
                rf"REVOKE ALL ON TABLE public\.{table} FROM anon, authenticated;", sql
            ), table
        # Nothing is ever granted to the public roles (not even indirectly through PUBLIC).
        for grant in re.finditer(r"GRANT\s+(.+?)\s+ON\s+TABLE\s+(\S+)\s+TO\s+([^;]+);", sql, re.I | re.S):
            assert grant.group(3).strip() == "service_role", grant.group(0)

    def test_service_role_gets_exactly_the_four_privileges(self, sql):
        for table in TABLES:
            grants = re.findall(rf"GRANT\s+([A-Z, ]+?)\s+ON\s+TABLE\s+public\.{table}\s+TO\s+service_role;", sql, re.I)
            assert len(grants) == 1, table
            privileges = {p.strip().upper() for p in grants[0].split(",")}
            assert privileges == {"SELECT", "INSERT", "UPDATE", "DELETE"}, table
        assert not re.search(r"GRANT\s+ALL\b", sql, re.I)
        assert not re.search(r"\bTO\s+(anon|authenticated|PUBLIC)\b", sql, re.I)

    def test_the_grant_comes_after_the_revoke(self, sql):
        for table in TABLES:
            revoke = sql.index(f"REVOKE ALL ON TABLE public.{table} FROM anon, authenticated;")
            grant = re.search(rf"GRANT [A-Z, ]+ ON TABLE public\.{table} TO service_role;", sql).start()
            assert grant > revoke, table
    def test_constraints(self, sql):
        subs = table_body(sql, "push_subscriptions")
        assert "lang text DEFAULT 'en'::text NOT NULL" in subs
        assert re.search(r"lang = ANY \(ARRAY\['en'::text, 'es'::text\]\)", subs)
        assert "failure_count integer DEFAULT 0 NOT NULL" in subs
        assert "endpoint text NOT NULL" in subs and "token_hash text NOT NULL" in subs
        places = table_body(sql, "push_watched_places")
        assert "country_code character(2) NOT NULL" in places
        assert "latitude numeric(10,7) NOT NULL" in places and "longitude numeric(10,7) NOT NULL" in places
        assert "last_level smallint," in places  # nullable
        assert re.search(r"latitude >= \('-90'\)::numeric\) AND \(latitude <= \(90\)::numeric", places)
        assert re.search(r"longitude >= \('-180'\)::numeric\) AND \(longitude <= \(180\)::numeric", places)
        assert re.search(r"last_level >= 0\) AND \(last_level <= 4", places)
        assert re.search(r"char_length\(place_key\) >= 1\) AND \(char_length\(place_key\) <= 80", places)

    def test_unique_keys_and_foreign_key(self, sql):
        assert re.search(r"push_subscriptions_endpoint_key\s+UNIQUE \(endpoint\)", sql)
        assert re.search(r"UNIQUE \(subscription_id, place_key\)", sql)
        assert re.search(
            r"FOREIGN KEY \(subscription_id\)\s+REFERENCES public\.push_subscriptions\(id\) ON DELETE CASCADE", sql
        )
        assert re.search(r"push_subscriptions_pkey\s+PRIMARY KEY \(id\)", sql)
        assert re.search(r"push_watched_places_pkey\s+PRIMARY KEY \(id\)", sql)

    def test_indexes(self, sql):
        assert re.search(r"idx_push_watched_places_checked\s+ON public\.push_watched_places USING btree \(last_checked_at\)", sql)
        assert re.search(r"idx_push_watched_places_subscription\s+ON public\.push_watched_places USING btree \(subscription_id\)", sql)


class TestMigration:
    def test_is_idempotent(self):
        creates = re.findall(r"CREATE (?:UNIQUE )?(TABLE|INDEX)\b(?! IF NOT EXISTS)", MIGRATION_SQL)
        assert creates == []  # every CREATE says IF NOT EXISTS
        assert len(re.findall(r"CREATE TABLE IF NOT EXISTS", MIGRATION_SQL)) == 2
        assert len(re.findall(r"CREATE INDEX IF NOT EXISTS", MIGRATION_SQL)) == 2
        assert not re.search(r"\bDROP\b", MIGRATION_SQL, re.I)
        assert not re.search(r"\bALTER TABLE\b(?![^;]*ENABLE ROW LEVEL SECURITY)", MIGRATION_SQL)

    def test_does_not_depend_on_the_account_tables(self):
        for name in ("auth.users", "profiles", "user_locations", "weather_alerts", "public.locations"):
            assert name not in MIGRATION_SQL

    def test_does_not_touch_other_tables(self):
        touched = set(re.findall(r"public\.(\w+)", MIGRATION_SQL))
        assert touched == set(TABLES)

    def test_statements_are_terminated(self):
        assert MIGRATION_SQL.strip().endswith(";")
        assert MIGRATION_SQL.count("(") == MIGRATION_SQL.count(")")


class TestSchemaMirror:
    def test_schema_has_the_same_tables_and_constraint_names_as_the_migration(self):
        for table in TABLES:
            assert f"CREATE TABLE public.{table} (" in SCHEMA_SQL
        names = set(re.findall(r"CONSTRAINT (push_\w+)", MIGRATION_SQL))
        assert names, "no named constraints found"
        for name in names:
            assert name in SCHEMA_SQL, name
        for index in ("idx_push_watched_places_checked", "idx_push_watched_places_subscription"):
            assert index in SCHEMA_SQL

    def test_existing_tables_are_still_there(self):
        for table in ("countries", "locations", "notifications", "weather_alerts", "prevention_recommendations"):
            assert f"CREATE TABLE public.{table} (" in SCHEMA_SQL

    def test_rls_is_enabled_only_where_intended(self):
        enabled = re.findall(r"ALTER TABLE public\.(\w+) ENABLE ROW LEVEL SECURITY;", SCHEMA_SQL)
        assert sorted(enabled) == sorted(TABLES)

    def test_public_access_checks_cover_the_new_tables(self):
        text = (ROOT / "supabase" / "checks" / "verify_public_access.py").read_text(encoding="utf-8")
        for table in TABLES:
            assert f'"{table}"' in text

class TestPermissionAudit:
    """supabase/checks/rls_audit.sql QUERY 4 checks the service_role privileges on the push tables."""

    AUDIT = code_only((ROOT / "supabase" / "checks" / "rls_audit.sql").read_text(encoding="utf-8"))

    def test_each_of_the_four_privileges_is_checked_separately(self):
        for table in TABLES:
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert f"to_regclass('public.{table}'), '{privilege}')" in self.AUDIT, (table, privilege)
        # A combined list would be true when ANY privilege is held.
        assert not re.search(r"'(SELECT|INSERT|UPDATE|DELETE)\s*,", self.AUDIT)

    def test_it_works_before_the_migration_exists(self):
        # Every reference to a push table goes through to_regclass (no error on a missing table).
        for table in TABLES:
            # Unsafe form: the table name as plain text (errors when the table does not exist yet).
            assert not re.search(rf"has_table_privilege\(\s*[\w.]+\s*,\s*'public\.{table}'", self.AUDIT)
            assert f"to_regclass('public.{table}')" in self.AUDIT

    def test_reports_the_columns_the_runbook_names(self):
        for column in ("push_subscriptions_crud", "push_watched_places_crud", "any_push_privilege"):
            assert f"AS {column}" in self.AUDIT
