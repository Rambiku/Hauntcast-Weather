# tests/test_m8_supabase_checks.py
"""M8 · Supabase verification tooling (supabase/checks/) and the catalog filter.

The scripts talk to Supabase, so here they run against fakes: a fake PostgREST
client for the data audit and an httpx MockTransport for the public-key probe.
"""
from __future__ import annotations

import base64
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from rest_framework.test import APIRequestFactory

ROOT = Path(__file__).resolve().parent.parent
CHECKS = ROOT / "supabase" / "checks"
factory = APIRequestFactory()


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"m8_{name}", CHECKS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


check_data = load("check_data")
verify = load("verify_public_access")

SEED_TEXT = (ROOT / "supabase" / "seed_recommendations.sql").read_text(encoding="utf-8")
HAZARDS_TEXT = (ROOT / "supabase" / "seed_hazards.sql").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Catalog endpoint only returns the 23 canonical slugs
# ---------------------------------------------------------------------------
class TestCatalogIsCanonical:
    def test_legacy_rows_are_left_out(self, monkeypatch):
        import apps.weather.views as views
        from apps.weather.constants import VALID_HAZARD_SLUGS

        rows = [
            {"code": slug, "name": slug, "description": "group:water | mvp:true | x"}
            for slug in sorted(VALID_HAZARD_SLUGS)
        ] + [
            {"code": "HEAVY_RAIN", "name": "Lluvia intensa", "description": "Precipitaciones intensas"},
            {"code": "FLOOD", "name": "Inundación", "description": None},
        ]
        monkeypatch.setattr(views, "_catalog_cache", None)
        with patch("apps.weather.views.HazardCategoryRepository.list_all", return_value=rows):
            resp = views.HazardListView.as_view()(factory.get("/api/v1/hazards"))
        slugs = [h["slug"] for h in resp.data["hazards"]]
        assert len(slugs) == 23 and set(slugs) == set(VALID_HAZARD_SLUGS)
        monkeypatch.setattr(views, "_catalog_cache", None)


# ---------------------------------------------------------------------------
# check_data.py
# ---------------------------------------------------------------------------
class TestSeedParsing:
    def test_recommendation_seed_has_the_known_shape(self):
        rows = check_data.parse_seed_recommendations(SEED_TEXT)
        assert len(rows) == 300
        assert {r["country"] for r in rows} == {"PE", "US", "MX"}
        assert {r["phase"] for r in rows} == {"before", "during", "after"}
        assert len({(r["hazard"], r["country"]) for r in rows}) == 28

    def test_hazard_seed_has_the_23_slugs(self):
        from apps.weather.constants import VALID_HAZARD_SLUGS

        assert set(check_data.parse_seed_hazard_codes(HAZARDS_TEXT)) == set(VALID_HAZARD_SLUGS)

    def test_emergency_seed_pairs(self):
        pairs = check_data.parse_seed_emergency_numbers(SEED_TEXT)
        assert ("PE", "116") in pairs and ("US", "911") in pairs and ("MX", "911") in pairs
        assert ("PE", "911") not in pairs  # removed by the seed's DELETE
        assert len(pairs) == 8


def _db_rows_from_seed(seed_rows, slug_ids, with_es=False):
    return [
        {
            "category_id": slug_ids[r["hazard"]],
            "title": f"{r['phase'].capitalize()} {check_data.MIDDLE_DOT} {r['country']} {check_data.MIDDLE_DOT} {r['source']}",
            "description": r["action"],
            "description_es": "es" if with_es else None,
        }
        for r in seed_rows
    ]


class TestAuditRecommendations:
    seed = check_data.parse_seed_recommendations(SEED_TEXT)
    slugs = sorted({r["hazard"] for r in seed})
    slug_ids = {s: f"id-{s}" for s in slugs}
    slug_by_id = {v: k for k, v in slug_ids.items()}

    def audit(self, db_rows, es=True):
        return check_data.audit_recommendations(db_rows, self.seed, self.slug_by_id, set(self.slugs), es)

    def test_identical_data_has_no_findings(self):
        report = self.audit(_db_rows_from_seed(self.seed, self.slug_ids))
        assert report["missing"] == [] and report["unexpected"] == [] and report["duplicates"] == []
        assert report["rows_in_db"] == 300

    def test_reports_omitted_combinations_separately_from_missing(self):
        report = self.audit(_db_rows_from_seed(self.seed, self.slug_ids))
        assert "huayco/US" in report["omitted_by_design"] and "tornado/PE" in report["omitted_by_design"]
        assert report["missing"] == []  # omitted by design is not a gap

    def test_missing_unexpected_and_duplicate_rows(self):
        rows = _db_rows_from_seed(self.seed, self.slug_ids)
        removed = rows.pop(0)
        rows.append(dict(rows[5]))  # duplicate
        rows.append({**rows[6], "description": "A row the seed does not define."})
        report = self.audit(rows)
        assert len(report["missing"]) == 1 and removed["description"][:30] in report["missing"][0]
        assert len(report["duplicates"]) == 1
        assert len(report["unexpected"]) == 1

    def test_spanish_coverage_per_country(self):
        rows = _db_rows_from_seed(self.seed, self.slug_ids, with_es=True)
        rows[0]["description_es"] = None
        report = self.audit(rows)
        assert report["spanish"]["rows_without_es"] == 1
        assert report["spanish"]["rows_with_es"] == 299
        assert sum(c["with_es"] for c in report["spanish"]["by_country"].values()) == 299

    def test_unreadable_titles_are_counted_not_crashing(self):
        rows = _db_rows_from_seed(self.seed, self.slug_ids)
        rows.append({"category_id": "id-huayco", "title": "no separators", "description": "x"})
        assert self.audit(rows)["unreadable_titles"] == 1


class TestOtherAudits:
    def test_hazards_flag_legacy_missing_and_duplicate_codes(self):
        expected = ["a", "b", "c"]
        report = check_data.audit_hazards([{"code": "a"}, {"code": "a"}, {"code": "LEGACY"}], expected)
        assert report["missing"] == ["b", "c"]
        assert report["unexpected"] == ["LEGACY"]
        assert report["duplicates"] == ["a"]

    def test_countries(self):
        report = check_data.audit_countries([{"iso_code": "PE "}, {"iso_code": "US"}])
        assert report["missing"] == ["MX"] and report["present"] == ["PE", "US"]

    def test_emergency_numbers(self):
        seed = {("PE", "116"), ("PE", "105")}
        report = check_data.audit_emergency_numbers(
            [{"country_code": "PE", "number": "116"}, {"country_code": "PE", "number": "911"}], seed
        )
        assert report["missing"] == ["PE 105"] and report["unexpected"] == ["PE 911"]
        assert report["per_country"] == {"PE": 2, "US": 0, "MX": 0}


class FakeTable:
    def __init__(self, client, name):
        self.client, self.name, self.columns, self.span = client, name, "", (0, 999)

    def select(self, columns):
        self.columns = columns
        return self

    def range(self, a, b):
        self.span = (a, b)
        return self

    def execute(self):
        if "description_es" in self.columns and not self.client.has_es:
            raise RuntimeError("42703 column prevention_recommendations.description_es does not exist")
        rows = self.client.tables[self.name]
        return SimpleNamespace(data=rows[self.span[0] : self.span[1] + 1])


class FakeClient:
    def __init__(self, tables, has_es=True):
        self.tables, self.has_es = tables, has_es

    def table(self, name):
        return FakeTable(self, name)


def make_project(has_es=True, legacy=False):
    seed = check_data.parse_seed_recommendations(SEED_TEXT)
    codes = check_data.parse_seed_hazard_codes(HAZARDS_TEXT)
    hazards = [
        {"id": f"id-{c}", "code": c, "name": c, "description": "group:water | mvp:true | x"} for c in codes
    ]
    if legacy:
        hazards.append({"id": "id-old", "code": "FLOOD", "name": "Inundación", "description": ""})
    ids = {c: f"id-{c}" for c in codes}
    recs = _db_rows_from_seed(seed, ids, with_es=has_es)
    emergency = [
        {"country_code": c, "number": n, "label": "x"}
        for c, n in sorted(check_data.parse_seed_emergency_numbers(SEED_TEXT))
    ]
    return FakeClient(
        {
            "weather_categories": hazards,
            "prevention_recommendations": recs,
            "countries": [{"iso_code": c, "name": c} for c in ("PE", "US", "MX")],
            "emergency_numbers": emergency,
            "locations": [],
            "push_subscriptions": [{"id": "sub-1"}],
            "push_watched_places": [
                {"id": "pl-1", "subscription_id": "sub-1", "last_level": 2, "last_checked_at": "2026-12-05T00:00:00Z"},
                {"id": "pl-2", "subscription_id": "sub-1", "last_level": None, "last_checked_at": None},
            ],
        },
        has_es=has_es,
    )


class TestBuildReport:
    def test_clean_project_exits_zero(self, capsys):
        assert check_data.main([], client_factory=lambda: make_project()) == 0
        out = capsys.readouterr().out
        assert "RESULT: OK" in out and "with_es=300" in out

    def test_missing_migration_is_reported_not_crashing(self):
        report = check_data.build_report(make_project(has_es=False))
        assert report["prevention_recommendations"]["spanish"]["column_exists"] is False
        assert report["prevention_recommendations"]["spanish"]["rows_with_es"] == 0

    def test_legacy_category_makes_the_run_fail(self, capsys):
        assert check_data.main(["--json"], client_factory=lambda: make_project(legacy=True)) == 1
        data = json.loads(capsys.readouterr().out)
        assert data["weather_categories"]["unexpected"] == ["FLOOD"]


class TestPushTablesAudit:
    def test_counts_without_reading_secrets(self):
        report = check_data.build_report(make_project())
        assert report["push"] == {
            "exists": True,
            "subscriptions": 1,
            "watched_places": 2,
            "never_checked": 1,
            "without_reference": 1,
            "invalid_levels": 0,
            "orphan_places": 0,
        }

    def test_missing_tables_are_reported_not_crashing(self):
        project = make_project()
        del project.tables["push_subscriptions"]
        report = check_data.build_report(project)
        assert report["push"] == {"exists": False}
        assert not check_data.has_problems(report)
        assert "tables not found" in check_data.format_report(report)

    def test_invalid_level_or_orphan_is_a_problem(self):
        project = make_project()
        project.tables["push_watched_places"].append(
            {"id": "pl-3", "subscription_id": "gone", "last_level": 9, "last_checked_at": None}
        )
        assert check_data.has_problems(check_data.build_report(project))


# ---------------------------------------------------------------------------
# verify_public_access.py
# ---------------------------------------------------------------------------
def transport(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def locked_project(request: httpx.Request) -> httpx.Response:
    """RLS on, no policies: reads empty, writes denied, update/delete silently match nothing."""
    if request.method == "GET":
        return httpx.Response(200, json=[])
    if request.method == "POST":
        return httpx.Response(401, json={"code": "42501", "message": "new row violates row-level security policy"})
    return httpx.Response(204)


def open_project(request: httpx.Request) -> httpx.Response:
    """Misconfigured: the public key may read, insert and update."""
    if request.method == "GET":
        return httpx.Response(200, json=[{"id": "1"}])
    if request.method == "POST":
        return httpx.Response(400, json={"code": "23502", "message": "null value violates not-null constraint"})
    if request.method == "PATCH":
        return httpx.Response(400, json={"code": "23502", "message": "null value violates not-null constraint"})
    return httpx.Response(204)


class TestVerifyPublicAccess:
    def test_locked_project_has_no_exposure(self):
        results = verify.run_checks("https://x.supabase.co", "sb_publishable_abc", transport(locked_project))
        assert len(results) == 48  # 12 tables x 4 operations
        assert not verify.has_exposure(results)
        assert {r.outcome for r in results if r.operation == "INSERT"} == {verify.BLOCKED}

    def test_misconfigured_project_is_flagged(self):
        results = verify.run_checks("https://x.supabase.co", "sb_publishable_abc", transport(open_project))
        exposed = {(r.table, r.operation) for r in results if r.outcome == verify.EXPOSED}
        assert ("locations", "INSERT") in exposed and ("countries", "UPDATE") in exposed
        assert ("countries", "SELECT") in exposed
        assert "EXPOSED" in verify.format_results(results)

    def test_delete_inconclusive_when_it_matches_nothing(self):
        results = verify.run_checks("https://x.supabase.co", "sb_publishable_abc", transport(locked_project))
        assert {r.outcome for r in results if r.operation == "DELETE"} == {verify.INCONCLUSIVE}

    def test_requests_can_never_change_data(self):
        """Every write is either an empty insert, a NULL-poisoned update or a match-nothing delete."""
        seen: list[httpx.Request] = []

        def handler(request):
            seen.append(request)
            return locked_project(request)

        verify.run_checks("https://x.supabase.co", "sb_publishable_abc", transport(handler))
        for req in seen:
            if req.method == "POST":
                assert json.loads(req.content) == {}
            elif req.method == "PATCH":
                body = json.loads(req.content)
                assert list(body.values()) == [None]  # sets a NOT NULL column to null
            elif req.method == "DELETE":
                value = req.url.params[next(iter(req.url.params))]
                assert value in ("eq.00000000-0000-0000-0000-000000000000", "eq.__no_such_country__")

    def test_publishable_key_is_not_sent_as_a_bearer_token(self):
        seen = []

        def handler(request):
            seen.append(request.headers)
            return locked_project(request)

        verify.run_checks("https://x.supabase.co", "sb_publishable_abc", transport(handler))
        assert all(h["apikey"] == "sb_publishable_abc" and "authorization" not in h for h in seen)

    @staticmethod
    def jwt(role):
        enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
        return f"{enc({'alg': 'HS256'})}.{enc({'role': role})}.sig"

    def test_server_keys_are_refused(self, monkeypatch, capsys):
        assert verify.is_server_key("sb_secret_abc")
        assert verify.is_server_key(self.jwt("service_role"))
        assert not verify.is_server_key(self.jwt("anon"))
        assert not verify.is_server_key("sb_publishable_abc")
        monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
        monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_secret_abc")
        with patch.object(verify, "run_checks", side_effect=AssertionError("must not run")):
            assert verify.main() == 2
        assert "Refusing" in capsys.readouterr().err

    def test_missing_configuration_is_a_usage_error(self, monkeypatch):
        for name in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_ANON_KEY"):
            monkeypatch.delenv(name, raising=False)
        assert verify.main() == 2

    def test_legacy_anon_jwt_is_also_sent_as_bearer(self):
        seen = []

        def handler(request):
            seen.append(request.headers)
            return locked_project(request)

        verify.run_checks("https://x.supabase.co", self.jwt("anon"), transport(handler))
        assert all(h["authorization"].startswith("Bearer ") for h in seen)


class TestAuditSqlFile:
    def test_is_read_only(self):
        lines = (CHECKS / "rls_audit.sql").read_text(encoding="utf-8").splitlines()
        code = "\n".join(line for line in lines if not line.strip().startswith("--"))
        statements = [s.strip().upper() for s in code.split(";") if s.strip()]
        assert len(statements) == 4
        assert all(s.startswith(("WITH", "SELECT")) for s in statements)

    def test_has_the_four_queries(self):
        text = (CHECKS / "rls_audit.sql").read_text(encoding="utf-8")
        for n in (1, 2, 3, 4):
            assert f"QUERY {n} " in text
