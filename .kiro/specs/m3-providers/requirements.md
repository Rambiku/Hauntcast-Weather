# M3a – Weather Providers: requirements

## Scope

Implement three weather provider adapters for the alert engine:
`open_meteo`, `nws`, and `usgs`.

## Functional requirements

### FR-1 WeatherProvider protocol
Every adapter must satisfy the `WeatherProvider` protocol defined in
`integrations/weather_providers/base.py`. Each has a `name: str`, a
`covers(country_code)` method, and a `fetch_alerts(lat, lon)` method that
returns a `ProviderResult` and never raises.

### FR-2 No exceptions to caller
All network, parse, and credential errors must be caught inside
`fetch_alerts`. On any failure the method returns
`ProviderResult(source=self.name, ok=False, alerts=[], error="…")`.

### FR-3 Skull Scale levels from risk_scale.py only
- NWS alerts: `nws_level(severity)` from `services.risk_scale`.
- Open-Meteo and USGS estimated levels: `cap_estimated(n)` from
  `services.risk_scale`. Estimated alerts never exceed level 3.
- Level 4 is reserved for official alerts only.

### FR-4 Exact hazard slugs
Every `HazardAlert.hazard` must be one of the 23 slugs listed in
`.kiro/steering/hazards.md`. Unrecognised events are silently skipped.

### FR-5 HTTP behaviour
- Library: `httpx`, 10-second timeout (`httpx.Timeout(10.0)`).
- NWS requests include
  `User-Agent: Hauntcast-Weather (github.com/Rambiku/Hauntcast-Weather)`.

### FR-6 In-process cache
Results are cached 10–15 minutes, keyed by coordinates rounded to 0.05°.
A cache hit returns the previous `ProviderResult` without an HTTP call.

### FR-7 Open-Meteo coverage
`covers()` returns `True` for any country code (global fallback).

Fetches hourly `precipitation`, `weather_code`, `wind_gusts_10m`,
`temperature_2m`, `uv_index`, `snowfall`, `visibility` for the next 24
hours. Emits one `HazardAlert` per active hazard at the worst observed
level in that window.

### FR-8 NWS coverage
`covers()` returns `True` only for `"US"`.

Parses the GeoJSON `features` array from
`https://api.weather.gov/alerts/active?point={lat},{lon}`. Maps each
`event` string to a slug via `NWS_EVENT_TO_SLUG`; unknown events are
skipped. Level from `nws_level(severity)`. Kind: `"official"`.

### FR-9 USGS coverage
`covers()` returns `True` for any country code.

Queries `https://earthquake.usgs.gov/fdsnws/event/1/query` for
earthquakes within 300 km of the point, magnitude ≥ 4.5, over the
last 24 hours. Maps magnitude to Skull Scale level; kind: `"official"`.

### FR-10 Timestamps
`starts_at` and `ends_at` are UTC ISO 8601 strings (e.g.
`"2026-11-25T12:00:00Z"`).

## Non-functional requirements

- NFR-1: `python manage.py check` passes with zero errors.
- NFR-2: Tests use saved JSON fixtures, never live HTTP calls.
- NFR-3: Hypothesis property-based tests cover level-mapping functions.
- NFR-4: `pytest tests/test_m3a_providers.py -v` passes with no failures.

---

## M3b – Additional providers: SENAMHI, SMN, GDACS

### FR-11 SENAMHI coverage (Peru)
`covers()` returns `True` only for `"PE"`.

Queries the INDECI GeoSINPAD ArcGIS REST service at
`https://geosinpad.indeci.gob.pe/indeci/rest/services/Ent_Tecnico_Cientificas/SENAMHI/MapServer`
across four layers (2, 3, 4, 5) using a point-intersects query (`f=json`,
`inSR=4326`, `spatialRel=esriSpatialRelIntersects`). ArcGIS uses x,y order:
the `geometry` parameter is `{lon},{lat}`.

Layer mapping:

| Layer | Slug | Level mapping | Kind |
|-------|------|---------------|------|
| 2 | `huayco` | `senamhi_level(NIVEL)` | official |
| 3 | `incendio_forestal` | FWI: BAJO→1, MODERADO→2, ALTO/MUY ALTO→3 via `cap_estimated` | estimated |
| 4 | `inundacion` | `senamhi_river_level(COLOR_TEXT)` — never by `NIVEL` | official |
| 5 | `lluvia_intensa` | `senamhi_level(NIVEL)` | official |

Empty `features` arrays mean no active alert (ok=True, no alerts). A failed
layer sets ok=False in the combined ProviderResult; other layers' alerts are
still returned.

`starts_at` = current UTC. `ends_at` = current UTC + 24 h (SENAMHI advisories
are 24-hour windows). `source_url` = `"https://www.senamhi.gob.pe/"`.
Cache TTL: 900 s, key `"senamhi:{lat_r}:{lon_r}"`.

### FR-12 SMN coverage (Mexico)
`covers()` returns `True` only for `"MX"`.

Downloads the nationwide daily forecast from
`https://smn.conagua.gob.mx/tools/GUI/webservices/?method=1` (gzip JSON,
~1300 municipality objects). The national download is cached for 3600 s
(key `"smn:national"`). Per-point results are cached for 900 s
(key `"smn:{lat_r}:{lon_r}"`).

The nearest municipality is found by Euclidean distance in degrees. If the
nearest is > 1.0 degree away, return ok=True with no alerts (the point is
outside Mexico).

Threshold table (all via `cap_estimated`, kind `"estimated"`):

| Slug | Field | L1 | L2 | L3 |
|------|-------|----|----|-----|
| `lluvia_intensa` | `prec` mm/day | ≥ 10 | ≥ 25 | ≥ 50 |
| `viento_fuerte` | `velvien` km/h | ≥ 50 | ≥ 70 | ≥ 100 |
| `ola_calor` | `tmax` °C | ≥ 36 | ≥ 39 | ≥ 42 |
| `helada` | `tmin` °C | ≤ 2 | ≤ 0 | ≤ -5 |

`starts_at` = current UTC. `ends_at` = current UTC + 24 h.
`source_url` = `"https://smn.conagua.gob.mx/"`.

### FR-13 GDACS coverage (global)
`covers()` returns `True` for any country code.

Queries `https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH`
for events in the last 7 days. Only events within 500 km of the request
point (Haversine distance) are returned.

Event type → slug:

| Type | Slug |
|------|------|
| TC | `ciclon_tropical` |
| FL | `inundacion` |
| EQ | `sismo` |
| VO | `volcan` |
| DR | `sequia` |
| WF | `incendio_forestal` |

Alert level → Skull Scale:
Green → 1, Orange → 2, Red → 3. Unknown → `UNKNOWN_LEVEL` (2).
Kind: `"official"`. Level 4 is never assigned (GDACS does not issue level 4
alerts in this mapping, preserving the invariant that estimated alerts ≤ 3).

Cache TTL: 900 s, key `"gdacs:{lat_r}:{lon_r}"`.
`id` = `"gdacs-{eventtype}-{eventid}"`.
`source_url` = event's `url.report` or `"https://www.gdacs.org/"`.

## M3b Non-functional requirements

- NFR-5: `pytest tests/test_m3b_providers.py -v` passes with no failures.
- NFR-6: `pytest tests/test_m3a_providers.py -v` still passes (no regression).
- NFR-7: Haversine implementation uses no new package dependency.
