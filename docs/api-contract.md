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
| GET | `/api/v1/recommendations` | What to do before, during and after for a hazard | M1 |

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
      "source": "INDECI"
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
  "source": "INDECI"
}
```

**Error responses:**

| Status | Body | Condition |
|--------|------|-----------|
| 400 | `{"error": "Missing required parameter: hazard"}` | `hazard` param absent |
| 400 | `{"error": "Missing required parameter: country"}` | `country` param absent |
| 400 | `{"error": "Invalid hazard slug"}` | `hazard` not in the 23 canonical slugs |
| 400 | `{"error": "Invalid country code"}` | `country` not matching `[A-Z]{2}` |
| 404 | `{"error": "No recommendations found", "hazard": "...", "country": "..."}` | No data for this combination |
| 503 | `{"error": "Data source unavailable", "detail": "..."}` | Supabase unreachable |

**Implementation note:** recommendations are stored as individual rows in
`prevention_recommendations`. The `title` column encodes phase, country and source as
`"Before · PE · INDECI"`. The repository resolves the category UUID from
`weather_categories.code`, filters by country token and groups rows into the
`before` / `during` / `after` lists returned here.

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
