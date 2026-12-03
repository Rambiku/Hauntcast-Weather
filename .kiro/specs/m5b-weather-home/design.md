# M5b · Design

Brief for implementers. Requirements are in `requirements.md` (R1–R11). All code, identifiers and docs are in English.

## 1. Time fields (never mix them)

| Field | Meaning | Source |
|---|---|---|
| `updated_at` (response) | When our backend built the response. Secondary data in the UI. | server clock |
| `issued_at`, `issued_precision` | When the source issued the bulletin (`date` or `datetime`). | SENAMHI `FECHA`/`FECHA_HORA`, NWS `sent`, SMN none |
| `starts_at`, `ends_at` | Official or modelled validity of the phenomenon. `None` = unknown. Never filled with the query time or an invented 24 h. | NWS onset/ends, GDACS, SMN day window, Open-Meteo run |
| `peak_starts_at`, `peak_ends_at` | Interval of the maximum value (estimated alerts only, only if derivable). | Open-Meteo |

`starts_at` is `str | None`. The alert engine must accept alerts without `starts_at`.

## 2. Priority rule (documented in the API contract)

`alerts` is sorted by this key, in order:
1. Higher `level` first.
2. `official` before `estimated`.
3. Known `probability_percent` before unknown; among known, higher first. Probability is never derived from the level.
4. Temporal proximity to now: active now (starts_at <= now < ends_at, or no `ends_at` and started) = 0; future = seconds until start; unknown = last.
5. `starts_at` (None last), `source`, `id` as deterministic tie-breakers.

`overall_level` is still the maximum level of the active alerts. The frontend shows `alerts[0]` as the featured alert.

## 3. Spatial granularity and caches

| Cache | Key | TTL | Notes |
|---|---|---|---|
| Open-Meteo forecast | 0.01° cell (`cell_key`) | 15 min | Query uses the precise coordinates of the first requester. Scope `area`, `resolution_km` 11. Failures are not cached. |
| NWS | `point_key(lat, lon, 4)` | 15 min | scope `point` |
| SENAMHI | `point_key(lat, lon, 5)` per layer | 15 min | Layers 2, 3, 5 scope `point`; layer 4 scope `regional`. Only `ok=True` results cached. |
| SMN | national dataset, 1 h | 1 h | Re-downloaded on `refresh`. Scope `municipality`. |
| USGS | 0.25° cell, fetch radius 340 km | 15 min | Exact distance filter ≤ 300 km at serve time. Scope `regional`. |
| GDACS | one global list | 15 min | Exact per-request distance filter ≤ 500 km. Scope `regional`. |
| `/risk` response | `point_key(lat, lon, 4)` | 600 s ok / 60 s degraded | Read bypassed on `refresh=true`; refresh also forces provider cache bypass. |
| Place name (`/locations/resolve`) | 0.1° cell (`PLACE_CELL_DEG`) | existing | The cached place is copied and returns the request's lat/lon. Caveat: a cell can straddle a country border; documented. |

Helpers are in `integrations/weather_providers/geo.py` (`haversine_km`, `cell_key`, `point_key`, ...).
Required tests: two close coordinates on opposite sides of a cell boundary get different cache keys.

## 4. Labels: risk level vs intensity

- **Risk level** is the Skull Scale 0–4 (names fixed by steering: 3 Danger/Peligro, 4 Extreme/Extremo). It is the only thing the indicator shows.
- **Intensity** is a separate field for estimated alerts: level 1 `moderate`, 2 `high`, 3 `extreme`. The UI shows it in a chip labeled "Intensity", never as the level name.
- Estimated titles: `"<Phenomenon>: <Intensity> (<metric>)"`, built from the computed level. A level 2 alert can never say "Extreme".
- Estimated alerts stay capped at level 3.
- Heat: slug `ola_calor`; estimated title is "High temperatures". It never says "heat wave". The description reports persistence (consecutive hours for Open-Meteo, consecutive days for SMN).

## 5. Open-Meteo algorithm

Request: precise lat/lon; `current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,wind_gusts_10m,is_day`; `hourly=precipitation,precipitation_probability,weather_code,wind_gusts_10m,temperature_2m,uv_index,snowfall,visibility`; `daily=temperature_2m_max,temperature_2m_min`; `forecast_days=4`; `timezone=auto`; `timeformat=unixtime`.

Validation (structural failure → `ok=False`, no alerts, no cache):
- `time` is a list of strictly increasing ints; every required hourly array is a list of the same length.
- Values are `None` or finite real numbers (bool excluded).
- A variable with no usable value inside its window → partial: `ok=False` with error, other alerts kept.

Windows: keep only samples in the future of `now`. `precipitation`, `snowfall`, `wind_gusts_10m` are "preceding hour" values (interval [T-1h, T]); the others are instants (interval [T, T+1h)). Rain and flood horizon 72 h; other hazards 24 h.

- Rain: each hourly value is compared with the spec threshold. Peak = hour with maximum.
- Flood: maximum sum over 6 **consecutive real hours**. A window containing a `None` or a time gap is skipped (missing values are never dropped and the rest summed).
- Thresholds are the ones in the M3 spec (unchanged); add boundary tests (value just below / at / above each threshold).
- `starts_at/ends_at` = contiguous run around the peak with level ≥ 1. `peak_starts_at/peak_ends_at` = peak sample or window interval.
- `probability_percent` = `precipitation_probability` at the peak hour (rain) or the maximum inside the peak window (flood), basis `"precipitation"`. Other hazards: `None`.
- Deterministic id: `open_meteo-<slug>-<peak_epoch>`.
- Review every estimated phenomenon: rain, flood, wind, frost, high temperature, storm, hail, snow, fog, UV.
- `fetch_current_weather` reuses the cached forecast (no second HTTP call). `temp_max_c/temp_min_c` come from the daily entry containing now. `grid_distance_km` = haversine(request, response lat/lon). Unusable `current` block → `status="unavailable"`.

## 6. Provider rules

- **SENAMHI**: use `senamhi_level_strict`, `senamhi_river_level_strict` and the strict FWI `RANGO` mapping. Unknown, empty or malformed values produce **no alert**; the quality issue sets `ok=False` and valid alerts from other layers are kept. `FECHA` (epoch ms) and `FECHA_HORA` (`27-NOV-26`, fixed English month map) fill `issued_at` with precision `date`. `starts_at/ends_at` are always `None`. Layer 4 query adds `distance=25000&units=esriSRUnit_Meter`; `distance_km` from `LATITUD/LONGITUD`; scope `regional`. `area_name` only from official `NOMBDEP/NOMBPROV/NOMBDIST` (plus station/basin for layer 4). Layer 3 `area_name` is `None`.
- **SMN**: nearest municipality by haversine km; `SMN_MAX_DISTANCE_KM = 30`; farther → `ok=False`, "No local coverage", no alerts. Evaluate days 0–3; per hazard keep the worst-level day (earliest on tie). `starts_at` = local midnight of `dloc` + `dh` hours as UTC; `ends_at` = +24 h; invalid `dh` → `None`. Probability only for `lluvia_intensa` from `probprec`. Invalid fields → partial quality issue. Wind thresholds apply to `velvien` (as in the M3 spec), not gusts `raf`. `distance_km` set; `area_name` = `"nes / nmun"`. Titles are English (generated by us).
- **NWS**: do not skip alerts without timestamps (skipping an official alert would lower risk). `starts_at` = onset → effective → `None`; `ends_at` = `ends` → `expires` → `None`; `issued_at` = `sent`; scope `point`; `area_name` = `areaDesc`.
- **USGS**: `distance_km` from `geometry.coordinates [lon, lat, depth]`; scope `regional`; `ends_at=None`.
- **GDACS**: `distance_km`; scope `regional`; `area_name` from the official `country` field; skip events without valid `fromdate` but mark `ok=False` if an in-range event was dropped.
- Providers never raise. `fetch_alerts(lat, lon, refresh=False)`; `_safe_fetch` passes `refresh=True` only if the provider signature accepts it.

## 7. Alert engine and API

- `compute_alerts(..., refresh=False)`; new `get_current_weather(lat, lon, providers=None, refresh=False)`.
- `GET /api/v1/risk?lat&lon&country&refresh=true|false` returns the existing shape plus `current_weather` (object with `status`; `unavailable` when no source answered) and per-alert new fields (all nullable): `issued_at, issued_precision, peak_starts_at, peak_ends_at, probability_percent, probability_basis, intensity, scope, resolution_km, distance_km`.
- `current_weather` choice: the first provider with `status="ok"` in this order: local official source (none yet), Open-Meteo.
- A weather failure never lowers `overall_level` and never shows calm.

## 8. Frontend design

- **Home order**: header (Rambiku mark, language, background pause) → `LocationBar` → `WeatherCard` → `PriorityAlertCard` (when alerts) or calm/insufficient-data state → other alerts → What to do now (level ≥ 3 before the featured visual) → sources.
- `WeatherCard`: temperature, condition (WMO code mapped in the frontend, en/es), max/min if present, wind, "Updated HH:mm" as secondary text. Unavailable → explicit text.
- `LocationBar`: place name, origin chip (`GPS` | `Searched city`), accuracy ("± 40 m") when known, never finer than known, button **Update location** (`getCurrentPosition`, `maximumAge: 0`, then `fetchRisk(..., {refresh: true})`), city search, "Back to my location" when origin is `search`.
- `PriorityAlertCard`: `alerts[0]`; hazard, level badge, official/estimated tag, intensity chip, scope text (point / area ~N km / regional N km away / municipality), source, period (or "Period not provided by the source"), probability (or "Probability not available"), official instructions first. A stepper shows one recommendation at a time for phase before / during / after with Previous / Next and a "Read all recommendations" link to the existing detail screen.
- Regional alerts (USGS, GDACS, SENAMHI layer 4) say "N km away", never "at your location". Sismo says "Occurred".
- **Visual identity**: dark warm palette with old gold (#d1a954) accent; Rajdhani 600/700 for uppercase geometric titles; Rambiku logo (white-on-transparent) in the header; Arequipa panorama as decorative background in two layers, scrolling left at base 1.0x (far layer slower), mirrored tiles for seamless looping, pausable (persisted), paused when `prefers-reduced-motion`. Cards are opaque dark so the page is readable with the background paused or off. Level colors stay as in `LEVEL_META`.
- All new strings in `en.json` and `es.json`.

## 9. Probability / peak availability matrix

| Source | Probability | Peak time |
|---|---|---|
| Open-Meteo rain, flood | yes (`precipitation_probability`) | yes |
| Open-Meteo other hazards | no | yes (max sample) |
| SMN rain | yes (`probprec`) | no (daily data) |
| SMN other | no | no |
| NWS, SENAMHI, GDACS, USGS | no | no |
