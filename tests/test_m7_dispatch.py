# tests/test_m7_dispatch.py
"""M7 · Dispatch of Web Push alerts: the rule applied to stored places, retries, claims.

Everything is offline: a fake alert engine (``compute``), a fake sender and the
in-memory Supabase fake of test_m7_push_api.py behind the real repositories.
"""
from __future__ import annotations

import base64
import io
import json
import threading
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from hypothesis import HealthCheck, given, settings as hyp_settings, strategies as st

from apps.notifications.management.commands.generate_vapid_keys import generate_vapid_keypair
from apps.notifications.repositories import PushStore
from integrations.weather_providers.base import HazardAlert
from services import alert_engine, notification_service
from services.notification_service import (
    SendResult,
    WebPushSender,
    build_payload,
    classify_status,
    dispatch,
    topic_for,
)
from tests.test_m7_push_api import FakeSupabase, db, push_settings  # noqa: F401  (fixtures)

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
OK = SendResult(True, 201)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def alert(level: int) -> HazardAlert:
    return HazardAlert(
        id=f"a{level}", hazard="lluvia_intensa", level=level, kind="official", source="senamhi",
        title="t", description="d", official_recommendation=None, area_name=None,
        starts_at=None, ends_at=None, source_url=None,
    )


def result(level: int, failing: tuple[str, ...] = (), sources=("senamhi", "open_meteo"), alerts=None, overall=None):
    """A fake engine answer. ``failing`` sources are reported ok=False."""
    levels = alerts if alerts is not None else ([level] if level > 0 else [])
    statuses = [alert_engine.SourceStatus(s, s not in failing, "down" if s in failing else None) for s in sources]
    return alert_engine.AlertsResult(
        alerts=[alert(lvl) for lvl in levels], sources_status=statuses,
        overall_level=level if overall is None else overall,
    )


class Engine:
    """Fake ``compute``: answers by (country, lat, lon) and counts the calls."""

    def __init__(self, default=None):
        self.answers: dict[tuple, object] = {}
        self.default = default
        self.calls: list[tuple] = []
        self._lock = threading.Lock()

    def __call__(self, country, lat, lon):
        with self._lock:
            self.calls.append((country, lat, lon))
        answer = self.answers.get((country, lat, lon), self.default)
        if isinstance(answer, Exception):
            raise answer
        return answer


class Sender:
    def __init__(self, *results):
        self.results = list(results)
        self.calls: list[SimpleNamespace] = []

    def __call__(self, subscription, payload, *, topic, ttl):
        self.calls.append(SimpleNamespace(subscription=subscription, payload=payload, topic=topic, ttl=ttl))
        return self.results.pop(0) if self.results else OK


def add_sub(db, endpoint="https://fcm.googleapis.com/fcm/send/e1", lang="en", failure_count=0):
    row = {
        "id": str(uuid.uuid4()), "endpoint": endpoint, "p256dh": "p", "auth": "a", "token_hash": "h",
        "lang": lang, "user_agent": None, "failure_count": failure_count, "last_success_at": None,
    }
    db.tables["push_subscriptions"].append(row)
    return row


def add_place(db, sub, key="PE:-16.41:-71.54", country="PE", lat=-16.409, lon=-71.537, level=None, checked=None, name="Arequipa"):
    row = {
        "id": str(uuid.uuid4()), "subscription_id": sub["id"], "place_key": key, "name": name, "region": None,
        "country_code": country, "latitude": lat, "longitude": lon, "last_level": level,
        "last_checked_at": checked, "last_notified_at": None,
    }
    db.tables["push_watched_places"].append(row)
    return row


def run(db, engine, sender, **kwargs):
    kwargs.setdefault("budget", 100)
    return dispatch(now=NOW, sender=sender, compute=engine, repo=kwargs.pop("repo", PushStore()), **kwargs)


def level_of(row):
    return row["last_level"]


KEY = ("PE", -16.409, -71.537)


# ---------------------------------------------------------------------------
# The rule applied by the dispatch
# ---------------------------------------------------------------------------
class TestRule:
    def test_first_complete_reading_establishes_the_reference_without_a_notice(self, db):
        place = add_place(db, add_sub(db), level=None)
        sender = Sender()
        summary = run(db, Engine(result(2)), sender)
        assert level_of(place) == 2 and sender.calls == []
        assert summary.checked == 1 and summary.rises == 0 and summary.notified == 0
        assert place["last_checked_at"] == "2026-12-05T12:00:00.000000Z"

    def test_first_degraded_reading_sets_nothing(self, db):
        place = add_place(db, add_sub(db), level=None)
        summary = run(db, Engine(result(2, failing=("senamhi",))), Sender())
        assert level_of(place) is None and summary.skipped_degraded == 1
        assert place["last_checked_at"]  # the query itself worked

    def test_equal_level_sends_nothing(self, db):
        place = add_place(db, add_sub(db), level=2)
        sender = Sender()
        summary = run(db, Engine(result(2)), sender)
        assert sender.calls == [] and level_of(place) == 2 and summary.rises == 0

    def test_rise_sends_exactly_one_push(self, db):
        sub = add_sub(db)
        place = add_place(db, sub, level=1)
        sender = Sender()
        summary = run(db, Engine(result(3)), sender)
        assert len(sender.calls) == 1
        assert level_of(place) == 3
        assert (summary.rises, summary.notified, summary.send_failures) == (1, 1, 0)
        assert place["last_notified_at"] == "2026-12-05T12:00:00.000000Z"
        assert sub["last_success_at"] and sub["failure_count"] == 0

    def test_a_drop_lowers_silently_and_a_later_rise_notifies_again(self, db):
        place = add_place(db, add_sub(db), level=3)
        sender = Sender()
        engine = Engine(result(1))
        run(db, engine, sender)
        assert level_of(place) == 1 and sender.calls == []
        engine.default = result(2)
        run(db, engine, sender)
        assert len(sender.calls) == 1 and level_of(place) == 2
        assert sender.calls[0].payload["previous_level"] == 1 and sender.calls[0].payload["level"] == 2

    def test_a_source_down_never_notifies_and_keeps_the_reference(self, db):
        place = add_place(db, add_sub(db), level=0)
        sender = Sender()
        # the engine raises overall_level to 2 when a source failed and nothing was found
        summary = run(db, Engine(result(2, failing=("senamhi",), alerts=[], overall=2)), sender)
        assert sender.calls == [] and level_of(place) == 0
        assert summary.skipped_degraded == 1 and summary.rises == 0

    def test_a_degraded_reading_cannot_lower_the_reference(self, db):
        place = add_place(db, add_sub(db), level=3)
        run(db, Engine(result(1, failing=("open_meteo",))), Sender())
        assert level_of(place) == 3

    def test_degraded_with_a_real_higher_alert_notifies(self, db):
        place = add_place(db, add_sub(db), level=1)
        sender = Sender()
        run(db, Engine(result(3, failing=("open_meteo",))), sender)
        assert len(sender.calls) == 1 and level_of(place) == 3

    def test_auxiliary_sources_do_not_make_a_reading_degraded(self, db):
        place = add_place(db, add_sub(db), level=3)
        reading = result(0, sources=("senamhi", "recommendations"), failing=("recommendations",))
        run(db, Engine(reading), Sender())
        assert level_of(place) == 0  # a complete drop

    def test_engine_exception_changes_nothing_and_is_counted(self, db):
        place = add_place(db, add_sub(db), level=1, checked="2026-12-01T00:00:00Z")
        sender = Sender()
        summary = run(db, Engine(RuntimeError("boom secret")), sender)
        assert summary.failed_queries == 1 and summary.checked == 0
        assert level_of(place) == 1 and place["last_checked_at"] == "2026-12-01T00:00:00Z"
        assert sender.calls == []

    def test_all_sources_failed_is_a_failed_query(self, db):
        place = add_place(db, add_sub(db), level=1, checked="2026-12-01T00:00:00Z")
        engine = Engine(result(2, failing=("senamhi", "open_meteo")))
        summary = run(db, engine, Sender())
        assert summary.failed_queries == 1 and summary.skipped_degraded == 0
        assert level_of(place) == 1 and place["last_checked_at"] == "2026-12-01T00:00:00Z"

    def test_no_provider_consulted_is_a_failed_query(self, db):
        add_place(db, add_sub(db), level=1)
        summary = run(db, Engine(result(2, sources=())), Sender())
        assert summary.failed_queries == 1

    def test_a_failed_engine_call_does_not_stop_the_other_places(self, db):
        sub = add_sub(db)
        bad = add_place(db, sub, key="BAD", lat=1.0, lon=1.0, level=1)
        good = add_place(db, sub, key="GOOD", lat=2.0, lon=2.0, level=1)
        engine = Engine(result(3))
        engine.answers[("PE", 1.0, 1.0)] = TimeoutError("x")
        sender = Sender()
        summary = run(db, engine, sender)
        assert summary.failed_queries == 1 and level_of(bad) == 1 and level_of(good) == 3
        assert len(sender.calls) == 1


# ---------------------------------------------------------------------------
# Retries and double runs
# ---------------------------------------------------------------------------
class TestNoDuplicates:
    def test_running_twice_with_the_same_rise_sends_once(self, db):
        add_place(db, add_sub(db), level=1)
        sender, engine = Sender(), Engine(result(3))
        first = run(db, engine, sender)
        second = run(db, engine, sender)
        assert len(sender.calls) == 1
        assert first.notified == 1 and second.notified == 0 and second.rises == 0

    @pytest.mark.parametrize("status", [503, 500, 429, 408])
    def test_a_transient_failure_rolls_the_claim_back_and_the_next_run_sends_once(self, db, status):
        sub = add_sub(db)
        place = add_place(db, sub, level=1)
        engine = Engine(result(3))
        failing = Sender(classify_status(status))
        first = run(db, engine, failing)
        assert len(failing.calls) == 1
        assert level_of(place) == 1  # claim undone
        assert first.send_failures == 1 and first.notified == 0 and first.rises == 1
        assert sub["failure_count"] == 1 and place["last_notified_at"] is None
        working = Sender()
        second = run(db, engine, working)
        assert len(working.calls) == 1 and level_of(place) == 3 and second.notified == 1
        assert sub["failure_count"] == 0  # a success resets the counter
        third = run(db, engine, working)
        assert len(working.calls) == 1 and third.rises == 0

    def test_two_overlapping_runs_send_once(self, db):
        add_place(db, add_sub(db), level=1)
        engine = Engine(result(3))

        class StaleStore(PushStore):
            """Run B read its list before run A claimed the rise."""

            def __init__(self, snapshot):
                super().__init__()
                self.snapshot = snapshot

            def list_due(self, limit):
                return self.snapshot

        snapshot = PushStore().list_due(10)
        sender = Sender()
        run(db, engine, sender)  # run A
        late = run(db, engine, sender, repo=StaleStore(snapshot))  # run B, stale view
        assert len(sender.calls) == 1
        assert late.rises == 0 and late.notified == 0

    def test_a_stale_lowering_cannot_overwrite_a_newer_claim(self, db):
        place = add_place(db, add_sub(db), level=1)
        snapshot = PushStore().list_due(10)  # run B saw level 1
        run(db, Engine(result(3)), Sender())  # run A claimed 1 -> 3

        class StaleStore(PushStore):
            def list_due(self, limit):
                return snapshot

        sender = Sender()
        # run B's reading says calm (0): it wants to lower from 1, but the stored level is already 3
        run(db, Engine(result(0)), sender, repo=StaleStore(snapshot))
        assert level_of(place) == 3 and sender.calls == []

    def test_gone_endpoint_410_deletes_the_subscription_and_its_places(self, db):
        sub = add_sub(db)
        add_place(db, sub, level=1)
        other = add_sub(db, endpoint="https://fcm.googleapis.com/fcm/send/e2")
        keep = add_place(db, other, key="X", lat=5.0, lon=5.0, level=3)
        sender = Sender(classify_status(410))
        summary = run(db, Engine(result(3)), sender)
        assert summary.removed_subscriptions == 1 and summary.send_failures == 1
        assert [s["id"] for s in db.tables["push_subscriptions"]] == [other["id"]]
        assert db.tables["push_watched_places"] == [keep]

    def test_404_also_deletes_the_subscription(self, db):
        add_place(db, add_sub(db), level=1)
        summary = run(db, Engine(result(3)), Sender(classify_status(404)))
        assert summary.removed_subscriptions == 1
        assert db.tables["push_subscriptions"] == [] and db.tables["push_watched_places"] == []

    def test_places_of_a_removed_subscription_are_skipped_in_the_same_run(self, db):
        sub = add_sub(db)
        add_place(db, sub, key="A", lat=1.0, lon=1.0, level=0, checked="2026-12-01T00:00:00Z")
        add_place(db, sub, key="B", lat=2.0, lon=2.0, level=0, checked="2026-12-02T00:00:00Z")
        sender = Sender(classify_status(410))
        run(db, Engine(result(3)), sender)
        assert len(sender.calls) == 1  # B was not pushed to a dead endpoint

    def test_a_400_counts_a_failure_and_never_resends(self, db):
        sub = add_sub(db)
        place = add_place(db, sub, level=1)
        engine = Engine(result(3))
        sender = Sender(classify_status(400))
        summary = run(db, engine, sender)
        assert summary.send_failures == 1 and summary.removed_subscriptions == 0
        assert sub["failure_count"] == 1
        assert level_of(place) == 3  # no rollback: a rejected push is not retried
        again = run(db, engine, sender)
        assert len(sender.calls) == 1 and again.rises == 0

    def test_ten_consecutive_failures_delete_the_subscription(self, db):
        sub = add_sub(db, failure_count=9)
        add_place(db, sub, level=1)
        summary = run(db, Engine(result(3)), Sender(classify_status(400)))
        assert summary.removed_subscriptions == 1 and db.tables["push_subscriptions"] == []

    def test_nine_failures_keep_it(self, db):
        sub = add_sub(db, failure_count=8)
        add_place(db, sub, level=1)
        run(db, Engine(result(3)), Sender(classify_status(400)))
        assert sub["failure_count"] == 9 and len(db.tables["push_subscriptions"]) == 1

    def test_a_local_sender_problem_rolls_back_without_counting_against_the_subscription(self, db):
        sub = add_sub(db)
        place = add_place(db, sub, level=1)
        local = SendResult(False, None, retryable=True, count_failure=False)
        run(db, Engine(result(3)), Sender(local))
        assert level_of(place) == 1 and sub["failure_count"] == 0

    def test_a_sender_that_raises_is_treated_as_a_retryable_local_failure(self, db):
        sub = add_sub(db)
        place = add_place(db, sub, level=1)

        def exploding(*args, **kwargs):
            raise RuntimeError("secret detail")

        summary = run(db, Engine(result(3)), exploding)
        assert summary.send_failures == 1 and level_of(place) == 1 and sub["failure_count"] == 0

    def test_disabled_subscription_behaviour_delete_is_the_off_switch(self, db):
        """There is no 'disabled' flag: a deleted subscription's places are simply gone."""
        sub = add_sub(db)
        add_place(db, sub, level=1)
        db.tables["push_watched_places"].clear()  # what DELETE /subscriptions/<id> cascades to
        sender = Sender()
        summary = run(db, Engine(result(4)), sender)
        assert sender.calls == [] and summary.checked == 0


# ---------------------------------------------------------------------------
# Budget, grouping, ordering
# ---------------------------------------------------------------------------
class TestBudgetAndGrouping:
    def test_zero_budget_stops_before_touching_anything(self, db):
        place = add_place(db, add_sub(db), level=1, checked="2026-12-01T00:00:00Z")
        engine = Engine(result(3))
        summary = run(db, engine, Sender(), budget=0)
        assert summary.budget_exhausted is True and summary.checked == 0
        assert engine.calls == [] and place["last_checked_at"] == "2026-12-01T00:00:00Z"

    def test_places_not_reached_keep_their_old_last_checked_at(self, db, monkeypatch):
        clock = SimpleNamespace(t=0.0)
        monkeypatch.setattr(notification_service, "_clock", lambda: clock.t)

        class TickingStore(PushStore):
            def mark_checked(self, *args, **kwargs):
                clock.t += 10  # every processed place costs 10 s
                return super().mark_checked(*args, **kwargs)

        sub = add_sub(db)
        first = add_place(db, sub, key="A", lat=1.0, lon=1.0, level=0, checked="2026-12-01T00:00:00Z")
        second = add_place(db, sub, key="B", lat=2.0, lon=2.0, level=0, checked="2026-12-02T00:00:00Z")
        third = add_place(db, sub, key="C", lat=3.0, lon=3.0, level=0, checked="2026-12-03T00:00:00Z")
        summary = run(db, Engine(result(0)), Sender(), budget=15, repo=TickingStore())
        assert summary.budget_exhausted is True and summary.checked == 2
        assert first["last_checked_at"].startswith("2026-12-05") and second["last_checked_at"].startswith("2026-12-05")
        assert third["last_checked_at"] == "2026-12-03T00:00:00Z"

    def test_the_least_recently_checked_places_go_first(self, db):
        sub = add_sub(db)
        add_place(db, sub, key="NEW", lat=1.0, lon=1.0, checked=None)
        add_place(db, sub, key="OLD", lat=2.0, lon=2.0, checked="2026-12-01T00:00:00Z")
        add_place(db, sub, key="MID", lat=3.0, lon=3.0, checked="2026-12-03T00:00:00Z")
        assert [row["place_key"] for row in PushStore().list_due(10)] == ["NEW", "OLD", "MID"]
        assert [row["place_key"] for row in PushStore().list_due(2)] == ["NEW", "OLD"]
        engine = Engine(result(0))
        run(db, engine, Sender())
        assert sorted(engine.calls) == [("PE", 1.0, 1.0), ("PE", 2.0, 2.0), ("PE", 3.0, 3.0)]

    def test_one_engine_call_is_shared_by_subscriptions_watching_the_same_place(self, db):
        one, two = add_sub(db), add_sub(db, endpoint="https://fcm.googleapis.com/fcm/send/e2", lang="es")
        add_place(db, one, level=1, lat=-16.40901, lon=-71.53701)
        add_place(db, two, level=1, lat=-16.40899, lon=-71.53699)  # same 4-decimal cell
        engine, sender = Engine(result(3)), Sender()
        summary = run(db, engine, sender)
        assert len(engine.calls) == 1
        assert len(sender.calls) == 2 and summary.notified == 2
        assert {c.subscription["lang"] for c in sender.calls} == {"en", "es"}

    def test_different_cells_or_countries_are_different_calls(self, db):
        sub = add_sub(db)
        add_place(db, sub, key="A", country="PE", lat=1.0, lon=1.0, level=0)
        add_place(db, sub, key="B", country="MX", lat=1.0, lon=1.0, level=0)
        add_place(db, sub, key="C", country="PE", lat=1.0002, lon=1.0, level=0)
        engine = Engine(result(0))
        run(db, engine, Sender())
        assert len(engine.calls) == 3

    def test_more_places_than_workers_are_all_processed(self, db):
        sub = add_sub(db)
        places = [add_place(db, sub, key=f"K{i}", lat=float(i), lon=float(i), level=0) for i in range(9)]
        engine, sender = Engine(result(2)), Sender()
        summary = run(db, engine, sender)
        assert summary.checked == 9 and len(sender.calls) == 9
        assert all(level_of(p) == 2 for p in places)

    def test_malformed_rows_are_skipped(self, db):
        class Store(PushStore):
            def list_due(self, limit):
                return [
                    {"id": "1", "place_key": "A", "country_code": "PE", "latitude": "x", "longitude": 1,
                     "last_level": 1, "subscription": {"id": "s", "lang": "en"}},
                    {"id": "2", "place_key": "B", "country_code": "PE", "latitude": 1, "longitude": 1,
                     "last_level": 1, "subscription": None},
                ]

        engine = Engine(result(3))
        summary = run(db, engine, Sender(), repo=Store())
        assert engine.calls == [] and summary.checked == 0

    def test_summary_shape(self, db):
        summary = run(db, Engine(result(0)), Sender())
        assert set(summary.as_dict()) == {
            "checked", "notified", "rises", "skipped_degraded", "failed_queries",
            "send_failures", "removed_subscriptions", "budget_exhausted", "elapsed_seconds",
        }
        json.dumps(summary.as_dict())


# ---------------------------------------------------------------------------
# Payload
# ---------------------------------------------------------------------------
class TestPayload:
    def test_english_payload_topic_and_ttl(self, db):
        add_place(db, add_sub(db, lang="en"), key="PE:-16.41:-71.54", level=1, name="Arequipa")
        sender = Sender()
        run(db, Engine(result(3)), sender)
        call = sender.calls[0]
        assert call.ttl == 3600
        assert call.topic == topic_for("PE:-16.41:-71.54") and len(call.topic) == 24
        payload = call.payload
        assert set(payload) == {"title", "body", "tag", "url", "level", "previous_level"}
        assert payload["tag"] == "place-PE:-16.41:-71.54" and payload["url"] == "/?place=PE:-16.41:-71.54"
        assert (payload["level"], payload["previous_level"]) == (3, 1)
        assert "Arequipa" in payload["title"]
        assert "Watchful" in payload["body"] and "Danger" in payload["body"]

    def test_spanish_payload(self, db):
        add_place(db, add_sub(db, lang="es"), level=2, name="Arequipa")
        sender = Sender()
        run(db, Engine(result(4)), sender)
        payload = sender.calls[0].payload
        assert "Arequipa" in payload["title"] and "riesgo" in payload["title"]
        assert "Precaución" in payload["body"] and "Extremo" in payload["body"]

    def test_topic_is_the_first_24_hex_chars_of_sha256(self):
        import hashlib

        assert topic_for("abc") == hashlib.sha256(b"abc").hexdigest()[:24]
        assert topic_for("a") != topic_for("b")

    def test_all_level_names(self):
        place = {"place_key": "k", "name": "N"}
        names_en = ["Calm", "Watchful", "Caution", "Danger", "Extreme"]
        names_es = ["Calma", "Atento", "Precaución", "Peligro", "Extremo"]
        for level in range(5):
            assert names_en[level] in build_payload(place, 0, level, "en")["body"]
            assert names_es[level] in build_payload(place, 0, level, "es")["body"]

    def test_unknown_language_falls_back_to_english(self):
        assert "Risk rose" in build_payload({"place_key": "k", "name": "N"}, 1, 2, "fr")["title"]


# ---------------------------------------------------------------------------
# Property: pushes == strict rises of the running reference
# ---------------------------------------------------------------------------
@given(st.lists(st.integers(min_value=0, max_value=4), min_size=1, max_size=12))
@hyp_settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_pushes_equal_the_rises_of_the_complete_reading_sequence(levels):
    fake = FakeSupabase()
    with patch("core.supabase_repository.get_client", return_value=fake):
        place = add_place(fake, add_sub(fake), level=None)
        sender, engine = Sender(), Engine()
        reference, expected = None, 0
        for level in levels:
            engine.default = result(level)
            run(fake, engine, sender)
            if reference is None:
                reference = level
            elif level > reference:
                expected += 1
                reference = level
            else:
                reference = level if level < reference else reference
        assert len(sender.calls) == expected
        assert level_of(place) == reference


# ---------------------------------------------------------------------------
# Real sender (pywebpush), offline
# ---------------------------------------------------------------------------
def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def browser_subscription(endpoint="https://fcm.googleapis.com/fcm/send/abc"):
    """A subscription as a browser would create it: a real P-256 key and a 16-byte auth secret."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    import os

    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return {"endpoint": endpoint, "p256dh": b64(public), "auth": b64(os.urandom(16))}, key


class FakeSession:
    def __init__(self, status=201, error: Exception | None = None):
        self.status, self.error, self.requests = status, error, []

    def post(self, endpoint, data=None, headers=None, timeout=None, **kwargs):
        self.requests.append(SimpleNamespace(endpoint=endpoint, data=data, headers=dict(headers or {}), timeout=timeout))
        if self.error is not None:
            raise self.error
        return SimpleNamespace(status_code=self.status, reason="r", text="body-with-detail", headers={})


class TestRealSender:
    PAYLOAD = {"title": "t", "body": "b", "tag": "place-k", "url": "/?place=k", "level": 3, "previous_level": 1}

    def make(self, session):
        public, private = generate_vapid_keypair()
        return WebPushSender(private, "mailto:alerts@example.org", session=session), public

    def test_encrypts_signs_and_sends_with_topic_and_ttl(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import ec

        session = FakeSession(201)
        sender, public = self.make(session)
        subscription, _ = browser_subscription()
        outcome = sender(subscription, self.PAYLOAD, topic="abcdef", ttl=3600)
        assert outcome.ok and outcome.status_code == 201
        sent = session.requests[0]
        assert sent.endpoint == subscription["endpoint"] and sent.timeout == 10.0
        headers = {k.lower(): v for k, v in sent.headers.items()}
        assert headers["topic"] == "abcdef" and headers["ttl"] == "3600"
        assert headers["urgency"] == "high" and headers["content-encoding"] == "aes128gcm"
        assert isinstance(sent.data, bytes) and b"place-k" not in sent.data  # the payload is encrypted
        scheme, _, rest = headers["authorization"].partition(" ")
        assert scheme == "vapid"
        fields = dict(part.strip().split("=", 1) for part in rest.split(","))
        assert fields["k"] == public
        public_key = ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256R1(), base64.urlsafe_b64decode(public + "=" * (-len(public) % 4))
        )
        claims = jwt.decode(fields["t"], public_key, algorithms=["ES256"], audience="https://fcm.googleapis.com")
        assert claims["sub"] == "mailto:alerts@example.org"

    def test_the_payload_decrypts_with_the_browser_key(self):
        import http_ece
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        session = FakeSession(201)
        sender, _ = self.make(session)
        subscription, browser_key = browser_subscription()
        sender(subscription, self.PAYLOAD, topic="t", ttl=60)
        plain = http_ece.decrypt(
            session.requests[0].data,
            private_key=browser_key,
            auth_secret=base64.urlsafe_b64decode(subscription["auth"] + "=="),
        )
        assert json.loads(plain) == self.PAYLOAD

    def test_urgency_is_normal_below_level_3(self):
        session = FakeSession(201)
        sender, _ = self.make(session)
        subscription, _ = browser_subscription()
        sender(subscription, {**self.PAYLOAD, "level": 2}, topic="t", ttl=60)
        assert "urgency" not in {k.lower() for k in session.requests[0].headers}

    @pytest.mark.parametrize(
        "status,expected",
        [
            (201, dict(ok=True)),
            (404, dict(ok=False, gone=True, retryable=False)),
            (410, dict(ok=False, gone=True, retryable=False)),
            (429, dict(ok=False, gone=False, retryable=True)),
            (503, dict(ok=False, gone=False, retryable=True)),
            (500, dict(ok=False, gone=False, retryable=True)),
            (400, dict(ok=False, gone=False, retryable=False)),
            (401, dict(ok=False, gone=False, retryable=False)),
            (413, dict(ok=False, gone=False, retryable=False)),
        ],
    )
    def test_http_statuses_are_classified_not_raised(self, status, expected):
        sender, _ = self.make(FakeSession(status))
        subscription, _ = browser_subscription()
        outcome = sender(subscription, self.PAYLOAD, topic="t", ttl=60)
        assert outcome.status_code == status
        for field, value in expected.items():
            assert getattr(outcome, field) == value, field

    def test_network_errors_are_retryable_and_do_not_count_against_the_subscription(self):
        import requests

        for error in (requests.Timeout("slow"), requests.ConnectionError("down")):
            sender, _ = self.make(FakeSession(error=error))
            subscription, _ = browser_subscription()
            outcome = sender(subscription, self.PAYLOAD, topic="t", ttl=60)
            assert not outcome.ok and outcome.retryable and not outcome.gone and not outcome.count_failure

    def test_a_broken_subscription_key_is_a_local_failure_not_an_exception(self):
        sender, _ = self.make(FakeSession(201))
        outcome = sender({"endpoint": "https://fcm.googleapis.com/x", "p256dh": "!!", "auth": "!!"}, self.PAYLOAD, topic="t", ttl=60)
        assert not outcome.ok and not outcome.count_failure

    def test_a_bad_private_key_is_a_local_failure_not_an_exception(self):
        sender = WebPushSender("not-a-key", "mailto:a@example.org", session=FakeSession(201))
        subscription, _ = browser_subscription()
        outcome = sender(subscription, self.PAYLOAD, topic="t", ttl=60)
        assert not outcome.ok and outcome.retryable and not outcome.count_failure

    def test_the_sender_never_logs_secrets(self, caplog):
        import logging

        caplog.set_level(logging.DEBUG)
        public, private = generate_vapid_keypair()
        subscription, _ = browser_subscription()
        sender = WebPushSender(private, "mailto:a@example.org", session=FakeSession(503))
        sender(subscription, self.PAYLOAD, topic="t", ttl=60)
        sender2 = WebPushSender(private, "mailto:a@example.org", session=FakeSession(201))
        sender2({"endpoint": subscription["endpoint"], "p256dh": "!!", "auth": subscription["auth"]}, self.PAYLOAD, topic="t", ttl=60)
        for secret in (private, subscription["auth"], subscription["p256dh"], subscription["endpoint"], "body-with-detail"):
            assert secret not in caplog.text

    def test_from_settings_requires_the_vapid_values(self, push_settings):
        assert isinstance(WebPushSender.from_settings(), WebPushSender)
        push_settings.VAPID_SUBJECT = ""
        with pytest.raises(notification_service.PushNotConfiguredError):
            WebPushSender.from_settings()

    def test_dispatch_without_a_sender_needs_vapid_configuration(self, push_settings, db):
        push_settings.VAPID_PRIVATE_KEY = ""
        with pytest.raises(notification_service.PushNotConfiguredError):
            dispatch(now=NOW, compute=Engine(result(0)), repo=PushStore(), budget=5)

    def test_end_to_end_with_the_real_sender_class(self, push_settings, db):
        subscription, _ = browser_subscription()
        sub = add_sub(db, endpoint=subscription["endpoint"])
        sub["p256dh"], sub["auth"] = subscription["p256dh"], subscription["auth"]
        place = add_place(db, sub, level=1)
        session = FakeSession(201)
        sender = WebPushSender(push_settings.VAPID_PRIVATE_KEY, push_settings.VAPID_SUBJECT, session=session)
        summary = dispatch(now=NOW, sender=sender, compute=Engine(result(3)), repo=PushStore(), budget=30)
        assert summary.notified == 1 and len(session.requests) == 1 and level_of(place) == 3


class TestClassifyStatus:
    @pytest.mark.parametrize("code", [200, 201, 202, 204])
    def test_success(self, code):
        assert classify_status(code).ok

    @pytest.mark.parametrize("code", [404, 410])
    def test_gone(self, code):
        result_ = classify_status(code)
        assert result_.gone and not result_.retryable and not result_.ok

    @pytest.mark.parametrize("code", [408, 429, 500, 502, 503, 504])
    def test_retryable(self, code):
        result_ = classify_status(code)
        assert result_.retryable and not result_.gone

    @pytest.mark.parametrize("code", [400, 401, 403, 413])
    def test_permanent_client_errors(self, code):
        result_ = classify_status(code)
        assert not (result_.ok or result_.retryable or result_.gone) and result_.count_failure


# ---------------------------------------------------------------------------
# VAPID keys and management commands
# ---------------------------------------------------------------------------
class TestVapidKeys:
    def test_generated_pair_has_the_expected_encoding(self):
        public, private = generate_vapid_keypair()
        assert "=" not in public and "=" not in private
        assert len(base64.urlsafe_b64decode(public + "==")) == 65 and base64.urlsafe_b64decode(public + "==")[0] == 4
        assert len(base64.urlsafe_b64decode(private + "==")) == 32
        assert generate_vapid_keypair() != (public, private)

    def test_a_real_signature_verifies_against_the_generated_public_key(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import ec
        from py_vapid import Vapid

        public, private = generate_vapid_keypair()
        vapid = Vapid.from_string(private)  # the loader pywebpush.webpush() uses for a string key
        headers = vapid.sign({"sub": "mailto:a@example.org", "aud": "https://fcm.googleapis.com", "exp": 4102444800})
        token = headers["Authorization"].split("t=")[1].split(",")[0]
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), base64.urlsafe_b64decode(public + "=="))
        claims = jwt.decode(token, key, algorithms=["ES256"], audience="https://fcm.googleapis.com")
        assert claims["sub"] == "mailto:a@example.org"
        assert headers["Authorization"].split("k=")[1].strip() == public

    def test_command_prints_the_two_environment_lines(self):
        out = io.StringIO()
        call_command("generate_vapid_keys", stdout=out, stderr=io.StringIO())
        lines = out.getvalue().strip().splitlines()
        assert lines[0].startswith("VAPID_PUBLIC_KEY=") and lines[1].startswith("VAPID_PRIVATE_KEY=")
        public, private = lines[0].split("=", 1)[1], lines[1].split("=", 1)[1]
        assert len(base64.urlsafe_b64decode(public + "==")) == 65 and len(base64.urlsafe_b64decode(private + "==")) == 32


class TestDispatchCommand:
    def test_prints_the_summary_as_json(self, push_settings, db):
        sub = add_sub(db)
        add_place(db, sub, level=None)
        out = io.StringIO()
        with patch.object(notification_service, "_default_compute", Engine(result(2))):
            call_command("dispatch_push", stdout=out)
        data = json.loads(out.getvalue())
        assert data["checked"] == 1 and data["notified"] == 0 and data["budget_exhausted"] is False
        assert set(data) >= {"checked", "notified", "rises", "elapsed_seconds"}

    def test_fails_when_push_is_not_configured(self, push_settings, db):
        push_settings.VAPID_PRIVATE_KEY = ""
        with pytest.raises(CommandError, match="not configured"):
            call_command("dispatch_push", stdout=io.StringIO())

    def test_fails_when_supabase_is_not_configured(self, push_settings, no_supabase_env):
        with pytest.raises(CommandError, match="Supabase"):
            call_command("dispatch_push", stdout=io.StringIO())

    def test_a_rise_goes_through_the_real_sender_class(self, push_settings, db):
        sub = add_sub(db)
        add_place(db, sub, level=0)
        sender = Sender()
        with patch.object(notification_service.WebPushSender, "from_settings", return_value=sender), patch.object(
            notification_service, "_default_compute", Engine(result(2))
        ):
            out = io.StringIO()
            call_command("dispatch_push", stdout=out)
        assert json.loads(out.getvalue())["notified"] == 1 and len(sender.calls) == 1
