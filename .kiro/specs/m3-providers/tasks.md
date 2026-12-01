# M3a – Weather Providers: tasks

## Task 1 — cache.py ✅
- [x] Create `integrations/weather_providers/cache.py` with `TTLCache` and
  `round_coords`.
- Acceptance: `TTLCache.get` returns `None` for missing/expired keys;
  `round_coords(-16.409, -71.537)` returns `(-16.4, -71.55)`.

## Task 2 — open_meteo.py ✅
- [x] Create `integrations/weather_providers/open_meteo.py` with
  `OpenMeteoProvider`.
- Acceptance: `covers("PE")` → `True`; fixture triggers `lluvia_intensa`
  level 2 and `radiacion_uv` level **3** (UV index ≥ 11 maps to level 3
  per the threshold table in design.md; the original criterion stated
  level 2, which was incorrect).
- [x] `fetch_alerts` uses precise `lat`/`lon` for the HTTP request; rounded
  coordinates are used only for the cache key.
- [x] `fetch_alerts` wraps all operations (round, cache, HTTP, parse) in a
  single `try/except`; never propagates exceptions.
- [x] Response validated before parsing: missing `hourly` or required
  variables returns `ProviderResult(ok=False, ...)`.
- [x] WMO level for `tormenta_electrica` and `granizo` computed by iterating
  all codes and taking the worst level, not the numerically highest code.

## Task 3 — nws.py ✅
- [x] Create `integrations/weather_providers/nws.py` with `NWSProvider`.
- Acceptance: `covers("US")` → `True`, `covers("PE")` → `False`;
  fixture maps `"Flood Warning"` to slug `"inundacion"`.
- [x] `fetch_alerts` uses precise `lat`/`lon` for the HTTP request; rounded
  coordinates are used only for the cache key.
- [x] `fetch_alerts` wraps all operations in a single `try/except`.
- [x] `onset`, `effective` and `expires` converted to UTC ISO 8601 via
  `_to_utc_iso` before creating the alert.
- [x] Alerts with no resolvable `starts_at` are skipped; `starts_at` is
  never an empty string.

## Task 4 — usgs.py ✅
- [x] Create `integrations/weather_providers/usgs.py` with `USGSProvider`.
- Acceptance: fixture produces two `sismo` alerts with levels 1 and 3.
- [x] `fetch_alerts` uses precise `lat`/`lon` for the HTTP request; rounded
  coordinates are used only for the cache key.
- [x] `fetch_alerts` wraps all operations in a single `try/except`.

## Task 5 — fixtures ✅
- [x] Create `tests/fixtures/nws_alerts_miami.json`.
- [x] Create `tests/fixtures/open_meteo_arequipa.json`.
- [x] Create `tests/fixtures/usgs_arequipa.json`.

## Task 6 — tests ✅
- [x] Create `tests/test_m3a_providers.py` covering all classes listed in
  the requirements.
- [x] Added tests for precise-coordinate HTTP requests (issue 1).
- [x] Added tests for incomplete Open-Meteo responses (issue 3).
- [x] Added tests for mixed WMO codes that must not trigger storm/hail (issue 4).
- [x] Added tests for NWS timestamp conversion and skipping of alerts with
  missing `starts_at` (issue 5).
- Acceptance: `pytest tests/test_m3a_providers.py -v` passes; zero live
  HTTP calls.

## Task 7 — manage.py check ✅
- [x] Confirm `python manage.py check` exits with zero errors.

---

## M3b – SENAMHI, SMN, GDACS

## Task 8 — senamhi.py ✅
- [x] Create `integrations/weather_providers/senamhi.py` with `SENAMHIProvider`.
- [x] Implements `WeatherProvider`; `covers("PE")` → True, all others → False.
- [x] Queries 4 ArcGIS layers; each uses precise `lat`/`lon` with `geometry={lon},{lat}`.
- [x] Layer 2/5: `senamhi_level(NIVEL)`; layer 4: `senamhi_river_level(COLOR_TEXT)`;
  layer 3: `fwi_level(RANGO)` → `cap_estimated`.
- [x] Empty `features` returns ok=True, no alerts for that layer.
- [x] Combined `ProviderResult.ok` is False if any layer call fails; alerts from
  successful layers are still returned.
- [x] Cache key `"senamhi:{lat_r}:{lon_r}"`, TTL 900 s.
- Acceptance: fixture layer 2 → `huayco` level 3 ✓; layer 4 → `inundacion` level 3 ✓;
  layer 5 → `lluvia_intensa` level 2 ✓.

## Task 9 — smn.py ✅
- [x] Create `integrations/weather_providers/smn.py` with `SMNProvider`.
- [x] Implements `WeatherProvider`; `covers("MX")` → True, all others → False.
- [x] National download cached at `"smn:national"` TTL 3600 s; per-point at
  `"smn:{lat_r}:{lon_r}"` TTL 900 s.
- [x] Nearest-municipality by Euclidean distance; > 1.0° away → ok=True, no alerts.
- [x] Thresholds map `prec`, `velvien`, `tmax`, `tmin` to slugs via `cap_estimated`.
- Acceptance: Guadalajara coords + prec=28.0 → `lluvia_intensa` level 2 ✓.

## Task 10 — gdacs.py ✅
- [x] Create `integrations/weather_providers/gdacs.py` with `GDACSProvider`.
- [x] Implements `WeatherProvider`; `covers(any)` → True.
- [x] Queries last 7 days; filters events > 500 km away (Haversine).
- [x] Maps `alertlevel` (Green/Orange/Red) and event type to slug.
- [x] Kind: `"official"`; never apply `cap_estimated`.
- [x] Cache key `"gdacs:{lat_r}:{lon_r}"`, TTL 900 s.
- Acceptance: TC Orange within 500 km → `ciclon_tropical` level 2 ✓; VO Red 1778 km away → filtered out ✓.

## Task 11 — fixtures and tests ✅
- [x] Create `tests/fixtures/senamhi_layer2_arequipa.json`.
- [x] Create `tests/fixtures/senamhi_layer4_arequipa.json`.
- [x] Create `tests/fixtures/senamhi_layer5_arequipa.json`.
- [x] Create `tests/fixtures/senamhi_empty.json`.
- [x] Create `tests/fixtures/smn_national.json`.
- [x] Create `tests/fixtures/gdacs_global.json`.
- [x] Create `tests/test_m3b_providers.py` covering all classes listed in
  requirements M3b.
- [x] `pytest tests/test_m3b_providers.py -v` passes (66/66); zero live HTTP calls.
- [x] `pytest tests/test_m3a_providers.py -v` still passes (56/56, no regression).
