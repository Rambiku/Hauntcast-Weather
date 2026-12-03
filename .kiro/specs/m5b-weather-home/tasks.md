# M5b · Tasks

## Foundations
- [x] 1. `base.py` new fields, `CurrentWeather`, `refresh` in the protocol
- [x] 2. `geo.py` helpers + `tests/test_geo.py`
- [x] 3. Strict SENAMHI level functions in `risk_scale.py`

## Backend A (Open-Meteo, engine, API, place cache)
- [x] 4. Rewrite `open_meteo.py` (design §5) + `tests/test_m3_open_meteo.py` + regenerated fixtures
- [x] 5. Engine: priority sort, `refresh`, `get_current_weather`, 4-decimal response cache key, `starts_at=None` accepted
- [x] 6. `RiskView`: `refresh`, `current_weather`; place cache cell 0.1°

## Backend B (other providers)
- [x] 7. SENAMHI strict + dates + layer 4 distance
- [x] 8. SMN km distance, 30 km limit, per-day validity, probability
- [x] 9. NWS no-skip timestamps; USGS/GDACS `distance_km` and scope

## Docs
- [x] 10. `docs/api-contract.md`, m3/m4/m5 specs, README, bitácora

## Frontend
- [x] 11. Assets (logo, background), fonts, theme
- [x] 12. `ScrollingBackground` with pause and reduced motion
- [x] 13. `useLocation` fresh position + accuracy + origin; `fetchRisk` refresh
- [x] 14. `WeatherCard`, `LocationBar`, `PriorityAlertCard` + recommendation stepper
- [x] 15. Detail screen updates, types, mocks, i18n
- [x] 16. Tests, build, lint, a11y and visual checks
