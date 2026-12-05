# tests/test_m7_push_api.py
"""M7 · Web Push API (/api/v1/push/) and its repositories, against an in-memory Supabase fake.

No network and no real Supabase are used. ``FakeSupabase`` is also imported by
tests/test_m7_dispatch.py.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from django.test import Client
from postgrest.exceptions import APIError

from apps.notifications.management.commands.generate_vapid_keys import generate_vapid_keypair
from apps.notifications.repositories import (
    PushSubscriptionRepository,
    PushWatchedPlaceRepository,
)
from apps.notifications.validation import host_allowed

# ---------------------------------------------------------------------------
# In-memory PostgREST fake
# ---------------------------------------------------------------------------
UNIQUE = {
    "push_subscriptions": [("endpoint",)],
    "push_watched_places": [("subscription_id", "place_key")],
}
DEFAULTS = {
    "push_subscriptions": {"lang": "en", "failure_count": 0, "user_agent": None, "last_success_at": None},
    "push_watched_places": {
        "region": None,
        "last_level": None,
        "last_checked_at": None,
        "last_notified_at": None,
    },
}


class FakeQuery:
    def __init__(self, db: "FakeSupabase", table: str):
        self.db, self.name = db, table
        self.op = "select"
        self.values: Any = None
        self.columns = "*"
        self.filters: list[tuple[str, str, Any]] = []
        self._order: tuple[str, bool, bool | None] | None = None
        self._limit: int | None = None

    # builders -------------------------------------------------------------
    def select(self, columns: str = "*"):
        self.columns = columns
        return self

    def insert(self, values):
        self.op, self.values = "insert", values
        return self

    def update(self, values):
        self.op, self.values = "update", values
        return self

    def delete(self):
        self.op = "delete"
        return self

    def eq(self, column, value):
        self.filters.append(("eq", column, value))
        return self

    def is_(self, column, value):
        self.filters.append(("is", column, value))
        return self

    def in_(self, column, values):
        self.filters.append(("in", column, list(values)))
        return self

    def order(self, column, *, desc=False, nullsfirst=None, foreign_table=None):
        self._order = (column, desc, nullsfirst)
        return self

    def limit(self, size):
        self._limit = size
        return self

    # execution ------------------------------------------------------------
    def _matches(self, row) -> bool:
        for kind, column, value in self.filters:
            current = row.get(column)
            if kind == "eq" and str(current) != str(value):
                return False
            if kind == "is" and not (value == "null" and current is None):
                return False
            if kind == "in" and current not in value:
                return False
        return True

    def execute(self):
        self.db.calls.append((self.name, self.op))
        if self.db.failure is not None:
            raise self.db.failure
        rows = self.db.tables.setdefault(self.name, [])
        if self.op == "insert":
            batch = self.values if isinstance(self.values, list) else [self.values]
            inserted = []
            for values in batch:
                row = {"id": str(uuid.uuid4()), **copy.deepcopy(DEFAULTS.get(self.name, {})), **copy.deepcopy(values)}
                for columns in UNIQUE.get(self.name, []):
                    if any(all(other.get(c) == row.get(c) for c in columns) for other in rows):
                        raise APIError({"code": "23505", "message": "duplicate key value violates unique constraint"})
                rows.append(row)
                inserted.append(copy.deepcopy(row))
            return SimpleNamespace(data=inserted)
        matched = [row for row in rows if self._matches(row)]
        if self.op == "update":
            for row in matched:
                row.update(copy.deepcopy(self.values))
            return SimpleNamespace(data=copy.deepcopy(matched))
        if self.op == "delete":
            for row in matched:
                rows.remove(row)
                if self.name == "push_subscriptions":  # ON DELETE CASCADE
                    self.db.tables["push_watched_places"] = [
                        p for p in self.db.tables.get("push_watched_places", []) if p["subscription_id"] != row["id"]
                    ]
            return SimpleNamespace(data=copy.deepcopy(matched))
        result = copy.deepcopy(matched)
        if self._order is not None:
            column, desc, nullsfirst = self._order
            nulls = [r for r in result if r.get(column) is None]
            rest = sorted((r for r in result if r.get(column) is not None), key=lambda r: r[column], reverse=desc)
            result = nulls + rest if nullsfirst else rest + nulls
        if self._limit is not None:
            result = result[: self._limit]
        if "push_subscriptions(" in self.columns:
            subs = {s["id"]: s for s in self.db.tables.get("push_subscriptions", [])}
            for row in result:
                row["push_subscriptions"] = copy.deepcopy(subs.get(row["subscription_id"]))
        return SimpleNamespace(data=result)


class FakeSupabase:
    def __init__(self):
        self.tables: dict[str, list[dict[str, Any]]] = {"push_subscriptions": [], "push_watched_places": []}
        self.calls: list[tuple[str, str]] = []
        self.failure: Exception | None = None

    def table(self, name: str) -> FakeQuery:
        return FakeQuery(self, name)


@pytest.fixture()
def db():
    fake = FakeSupabase()
    with patch("core.supabase_repository.get_client", return_value=fake):
        yield fake


KEYS = generate_vapid_keypair()
P256DH = "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM"
AUTH = "tBHItJI5svbpez7KI4CCXg"
ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc123"


@pytest.fixture()
def push_settings(settings):
    settings.VAPID_PUBLIC_KEY = KEYS[0]
    settings.VAPID_PRIVATE_KEY = KEYS[1]
    settings.VAPID_SUBJECT = "mailto:alerts@example.org"
    settings.PUSH_DISPATCH_TOKEN = "dispatch-secret-token"
    settings.PUSH_DISPATCH_BUDGET_SECONDS = 20
    settings.PUSH_ENDPOINT_HOSTS = [
        "fcm.googleapis.com",
        "*.push.services.mozilla.com",
        "*.push.apple.com",
        "*.notify.windows.com",
    ]
    return settings


def place(key="PE:-16.41:-71.54", **overrides):
    base = {
        "key": key,
        "name": "Arequipa",
        "region": "Arequipa",
        "country_code": "PE",
        "lat": -16.409,
        "lon": -71.537,
        "level": 1,
    }
    return {**base, **overrides}


def body(endpoint=ENDPOINT, auth=AUTH, places=None, lang="en", **extra):
    return {
        "subscription": {"endpoint": endpoint, "keys": {"p256dh": P256DH, "auth": auth}},
        "lang": lang,
        "places": [place()] if places is None else places,
        **extra,
    }


client = Client()


def post_json(path, payload, **headers):
    data = payload if isinstance(payload, str) else json.dumps(payload)
    return client.post(path, data=data, content_type="application/json", **headers)


def subscribe(payload=None, **headers):
    return post_json("/api/v1/push/subscriptions", body() if payload is None else payload, **headers)


def bearer(token):
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


def put_places(sub_id, places, token=None, **extra):
    headers = bearer(token) if token else {}
    return client.put(
        f"/api/v1/push/subscriptions/{sub_id}/places",
        data=json.dumps({"places": places, **extra}),
        content_type="application/json",
        **headers,
    )


# ---------------------------------------------------------------------------
# GET config
# ---------------------------------------------------------------------------
class TestConfig:
    def test_enabled_when_the_three_vapid_values_are_set(self, push_settings):
        resp = client.get("/api/v1/push/config")
        assert resp.status_code == 200
        assert resp.json() == {"enabled": True, "public_key": KEYS[0]}

    @pytest.mark.parametrize("missing", ["VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"])
    def test_disabled_when_any_value_is_missing(self, push_settings, missing):
        setattr(push_settings, missing, "")
        data = client.get("/api/v1/push/config").json()
        assert data == {"enabled": False, "public_key": None}

    def test_never_returns_the_private_key(self, push_settings):
        assert KEYS[1] not in client.get("/api/v1/push/config").content.decode()

    def test_subscribing_is_refused_when_disabled(self, push_settings, db):
        push_settings.VAPID_PRIVATE_KEY = ""
        resp = subscribe()
        assert resp.status_code == 503
        assert resp.json() == {"error": "Push alerts are not configured"}
        assert db.tables["push_subscriptions"] == []


# ---------------------------------------------------------------------------
# POST subscriptions
# ---------------------------------------------------------------------------
class TestSubscribe:
    def test_creates_the_subscription_and_returns_the_token_once(self, push_settings, db):
        resp = subscribe()
        assert resp.status_code == 201
        data = resp.json()
        assert set(data) == {"id", "token", "places"}
        assert data["places"] == 1
        assert len(data["token"]) >= 43  # token_urlsafe(32)
        stored = db.tables["push_subscriptions"][0]
        assert stored["id"] == data["id"]
        assert stored["token_hash"] == hashlib.sha256(data["token"].encode()).hexdigest()
        assert data["token"] not in json.dumps(db.tables)  # only the hash is stored
        assert stored["endpoint"] == ENDPOINT and stored["lang"] == "en"
        watched = db.tables["push_watched_places"][0]
        assert watched["subscription_id"] == data["id"] and watched["last_level"] == 1
        assert watched["latitude"] == -16.409 and watched["country_code"] == "PE"

    def test_tokens_are_random(self, push_settings, db):
        first = subscribe(body(endpoint="https://fcm.googleapis.com/fcm/send/one")).json()["token"]
        second = subscribe(body(endpoint="https://fcm.googleapis.com/fcm/send/two")).json()["token"]
        assert first != second

    def test_same_endpoint_and_auth_renews_with_a_new_token_and_the_old_one_stops_working(self, push_settings, db):
        first = subscribe().json()
        again = subscribe(body(lang="es"))
        assert again.status_code == 200
        renewed = again.json()
        assert renewed["id"] == first["id"] and renewed["token"] != first["token"]
        assert len(db.tables["push_subscriptions"]) == 1
        assert db.tables["push_subscriptions"][0]["lang"] == "es"
        assert put_places(first["id"], [], first["token"]).status_code == 401
        assert put_places(first["id"], [], renewed["token"]).status_code == 200

    def test_same_endpoint_with_other_auth_is_forbidden(self, push_settings, db):
        first = subscribe().json()
        resp = subscribe(body(auth="AAAAAAAAAAAAAAAAAAAAAA"))
        assert resp.status_code == 403
        assert db.tables["push_subscriptions"][0]["auth"] == AUTH
        assert put_places(first["id"], [], first["token"]).status_code == 200  # token untouched

    def test_user_agent_is_stored_truncated(self, push_settings, db):
        subscribe(HTTP_USER_AGENT="x" * 1000)
        assert len(db.tables["push_subscriptions"][0]["user_agent"]) == 255

    @pytest.mark.parametrize(
        "endpoint",
        [
            "http://fcm.googleapis.com/fcm/send/abc",
            "https://localhost/push",
            "https://127.0.0.1/push",
            "https://169.254.169.254/latest/meta-data",
            "https://[::1]/push",
            "https://2130706433/push",
            "https://evil.example.com/push",
            "https://fcm.googleapis.com.evil.com/push",
            "https://evilfcm.googleapis.com/push",
            "https://push.apple.com/x",  # the wildcard needs a label before the suffix
            "https://user:pw@fcm.googleapis.com/push",
            "https://evil.com\\@fcm.googleapis.com/push",
            "https://fcm.googleapis.com:8443/push",
            "https://fcm.googleapis.com/" + "a" * 2100,
            "ftp://fcm.googleapis.com/push",
            "//fcm.googleapis.com/push",
            "",
            None,
            12345,
        ],
    )
    def test_ssrf_and_malformed_endpoints_are_rejected(self, push_settings, db, endpoint):
        resp = subscribe(body(endpoint=endpoint))
        assert resp.status_code == 400
        assert db.tables["push_subscriptions"] == []
        assert set(resp.json()) == {"error"}

    @pytest.mark.parametrize(
        "endpoint",
        [
            "https://fcm.googleapis.com/fcm/send/abc",
            "https://updates.push.services.mozilla.com/wpush/v2/abc",
            "https://web.push.apple.com/abc",
            "https://wns2-par02p.notify.windows.com/w/?token=abc",
        ],
    )
    def test_known_push_services_are_accepted(self, push_settings, db, endpoint):
        assert subscribe(body(endpoint=endpoint)).status_code == 201

    def test_the_allowlist_comes_from_the_environment_setting(self, push_settings, db):
        push_settings.PUSH_ENDPOINT_HOSTS = ["push.example.org"]
        assert subscribe().status_code == 400
        assert subscribe(body(endpoint="https://push.example.org/x")).status_code == 201

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda b: b["places"].extend(place(key=f"PE:k{i}") for i in range(10)),  # 11 places
            lambda b: b["places"][0].update(key="bad key!"),
            lambda b: b["places"][0].update(key=""),
            lambda b: b["places"][0].update(key="k" * 81),
            lambda b: b["places"][0].update(lat=91),
            lambda b: b["places"][0].update(lat=-91),
            lambda b: b["places"][0].update(lon=181),
            lambda b: b["places"][0].update(lon="10"),
            lambda b: b["places"][0].update(lat=True),
            lambda b: b["places"][0].update(lat=float("nan")),
            lambda b: b["places"][0].update(country_code="pe"),
            lambda b: b["places"][0].update(country_code="PER"),
            lambda b: b["places"][0].update(country_code=None),
            lambda b: b["places"][0].update(level=7),
            lambda b: b["places"][0].update(level=-1),
            lambda b: b["places"][0].update(level="2"),
            lambda b: b["places"][0].update(level=True),
            lambda b: b["places"][0].update(name=""),
            lambda b: b["places"][0].update(name="n" * 121),
            lambda b: b["places"].append(place()),  # duplicated key
            lambda b: b.update(places={"key": "x"}),
            lambda b: b["places"].append("not an object"),
            lambda b: b.update(lang="fr"),
            lambda b: b["subscription"]["keys"].update(auth="not base64!"),
            lambda b: b["subscription"]["keys"].pop("p256dh"),
            lambda b: b["subscription"].pop("keys"),
            lambda b: b.update(subscription="https://fcm.googleapis.com/x"),
        ],
    )
    def test_limits_and_bad_values_are_rejected(self, push_settings, db, mutate):
        payload = body()
        mutate(payload)
        # json.dumps writes NaN, which Python accepts back: the server must still reject it.
        resp = subscribe(payload)
        assert resp.status_code == 400
        assert db.tables["push_subscriptions"] == [] and db.tables["push_watched_places"] == []

    def test_ten_places_are_accepted(self, push_settings, db):
        places = [place(key=f"PE:k{i}") for i in range(10)]
        assert subscribe(body(places=places)).json()["places"] == 10

    def test_coordinates_at_the_limits_are_accepted(self, push_settings, db):
        places = [place(key="a", lat=90, lon=180), place(key="b", lat=-90, lon=-180, level=None)]
        assert subscribe(body(places=places)).status_code == 201

    @pytest.mark.parametrize("raw", ["{not json", "", "[1, 2]", "null", '"text"', "\xff\xfe"])
    def test_malformed_bodies_get_a_plain_400(self, push_settings, db, raw):
        resp = client.post("/api/v1/push/subscriptions", data=raw, content_type="application/json")
        assert resp.status_code == 400
        text = resp.content.decode()
        for fragment in ("Expecting", "JSON parse", "Traceback", "line 1 column"):
            assert fragment not in text

    def test_oversized_body_is_rejected(self, push_settings, db):
        resp = subscribe(body(places=[place(name="n" * 70000)]))
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# PUT places / DELETE
# ---------------------------------------------------------------------------
class TestManage:
    def test_missing_wrong_or_foreign_tokens_are_401(self, push_settings, db):
        mine = subscribe(body(endpoint="https://fcm.googleapis.com/fcm/send/mine")).json()
        other = subscribe(body(endpoint="https://fcm.googleapis.com/fcm/send/other")).json()
        assert put_places(mine["id"], []).status_code == 401
        assert put_places(mine["id"], [], "wrong-token").status_code == 401
        assert put_places(mine["id"], [], other["token"]).status_code == 401
        assert client.put(
            f"/api/v1/push/subscriptions/{mine['id']}/places",
            data="{}",
            content_type="application/json",
            HTTP_AUTHORIZATION="Basic abc",
        ).status_code == 401
        assert put_places(mine["id"], [], mine["token"]).status_code == 200

    def test_unknown_subscription_is_404(self, push_settings, db):
        assert put_places(uuid.uuid4(), [], "x").status_code == 404

    def test_put_replaces_places_and_keeps_the_level_of_retained_ones(self, push_settings, db):
        created = subscribe(body(places=[place(key="A", level=1), place(key="B", level=None), place(key="C", level=3)])).json()
        sub_id, token = created["id"], created["token"]
        for row in db.tables["push_watched_places"]:  # the dispatch has been working
            if row["place_key"] == "A":
                row["last_level"] = 4
        resp = put_places(
            sub_id,
            [place(key="A", level=0, name="Renamed"), place(key="B", level=2), place(key="D", level=1)],
            token,
            lang="es",
        )
        assert resp.status_code == 200 and resp.json() == {"places": 3}
        rows = {r["place_key"]: r for r in db.tables["push_watched_places"]}
        assert set(rows) == {"A", "B", "D"}  # C removed, D added
        assert rows["A"]["last_level"] == 4 and rows["A"]["name"] == "Renamed"  # stored level wins
        assert rows["B"]["last_level"] == 2  # null seeded from the client level
        assert rows["D"]["last_level"] == 1
        assert db.tables["push_subscriptions"][0]["lang"] == "es"

    def test_put_validates_like_post(self, push_settings, db):
        created = subscribe().json()
        too_many = [place(key=f"k{i}") for i in range(11)]
        assert put_places(created["id"], too_many, created["token"]).status_code == 400
        assert put_places(created["id"], [place(level=9)], created["token"]).status_code == 400
        assert put_places(created["id"], [], created["token"], lang="zz").status_code == 400
        assert len(db.tables["push_watched_places"]) == 1  # untouched

    def test_delete_removes_everything_and_the_token_is_useless_afterwards(self, push_settings, db):
        created = subscribe().json()
        url = f"/api/v1/push/subscriptions/{created['id']}"
        assert client.delete(url, **bearer(created["token"])).status_code == 204
        assert db.tables["push_subscriptions"] == [] and db.tables["push_watched_places"] == []
        assert client.delete(url, **bearer(created["token"])).status_code == 404
        assert put_places(created["id"], [], created["token"]).status_code == 404

    def test_delete_with_a_bad_token_is_401_and_keeps_the_data(self, push_settings, db):
        created = subscribe().json()
        url = f"/api/v1/push/subscriptions/{created['id']}"
        assert client.delete(url).status_code == 401
        assert client.delete(url, **bearer("nope")).status_code == 401
        assert len(db.tables["push_subscriptions"]) == 1

    def test_delete_unknown_id_is_404(self, push_settings, db):
        assert client.delete(f"/api/v1/push/subscriptions/{uuid.uuid4()}", **bearer("x")).status_code == 404

    def test_a_malformed_id_does_not_match_any_route(self, push_settings, db):
        assert client.delete("/api/v1/push/subscriptions/not-a-uuid", **bearer("x")).status_code == 404


# ---------------------------------------------------------------------------
# POST dispatch
# ---------------------------------------------------------------------------
class TestDispatchEndpoint:
    def test_503_when_the_dispatch_token_is_not_configured(self, push_settings, db):
        push_settings.PUSH_DISPATCH_TOKEN = ""
        resp = client.post("/api/v1/push/dispatch", HTTP_X_DISPATCH_TOKEN="anything")
        assert resp.status_code == 503

    @pytest.mark.parametrize("headers", [{}, {"HTTP_X_DISPATCH_TOKEN": "wrong"}, {"HTTP_X_DISPATCH_TOKEN": ""}, {"HTTP_X_DISPATCH_TOKEN": "é"}])
    def test_401_without_or_with_a_wrong_token(self, push_settings, db, headers):
        resp = client.post("/api/v1/push/dispatch", **headers)
        assert resp.status_code == 401
        assert db.calls == []  # nothing ran

    def test_200_with_the_summary(self, push_settings, db):
        resp = client.post("/api/v1/push/dispatch", HTTP_X_DISPATCH_TOKEN="dispatch-secret-token")
        assert resp.status_code == 200
        data = resp.json()
        assert set(data) == {
            "checked", "notified", "rises", "skipped_degraded", "failed_queries",
            "send_failures", "removed_subscriptions", "budget_exhausted", "elapsed_seconds",
        }
        assert data["checked"] == 0 and data["budget_exhausted"] is False

    def test_the_token_is_not_accepted_as_a_query_parameter(self, push_settings, db):
        assert client.post("/api/v1/push/dispatch?token=dispatch-secret-token").status_code == 401

    def test_503_when_vapid_is_missing(self, push_settings, db):
        push_settings.VAPID_PRIVATE_KEY = ""
        resp = client.post("/api/v1/push/dispatch", HTTP_X_DISPATCH_TOKEN="dispatch-secret-token")
        assert resp.status_code == 503 and resp.json() == {"error": "Push alerts are not configured"}

    def test_get_is_not_allowed(self, push_settings):
        assert client.get("/api/v1/push/dispatch").status_code == 405


# ---------------------------------------------------------------------------
# Secrets and error text
# ---------------------------------------------------------------------------
class TestNoLeaks:
    def test_no_response_or_log_line_contains_secrets(self, push_settings, db, caplog):
        caplog.set_level(logging.DEBUG)
        secrets_seen: list[str] = []
        responses = []
        created = subscribe()
        responses.append(created)
        data = created.json()
        secrets_seen.append(data["token"])
        renewed = subscribe(body(lang="es"))
        responses.append(renewed)
        secrets_seen.append(renewed.json()["token"])
        responses.append(subscribe(body(auth="AAAAAAAAAAAAAAAAAAAAAA")))
        responses.append(put_places(data["id"], [place(level=9)], renewed.json()["token"]))
        responses.append(put_places(data["id"], [], "bad"))
        responses.append(client.get("/api/v1/push/config"))
        responses.append(client.post("/api/v1/push/dispatch", HTTP_X_DISPATCH_TOKEN="dispatch-secret-token"))
        responses.append(client.post("/api/v1/push/dispatch", HTTP_X_DISPATCH_TOKEN="nope"))
        responses.append(client.delete(f"/api/v1/push/subscriptions/{data['id']}", **bearer(renewed.json()["token"])))
        db.failure = APIError({"code": "XX000", "message": "relation push_subscriptions secret-detail"})
        responses.append(subscribe(body(endpoint="https://fcm.googleapis.com/fcm/send/zzz")))

        forbidden = [KEYS[1], AUTH, P256DH, "dispatch-secret-token"]
        for response in responses:
            text = response.content.decode()
            assert not any(secret in text for secret in forbidden)
        # a manage token is returned only by the response that created it
        assert secrets_seen[0] in created.content.decode()
        assert all(secrets_seen[0] not in r.content.decode() for r in responses if r is not created)
        assert all(secrets_seen[1] not in r.content.decode() for r in responses if r is not renewed)
        for secret in (*forbidden, *secrets_seen):
            assert secret not in caplog.text

    def test_supabase_failures_are_a_generic_503_without_exception_text(self, push_settings, db):
        db.failure = APIError({"code": "42P01", "message": "relation push_subscriptions does not exist secret-detail"})
        for response in (
            subscribe(),
            client.delete(f"/api/v1/push/subscriptions/{uuid.uuid4()}", **bearer("x")),
            put_places(uuid.uuid4(), [], "x"),
            client.post("/api/v1/push/dispatch", HTTP_X_DISPATCH_TOKEN="dispatch-secret-token"),
        ):
            assert response.status_code == 503
            text = response.content.decode()
            assert "secret-detail" not in text and "push_subscriptions" not in text and "42P01" not in text

    def test_missing_supabase_credentials_are_a_503(self, push_settings, no_supabase_env):
        resp = subscribe()
        assert resp.status_code == 503
        assert "SUPABASE_URL" not in resp.content.decode()

    def test_validation_errors_never_echo_the_input(self, push_settings, db):
        needle = "ZZ-UNIQUE-NEEDLE-ZZ"
        for payload in (
            body(endpoint=f"http://{needle}.example.com/x"),
            body(places=[place(key=f"bad {needle}")]),
            body(places=[place(name=needle * 20)]),
            body(lang=needle),
        ):
            resp = subscribe(payload)
            assert resp.status_code == 400
            assert needle not in resp.content.decode()


# ---------------------------------------------------------------------------
# Validation helpers and repositories
# ---------------------------------------------------------------------------
class TestHostAllowed:
    def test_exact_and_wildcard_hosts(self):
        allowed = ["fcm.googleapis.com", "*.push.apple.com"]
        assert host_allowed("fcm.googleapis.com", allowed)
        assert host_allowed("web.push.apple.com", allowed)
        assert host_allowed("a.b.push.apple.com", allowed)
        assert not host_allowed("push.apple.com", allowed)
        assert not host_allowed("evilpush.apple.com", allowed)
        assert not host_allowed("fcm.googleapis.com.evil.com", allowed)

    def test_bare_wildcards_never_match_everything(self):
        assert not host_allowed("anything.com", ["*", "*.", "*.com"])


class TestRepositories:
    def test_claim_rise_is_a_compare_and_set(self, db):
        subs = PushSubscriptionRepository()
        places = PushWatchedPlaceRepository()
        sub = subs.insert({"endpoint": ENDPOINT, "p256dh": P256DH, "auth": AUTH, "token_hash": "h", "lang": "en"})
        places.replace_places(sub["id"], [place(key="A", level=1), place(key="B", level=None)])
        rows = {r["place_key"]: r for r in db.tables["push_watched_places"]}
        a, b = rows["A"]["id"], rows["B"]["id"]
        assert places.claim_rise(a, 1, 3) is True
        assert places.claim_rise(a, 1, 3) is False  # second claim loses
        assert db.tables["push_watched_places"][0]["last_level"] == 3
        assert places.claim_rise(b, None, 2) is True  # null old level uses IS NULL
        assert places.claim_rise(b, None, 2) is False

    def test_rollback_claim_only_undoes_the_claim_it_made(self, db):
        subs = PushSubscriptionRepository()
        places = PushWatchedPlaceRepository()
        sub = subs.insert({"endpoint": ENDPOINT, "p256dh": P256DH, "auth": AUTH, "token_hash": "h", "lang": "en"})
        places.replace_places(sub["id"], [place(key="A", level=1)])
        pid = db.tables["push_watched_places"][0]["id"]
        assert places.claim_rise(pid, 1, 3)
        assert places.rollback_claim(pid, 3, 1) is True
        assert db.tables["push_watched_places"][0]["last_level"] == 1
        assert places.rollback_claim(pid, 3, 1) is False  # nothing left to undo
        places.mark_checked(pid, 4)
        assert places.rollback_claim(pid, 3, 1) is False  # a newer level is not overwritten
        assert db.tables["push_watched_places"][0]["last_level"] == 4

    def test_mark_checked_keeps_or_sets_the_level_and_can_be_conditional(self, db):
        from apps.notifications.repositories import UNSET

        subs = PushSubscriptionRepository()
        places = PushWatchedPlaceRepository()
        sub = subs.insert({"endpoint": ENDPOINT, "p256dh": P256DH, "auth": AUTH, "token_hash": "h", "lang": "en"})
        places.replace_places(sub["id"], [place(key="A", level=2)])
        pid = db.tables["push_watched_places"][0]["id"]
        assert places.mark_checked(pid, None, UNSET) is True
        row = db.tables["push_watched_places"][0]
        assert row["last_level"] == 2 and row["last_checked_at"]
        assert places.mark_checked(pid, 0, expected_level=1) is False  # stored level is 2
        assert db.tables["push_watched_places"][0]["last_level"] == 2
        assert places.mark_checked(pid, 0, expected_level=2) is True
        assert db.tables["push_watched_places"][0]["last_level"] == 0

    def test_list_due_orders_never_checked_first_and_joins_the_subscription(self, db):
        subs = PushSubscriptionRepository()
        places = PushWatchedPlaceRepository()
        sub = subs.insert({"endpoint": ENDPOINT, "p256dh": P256DH, "auth": AUTH, "token_hash": "h", "lang": "es"})
        places.replace_places(sub["id"], [place(key=k) for k in "ABC"])
        stamps = {"A": "2026-12-05T10:00:00Z", "B": None, "C": "2026-12-05T09:00:00Z"}
        for row in db.tables["push_watched_places"]:
            row["last_checked_at"] = stamps[row["place_key"]]
        due = places.list_due(10)
        assert [r["place_key"] for r in due] == ["B", "C", "A"]
        assert due[0]["subscription"]["lang"] == "es" and due[0]["subscription"]["endpoint"] == ENDPOINT
        assert "push_subscriptions" not in due[0]
        assert [r["place_key"] for r in places.list_due(2)] == ["B", "C"]

    def test_record_failure_counts_and_success_resets(self, db):
        subs = PushSubscriptionRepository()
        sub = subs.insert({"endpoint": ENDPOINT, "p256dh": P256DH, "auth": AUTH, "token_hash": "h", "lang": "en"})
        assert subs.record_failure(sub["id"]) == 1
        assert subs.record_failure(sub["id"]) == 2
        subs.record_success(sub["id"])
        row = subs.get_by_id(sub["id"])
        assert row["failure_count"] == 0 and row["last_success_at"]
        assert subs.record_failure("00000000-0000-0000-0000-000000000000") == 0

    def test_lookups_return_none_when_missing(self, db):
        subs = PushSubscriptionRepository()
        assert subs.get_by_id("nope") is None and subs.get_by_endpoint("nope") is None
        assert subs.delete("nope") is False
