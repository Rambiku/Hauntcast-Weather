"""Read-only audit of the data in the Supabase project.

Run it from the repository root with the SERVER key in the environment (.env):

    python supabase/checks/check_data.py            # human readable report
    python supabase/checks/check_data.py --json     # machine readable

It only performs SELECT queries through the same client Django uses
(core.supabase_client). It compares the live tables with what the versioned
seeds (supabase/seed_*.sql) define, and separates:

* missing    : defined by the seed but absent from the database (a real gap);
* omitted    : MVP hazard x country combinations the seed leaves out on purpose
               (no applicable official guidance), reported but not an error;
* unexpected : rows in the database that the seed does not define;
* duplicates : more than one row for the same key.

Exit code: 0 when there is nothing missing, unexpected or duplicated, else 1.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
SEED_DIR = ROOT / "supabase"
MIDDLE_DOT = "\u00b7"
COUNTRIES = ("PE", "US", "MX")
PHASES = ("before", "during", "after")

_BLOCK_RE = re.compile(
    r"INSERT INTO prevention_recommendations \(category_id, severity, title, description\)\s*"
    r"SELECT wc\.id, '(\w+)', '([^']+)', action\s*FROM weather_categories wc,\s*"
    r"\(VALUES(.*?)\) AS t\(action\)\s*WHERE wc\.code = '(\w+)'",
    re.S,
)
_ACTION_RE = re.compile(r"\(\s*'((?:[^']|'')*)'\s*\)")
_EMERGENCY_RE = re.compile(r"\(\s*'([A-Z]{2})',\s*'((?:[^']|'')*)',\s*'((?:[^']|'')*)',", re.S)


# --------------------------------------------------------------------------
# Seed parsing (pure functions)
# --------------------------------------------------------------------------
def parse_seed_recommendations(text: str) -> list[dict[str, str]]:
    """Rows of seed_recommendations.sql: hazard, country, phase, source, severity, action."""
    rows = []
    for severity, title, values, hazard in _BLOCK_RE.findall(text):
        phase, country, source = (p.strip() for p in title.split(MIDDLE_DOT))
        for action in _ACTION_RE.findall(values):
            rows.append(
                {
                    "hazard": hazard,
                    "country": country,
                    "phase": phase.lower(),
                    "source": source,
                    "severity": severity,
                    "action": action.replace("''", "'"),
                }
            )
    return rows


def parse_seed_emergency_numbers(text: str) -> set[tuple[str, str]]:
    """(country, number) pairs inserted by the seed (after its DELETE of obsolete ones)."""
    start = text.index("INSERT INTO emergency_numbers")
    block = text[start:]
    numbers = set()
    for country, label, number in _EMERGENCY_RE.findall(block):
        numbers.add((country, number.replace("''", "'")))
    return numbers


def parse_seed_hazard_codes(text: str) -> list[str]:
    return re.findall(r"^\s*\('(\w+)',\s*$", text, re.M)


# --------------------------------------------------------------------------
# Comparison (pure functions, unit tested)
# --------------------------------------------------------------------------
def audit_hazards(rows: list[dict[str, Any]], expected: list[str]) -> dict[str, Any]:
    codes = [r.get("code") for r in rows]
    counts = collections.Counter(codes)
    return {
        "count": len(rows),
        "expected": len(expected),
        "missing": sorted(set(expected) - set(codes)),
        "unexpected": sorted(c for c in set(codes) - set(expected) if c),
        "duplicates": sorted(c for c, n in counts.items() if n > 1),
    }


def audit_countries(rows: list[dict[str, Any]], expected: tuple[str, ...] = COUNTRIES) -> dict[str, Any]:
    codes = [(r.get("iso_code") or "").strip() for r in rows]
    counts = collections.Counter(codes)
    return {
        "count": len(rows),
        "present": sorted(set(codes)),
        "missing": sorted(set(expected) - set(codes)),
        "duplicates": sorted(c for c, n in counts.items() if n > 1),
    }


def _row_key(row: dict[str, Any], slug_by_id: dict[str, str]) -> tuple[str, str, str, str] | None:
    parts = [p.strip() for p in (row.get("title") or "").split(MIDDLE_DOT)]
    if len(parts) != 3:
        return None
    hazard = slug_by_id.get(row.get("category_id") or "")
    if hazard is None:
        return None
    return hazard, parts[1], parts[0].lower(), row.get("description") or ""


def audit_recommendations(
    db_rows: list[dict[str, Any]],
    seed_rows: list[dict[str, str]],
    slug_by_id: dict[str, str],
    mvp_hazards: set[str],
    es_column_exists: bool,
) -> dict[str, Any]:
    seed_keys = {(r["hazard"], r["country"], r["phase"], r["action"]) for r in seed_rows}
    db_keys: collections.Counter = collections.Counter()
    unreadable = 0
    for row in db_rows:
        key = _row_key(row, slug_by_id)
        if key is None:
            unreadable += 1
        else:
            db_keys[key] += 1

    combos_seed = {(r["hazard"], r["country"]) for r in seed_rows}
    combos_db = {(k[0], k[1]) for k in db_keys}
    omitted = sorted((h, c) for h in mvp_hazards for c in COUNTRIES if (h, c) not in combos_seed)

    by_combo: dict[str, dict[str, int]] = collections.defaultdict(lambda: {p: 0 for p in PHASES})
    for (hazard, country, phase, _), n in db_keys.items():
        if phase in PHASES:
            by_combo[f"{hazard}/{country}"][phase] += n

    translated = sum(1 for r in db_rows if (r.get("description_es") or "").strip())
    es_by_country: dict[str, dict[str, int]] = {c: {"rows": 0, "with_es": 0} for c in COUNTRIES}
    for row in db_rows:
        key = _row_key(row, slug_by_id)
        if key and key[1] in es_by_country:
            es_by_country[key[1]]["rows"] += 1
            es_by_country[key[1]]["with_es"] += 1 if (row.get("description_es") or "").strip() else 0

    return {
        "rows_in_db": len(db_rows),
        "rows_in_seed": len(seed_rows),
        "hazard_country_combos_in_db": len(combos_db),
        "hazard_country_combos_in_seed": len(combos_seed),
        "missing": sorted(f"{h}/{c}/{p}: {a[:50]}" for h, c, p, a in seed_keys - set(db_keys)),
        "unexpected": sorted(f"{h}/{c}/{p}: {a[:50]}" for h, c, p, a in set(db_keys) - seed_keys),
        "duplicates": sorted(f"{h}/{c}/{p}: {a[:50]}" for (h, c, p, a), n in db_keys.items() if n > 1),
        "unreadable_titles": unreadable,
        "omitted_by_design": [f"{h}/{c}" for h, c in omitted],
        "per_combo_phase_counts": dict(sorted(by_combo.items())),
        "spanish": {
            "column_exists": es_column_exists,
            "rows_with_es": translated,
            "rows_without_es": len(db_rows) - translated,
            "by_country": es_by_country,
        },
    }


def audit_emergency_numbers(rows: list[dict[str, Any]], seed_pairs: set[tuple[str, str]]) -> dict[str, Any]:
    db_pairs = [(r.get("country_code"), r.get("number")) for r in rows]
    counts = collections.Counter(db_pairs)
    per_country = collections.Counter(c for c, _ in db_pairs)
    return {
        "count": len(rows),
        "per_country": {c: per_country.get(c, 0) for c in COUNTRIES},
        "missing": sorted(f"{c} {n}" for c, n in seed_pairs - set(db_pairs)),
        "unexpected": sorted(f"{c} {n}" for c, n in set(db_pairs) - seed_pairs),
        "duplicates": sorted(f"{c} {n}" for (c, n), k in counts.items() if k > 1),
    }


def audit_push_tables(subscriptions: list[dict[str, Any]], places: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts of the M7 push tables. Secrets (endpoint, keys, token hash) are never read."""
    subscription_ids = {r.get("id") for r in subscriptions}
    return {
        "exists": True,
        "subscriptions": len(subscriptions),
        "watched_places": len(places),
        "never_checked": sum(1 for r in places if not r.get("last_checked_at")),
        "without_reference": sum(1 for r in places if r.get("last_level") is None),
        "invalid_levels": sum(
            1 for r in places if r.get("last_level") is not None and r.get("last_level") not in range(5)
        ),
        "orphan_places": sum(1 for r in places if r.get("subscription_id") not in subscription_ids),
    }


def has_problems(report: dict[str, Any]) -> bool:
    for section in ("weather_categories", "countries", "prevention_recommendations", "emergency_numbers"):
        for field in ("missing", "unexpected", "duplicates"):
            if report[section].get(field):
                return True
    push = report.get("push", {})
    return bool(push.get("invalid_levels") or push.get("orphan_places"))


# --------------------------------------------------------------------------
# Live queries (read only)
# --------------------------------------------------------------------------
def fetch_all(client, table: str, columns: str) -> list[dict[str, Any]]:
    """Page through a table (PostgREST caps a response at 1000 rows)."""
    rows: list[dict[str, Any]] = []
    start, size = 0, 1000
    while True:
        chunk = client.table(table).select(columns).range(start, start + size - 1).execute().data or []
        rows.extend(chunk)
        if len(chunk) < size:
            return rows
        start += size


def build_report(client) -> dict[str, Any]:
    recs_seed_text = (SEED_DIR / "seed_recommendations.sql").read_text(encoding="utf-8")
    hazards_seed_text = (SEED_DIR / "seed_hazards.sql").read_text(encoding="utf-8")
    seed_rows = parse_seed_recommendations(recs_seed_text)
    expected_hazards = parse_seed_hazard_codes(hazards_seed_text)

    hazard_rows = fetch_all(client, "weather_categories", "id, code, name, description")
    slug_by_id = {r["id"]: r["code"] for r in hazard_rows}
    mvp = {r["code"] for r in hazard_rows if "mvp:true" in (r.get("description") or "")}
    # An MVP hazard the seed covers for some countries but not others is "omitted by design"
    # for the others (e.g. huayco in US/MX: no applicable official guidance).
    mvp_with_guidance = mvp & {r["hazard"] for r in seed_rows}

    try:
        rec_rows = fetch_all(client, "prevention_recommendations", "category_id, title, description, description_es")
        es_exists = True
    except Exception as exc:  # noqa: BLE001 - column missing until the migration is applied
        if "description_es" not in str(exc) and "42703" not in str(exc):
            raise
        rec_rows = fetch_all(client, "prevention_recommendations", "category_id, title, description")
        es_exists = False

    country_rows = fetch_all(client, "countries", "iso_code, name")
    emergency_rows = fetch_all(client, "emergency_numbers", "country_code, number, label")
    location_rows = fetch_all(client, "locations", "country_id, name, region")

    try:
        push = audit_push_tables(
            fetch_all(client, "push_subscriptions", "id"),
            fetch_all(client, "push_watched_places", "id, subscription_id, last_level, last_checked_at"),
        )
    except Exception as exc:  # noqa: BLE001 - tables missing until the M7 migration is applied
        if not any(marker in str(exc) for marker in ("push_", "42P01", "PGRST205")):
            raise
        push = {"exists": False}
    return {
        "weather_categories": audit_hazards(hazard_rows, expected_hazards),
        "countries": audit_countries(country_rows),
        "prevention_recommendations": audit_recommendations(rec_rows, seed_rows, slug_by_id, mvp_with_guidance, es_exists),
        "emergency_numbers": audit_emergency_numbers(emergency_rows, parse_seed_emergency_numbers(recs_seed_text)),
        "locations": {"count": len(location_rows)},
        "push": push,
    }


def format_report(report: dict[str, Any]) -> str:
    lines: list[str] = []
    h, c = report["weather_categories"], report["countries"]
    r, e = report["prevention_recommendations"], report["emergency_numbers"]
    lines.append(f"weather_categories : {h['count']} rows (expected {h['expected']}); "
                 f"missing={h['missing']} unexpected={h['unexpected']} duplicates={h['duplicates']}")
    lines.append(f"countries          : {c['count']} rows; present={c['present']} missing={c['missing']} duplicates={c['duplicates']}")
    lines.append(f"prevention_recomm. : {r['rows_in_db']} rows in DB / {r['rows_in_seed']} in seed; "
                 f"{r['hazard_country_combos_in_db']} hazard-country combos in DB / {r['hazard_country_combos_in_seed']} in seed")
    for field in ("missing", "unexpected", "duplicates"):
        lines.append(f"  {field:<10}: {len(r[field])}" + (f"  e.g. {r[field][:3]}" if r[field] else ""))
    lines.append(f"  omitted by design (MVP hazard x country, no official guidance): {r['omitted_by_design']}")
    es = r["spanish"]
    lines.append(f"  Spanish: column description_es exists={es['column_exists']}; "
                 f"with_es={es['rows_with_es']} without_es={es['rows_without_es']}; by country={es['by_country']}")
    lines.append(f"emergency_numbers  : {e['count']} rows; per country={e['per_country']}; "
                 f"missing={e['missing']} unexpected={e['unexpected']} duplicates={e['duplicates']}")
    lines.append(f"locations          : {report['locations']['count']} rows")
    p = report["push"]
    if p.get("exists"):
        lines.append(f"push (M7)          : {p['subscriptions']} subscriptions, {p['watched_places']} watched places; "
                     f"never_checked={p['never_checked']} without_reference={p['without_reference']} "
                     f"invalid_levels={p['invalid_levels']} orphans={p['orphan_places']}")
    else:
        lines.append("push (M7)          : tables not found (apply supabase/migrations/20261205000000_add_push_alerts.sql)")
    lines.append("RESULT: " + ("PROBLEMS FOUND" if has_problems(report) else "OK"))
    return "\n".join(lines)


def main(argv: list[str] | None = None, client_factory: Callable[[], Any] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)

    if client_factory is None:
        sys.path.insert(0, str(ROOT))
        from core.supabase_client import get_client as client_factory  # noqa: PLC0415

    report = build_report(client_factory())
    print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else format_report(report))
    return 1 if has_problems(report) else 0


if __name__ == "__main__":
    raise SystemExit(main())
