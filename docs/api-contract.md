# Hauntcast Weather — API Contract

> **This document may only be modified through a Pull Request approved by both teammates.**

All endpoints are served under `/api/v1/`.
JSON keys are in `snake_case`. Timestamps are UTC ISO 8601 (e.g. `2026-11-24T18:00:00Z`).

**Language policy:** all text returned by the API is in **English**. Language switching
(English / Spanish) is handled entirely by the frontend.

**Exception - verbatim source text:** provider-generated titles and descriptions
are in English. Text copied directly from an official source (such as SENAMHI
`DESCRIPCIO`, `TITULO`, `PELIGRO_NI` or `RECOMENDAC`) may remain in the source
language to preserve the authority's wording. The frontend may display a
translated summary alongside it, while keeping the source text available.

---

## Endpoints

| Method | Path | Description | Module |
|--------|------|-------------|--------|
| GET | `/api/v1/risk` | Overall risk level, active alerts and recommendations for a location | M4 |
| GET | `/api/v1/locations/resolve` | Resolve coordinates to country, region and city | M2 |
| GET | `/api/v1/locations/search` | Search cities by name | M2 |
| GET | `/api/v1/hazards` | Hazard catalog (slug, English name, group, mvp flag) | M1 |
| GET | `/api/v1/recommendations` | What to do before, during and after for a hazard (English + Spanish) | M1, M8 |
| GET | `/api/v1/push/config` | Whether Web Push is available and the public VAPID key | M7 |
| POST | `/api/v1/push/subscriptions` | Register this device for risk-rise alerts with the app closed (no account) | M7 |
| PUT, DELETE | `/api/v1/push/subscriptions/<id>[/places]` | Replace the watched places / turn alerts off (bearer token) | M7 |
| POST | `/api/v1/push/dispatch` | Scheduler entry point (secret header) | M7 |
| GET | `/healthz` | Liveness probe for the host (not under `/api/v1`, no Supabase, no providers) | M8 |

---

## GET /api/v1/risk

**Query parameters:** `lat` (float), `lon` (float), `refresh` (optional, `true`|`false`, default `false`). Any other `refresh` value returns 400. `refresh=true` skips the response cache and every provider cache; the frontend sends it when the user presses "Update location" or retries.

**Response schema:**

```json
{
  "location": {
    "lat": -16.409,
    "lon": -71.537,
    "country_code": "PE",
    "region": "Arequipa",
    "city": "Arequipa"
  },
  "overall_level": 3,
  "updated_at": "2026-11-21T14:00:00Z",
  "current_weather": {
    "status": "ok",
    "source": "open_meteo",
    "observed_at": "2026-11-21T13:45:00Z",
    "temperature_c": 17.2,
    "apparent_temperature_c": 16.0,
    "relative_humidity_pct": 38,
    "weather_code": 2,
    "is_day": true,
    "wind_speed_kmh": 12.4,
    "wind_gusts_kmh": 21.6,
    "temp_max_c": 24.1,
    "temp_min_c": 8.3,
    "scope": "area",
    "resolution_km": 11,
    "grid_distance_km": 5.5,
    "error": null
  },
  "sources_status": [
    { "source": "senamhi", "ok": true,  "error": null },
    { "source": "open_meteo", "ok": true, "error": null }
  ],
  "alerts": [
    {
      "id": "senamhi-quebrada-12345",
      "hazard": "huayco",
      "level": 3,
      "kind": "official",
      "source": "senamhi",
      "title": "Debris flow warning",
      "description": "Heavy rain forecast is likely to activate ravines...",
      "official_recommendation": "Stay alert and follow official information...",
      "area_name": "Arequipa / Arequipa / Cayma",
      "issued_at": "2026-11-21T00:00:00Z",
      "issued_precision": "date",
      "starts_at": null,
      "ends_at": null,
      "peak_starts_at": null,
      "peak_ends_at": null,
      "probability_percent": null,
      "probability_basis": null,
      "intensity": null,
      "scope": "point",
      "resolution_km": null,
      "distance_km": null,
      "source_url": "https://www.senamhi.gob.pe/"
    }
  ],
  "recommendations": {
    "huayco": {
      "before": ["Identify safe evacuation routes.", "..."],
      "during": ["Move away from ravines immediately.", "..."],
      "after":  ["Do not return until authorities confirm it is safe.", "..."],
      "source": "INDECI",
      "translations": {
        "es": {
          "before": ["Identifica rutas de evacuación seguras.", "..."],
          "during": ["Aléjate de inmediato de las quebradas.", "..."],
          "after":  ["No regreses hasta que las autoridades confirmen que es seguro.", "..."]
        }
      }
    }
  },
  "emergency_numbers": [
    { "label": "Fire Department (Bomberos)", "number": "116" }
  ]
}
```

**Field notes:**

| Field | Type | Constraint |
|-------|------|-----------|
| `overall_level` | `int` | 0–4; maximum of all active alert levels (Skull Scale) |
| `kind` | `str` | `"official"` or `"estimated"` only |
| `level` | `int` | 0–4 (Skull Scale) |
| `sources_status[].ok` | `bool` | `false` means the source failed; never hide this as level 0 |
| All `*_at` fields | `str \| null` | UTC ISO 8601; frontend converts to local time |
| `updated_at` | `str` | When our backend built the response. Never the time of a phenomenon. |
| `current_weather` | `object` | Always present. `status` is `"ok"` or `"unavailable"`; when unavailable the other fields are `null` and `error` explains why. Missing weather never lowers `overall_level` and is never shown as calm. |
| `current_weather.observed_at` | `str \| null` | Time of the source measurement. Secondary data. |
| `current_weather.grid_distance_km` | `float \| null` | Distance between the requested point and the model grid point used. |
| `issued_at` / `issued_precision` | `str \| null` / `"date" \| "datetime" \| null` | When the source issued the bulletin. SENAMHI gives only a date. |
| `starts_at` / `ends_at` | `str \| null` | Validity read from the source. `null` means the source does not say; it is never replaced by the query time or an assumed duration. SENAMHI always returns `null`. |
| `peak_starts_at` / `peak_ends_at` | `str \| null` | Interval of the maximum value. Estimated alerts only, and only when derivable (Open-Meteo). `null` for SMN (daily data) and all official sources. |
| `probability_percent` / `probability_basis` | `int \| null` / `str \| null` | Probability supplied by the source (`"precipitation"`). Never derived from `level` or from `kind`. Only Open-Meteo rain and flood and SMN rain provide it. |
| `intensity` | `"moderate" \| "high" \| "extreme" \| null` | Estimated alerts only: level 1, 2, 3. It describes the intensity of the phenomenon and is separate from the Skull Scale name. Official alerts: `null`. |
| `scope` | `"point" \| "area" \| "municipality" \| "regional"` | What the alert covers: an exact point, a model grid area, a municipality, or a regional event that may be far from the user. |
| `resolution_km` | `float \| null` | Approximate resolution when `scope` is `"area"`. |
| `distance_km` | `float \| null` | Distance from the requested point to the event or station (USGS, GDACS, SENAMHI river layer, SMN municipality). `null` when it cannot be determined. |

**Sort order of `alerts` (priority rule).** The array is sorted by: (1) higher `level`; (2) `official` before `estimated`; (3) known `probability_percent` before unknown, higher first; (4) temporal proximity to now (active now, then soonest start, then unknown); (5) `starts_at`, `source`, `id` as deterministic tie-breakers. The frontend shows `alerts[0]` as the featured alert. `overall_level` is still the maximum level among active alerts.

**Estimated titles and levels.** Estimated alert titles follow `"<Phenomenon>: <Intensity> (<metric>)"` and are generated from the computed level, so a title never contradicts its level. Skull Scale names (3 Danger/Peligro, 4 Extreme/Extremo) belong to the level indicator only. Estimated alerts never exceed level 3. Estimated `ola_calor` alerts are titled "High temperatures" and report how many consecutive hours (Open-Meteo) or days (SMN) the threshold held.

**Granularity and caching.** Open-Meteo is queried with the exact coordinates and cached by a 0.01° cell (about 1 km), reporting `scope: "area"`. The assembled response is cached by coordinates at 4 decimals (about 11 m) for 10 minutes (60 s when degraded). SENAMHI uses 5 decimals; layers 2, 3, 5 are `point`, layer 4 (river stations within 25 km) is `regional` with `distance_km`. SMN uses the nearest municipality within 30 km, otherwise reports "No local coverage". USGS (300 km) and GDACS (500 km) alerts are `regional` with `distance_km`: they describe an event in the surrounding region, not at the user's position. Place names (`/locations/resolve`) use a coarser 0.1° cell.

---

## GET /api/v1/locations/resolve

**Query parameters:** `lat` (float), `lon` (float)

**Response schema:**

```json
{
  "lat": -16.409,
  "lon": -71.537,
  "country_code": "PE",
  "region": "Arequipa",
  "city": "Arequipa"
}
```

---

## GET /api/v1/locations/search

**Query parameters:** `q` (string)

**Response schema:**

```json
{
  "results": [
    {
      "name": "Arequipa",
      "region": "Arequipa",
      "country_code": "PE",
      "lat": -16.409,
      "lon": -71.537
    }
  ]
}
```

---

## GET /api/v1/hazards

Only the 23 canonical slugs of `.kiro/steering/hazards.md` are returned. Rows of `weather_categories` with any other code (for example the legacy upper-case codes created before the M1 seed) are left out.

**Response schema:**

```json
{
  "hazards": [
    {
      "slug": "huayco",
      "name_en": "Debris flows",
      "group": "water",
      "mvp": true
    }
  ]
}
```

**Field notes:**

| Field | Type | Description |
|-------|------|-------------|
| `slug` | `str` | Canonical identifier — matches `weather_categories.code` in the database and the frontend animation folder name |
| `name_en` | `str` | English hazard name — read from `weather_categories.name` |
| `group` | `str` | One of `water`, `cold_heat`, `wind_sea`, `earth_fire_air` — parsed from `weather_categories.description` |
| `mvp` | `bool` | `true` for the 11 hazards that must work for the demo — parsed from `weather_categories.description` |

The response always contains all 23 hazards and is cached in memory for the lifetime of the
server process (the catalog does not change between deploys).

---

## GET /api/v1/recommendations

**Query parameters:** `hazard` (slug), `country` (ISO 3166-1 alpha-2)

**Response schema:**

```json
{
  "hazard": "huayco",
  "country": "PE",
  "before": ["Identify safe evacuation routes.", "..."],
  "during": ["Move away from ravines immediately.", "..."],
  "after":  ["Do not return until authorities confirm it is safe.", "..."],
  "source": "INDECI",
  "translations": {
    "es": {
      "before": ["Identifica rutas de evacuación seguras.", "..."],
      "during": ["Aléjate de inmediato de las quebradas.", "..."],
      "after":  ["No regreses hasta que las autoridades confirmen que es seguro.", "..."]
    }
  }
}
```

**Translations (`translations.es`).** The English lists (`before`, `during`, `after`) and
`source` are unchanged. `translations.es` has the same three phases with the **same order and
length**: item `i` of `translations.es.during` is the Spanish text of item `i` of `during`.
An action with no Spanish text (the `description_es` column is `NULL` or blank, or the column
does not exist yet because the migration was not applied) repeats its **English** text in that
position, so the client never receives holes and can switch language without asking again.
The same object is returned inside `/api/v1/risk` -> `recommendations.<slug>`; both endpoints
build it in `RecommendationRepository`. `official_recommendation` of an alert is **not**
translated: it is shown in the language the provider published it.

**Error responses:**

| Status | Body | Condition |
|--------|------|-----------|
| 400 | `{"error": "Missing required parameter: hazard"}` | `hazard` param absent |
| 400 | `{"error": "Missing required parameter: country"}` | `country` param absent |
| 400 | `{"error": "Invalid hazard slug"}` | `hazard` not in the 23 canonical slugs |
| 400 | `{"error": "Invalid country code"}` | `country` not matching `[A-Z]{2}` |
| 404 | `{"error": "No recommendations found", "hazard": "...", "country": "..."}` | No data for this combination |
| 503 | `{"error": "Data source unavailable", "detail": "Supabase request failed"}` | Supabase unreachable. `detail` is a fixed message; the real error goes to the server log, never to the response. |

**Implementation note:** recommendations are stored as individual rows in
`prevention_recommendations`. The `title` column encodes phase, country and source as
`"Before · PE · INDECI"`. The repository resolves the category UUID from
`weather_categories.code`, filters by country token and groups rows into the
`before` / `during` / `after` lists returned here.

---

## GET /healthz

Liveness probe for Render (`healthCheckPath: /healthz`). It lives outside `/api/v1`.

```json
{ "status": "ok" }
```

It answers `200` while Django is running, answers `HEAD`, and never touches Supabase or a
weather provider, so an outage of an external service cannot make the host restart a healthy
process. It is exempt from the HTTPS redirect. Dependency problems are reported by
`/api/v1/risk` in `sources_status`. The former `/api/v1/locations/test-connection/` diagnostic
endpoint (it returned table rows and raw exception text) was removed in M8.

---

## Saved places and risk-rise alerts (M7)

**No account is needed.** Saved places live in the browser (`localStorage`, key `hauntcast.places`: stable id `<CC>:<lat 2dp>:<lon 2dp>`, name, region, country, coordinates rounded to 3 decimals, save time; at most 10). They are personal to the device and are **not** the Supabase table `locations`, which is the backend's shared cache of resolved places. The API is only involved for alerts with the app closed.

**When is a place's level "risen"?** One rule, implemented in the browser (`frontend/src/lib/placeLevels.ts`) and in the backend (`services/notification_service.py`) and tested with one shared file, `tests/fixtures/place_level_cases.json`. The reference is the last *valid* level of the place; the first valid reading sets it.

| Reading | Result |
|---|---|
| Request failed, or demo (`source: "demo"`) data | ignored: reference unchanged, never a notice |
| **Complete** (the request worked, at least one provider reported, every provider ok; `recommendations` and `emergency_numbers` do not count) | `overall_level` is compared with the reference: higher = **rise (the only case that notifies)**, lower = reference lowered silently, equal = nothing. With no reference it sets one. |
| **Degraded** (some provider not ok) | `overall_level` is NOT used (the engine raises it to 2 when a source failed and nothing was found). Only the highest level among its real alerts counts, and only to RAISE the reference. With no reference it sets nothing. |

A notice is created after the reference is written, so reading the same answer again (retry, refetch, second tab) is "equal". In the browser, the same jump for the same place inside 10 minutes is the same rise. The browser monitors saved places on every screen (dashboard, alert detail, `/scenes`): on the dashboard it reuses the `/api/v1/risk` answer the screen loaded for the place it shows, and it queries each saved place at most once every 10 minutes, one query at a time.

### Web Push endpoints (all under `/api/v1/push/`)

Web Push needs VAPID keys on the server and the M7 push tables. It is **off in the first deploy**: without the keys `config` answers `enabled: false`, the app never asks for notification permission, `subscriptions` and `dispatch` answer 503 without touching the database (the push tables may not exist yet), and everything else about M7 keeps working (notices while the app is open).

`GET /api/v1/push/config` -> `{"enabled": true, "public_key": "<base64url VAPID public key>"}` (`public_key` is `null` when disabled).

`POST /api/v1/push/subscriptions`

```json
{
  "subscription": { "endpoint": "https://fcm.googleapis.com/fcm/send/...", "keys": { "p256dh": "...", "auth": "..." } },
  "lang": "es",
  "places": [
    { "key": "PE:-16.41:-71.54", "name": "Arequipa", "region": "Arequipa", "country_code": "PE",
      "lat": -16.409, "lon": -71.537, "level": 2 }
  ]
}
```

| Status | Meaning |
|---|---|
| `201 {"id", "token", "places"}` | New device. `token` is shown **once**; only its SHA-256 is stored. Keep it to manage this device. |
| `200 {"id", "token", "places"}` | Same endpoint registered again with the same `keys.auth` (proof of possession): a new token is issued, the old one stops working. |
| `403` | The endpoint exists with another `auth`. |
| `400 {"error"}` | Invalid body: endpoint must be `https`, on the push-service allowlist (`PUSH_ENDPOINT_HOSTS`), without credentials, IP literal or unusual port; at most 10 places; `key` `^[A-Za-z0-9:._-]{1,80}$` and unique; `country_code` `^[A-Z]{2}$`; coordinates in range; `level` null or 0-4; `lang` `en`/`es`; body at most 64 KB. |
| `503 {"error": "Push alerts are not configured"}` | No VAPID keys on the server. |

`PUT /api/v1/push/subscriptions/<id>/places` with `Authorization: Bearer <token>`, body `{"lang": "es", "places": [...]}`: replaces the watched places and keeps the stored level of the places that stay. `200 {"places": n}`.

`DELETE /api/v1/push/subscriptions/<id>` with the bearer token: turns alerts off for the device. `204`. Unknown id `404`; wrong or missing token `401`.

`POST /api/v1/push/dispatch` with header `X-Dispatch-Token: <PUSH_DISPATCH_TOKEN>`: runs one dispatch (see below) and answers `200`

```json
{ "checked": 12, "notified": 1, "rises": 1, "skipped_degraded": 2, "failed_queries": 0,
  "send_failures": 0, "removed_subscriptions": 0, "budget_exhausted": false, "elapsed_seconds": 8.4 }
```

`503` when `PUSH_DISPATCH_TOKEN` or the VAPID keys are not set, `401` for a missing or wrong token. It is meant for a scheduler, not for browsers.

**Dispatch.** Places are checked oldest first inside a time budget (`PUSH_DISPATCH_BUDGET_SECONDS`, default 20 s, below Gunicorn's 30 s worker timeout), one engine call per distinct place, using the same rule. A rise is first *claimed* with a compare-and-set update of the stored level and only the run that wins the claim sends, so retries and overlapping runs do not duplicate a push. A retryable send failure (timeout, 429, 5xx) rolls the claim back so the next run sends once. `404`/`410` from the push service delete the subscription. The push carries `{title, body, tag: "place-<key>", url: "/?place=<key>", level, previous_level}` in the language of the subscription and uses a `Topic` so a newer notice for a place replaces an older undelivered one. The payload never contains tokens or keys.

**Storage.** New tables `push_subscriptions` and `push_watched_places` (RLS enabled, no policies, `REVOKE ALL` from `anon` and `authenticated`: only Django with the server key reads or writes them). The account tables `profiles`, `user_locations` and `notifications` need `auth.users` and `weather_alerts`, do not fit a device without an account, and stay unused until an optional login exists.

## Errors never expose internals

503 bodies (`Data source unavailable`, `Risk engine unavailable`) carry a **fixed** `detail`
(`Supabase request failed`, `Unexpected error`). In `/api/v1/risk`, `sources_status[].error` for
`recommendations` and `emergency_numbers` is `Data source unavailable`. Exception text is logged
on the server only.

## Demo (simulated) alerts

The frontend can simulate an alert with `?demo=<slug>&level=<0-4>&also=<slug:level,...>`; it
never comes from this API. A simulated alert is recognised by `source === "demo"` and is shown
as "Simulated"/"Simulada" (never as official or estimated). The query parameters are kept when
opening an alert and when going back.

---

## Shared Types

### HazardAlert

```python
@dataclasses.dataclass
class HazardAlert:
    id: str                            # unique alert identifier
    hazard: str                        # one of the 23 slugs listed below
    level: int                         # 0–4 Skull Scale
    kind: str                          # "official" | "estimated"
    source: str                        # e.g. "senamhi", "nws", "open_meteo"
    title: str
    description: str
    official_recommendation: str | None
    area_name: str | None
    source_url: str | None
    issued_at: str | None = None       # source issue time, UTC ISO 8601
    issued_precision: str | None = None  # "date" | "datetime"
    starts_at: str | None = None       # source/model validity start; None = unknown
    ends_at: str | None = None
    peak_starts_at: str | None = None
    peak_ends_at: str | None = None
    probability_percent: int | None = None
    probability_basis: str | None = None
    intensity: str | None = None       # "moderate" | "high" | "extreme" (estimated only)
    scope: str | None = None           # "point" | "area" | "municipality" | "regional"
    resolution_km: float | None = None
    distance_km: float | None = None
```

### ProviderResult

```python
@dataclasses.dataclass
class ProviderResult:
    source: str              # provider name, matches HazardAlert.source
    ok: bool                 # True = fetch succeeded; False = fetch failed
    alerts: list[HazardAlert]  # may contain partial results for multi-request providers
    error: str | None        # None when ok=True; error description when ok=False
```

### WeatherProvider (Protocol)

```python
class WeatherProvider(Protocol):
    name: str

    def covers(self, country_code: str) -> bool: ...

    def fetch_alerts(self, lat: float, lon: float, refresh: bool = False) -> ProviderResult:
        """MUST NOT raise. Failures return ok=False and an error; multi-request
        providers may retain alerts returned by successful subrequests."""
        ...
```

---

## Hazard Catalog

All 23 slugs are fixed. Changes require a PR approved by both teammates.
`name_en` is the value stored in `weather_categories.name` (English only).
`group` and `mvp` are encoded in `weather_categories.description`.

### Group: water

| Slug | name_en | MVP |
|------|---------|-----|
| `lluvia_intensa` | Heavy rain | ✅ |
| `huayco` | Debris flows | ✅ |
| `inundacion` | Floods | ✅ |
| `tormenta_electrica` | Thunderstorms | ✅ |
| `granizo` | Hail | |
| `deslizamiento` | Landslides | |

### Group: cold_heat

| Slug | name_en | MVP |
|------|---------|-----|
| `helada` | Frost | ✅ |
| `ola_calor` | Heat wave | ✅ |
| `radiacion_uv` | Extreme UV radiation | ✅ |
| `nevada` | Snow and blizzards | |
| `friaje` | Cold surge (Amazon) | |

### Group: wind_sea

| Slug | name_en | MVP |
|------|---------|-----|
| `viento_fuerte` | Strong winds | ✅ |
| `ciclon_tropical` | Tropical cyclone | ✅ |
| `tornado` | Tornado | ✅ |
| `oleaje` | Abnormal waves | |
| `tsunami` | Tsunami | |

### Group: earth_fire_air

| Slug | name_en | MVP |
|------|---------|-----|
| `sismo` | Earthquake | ✅ |
| `incendio_forestal` | Wildfire | |
| `volcan` | Volcanic activity | |
| `niebla` | Dense fog | |
| `polvo` | Dust storm | |
| `calidad_aire` | Poor air quality | |
| `sequia` | Drought | |

---

## Skull Scale

| Level | Name | Color |
|-------|------|-------|
| 0 | Calm | Purple |
| 1 | Watchful | Green |
| 2 | Caution | Yellow |
| 3 | Danger | Orange |
| 4 | Extreme | Red |

- `overall_level` is the **maximum** level of all active alerts. It is 0 only when all sources
  responded and found no active hazards.
- Estimated alerts (`kind: "estimated"`) are capped at level 3. Level 4 is reserved for
  official alerts.
- Unknown or malformed source data maps to level 2 — it never lowers the risk.
