# M3a – Weather Providers: design

## Module layout

```
integrations/weather_providers/
    cache.py        TTLCache + round_coords
    open_meteo.py   OpenMeteoProvider
    nws.py          NWSProvider
    usgs.py         USGSProvider
tests/fixtures/
    open_meteo_arequipa.json
    nws_alerts_miami.json
    usgs_arequipa.json
tests/
    test_m3a_providers.py
```

## cache.py

```python
class TTLCache:
    ttl_seconds: int              # default 900 (15 min)
    _store: dict[str, {value, ts}]

    get(key) -> Any | None        # None if missing or expired
    set(key, value) -> None       # stores with monotonic timestamp

def round_coords(lat, lon, precision=0.05) -> (float, float)
    # rounds each coordinate to the nearest precision degree
    # identical algorithm to apps/locations/cache.py
```

Each provider keeps its own `TTLCache` instance. Cache key:
`f"{lat_r}:{lon_r}"` where `(lat_r, lon_r) = round_coords(lat, lon)`.

## OpenMeteoProvider

**Endpoint:**
`https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}
  &hourly=precipitation,weather_code,wind_gusts_10m,temperature_2m,
          uv_index,snowfall,visibility
  &forecast_days=1&timezone=UTC`

**Threshold table (worst value over 24 h → Skull Scale level):**

| Slug | Variable | Condition L1 | Condition L2 | Condition L3 |
|---|---|---|---|---|
| `lluvia_intensa` | `precipitation` mm/h | ≥ 5 | ≥ 15 | ≥ 30 |
| `tormenta_electrica` | `weather_code` | == 95 | in {96,97} | == 99 |
| `granizo` | `weather_code` | — | == 96 | == 99 |
| `viento_fuerte` | `wind_gusts_10m` km/h | ≥ 50 | ≥ 70 | ≥ 100 |
| `helada` | `temperature_2m` °C | ≤ 2 | ≤ 0 | ≤ -5 |
| `ola_calor` | `temperature_2m` °C | ≥ 36 | ≥ 39 | ≥ 42 |
| `radiacion_uv` | `uv_index` | ≥ 6 | ≥ 8 | ≥ 11 |
| `nevada` | `snowfall` cm/h | ≥ 1 | ≥ 5 | ≥ 10 |
| `niebla` | `visibility` m | ≤ 1000 | ≤ 500 | ≤ 100 |
| `inundacion` | precipitation 6-h sum | ≥ 50 mm | ≥ 100 mm | ≥ 200 mm |

A hazard is emitted only when at least level 1 is reached.
All levels go through `cap_estimated(n)` before being stored.
`starts_at` = current UTC, `ends_at` = current UTC + 24 h.

## NWSProvider

**Endpoint:** `GET https://api.weather.gov/alerts/active?point={lat},{lon}`
**Headers:** `User-Agent: Hauntcast-Weather (github.com/Rambiku/Hauntcast-Weather)`

Each `feature.properties` becomes one `HazardAlert`:
- `hazard` ← `NWS_EVENT_TO_SLUG.get(event)` (skip if None)
- `level` ← `nws_level(props["severity"])`
- `kind` = `"official"`
- `id` = `props.get("id")` or constructed fallback
- `title` = `props.get("headline", event)`
- `description` = `props.get("description", "")`
- `official_recommendation` = `props.get("instruction")`
- `area_name` = `props.get("areaDesc")`
- `starts_at` = `props.get("onset") or props.get("effective")`
- `ends_at` = `props.get("expires")`

## USGSProvider

**Endpoint:**
```
GET https://earthquake.usgs.gov/fdsnws/event/1/query
  ?format=geojson&latitude={lat}&longitude={lon}
  &maxradiuskm=300&minmagnitude=4.5
  &starttime={now-24h}&endtime={now}
```

**Magnitude → Skull Scale:**

| Range | Raw level | After cap_estimated |
|---|---|---|
| 4.5–5.4 | 1 | 1 |
| 5.5–6.4 | 2 | 2 |
| 6.5–7.4 | 3 | 3 |
| ≥ 7.5 | 3 | 3 |

Each feature becomes one `HazardAlert`:
- `id` = `"usgs-" + feature["id"]`
- `hazard` = `"sismo"`
- `kind` = `"official"`
- `source` = `"usgs"`
- `starts_at` / `ends_at` from `feature.properties.time` (epoch ms → ISO 8601)

## Error handling (all providers)

```
try:
    response = httpx.get(url, timeout=10.0, ...)
    response.raise_for_status()
    data = response.json()
    alerts = _parse(data)
    return ProviderResult(source=self.name, ok=True, alerts=alerts, error=None)
except Exception as exc:
    return ProviderResult(source=self.name, ok=False, alerts=[], error=str(exc))
```

## Testing strategy

- One fixture JSON per provider, committed under `tests/fixtures/`.
- `unittest.mock.patch("httpx.get")` injects the fixture or simulates errors.
- Hypothesis property tests verify level-mapping functions in isolation
  (no network, no Django).

---

## M3b – SENAMHI, SMN, GDACS

### Module layout additions

```
integrations/weather_providers/
    senamhi.py      SENAMHIProvider
    smn.py          SMNProvider
    gdacs.py        GDACSProvider
tests/fixtures/
    senamhi_layer2_arequipa.json
    senamhi_layer4_arequipa.json
    senamhi_layer5_arequipa.json
    senamhi_empty.json
    smn_national.json
    gdacs_global.json
tests/
    test_m3b_providers.py
```

### SENAMHIProvider

**Base URL:**
`https://geosinpad.indeci.gob.pe/indeci/rest/services/Ent_Tecnico_Cientificas/SENAMHI/MapServer`

**Common query parameters** (sent to every layer):
```
geometryType=esriGeometryPoint
inSR=4326
spatialRel=esriSpatialRelIntersects
outFields=*
returnGeometry=false
f=json
geometry={lon},{lat}    ← ArcGIS x,y order: longitude first
```

**Layer details:**

| Layer | URL suffix | Slug | Level fn | Kind | Key fields |
|-------|-----------|------|----------|------|------------|
| 2 | `/2/query` | `huayco` | `senamhi_level(NIVEL)` | official | `NIVEL`, `DESCRIPCIO`, `RECOMENDAC`, `NOMBDEP`, `NOMBPROV`, `NOMBDIST` |
| 3 | `/3/query` | `incendio_forestal` | `fwi_level(RANGO)` → `cap_estimated` | estimated | `RANGO`, `INTENSIDAD` |
| 4 | `/4/query` | `inundacion` | `senamhi_river_level(COLOR_TEXT)` | official | `COLOR_TEXT`, `TITULO`, `PELIGRO_NI`, `RECOMENDAC`, `NOM_CUENCA` |
| 5 | `/5/query` | `lluvia_intensa` | `senamhi_level(NIVEL)` | official | `NIVEL`, `DESCRIPCIO`, `RECOMENDAC` |

**FWI level mapping (layer 3):**
```python
def fwi_level(rango: str) -> int:
    mapping = {"bajo": 1, "moderado": 2, "alto": 3, "muy alto": 3}
    return mapping.get((rango or "").strip().lower(), UNKNOWN_LEVEL)
```
Then apply `cap_estimated(fwi_level(rango))`.

**Alert field construction:**
- `area_name`: layers 2/5 → `"{NOMBDEP} / {NOMBPROV} / {NOMBDIST}"`; layer 4 → `NOM_CUENCA`; layer 3 → `None`.
- `official_recommendation`: layers 2/4/5 → `attrs.get("RECOMENDAC")`; layer 3 → `None`.
- `id` = `f"senamhi-layer{layer_num}-{md5(stable_string).hexdigest()[:12]}"`.
- `starts_at` = current UTC ISO. `ends_at` = current UTC + 24 h ISO.
- `source_url` = `"https://www.senamhi.gob.pe/"`.

**Multi-layer fetch strategy:**
Make four independent HTTP calls. Collect alerts from all successful calls.
If any call fails, include an error message for that layer. The combined
`ProviderResult.ok` is `False` if any layer failed; `ProviderResult.alerts`
still contains alerts from successful layers.
Cache key: `f"senamhi:{lat_r}:{lon_r}"`. TTL: 900 s.

### SMNProvider

**National endpoint:** `GET https://smn.conagua.gob.mx/tools/GUI/webservices/?method=1`

Response: gzip-encoded JSON array of municipality objects. `httpx` decompresses
gzip automatically via `Accept-Encoding`. Parse with `response.json()`.

National download cached at key `"smn:national"` with TTL 3600 s.
Per-point result cached at key `"smn:{lat_r}:{lon_r}"` with TTL 900 s.

**Municipality fields used:**
```
nes, nmun       state and municipality name
lat, lon        centroid in degrees
prec            precipitation mm/day
tmax            maximum temperature °C
tmin            minimum temperature °C
velvien         wind speed km/h
```

**Nearest-municipality search:**
Euclidean distance in degrees: `sqrt((lat - m.lat)² + (lon - m.lon)²)`.
If the minimum distance > 1.0°, return ok=True, alerts=[].

**Threshold table:**

| Slug | Field | L1 threshold | L2 threshold | L3 threshold |
|------|-------|-------------|-------------|-------------|
| `lluvia_intensa` | `prec` ≥ | 10 mm | 25 mm | 50 mm |
| `viento_fuerte` | `velvien` ≥ | 50 km/h | 70 km/h | 100 km/h |
| `ola_calor` | `tmax` ≥ | 36 °C | 39 °C | 42 °C |
| `helada` | `tmin` ≤ | 2 °C | 0 °C | -5 °C |

All levels capped at 3 via `cap_estimated`. Kind: `"estimated"`.

**Alert fields:**
- `id` = `f"smn-{slug}-{uuid4().hex[:8]}"`.
- `area_name` = `f"{mun['nes']} / {mun['nmun']}"`.
- `starts_at` = current UTC ISO. `ends_at` = current UTC + 24 h ISO.
- `source_url` = `"https://smn.conagua.gob.mx/"`.

### GDACSProvider

**Endpoint:**
```
GET https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH
  ?eventtype=&fromDate={from}&toDate={to}&alertlevel=&country=&limit=50
```
Where `from` = now − 7 days and `to` = now, both as `YYYY-MM-DD`.

**Distance filter:** discard events > 500 km from the request point.
Haversine implementation (no new dependency):
```python
def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    R = 6371.0
    phi1, phi2 = radians(lat1), radians(lat2)
    dphi = radians(lat2 - lat1)
    dlambda = radians(lon2 - lon1)
    a = sin(dphi/2)**2 + cos(phi1)*cos(phi2)*sin(dlambda/2)**2
    return R * 2 * asin(sqrt(a))
```

**Event type → slug:**
```python
GDACS_TYPE_TO_SLUG = {
    "TC": "ciclon_tropical",
    "FL": "inundacion",
    "EQ": "sismo",
    "VO": "volcan",
    "DR": "sequia",
    "WF": "incendio_forestal",
}
```

**Alert level → Skull Scale:**
Green → 1, Orange → 2, Red → 3. Unknown/missing → `UNKNOWN_LEVEL` (2).
Kind: `"official"`. Never apply `cap_estimated` (GDACS is official).

**Alert fields:**
- `id` = `f"gdacs-{eventtype}-{props.get('eventid', 'unknown')}"`.
- `title` = `props.get("name", eventtype)`.
- `description` = `props.get("description", "")`.
- `starts_at` = `props["fromdate"]` as UTC ISO. `ends_at` = `props["todate"]` as UTC ISO.
- `source_url` = `props.get("url", {}).get("report") or "https://www.gdacs.org/"`.
- `area_name` = None.

Cache key: `f"gdacs:{lat_r}:{lon_r}"`. TTL: 900 s.

> **M5b update.** See .kiro/specs/m5b-weather-home/design.md: providers now report scope, distance_km, issued_at and nullable starts_at/ends_at; SENAMHI unknown values create no alert; SMN uses km distance with a 30 km limit; NWS alerts without timestamps are kept; Open-Meteo estimated titles follow "<Phenomenon>: <Intensity> (<metric>)"; estimated heat is "High temperatures".
