from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from core.supabase_repository import SupabaseRepository


class NotificationRepository(SupabaseRepository):
    table_name = "notifications"


#: Marks "do not filter on the previous level" in ``mark_checked``.
UNSET: Any = object()

_SUBSCRIPTION_COLUMNS = "id, endpoint, p256dh, auth, lang, failure_count"
_PLACE_COLUMNS = (
    "id, subscription_id, place_key, name, region, country_code, latitude, longitude, "
    "last_level, last_checked_at, last_notified_at"
)


def _iso(moment: datetime | None = None) -> str:
    moment = moment or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class PushSubscriptionRepository(SupabaseRepository):
    """One row per browser push subscription. Only Django (server key) touches it."""

    table_name = "push_subscriptions"

    def get_by_id(self, subscription_id: str) -> dict[str, Any] | None:
        rows = self.table.select("*").eq("id", str(subscription_id)).limit(1).execute().data or []
        return rows[0] if rows else None

    def get_by_endpoint(self, endpoint: str) -> dict[str, Any] | None:
        rows = self.table.select("*").eq("endpoint", endpoint).limit(1).execute().data or []
        return rows[0] if rows else None

    def insert(self, values: Mapping[str, Any]) -> dict[str, Any]:
        rows = self.table.insert(dict(values)).execute().data or []
        return rows[0]

    def update_token_and_keys(
        self,
        subscription_id: str,
        token_hash: str,
        p256dh: str,
        auth: str,
        lang: str,
        user_agent: str | None = None,
    ) -> None:
        """Rotate the manage token (the old one stops working) and refresh the keys."""
        values: dict[str, Any] = {
            "token_hash": token_hash,
            "p256dh": p256dh,
            "auth": auth,
            "lang": lang,
            "failure_count": 0,
            "updated_at": _iso(),
        }
        if user_agent is not None:
            values["user_agent"] = user_agent
        self.table.update(values).eq("id", str(subscription_id)).execute()

    def update_lang(self, subscription_id: str, lang: str) -> None:
        self.table.update({"lang": lang, "updated_at": _iso()}).eq("id", str(subscription_id)).execute()

    def delete(self, subscription_id: str) -> bool:  # type: ignore[override]
        """Delete the subscription (its watched places go with it). True if a row was removed."""
        rows = self.table.delete().eq("id", str(subscription_id)).execute().data or []
        return bool(rows)

    def record_success(self, subscription_id: str, now: datetime | None = None) -> None:
        self.table.update({"last_success_at": _iso(now), "failure_count": 0}).eq(
            "id", str(subscription_id)
        ).execute()

    def record_failure(self, subscription_id: str) -> int:
        """Add one consecutive failure and return the new total (read, then write)."""
        current = self.get_by_id(subscription_id)
        if current is None:
            return 0
        count = int(current.get("failure_count") or 0) + 1
        self.table.update({"failure_count": count}).eq("id", str(subscription_id)).execute()
        return count


class PushWatchedPlaceRepository(SupabaseRepository):
    """Places a subscription wants to be warned about, with their last valid level."""

    table_name = "push_watched_places"

    def list_for_subscription(self, subscription_id: str) -> list[dict[str, Any]]:
        return (
            self.table.select("*").eq("subscription_id", str(subscription_id)).execute().data or []
        )

    def replace_places(self, subscription_id: str, places: list[Mapping[str, Any]]) -> int:
        """Make the watched places of a subscription equal to ``places``.

        A place that stays keeps its stored ``last_level`` (the client level only
        seeds it when the stored one is null); places that disappear are deleted.
        Returns the number of places after the change.
        """
        sub_id = str(subscription_id)
        existing = {row["place_key"]: row for row in self.list_for_subscription(sub_id)}
        wanted = {place["key"] for place in places}

        stale = sorted(key for key in existing if key not in wanted)
        if stale:
            self.table.delete().eq("subscription_id", sub_id).in_("place_key", stale).execute()

        to_insert: list[dict[str, Any]] = []
        for place in places:
            fields = {
                "name": place["name"],
                "region": place.get("region"),
                "country_code": place["country_code"],
                "latitude": place["lat"],
                "longitude": place["lon"],
            }
            current = existing.get(place["key"])
            if current is None:
                to_insert.append(
                    {
                        "subscription_id": sub_id,
                        "place_key": place["key"],
                        "last_level": place.get("level"),
                        **fields,
                    }
                )
                continue
            if current.get("last_level") is None and place.get("level") is not None:
                fields["last_level"] = place["level"]
            self.table.update(fields).eq("id", current["id"]).execute()
        if to_insert:
            self.table.insert(to_insert).execute()
        return len(wanted)

    def list_due(self, limit: int) -> list[dict[str, Any]]:
        """Watched places, least recently checked first (never checked first), with their subscription.

        Each row carries the subscription under the key ``subscription``.
        """
        rows = (
            self.table.select(f"{_PLACE_COLUMNS}, push_subscriptions({_SUBSCRIPTION_COLUMNS})")
            .order("last_checked_at", desc=False, nullsfirst=True)
            .limit(limit)
            .execute()
            .data
            or []
        )
        flattened = []
        for row in rows:
            row = dict(row)
            row["subscription"] = row.pop("push_subscriptions", None)
            flattened.append(row)
        return flattened

    def mark_checked(
        self,
        place_id: str,
        level: int | None = None,
        expected_level: Any = UNSET,
        now: datetime | None = None,
    ) -> bool:
        """Record a successful query. ``level=None`` keeps the stored level.

        With ``expected_level`` (an int or None) the update only applies while the
        stored level still equals it, so a slower run cannot overwrite a newer claim.
        """
        values: dict[str, Any] = {"last_checked_at": _iso(now)}
        if level is not None:
            values["last_level"] = level
        query = self.table.update(values).eq("id", str(place_id))
        if expected_level is not UNSET:
            query = self._match_level(query, expected_level)
        return bool(query.execute().data)

    def mark_notified(self, place_id: str, now: datetime | None = None) -> None:
        self.table.update({"last_notified_at": _iso(now)}).eq("id", str(place_id)).execute()

    def claim_rise(self, place_id: str, old_level: int | None, new_level: int, now: datetime | None = None) -> bool:
        """Compare-and-set ``last_level`` old -> new. True only for the run that wins."""
        query = self.table.update({"last_level": new_level, "last_checked_at": _iso(now)}).eq(
            "id", str(place_id)
        )
        return bool(self._match_level(query, old_level).execute().data)

    def rollback_claim(self, place_id: str, new_level: int, old_level: int | None) -> bool:
        """Undo a claim (same compare-and-set in reverse) after a retryable send failure."""
        query = self.table.update({"last_level": old_level}).eq("id", str(place_id))
        return bool(self._match_level(query, new_level).execute().data)

    @staticmethod
    def _match_level(query: Any, level: int | None) -> Any:
        if level is None:
            return query.is_("last_level", "null")
        return query.eq("last_level", level)


class PushStore:
    """Everything the dispatch needs, over the two tables."""

    def __init__(
        self,
        subscriptions: PushSubscriptionRepository | None = None,
        places: PushWatchedPlaceRepository | None = None,
    ) -> None:
        self.subscriptions = subscriptions or PushSubscriptionRepository()
        self.places = places or PushWatchedPlaceRepository()

    def list_due(self, limit: int) -> list[dict[str, Any]]:
        return self.places.list_due(limit)

    def mark_checked(self, place_id: str, level: int | None = None, expected_level: Any = UNSET, now: datetime | None = None) -> bool:
        return self.places.mark_checked(place_id, level, expected_level, now)

    def mark_notified(self, place_id: str, now: datetime | None = None) -> None:
        self.places.mark_notified(place_id, now)

    def claim_rise(self, place_id: str, old_level: int | None, new_level: int, now: datetime | None = None) -> bool:
        return self.places.claim_rise(place_id, old_level, new_level, now)

    def rollback_claim(self, place_id: str, new_level: int, old_level: int | None) -> bool:
        return self.places.rollback_claim(place_id, new_level, old_level)

    def delete_subscription(self, subscription_id: str) -> bool:
        return self.subscriptions.delete(subscription_id)

    def record_success(self, subscription_id: str, now: datetime | None = None) -> None:
        self.subscriptions.record_success(subscription_id, now)

    def record_failure(self, subscription_id: str) -> int:
        return self.subscriptions.record_failure(subscription_id)
