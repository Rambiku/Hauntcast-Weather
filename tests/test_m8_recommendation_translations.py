"""Static checks for supabase/seed_recommendations_es.sql (no network, no DB).

The Spanish seeder must cover exactly the rows created by
supabase/seed_recommendations.sql and keep numbers, acronyms and punctuation
of the English text.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from apps.weather.constants import VALID_HAZARD_SLUGS

ROOT = Path(__file__).resolve().parent.parent
SEED_PATH = ROOT / "supabase" / "seed_recommendations.sql"
ES_PATH = ROOT / "supabase" / "seed_recommendations_es.sql"

ALLOWED_PHASES = {"before", "during", "after"}
ALLOWED_COUNTRIES = {"PE", "US", "MX"}
EXPECTED_KEYS = 300

# English sentences allowed to equal their Spanish text (none needed so far).
EQUAL_TEXT_ALLOWLIST: set[str] = set()

_SEED_BLOCK = re.compile(
    r"SELECT wc\.id, '\w+', '([^']+)', action\s*FROM weather_categories wc,\s*"
    r"\(VALUES(.*?)\) AS t\(action\)\s*WHERE wc\.code = '(\w+)'",
    re.S,
)
_SEED_ACTION = re.compile(r"^\s*\('((?:[^']|'')*)'\)", re.M)
_ES_TUPLE = re.compile(
    r"\(\s*'(\w+)',\s*'(\w+)',\s*'(\w+)',\s*'((?:[^']|'')*)',\s*'((?:[^']|'')*)'\)",
    re.S,
)
_ACRONYM = re.compile(r"\b[A-Z]{2,}\b")


def _unescape(text: str) -> str:
    return text.replace("''", "'")


def _parse_seed() -> list[tuple[str, str, str, str, str]]:
    text = SEED_PATH.read_text(encoding="utf-8")
    rows = []
    for m in _SEED_BLOCK.finditer(text):
        title, values, code = m.groups()
        phase, country, source = (p.strip() for p in title.split("\u00b7"))
        for action in _SEED_ACTION.findall(values):
            rows.append((code, country, phase.lower(), _unescape(action), source))
    return rows


def _parse_es() -> list[tuple[str, str, str, str, str]]:
    text = ES_PATH.read_text(encoding="utf-8")
    values = text.split("VALUES", 1)[1].split("DO $$", 1)[0]
    return [
        (h, c, p, _unescape(en), _unescape(es))
        for h, c, p, en, es in _ES_TUPLE.findall(values)
    ]


SEED_ROWS = _parse_seed()
ES_ROWS = _parse_es()
ES_SQL = ES_PATH.read_text(encoding="utf-8")
SOURCE_BY_KEY = {r[:4]: r[4] for r in SEED_ROWS}
ES_BY_KEY = {r[:4]: r[4] for r in ES_ROWS}


def test_parsers_find_all_rows() -> None:
    assert len(SEED_ROWS) == EXPECTED_KEYS
    assert len(ES_ROWS) == EXPECTED_KEYS
    assert ES_SQL.count("\n  ('") == EXPECTED_KEYS


def test_keys_match_seed_exactly() -> None:
    seed_keys = [r[:4] for r in SEED_ROWS]
    es_keys = [r[:4] for r in ES_ROWS]
    assert len(set(seed_keys)) == len(seed_keys), "seed has duplicate keys"
    assert len(set(es_keys)) == len(es_keys), "translation file has duplicate keys"
    assert set(es_keys) == set(seed_keys)


def test_keys_use_allowed_values() -> None:
    for hazard, country, phase, _en, _es in ES_ROWS:
        assert hazard in VALID_HAZARD_SLUGS, hazard
        assert country in ALLOWED_COUNTRIES, country
        assert phase in ALLOWED_PHASES, phase


def test_rows_ordered_by_hazard_country_phase() -> None:
    order_h = list(dict.fromkeys(r[0] for r in SEED_ROWS))
    order_c = {"PE": 0, "US": 1, "MX": 2}
    order_p = {"before": 0, "during": 1, "after": 2}
    keys = [(order_h.index(r[0]), order_c[r[1]], order_p[r[2]]) for r in ES_ROWS]
    assert keys == sorted(keys)


@pytest.mark.parametrize("row", ES_ROWS, ids=lambda r: f"{r[0]}-{r[1]}-{r[2]}-{r[3][:25]}")
def test_translation_quality(row: tuple[str, str, str, str, str]) -> None:
    _h, _c, _p, en, es = row
    assert es.strip(), "empty translation"
    assert es == es.strip(), "leading/trailing space"
    if en not in EQUAL_TEXT_ALLOWLIST:
        assert es != en, "translation equals English"
    assert es[-1] == en[-1], f"final punctuation differs: {en[-1]!r} vs {es[-1]!r}"
    for marker in ("TODO", "XXX", "?? "):
        assert marker not in es
    assert Counter(re.findall(r"\d+", es)) == Counter(re.findall(r"\d+", en))
    for acronym in set(_ACRONYM.findall(en)):
        assert acronym in es, f"missing acronym {acronym}"
    if "Ready.gov" in en:
        assert "Ready.gov" in es
    ratio = len(es) / len(en)
    assert 0.6 <= ratio <= 1.8, f"length ratio {ratio:.2f}"


def test_sql_structure() -> None:
    assert "BEGIN;" in ES_SQL
    assert "COMMIT;" in ES_SQL
    assert "CREATE TEMP TABLE _recommendation_es" in ES_SQL
    assert "ON COMMIT DROP" in ES_SQL
    assert "UPDATE prevention_recommendations" in ES_SQL
    assert "IS DISTINCT FROM" in ES_SQL
    assert "RAISE WARNING 'UNMATCHED" in ES_SQL
    assert "RAISE WARNING 'AMBIGUOUS" in ES_SQL
    for column in ("translations_in_file", "rows_in_table", "rows_with_es", "rows_without_es"):
        assert column in ES_SQL


def test_never_sets_english_description() -> None:
    assert not re.search(r"\bSET\s+description\b(?!_es)", ES_SQL, re.I)
    assert not re.search(r"\bSET\s+description\s*=", ES_SQL, re.I)
    set_targets = re.findall(r"\bSET\s+(\w+)", ES_SQL, re.I)
    assert set_targets == ["description_es"]
    assert not re.search(r"\b(INSERT\s+INTO|DELETE\s+FROM)\s+prevention_recommendations", ES_SQL, re.I)


# (hazard, country, phase, source, English prefix, any-of expected Spanish words)
SANITY_CASES = [
    ("huayco", "PE", "before", "INDECI", "Identify whether your home is near a ravine", ["quebrada"]),
    ("ola_calor", "PE", "before", "CENEPRED", "Close blinds and curtains", ["persianas"]),
    ("huayco", "PE", "during", "INDECI", "Do not attempt to cross an active debris flow", ["huayco"]),
    ("sismo", "US", "during", "Ready.gov", "Drop, Cover and Hold On", ["sujétate"]),
    ("sismo", "US", "after", "Ready.gov", "Expect aftershocks", ["réplica"]),
    ("sismo", "MX", "before", "CENAPRED", "Participate in earthquake drills", ["simulacros", "sismo"]),
    ("sismo", "PE", "after", "INDECI", "Call 115 (INDECI)", ["115", "emergencias"]),
    ("tornado", "US", "during", "Ready.gov", "Get under a sturdy table", ["mesa resistente"]),
    ("ciclon_tropical", "MX", "during", "CENAPRED", "Do not go outside during the eye", ["ojo", "ciclón"]),
    ("lluvia_intensa", "PE", "before", "INDECI", "Clear gutters and drains", ["canaletas"]),
    ("tormenta_electrica", "PE", "after", "INDECI", "Report downed poles", ["105", "PNP"]),
    ("radiacion_uv", "US", "before", "Ready.gov", "Apply broad-spectrum SPF 30+", ["protector solar"]),
    ("helada", "MX", "after", "CENAPRED", "Report crop damage to SENASICA", ["SENASICA", "cultivos"]),
]


@pytest.mark.parametrize("case", SANITY_CASES, ids=lambda c: f"{c[0]}-{c[1]}-{c[2]}")
def test_sanity_key_spanish_words(case: tuple) -> None:
    hazard, country, phase, source, prefix, words = case
    matches = [
        key
        for key in ES_BY_KEY
        if key[:3] == (hazard, country, phase) and key[3].startswith(prefix)
    ]
    assert len(matches) == 1, f"expected one key for {case[:3]} / {prefix!r}, got {len(matches)}"
    key = matches[0]
    assert SOURCE_BY_KEY[key] == source
    spanish = ES_BY_KEY[key].lower()
    assert any(word.lower() in spanish for word in words), (words, ES_BY_KEY[key])
