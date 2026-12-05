"""Check what the PUBLIC Supabase key can do against the project tables.

    SUPABASE_URL=https://<ref>.supabase.co \
    SUPABASE_PUBLISHABLE_KEY=sb_publishable_... \
    python supabase/checks/verify_public_access.py

Use the publishable key (or the legacy `anon` key) from Project Settings -> API Keys.
The script REFUSES to run with a server key (sb_secret_... or a service_role JWT).

It cannot damage data, even if the project were misconfigured:

* INSERT   sends an empty row. Every table has NOT NULL columns without a default, so a
           permitted insert is rejected by a constraint (23502) and nothing is stored.
           A blocked insert is rejected earlier by RLS / privileges (42501, HTTP 401/403).
           The two outcomes tell "blocked" and "permitted" apart.
* UPDATE   targets every row but sets a NOT NULL column to null. If the update were
           permitted it fails with 23502 and changes nothing; if RLS hides the rows it
           affects 0 rows and succeeds silently ("blocked or nothing visible").
* DELETE   uses a filter that matches nothing, so it can never delete. It can only prove a
           missing DELETE privilege; whether RLS would allow a real delete must be read from
           the SQL audit (supabase/checks/rls_audit.sql, QUERY 1), which is authoritative.
* SELECT   reads one row per table to confirm nothing is exposed.

Exit code: 0 when no table is exposed for read or write, 1 otherwise, 2 on bad usage.
"""
from __future__ import annotations

import base64
import json
import os
import sys
from dataclasses import dataclass
from typing import Any

import httpx

# table -> (NOT NULL column used to poison UPDATE, column used by the match-nothing DELETE filter)
TABLES: dict[str, tuple[str, str]] = {
    "countries": ("name", "id"),
    "emergency_numbers": ("country_code", "country_code"),
    "locations": ("name", "id"),
    "notifications": ("title", "id"),
    "prevention_recommendations": ("title", "id"),
    "profiles": ("id", "id"),
    "push_subscriptions": ("endpoint", "id"),
    "push_watched_places": ("place_key", "id"),
    "user_locations": ("user_id", "id"),
    "weather_alerts": ("title", "id"),
    "weather_categories": ("code", "id"),
    "weather_observations": ("source", "id"),
}
NO_MATCH = {"id": "00000000-0000-0000-0000-000000000000", "country_code": "__no_such_country__"}

BLOCKED = "blocked"
EXPOSED = "EXPOSED"
INCONCLUSIVE = "inconclusive"


@dataclass
class Result:
    table: str
    operation: str
    outcome: str  # BLOCKED | EXPOSED | INCONCLUSIVE
    detail: str


def _error_code(body: Any) -> str:
    return str(body.get("code", "")) if isinstance(body, dict) else ""


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def classify_read(status: int, body: Any) -> tuple[str, str]:
    if status in (401, 403, 404) or _error_code(body) in ("42501", "PGRST205"):
        return BLOCKED, f"HTTP {status}"
    if status == 200 and isinstance(body, list):
        if body:
            return EXPOSED, f"HTTP 200, {len(body)} row(s) readable without the server key"
        return BLOCKED, "HTTP 200, 0 rows (RLS filters everything)"
    return INCONCLUSIVE, f"HTTP {status}"


def classify_insert(status: int, body: Any) -> tuple[str, str]:
    code = _error_code(body)
    if code == "42501" or status in (401, 403):
        return BLOCKED, f"HTTP {status} {code or 'denied'}"
    if status == 404 or code == "PGRST205":
        return BLOCKED, "table not exposed"
    if code.startswith(("22", "23")):
        return EXPOSED, f"insert PERMITTED, stopped only by constraint {code} (nothing stored)"
    if 200 <= status < 300:
        return EXPOSED, f"HTTP {status}: a row may have been created, check the table"
    return INCONCLUSIVE, f"HTTP {status} {code}"


def classify_update(status: int, body: Any) -> tuple[str, str]:
    code = _error_code(body)
    if code == "42501" or status in (401, 403):
        return BLOCKED, f"HTTP {status} {code or 'denied'}"
    if status == 404 or code == "PGRST205":
        return BLOCKED, "table not exposed"
    if code.startswith(("22", "23")):
        return EXPOSED, f"update PERMITTED on visible rows, stopped only by constraint {code}"
    if 200 <= status < 300:
        return BLOCKED, "0 rows affected (blocked by RLS, or no visible rows)"
    return INCONCLUSIVE, f"HTTP {status} {code}"


def classify_delete(status: int, body: Any) -> tuple[str, str]:
    code = _error_code(body)
    if code == "42501" or status in (401, 403):
        return BLOCKED, f"HTTP {status} {code or 'denied'} (no DELETE privilege)"
    if status == 404 or code == "PGRST205":
        return BLOCKED, "table not exposed"
    if 200 <= status < 300:
        return INCONCLUSIVE, "match-nothing delete accepted: cannot prove RLS from outside, see rls_audit.sql"
    return INCONCLUSIVE, f"HTTP {status} {code}"


def key_role(key: str) -> str | None:
    """Role claim of a legacy JWT key ('anon', 'service_role'); None for sb_* keys."""
    parts = key.split(".")
    if len(parts) != 3:
        return None
    try:
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        return json.loads(base64.urlsafe_b64decode(payload)).get("role")
    except (ValueError, json.JSONDecodeError):
        return None


def is_server_key(key: str) -> bool:
    return key.startswith("sb_secret_") or key_role(key) == "service_role"


def run_checks(url: str, key: str, client: httpx.Client | None = None) -> list[Result]:
    headers = {"apikey": key, "Content-Type": "application/json"}
    if key_role(key) is not None:  # legacy JWT keys are also sent as bearer token
        headers["Authorization"] = f"Bearer {key}"
    own_client = client is None
    http = client or httpx.Client(timeout=15.0)
    base = url.rstrip("/") + "/rest/v1"
    results: list[Result] = []
    try:
        for table, (poison_col, delete_col) in TABLES.items():
            read = http.get(f"{base}/{table}", params={"select": "*", "limit": "1"}, headers=headers)
            results.append(Result(table, "SELECT", *classify_read(read.status_code, _json(read))))

            ins = http.post(f"{base}/{table}", json={}, headers=headers)
            results.append(Result(table, "INSERT", *classify_insert(ins.status_code, _json(ins))))

            upd = http.patch(
                f"{base}/{table}",
                params={poison_col: "not.is.null"},
                json={poison_col: None},
                headers=headers,
            )
            results.append(Result(table, "UPDATE", *classify_update(upd.status_code, _json(upd))))

            dele = http.delete(f"{base}/{table}", params={delete_col: f"eq.{NO_MATCH[delete_col]}"}, headers=headers)
            results.append(Result(table, "DELETE", *classify_delete(dele.status_code, _json(dele))))
    finally:
        if own_client:
            http.close()
    return results


def has_exposure(results: list[Result]) -> bool:
    return any(r.outcome == EXPOSED for r in results)


def format_results(results: list[Result]) -> str:
    lines = [f"{'table':<28}{'op':<8}{'outcome':<14}detail"]
    lines += [f"{r.table:<28}{r.operation:<8}{r.outcome:<14}{r.detail}" for r in results]
    lines.append("RESULT: " + ("EXPOSED, review the rows above" if has_exposure(results) else "no table is exposed to the public key"))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = (os.environ.get("SUPABASE_PUBLISHABLE_KEY") or os.environ.get("SUPABASE_ANON_KEY") or "").strip()
    if not url or not key:
        print("Set SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY (the PUBLIC key).", file=sys.stderr)
        return 2
    if is_server_key(key):
        print("Refusing to run: this is a server key. Use the publishable/anon key.", file=sys.stderr)
        return 2
    results = run_checks(url, key)
    print(format_results(results))
    return 1 if has_exposure(results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
