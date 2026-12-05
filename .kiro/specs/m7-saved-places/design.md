# M7 · Design

## 1. Rule (shared by browser and backend)

`reference` = last valid level of a place (0-4 or none). A **reading** is the result of one risk query.

* `complete` = the request worked AND at least one provider reported AND every provider reported ok. `recommendations` and `emergency_numbers` (auxiliary Supabase lookups) are ignored for this.
* `value` = `overall_level` for a complete reading; for a degraded one, the highest level among its real alerts (0 if none). The degraded `overall_level` is never used because the engine raises it to 2 when a source failed and nothing was found ("unknown never lowers risk").
* Simulated (`source === "demo"`) readings and requests that failed are ignored. A complete reading whose `overall_level` is not an integer 0-4 is ignored.

| reference | reading | action | reference after |
|---|---|---|---|
| none | complete | `establish` | value |
| none | degraded / failed / ignored | `ignore` | none |
| r | ignored (failed, simulated, invalid) | `ignore` | r |
| r | value > r (complete or degraded) | `rise` (**the only action that notifies**) | value |
| r | value < r and complete | `lower` | value |
| r | otherwise (equal; degraded and lower) | `keep` | r |

Cases: `tests/fixtures/place_level_cases.json` (both test suites read it).

## 2. Browser

* `lib/places.ts` + `hooks/useSavedPlaces.ts`: `hauntcast.places` in localStorage, id `"<CC>:<lat 2dp>:<lon 2dp>"` (e.g. `PE:-16.41:-71.54`), max 10, synced across tabs through the `storage` event.
* `lib/placeLevels.ts`: pure `evaluateReading`, stores `hauntcast.placeLevels` (reference per id) and `hauntcast.placeNotices` (max 20; id `"<placeId>:<from>><to>:<time>"`). `recordReading` evaluates, commits the reference BEFORE returning the notice, so a repeated reading is `keep`.
* `hooks/usePlaceWatcher.ts`: feeds readings from (a) the risk of the place being shown and (b) polling the other saved places (`fetchRisk`, 10 min, visibility, sequential). Skipped in demo mode.
* UI: save/remove toggle in the location bar, `SavedPlaces` panel (open, remove, last level), `PlaceNotices` banner (place, from, to, link to the detail), `PushSettings` (enable / disable, states: unsupported, denied, server off, on). `?place=<id>` opens a saved place (used by the push click).
* `public/sw.js`: `push` shows the notification (tag per place, so a new one replaces the old), `notificationclick` focuses/opens `/?place=<id>`.

## 3. Backend (Web Push)

### 3.1 Tables (migration `supabase/migrations/20261205000000_add_push_alerts.sql`)

The account tables (`profiles`, `user_locations`, `notifications`) need `auth.users` and `weather_alerts`, so they do not fit a device without an account; they stay untouched for a future optional login. Two new tables, RLS **enabled**, **no policies**, `REVOKE ALL ... FROM anon, authenticated`:

```
push_subscriptions(id uuid pk, endpoint text unique not null, p256dh text not null, auth text not null,
                   token_hash text not null, lang text check in ('en','es') default 'en', user_agent text,
                   created_at, updated_at, last_success_at, failure_count int default 0)
push_watched_places(id uuid pk, subscription_id uuid fk -> push_subscriptions on delete cascade,
                    place_key text not null, name text not null, region text, country_code char(2) not null,
                    latitude numeric(10,7) not null, longitude numeric(10,7) not null,
                    last_level smallint null check 0..4, last_checked_at, last_notified_at, created_at,
                    unique(subscription_id, place_key))
```

### 3.2 API (all JSON, under `/api/v1/push/`)

| Method + path | Auth | Purpose |
|---|---|---|
| `GET config` | none | `{"enabled": bool, "public_key": str\|null}`; `enabled=false` when VAPID keys are not configured |
| `POST subscriptions` | none | body `{subscription:{endpoint,keys:{p256dh,auth}}, lang, places:[{key,name,region,country_code,lat,lon,level}]}` -> `201 {id, token, places}`. Same endpoint again with the same `keys.auth` -> `200` and a NEW token. Same endpoint, other auth -> `403` |
| `PUT subscriptions/<uuid>/places` | `Authorization: Bearer <token>` | replace the watched places (and `lang`); keeps `last_level` of places that stay -> `200 {places: n}` |
| `DELETE subscriptions/<uuid>` | Bearer | `204` (turn alerts off). Unknown id `404`, bad token `401` |
| `POST dispatch` | header `X-Dispatch-Token` | runs one dispatch; `503` if `PUSH_DISPATCH_TOKEN` is unset, `401` if wrong; `200` summary `{checked, notified, rises, skipped_degraded, failed_queries, send_failures, removed_subscriptions, budget_exhausted, elapsed_seconds}` |

* The manage token is random (32 bytes, urlsafe). Only its SHA-256 is stored; compare with `hmac.compare_digest`.
* Validation: endpoint `https`, <= 2048 chars, host must match `PUSH_ENDPOINT_HOSTS` (default `fcm.googleapis.com,*.push.services.mozilla.com,*.push.apple.com,*.notify.windows.com`) so the server cannot be made to call internal URLs; max 10 places; `place_key` `^[A-Za-z0-9:._-]{1,80}$`; lat/lon ranges; `country_code ^[A-Z]{2}$`; name <= 120; `level` null or 0-4.
* Errors never contain exception text (same rule as M8).

### 3.3 Dispatch (`services/notification_service.py`, `python manage.py dispatch_push`)

1. Load watched places ordered by `last_checked_at` (null first); stop at the time budget (`PUSH_DISPATCH_BUDGET_SECONDS`, default 20, below Gunicorn's 30 s worker timeout).
2. One engine call per distinct (country, lat, lon rounded to 4 decimals) through `alert_engine.compute_alerts` (not through `/api/v1/risk`: no Supabase recommendation lookups), a few in parallel.
3. Apply the rule of section 1. `skipped_degraded` counts degraded readings that did not change anything; a failed query changes nothing.
4. `rise`: **claim** with a compare-and-set update (`last_level = new WHERE id = ? AND last_level IS NOT DISTINCT FROM old`). Only the run that wins the claim sends. If the send fails with a retryable error (timeout, 429, 5xx) the claim is rolled back (same CAS in reverse) so the next run sends once; 404/410 delete the subscription; other 4xx count a failure. Two overlapping runs or a retried run therefore never send twice.
5. Payload (language of the subscription): `{title, body, tag: "place-<key>", url: "/?place=<key>", level, previous_level}`. `Topic` header = first 24 hex chars of sha256(place_key); TTL 3600.
6. `last_checked_at` is updated for every place that was queried successfully.

### 3.4 Scheduling and hosting

The dispatch must be called every ~15 minutes. Render Cron Jobs are a paid service type, so the repository ships a GitHub Actions schedule (`.github/workflows/push-dispatch.yml`) that POSTs to `/api/v1/push/dispatch`, and the same command works as a Render cron job (`python manage.py dispatch_push`) or from Supabase pg_cron. A free Render web service sleeps; the scheduled call wakes it.

### 3.5 Environment

`VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` (`mailto:` or `https:`), `PUSH_DISPATCH_TOKEN`, optional `PUSH_DISPATCH_BUDGET_SECONDS`, `PUSH_ENDPOINT_HOSTS`. `python manage.py generate_vapid_keys` prints a new pair. Without keys the feature reports `enabled=false`, the rest of the app is unaffected.