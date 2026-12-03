# Requirements — M5b · Weather-first home screen and honest data scope

## Introduction

M5b reworks the main screen so the **current weather** is the first thing the
user sees and the **highest-priority alert** has a featured card, and it fixes
the backend data problems that would otherwise make that card misleading
(wrong times, fake probabilities, results reused for another place).

It is an MVP increment on top of M3 (providers), M4 (alert engine, `/risk`) and
M5 (frontend). It adds **no** extended-forecast screen or endpoint and **no**
persistent history: everything is computed from the series each provider
already returns and kept in short-lived caches.

Language policy is unchanged: API text is English, the frontend translates
(English/Spanish), official source text is shown verbatim.

## Glossary

- **Current weather**: temperature, condition, wind, today's high/low at the
  location, from Open-Meteo's `current` and `daily` data.
- **Featured alert**: `alerts[0]` of `/api/v1/risk`; the backend sorts alerts by
  the priority rule in the design document.
- **Risk level**: the Skull Scale rating 0-4 (`level`, `overall_level`).
- **Intensity**: how large the forecast value is for *estimated* alerts
  (`moderate` / `high` / `extreme`). Not the risk level.
- **Probability**: a value the source itself provides. Never derived.
- **Scope**: how an alert relates to the queried point: `point`, `area`,
  `municipality`, `regional`.
- **Cell**: a square of `size_deg` degrees used to group coordinates in a cache.
- **Refresh**: `GET /api/v1/risk?...&refresh=true`; bypasses every cache.

## Requirements

### R1 Current weather first
1. `GET /api/v1/risk` SHALL return `current_weather` with the fields in
   docs/api-contract.md. Fields the source did not supply are `null`.
2. `current_weather.status` SHALL be `"unavailable"` (with `error`) when the
   lookup failed or has no temperature. It SHALL NOT be omitted or filled with
   neutral values.
3. The main screen SHALL show a current-weather card before any alert:
   temperature, condition, high/low (if present), wind (if present) and the
   observation time as secondary text.
4. When `current_weather.status` is `"unavailable"` the card SHALL say so
   explicitly. A failed lookup SHALL NOT be shown as calm weather.
5. The update time (`updated_at`) SHALL be labelled as when the data was
   fetched, never as when a phenomenon is expected.

### R2 Location origin and update
1. The UI SHALL show the active location and its origin: device GPS or a
   searched city.
2. A visible **Update location** button SHALL request a *new* position from the
   browser (not a stored one) and re-query risk with `refresh=true`.
3. The UI SHALL show the device accuracy when the browser reports it, rounded
   so it does not claim more precision than is known, and SHALL keep city
   search as an alternative.
4. When a searched city is active the UI SHALL offer to go back to the current
   location, which also requests a new position.
5. Failure to get a new position (denied, unavailable, timeout) SHALL be shown
   next to the button and SHALL NOT clear the data already on screen.

### R3 Featured alert and recommendations
1. The main screen SHALL show the featured alert in a prominent card, even when
   the overall level is 2: phenomenon, risk level, official/estimated,
   area or scope, source, expected period when known, probability when
   provided, intensity for estimated alerts, and distance for regional events.
2. Unknown values SHALL be shown as unknown (for example "Period not stated by
   the source"). The UI SHALL NOT invent a period or a probability.
3. The card SHALL show one recommendation at a time, labelled with its phase
   (before / during / after), with previous/next controls and a "Read all
   recommendations" action that opens the existing alert detail.
4. Official instructions from the source (`official_recommendation`) SHALL be
   shown first and highlighted.
5. Remaining alerts SHALL be listed below as compact cards that open the same
   detail screen.

### R4 Priority rule
1. `alerts` SHALL be sorted by the rule documented in the design: risk level,
   then official before estimated, then known probability, then temporal
   proximity, then stable tie-breakers.
2. `overall_level` SHALL remain the maximum level of the active alerts and
   SHALL NOT take probability or intensity into account.
3. Risk level SHALL never be presented as a probability.

### R5 Honest times
1. `starts_at` / `ends_at` SHALL carry only what the source states; `null`
   means "not stated". They SHALL NOT be replaced by the query time or by an
   assumed duration (no automatic 24 h).
2. SENAMHI and SMN dates SHALL be read from the source: SENAMHI `FECHA` /
   `FECHA_HORA` (issue date, date precision) and SMN `dloc` + `dh` (forecast
   day). When the source states no validity period the alert says so.
3. Estimated hourly alerts SHALL carry the period around the peak and the
   interval of greatest intensity when the series allows it, else `null`.
4. `updated_at` SHALL remain the response generation time.

### R6 Estimated alerts: names, series and validation
1. The title of an estimated alert SHALL be generated from its computed level
   and SHALL carry the intensity word (level 1 moderate, 2 high, 3 extreme).
   The word SHALL be a separate `intensity` field as well.
2. Rain and flood SHALL be evaluated on up to 72 hourly values with each value
   tied to its hour. Accumulations SHALL use real consecutive hours; a missing
   or non-consecutive hour SHALL NOT be skipped over.
3. High temperatures SHALL be titled "High temperatures"; the phenomenon SHALL
   NOT be called a heat wave. Persistence (consecutive hours above the lowest
   threshold) SHALL be reported in the description.
4. Hourly arrays SHALL be validated (list type, same length as `time`, strictly
   increasing hours, finite numbers or null) before any alert is built.
   Structural problems fail the provider; null/non-finite values are treated as
   missing, and a variable with no usable value in its window SHALL be reported
   as incomplete (`ok=false`) instead of as "no hazard".
5. Thresholds SHALL stay those in `.kiro/specs/m3-providers/design.md`;
   boundary values SHALL be covered by tests.
6. All estimated hazards SHALL be reviewed: rain, flood, wind, frost, high
   temperature, UV, thunderstorm, hail, snow, fog.

### R7 Probability
1. `probability_percent` SHALL be set only from a source-supplied value:
   Open-Meteo `precipitation_probability` (rain, flood) and SMN `probprec`
   (rain). Every other phenomenon/provider SHALL return `null`.
2. `probability_basis` SHALL say what the probability refers to.
3. The UI SHALL show "Probability not provided by the source" when null.

### R8 Spatial cells and caches
1. Place-name resolution and risk computation SHALL use separate caches with
   separate granularity; place names MAY use a coarser cell.
2. The assembled `/risk` response SHALL be cached per (almost) exact point
   only, so a response is never reused for another coordinate.
3. Each provider SHALL use the granularity documented in the design, SHALL
   report its scope/resolution in the alert, and SHALL NOT present area data
   as street-level precision.
4. SENAMHI and NWS SHALL keep exact-point queries and point-level cache keys.
5. A coordinate on either side of a cell boundary SHALL map to different cells
   (tests).
6. `refresh=true` SHALL skip the response cache and every provider cache.

### R9 Provider data quality
1. SENAMHI levels that are unknown/empty/malformed SHALL NOT become a level-2
   alert. They SHALL be reported as a data-quality problem (`ok=false`), while
   valid alerts from other features and layers are kept.
2. SENAMHI `area_name` SHALL be built only from official fields; if absent it
   is `null`.
3. SENAMHI layer 4 (river stations) SHALL be queried with a search distance and
   SHALL report `distance_km` and `scope="regional"`.
4. SMN SHALL choose the municipality by distance in kilometres, with a maximum
   of 30 km; farther away it SHALL report no local coverage (`ok=false`)
   instead of using a distant municipality's data. The alert SHALL name the
   municipality and its distance.
5. GDACS and USGS alerts SHALL carry `distance_km` and `scope="regional"`; the
   UI SHALL present them as regional events with their distance.

### R10 Visual direction
1. The background SHALL be the supplied Arequipa landscape, scrolling
   continuously to the left at a base speed of 1.0x, as decoration only.
2. A far layer SHALL move slower than the near layer.
3. The user SHALL be able to pause the motion; `prefers-reduced-motion`
   SHALL start it paused/disabled. Weather and alerts SHALL stay legible with
   the background paused or off.
4. The Rambiku logo SHALL be the system mark, unmodified (no distortion,
   recolouring or reinterpretation of the character).
5. Palette: old gold on dark warm tones, meeting WCAG AA contrast; titles in a
   geometric display face; short texts.
6. The layout SHALL work from 375 px to desktop.

### R11 Scope guard
1. No extended-forecast endpoint or screen, no stored history.
2. Reuse `/risk`, `/locations/resolve`, `/locations/search`, `/recommendations`.
3. Keep the four ideas distinct in the UI and the API: current weather, active
   alert, provider estimate, and time of the query.
