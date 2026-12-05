"""M7 · Risk-rise alerts: the shared place-level rule and the Web Push dispatch.

Two things live here:

* ``evaluate_reading``: the pure rule that decides, for one place, whether a new
  risk reading is the first reference, a rise (the only action that notifies),
  a silent lowering or nothing. The browser implements the same rule and both
  suites read ``tests/fixtures/place_level_cases.json``.
* ``dispatch``: the job that checks every watched place with the real alert
  engine, applies the rule and sends one Web Push per confirmed rise.

All database access goes through ``apps.notifications.repositories``. The
dispatch never raises because of one bad place or one bad push endpoint, and it
never logs or returns tokens, push keys or the VAPID private key.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping

from services import alert_engine

logger = logging.getLogger(__name__)

__all__ = [
    "AUXILIARY_SOURCES",
    "Decision",
    "DispatchSummary",
    "PushNotConfiguredError",
    "Reading",
    "SendResult",
    "WebPushSender",
    "build_payload",
    "classify_status",
    "dispatch",
    "evaluate_reading",
    "is_complete",
    "push_enabled",
    "reading_from_alerts_result",
    "topic_for",
]

# --------------------------------------------------------------------------
# Rule (design section 1)
# --------------------------------------------------------------------------

#: Lookups the /risk view adds next to the providers. They never make a reading degraded.
AUXILIARY_SOURCES: frozenset[str] = frozenset({"recommendations", "emergency_numbers"})

ESTABLISH = "establish"
RISE = "rise"
LOWER = "lower"
KEEP = "keep"
IGNORE = "ignore"


@dataclass(frozen=True)
class Reading:
    """One risk query, in the compact form the rule needs.

    ``overall_level`` and ``alert_levels`` are typed ``Any`` on purpose: the rule
    must survive malformed values instead of trusting them.
    """

    ok: bool
    overall_level: Any = None
    alert_levels: tuple[Any, ...] = ()
    sources: Mapping[str, bool] = field(default_factory=dict)
    simulated: bool = False


@dataclass(frozen=True)
class Decision:
    """Outcome of the rule.

    ``reference`` is the reference level AFTER applying the action (``None`` when
    there is still none). ``value`` is the level the reading counted for, or
    ``None`` when the reading was ignored.
    """

    action: str
    reference: int | None
    value: int | None = None


def _valid_level(level: Any) -> bool:
    return isinstance(level, int) and not isinstance(level, bool) and 0 <= level <= 4


def _relevant_sources(reading: Reading) -> dict[str, bool]:
    sources = reading.sources if isinstance(reading.sources, Mapping) else {}
    return {name: ok for name, ok in sources.items() if name not in AUXILIARY_SOURCES}


def is_complete(reading: Reading) -> bool:
    """The request worked, at least one provider reported and every provider reported ok."""
    if not reading.ok:
        return False
    relevant = _relevant_sources(reading)
    return bool(relevant) and all(ok is True for ok in relevant.values())


def evaluate_reading(reference: int | None, reading: Reading) -> Decision:
    """Judge ``reading`` against the last valid level of a place.

    | reference | reading                                   | action    |
    |-----------|-------------------------------------------|-----------|
    | none      | complete                                  | establish |
    | none      | degraded / failed / ignored               | ignore    |
    | r         | ignored (failed, simulated, invalid)      | ignore    |
    | r         | value > r (complete or degraded)          | rise      |
    | r         | value < r and complete                    | lower     |
    | r         | otherwise                                 | keep      |

    ``value`` is ``overall_level`` for a complete reading and the highest level
    among the real alerts for a degraded one (the degraded ``overall_level`` is
    never used: the engine raises it to 2 when a source failed). Unknown never
    lowers the reference.
    """
    if reference is not None and not _valid_level(reference):
        reference = None
    if not reading.ok or reading.simulated:
        return Decision(IGNORE, reference)

    complete = is_complete(reading)
    if complete:
        if not _valid_level(reading.overall_level):
            return Decision(IGNORE, reference)
        value = int(reading.overall_level)
    else:
        levels = reading.alert_levels if isinstance(reading.alert_levels, (list, tuple)) else ()
        value = max((lvl for lvl in levels if _valid_level(lvl)), default=0)

    if reference is None:
        if complete:
            return Decision(ESTABLISH, value, value)
        return Decision(IGNORE, None)
    if value > reference:
        return Decision(RISE, value, value)
    if value < reference and complete:
        return Decision(LOWER, value, value)
    return Decision(KEEP, reference, value)


def reading_from_alerts_result(result: alert_engine.AlertsResult) -> Reading:
    """Build a ``Reading`` from the engine output (a failed engine call is not a Reading)."""
    sources: dict[str, bool] = {}
    for status in result.sources_status:
        sources[status.source] = sources.get(status.source, True) and bool(status.ok)
    return Reading(
        ok=True,
        overall_level=result.overall_level,
        alert_levels=tuple(alert.level for alert in result.alerts),
        sources=sources,
        simulated=False,
    )


# --------------------------------------------------------------------------
# Push payload and sender
# --------------------------------------------------------------------------

PUSH_TTL_SECONDS = 3600
MAX_CONSECUTIVE_FAILURES = 10
MAX_PLACES_PER_RUN = 500
MAX_WORKERS = 4
DEFAULT_BUDGET_SECONDS = 20.0

LEVEL_NAMES: dict[str, tuple[str, ...]] = {
    "en": ("Calm", "Watchful", "Caution", "Danger", "Extreme"),
    "es": ("Calma", "Atento", "Precaución", "Peligro", "Extremo"),
}


class PushNotConfiguredError(RuntimeError):
    """VAPID keys or subject are missing: push alerts cannot be sent."""


def _setting(name: str, default: Any = "") -> Any:
    from django.conf import settings

    value = getattr(settings, name, default)
    return default if value is None else value


def push_enabled() -> bool:
    """True only when the VAPID public key, private key and subject are all set."""
    return all(str(_setting(name, "")).strip() for name in ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"))


def topic_for(place_key: str) -> str:
    """Web Push ``Topic`` header: a new push for the same place replaces the pending one."""
    return hashlib.sha256(place_key.encode("utf-8")).hexdigest()[:24]


def build_payload(place: Mapping[str, Any], previous_level: int, level: int, lang: str) -> dict[str, Any]:
    """Notification content in the language of the subscription (``en`` or ``es``)."""
    lang = lang if lang in LEVEL_NAMES else "en"
    names = LEVEL_NAMES[lang]
    name = str(place.get("name") or place.get("place_key") or "")
    key = str(place["place_key"])
    before, after = names[previous_level], names[level]
    if lang == "es":
        title = f"Subió el riesgo en {name}"
        body = f"{before} (nivel {previous_level}) → {after} (nivel {level}). Abre Hauntcast para ver qué hacer ahora."
    else:
        title = f"Risk rose in {name}"
        body = f"{before} (level {previous_level}) → {after} (level {level}). Open Hauntcast to see what to do now."
    return {
        "title": title,
        "body": body,
        "tag": f"place-{key}",
        "url": f"/?place={key}",
        "level": level,
        "previous_level": previous_level,
    }


@dataclass(frozen=True)
class SendResult:
    """Outcome of one push send. A sender returns it instead of raising.

    ``count_failure`` is False for local problems (bad key, no network from our
    side) that say nothing about the health of the subscription.
    """

    ok: bool
    status_code: int | None = None
    retryable: bool = False
    gone: bool = False
    count_failure: bool = True


def classify_status(status_code: int) -> SendResult:
    """Map an HTTP status from a push service to a ``SendResult``."""
    if 200 <= status_code < 300:
        return SendResult(True, status_code)
    if status_code in (404, 410):
        return SendResult(False, status_code, gone=True)
    if status_code in (408, 429) or status_code >= 500:
        return SendResult(False, status_code, retryable=True)
    return SendResult(False, status_code)


class WebPushSender:
    """Sends one encrypted push with ``pywebpush`` and never raises."""

    def __init__(self, private_key: str, subject: str, session: Any = None, timeout: float = 10.0) -> None:
        self._private_key = private_key
        self._subject = subject
        self._session = session
        self._timeout = timeout

    @classmethod
    def from_settings(cls) -> "WebPushSender":
        if not push_enabled():
            raise PushNotConfiguredError("VAPID keys are not configured")
        return cls(
            private_key=str(_setting("VAPID_PRIVATE_KEY")).strip(),
            subject=str(_setting("VAPID_SUBJECT")).strip(),
        )

    def __call__(self, subscription: Mapping[str, Any], payload: Mapping[str, Any], *, topic: str, ttl: int) -> SendResult:
        import requests
        from pywebpush import WebPushException, webpush

        headers = {"Topic": topic}
        if int(payload.get("level", 0)) >= 3:
            headers["Urgency"] = "high"
        try:
            response = webpush(
                subscription_info={
                    "endpoint": subscription["endpoint"],
                    "keys": {"p256dh": subscription["p256dh"], "auth": subscription["auth"]},
                },
                data=json.dumps(payload, ensure_ascii=False),
                vapid_private_key=self._private_key,
                vapid_claims={"sub": self._subject},  # fresh dict: webpush mutates it
                ttl=ttl,
                headers=headers,
                timeout=self._timeout,
                requests_session=self._session,
            )
        except WebPushException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if isinstance(status, int):
                return classify_status(status)
            # No HTTP answer: the encryption or the VAPID signature failed locally.
            logger.error("Web Push could not be prepared (%s)", type(exc).__name__)
            return SendResult(False, None, retryable=True, count_failure=False)
        except requests.RequestException as exc:
            logger.warning("Web Push delivery failed (%s)", type(exc).__name__)
            return SendResult(False, None, retryable=True, count_failure=False)
        except Exception as exc:  # noqa: BLE001 - a sender must never raise into the dispatch
            logger.error("Web Push failed unexpectedly (%s)", type(exc).__name__)
            return SendResult(False, None, retryable=True, count_failure=False)
        status = getattr(response, "status_code", 201)
        return classify_status(status if isinstance(status, int) else 201)


# --------------------------------------------------------------------------
# Dispatch (design section 3.3)
# --------------------------------------------------------------------------

_clock: Callable[[], float] = time.monotonic  # patched by tests to control the time budget

Sender = Callable[..., SendResult]
Compute = Callable[[str, float, float], alert_engine.AlertsResult]


@dataclass
class DispatchSummary:
    """What one run did.

    * ``checked``: places evaluated against a successful reading.
    * ``rises``: confirmed rises this run won (the compare-and-set claim succeeded).
    * ``notified``: pushes accepted by the push service.
    * ``skipped_degraded``: degraded readings that changed nothing.
    * ``failed_queries``: engine calls that raised or where no provider answered.
    * ``send_failures``: pushes that were not accepted.
    * ``removed_subscriptions``: subscriptions deleted (gone endpoint or too many failures).
    * ``budget_exhausted``: the time budget ended the run before every place was reached.
    """

    checked: int = 0
    notified: int = 0
    rises: int = 0
    skipped_degraded: int = 0
    failed_queries: int = 0
    send_failures: int = 0
    removed_subscriptions: int = 0
    budget_exhausted: bool = False
    elapsed_seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _default_compute(country_code: str, lat: float, lon: float) -> alert_engine.AlertsResult:
    return alert_engine.compute_alerts(country_code, lat, lon)


def _budget_from_settings() -> float:
    try:
        value = float(_setting("PUSH_DISPATCH_BUDGET_SECONDS", DEFAULT_BUDGET_SECONDS))
    except (TypeError, ValueError):
        return DEFAULT_BUDGET_SECONDS
    return value if value >= 0 else DEFAULT_BUDGET_SECONDS


def _valid_reference(value: Any) -> int | None:
    return value if _valid_level(value) else None


def _query_key(row: Mapping[str, Any]) -> tuple[str, float, float] | None:
    try:
        return (str(row["country_code"]).upper(), round(float(row["latitude"]), 4), round(float(row["longitude"]), 4))
    except (KeyError, TypeError, ValueError):
        return None


def _run_query(compute: Compute, key: tuple[str, float, float]) -> Reading | None:
    """One engine call. ``None`` = failed query (exception or no provider answered)."""
    try:
        reading = reading_from_alerts_result(compute(*key))
    except Exception as exc:  # noqa: BLE001 - one bad place must not stop the run
        logger.warning("Risk query failed for a watched place (%s)", type(exc).__name__)
        return None
    if not any(_relevant_sources(reading).values()):
        return None
    return reading


def _chunks(items: list[Any], size: int) -> Iterable[list[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def dispatch(
    now: datetime | None = None,
    sender: Sender | None = None,
    compute: Compute | None = None,
    repo: Any = None,
    budget: float | None = None,
) -> DispatchSummary:
    """Check the watched places and send one push per confirmed rise.

    Args:
        now: timestamp stored as ``last_checked_at`` / ``last_notified_at``.
        sender: ``sender(subscription, payload, topic=..., ttl=...) -> SendResult``;
            defaults to ``WebPushSender.from_settings()`` (raises
            ``PushNotConfiguredError`` without VAPID keys).
        compute: ``compute(country_code, lat, lon) -> AlertsResult``; defaults to
            ``alert_engine.compute_alerts`` (not ``/api/v1/risk``).
        repo: store with the methods of ``apps.notifications.repositories.PushStore``.
        budget: seconds before the run stops early (default
            ``PUSH_DISPATCH_BUDGET_SECONDS``, 20).

    A rise is first CLAIMED with a compare-and-set update of ``last_level``; only
    the run that wins the claim sends. A retryable failure (timeout, 429, 5xx)
    rolls the claim back so the next run sends exactly once.
    """
    started = _clock()
    now = now or datetime.now(timezone.utc)
    budget = _budget_from_settings() if budget is None else budget
    sender = sender or WebPushSender.from_settings()
    compute = compute or _default_compute
    if repo is None:
        from apps.notifications.repositories import PushStore

        repo = PushStore()

    summary = DispatchSummary()

    def out_of_time() -> bool:
        if _clock() - started >= budget:
            summary.budget_exhausted = True
            return True
        return False

    groups: dict[tuple[str, float, float], list[dict[str, Any]]] = {}
    for row in repo.list_due(MAX_PLACES_PER_RUN):
        key = _query_key(row)
        if key is None or not isinstance(row.get("subscription"), Mapping):
            continue
        groups.setdefault(key, []).append(row)

    removed: set[str] = set()
    executor = ThreadPoolExecutor(max_workers=MAX_WORKERS)
    try:
        for chunk in _chunks(list(groups), MAX_WORKERS):
            if out_of_time():
                break
            futures = {key: executor.submit(_run_query, compute, key) for key in chunk}
            remaining = max(budget - (_clock() - started), 0.0)
            wait(futures.values(), timeout=remaining)
            for key in chunk:
                future = futures[key]
                if not future.done():
                    summary.budget_exhausted = True  # still running: leave its places for the next run
                    continue
                reading = future.result()
                if reading is None:
                    summary.failed_queries += 1
                    continue
                for row in groups[key]:
                    if out_of_time():
                        break
                    if str(row["subscription"]["id"]) in removed:
                        continue
                    _process_place(row, reading, summary, repo, sender, now, removed)
                if summary.budget_exhausted:
                    break
            if summary.budget_exhausted:
                break
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
    summary.elapsed_seconds = round(_clock() - started, 3)
    return summary


def _process_place(
    row: Mapping[str, Any],
    reading: Reading,
    summary: DispatchSummary,
    repo: Any,
    sender: Sender,
    now: datetime,
    removed: set[str],
) -> None:
    from apps.notifications.repositories import UNSET

    place_id = str(row["id"])
    reference = _valid_reference(row.get("last_level"))
    decision = evaluate_reading(reference, reading)
    summary.checked += 1

    if decision.action in (ESTABLISH, LOWER):
        repo.mark_checked(place_id, decision.reference, expected_level=reference, now=now)
        return
    if decision.action != RISE:
        repo.mark_checked(place_id, None, expected_level=UNSET, now=now)
        if not is_complete(reading):
            summary.skipped_degraded += 1
        return

    new_level = int(decision.reference)  # a rise always has a reference and a value
    if not repo.claim_rise(place_id, reference, new_level, now=now):
        return  # another run owns this rise
    summary.rises += 1

    subscription = row["subscription"]
    subscription_id = str(subscription["id"])
    payload = build_payload(row, int(reference), new_level, str(subscription.get("lang") or "en"))
    try:
        result = sender(subscription, payload, topic=topic_for(str(row["place_key"])), ttl=PUSH_TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001 - custom senders may raise; treat as a retryable local failure
        logger.error("Push sender raised (%s)", type(exc).__name__)
        result = SendResult(False, None, retryable=True, count_failure=False)

    if result.ok:
        summary.notified += 1
        repo.record_success(subscription_id)
        repo.mark_notified(place_id, now=now)
        return

    summary.send_failures += 1
    if result.gone:
        repo.delete_subscription(subscription_id)
        removed.add(subscription_id)
        summary.removed_subscriptions += 1
        return
    if result.retryable:
        repo.rollback_claim(place_id, new_level, reference)
    if result.count_failure:
        failures = repo.record_failure(subscription_id)
        if failures >= MAX_CONSECUTIVE_FAILURES:
            repo.delete_subscription(subscription_id)
            removed.add(subscription_id)
            summary.removed_subscriptions += 1
