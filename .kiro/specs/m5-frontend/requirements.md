# Requirements — M5 · Simple Frontend

## Introduction

Module M5 builds the complete Phase 1 user interface: a clean, functional
app with no Halloween styling. Its job is to make everything already built
in the backend visible and usable. The UI must work with mocks first, then
switch to the real API after Milestone B.

The two most important constraints for M5 are:

1. **Phase 2 readiness.** Risk level lives in `<RiskBadge level>` and the
   hazard visual lives in `<HazardScene hazard level>`. These two components
   are the only things M6 replaces; everything else stays.
2. **Works without an account.** The judges must be able to open the URL,
   grant location permission (or search a city), and see real data in under
   10 seconds.

**Owners:** Luciana (structure, main screen, location) + Gabriel (API
connection, alert detail, error states).
**Prerequisite:** M0 complete (contract frozen, backend running).
**Milestone B** (switch from mocks to real API) triggers when M4 is done.

---

## Glossary

- **API client** — the module `src/api/client.ts` that wraps every
  `fetch()` call to the backend.
- **Mock** — a JSON file in `src/mocks/` that follows the API contract
  exactly and is used before the real endpoint exists.
- **`<RiskBadge level>`** — the single component that shows the overall
  Skull Scale level (0–4) with color, number and text. Must be trivially
  swappable in M6.
- **`<HazardScene hazard level>`** — the component that shows the visual
  for a specific hazard at a given level. Phase 1: an emoji or icon only.
  Must be trivially swappable in M6.
- **Overall level** — the integer 0–4 from `overall_level` in the
  `/api/v1/risk` response.
- **Calm state** — the screen shown when `overall_level === 0` and all
  sources responded successfully.
- **Source unavailable** — any alert with `kind` absent or any entry in
  `sources_status` with `ok: false`.
- **i18n** — the bilingual English / Spanish support. English is the
  default and the language judges will use.

---

## Requirements

### Requirement 1: Project scaffold

**User story:** As a developer, I want a Vite + React + TypeScript project
in `frontend/`, so both teammates can start immediately with a working dev
server.

#### Acceptance criteria

1. `frontend/` SHALL contain a Vite + React project initialized with the
   TypeScript template (`npm create vite@latest frontend -- --template react-ts`
   or equivalent).
2. Running `npm install && npm run dev` from `frontend/` SHALL start a dev
   server at `http://localhost:5173` with no errors.
3. `frontend/vite.config.ts` SHALL define an API proxy so that requests to
   `/api/` are forwarded to `http://localhost:8000`, removing the need to
   configure CORS during development.
4. The project SHALL include `react-router-dom` for client-side routing.
5. `frontend/.gitignore` SHALL exclude `node_modules/` and `dist/`.

---

### Requirement 2: Mock data

**User story:** As a frontend developer, I want a mock JSON file that
follows the API contract, so I can build and test screens before the
backend endpoint is ready.

#### Acceptance criteria

1. `frontend/src/mocks/risk.json` SHALL exist and follow the
   `/api/v1/risk` response shape defined in `docs/api-contract.md`
   exactly: `location`, `overall_level`, `updated_at`, `sources_status`,
   `alerts`, `recommendations`, `emergency_numbers`.
2. The mock SHALL include at least two alerts with different hazards and
   levels (at least one `official` and one `estimated`), so all UI states
   can be exercised with the mock alone.
3. The mock SHALL include at least one entry in `sources_status` with
   `ok: false` to exercise the source-unavailable warning.
4. `frontend/src/mocks/hazards.json` SHALL exist and follow the
   `/api/v1/hazards` response shape: `{ "hazards": [...] }` with all 23
   slugs present.
5. All mock data SHALL be valid TypeScript when imported; field names and
   types SHALL match the contract interfaces defined in
   `src/types/api.ts`.

---

### Requirement 3: API client and TypeScript types

**User story:** As a frontend developer, I want a typed API client and
shared interfaces, so every screen imports the same types and I never
have to guess field names.

#### Acceptance criteria

1. `frontend/src/types/api.ts` SHALL define and export TypeScript
   interfaces for every shape in the API contract: `RiskResponse`,
   `HazardAlert`, `Recommendation`, `EmergencyNumber`, `SourceStatus`,
   `HazardItem`, `LocationResult`.
2. `frontend/src/api/client.ts` SHALL export at minimum:
   - `fetchRisk(lat: number, lon: number): Promise<RiskResponse>`
   - `searchCities(q: string): Promise<LocationResult[]>`
   The functions SHALL use the Vite proxy (`/api/v1/…`) when
   `import.meta.env.PROD` is false, and the value of
   `import.meta.env.VITE_API_BASE_URL` in production.
3. WHEN the backend returns a non-2xx status, the client functions SHALL
   throw an `ApiError` with `status` and `message` fields so callers can
   show appropriate error UI without parsing raw `Response` objects.
4. While the real API is unavailable, THE app SHALL fall back to the mock
   data via a `USE_MOCK` flag in `src/api/client.ts` (default `false`;
   set to `true` during Phase 1 development before Milestone B).

---

### Requirement 4: Real-time location

**User story:** As a user, I want the app to follow my GPS position while
it is open, so I always see the risk for where I actually am.

#### Acceptance criteria

1. THE app SHALL request geolocation permission on the main screen using
   `navigator.geolocation.watchPosition`.
2. THE app SHALL re-fetch `/api/v1/risk` only when the user has moved more
   than approximately 1 km from the last queried position OR 10 minutes
   have elapsed since the last fetch — whichever comes first.
3. WHEN the user denies geolocation permission, THE app SHALL display a
   city search input and use `searchCities` to let the user pick a
   location manually.
4. THE app SHALL show a loading indicator while the first location fix and
   risk fetch are in progress.
5. WHEN the app regains focus (`visibilitychange` to `visible`) after more
   than 10 minutes, THE app SHALL re-fetch risk data for the current
   position.

---

### Requirement 5: Main screen

**User story:** As a user, I want to see the current risk level and all
active alerts for my location at a glance.

#### Acceptance criteria

1. THE main screen SHALL display, in order from top to bottom:
   a. Location name: city and country. The country is shown by its
      readable name in the selected language (e.g. "Peru" / "Perú"), converted
      in the frontend from the ISO `country_code` with `Intl.DisplayNames`;
      the ISO code is the fallback when no name can be resolved.
   b. `<RiskBadge level>` showing overall level, color and label text.
   c. If `overall_level >= 3`: a "What to do now" block listing the
      `during` actions for the highest-level alert, **before** any
      animation or decorative element.
   d. The list of active alerts (one `<AlertCard>` per alert).
   e. Source status warnings for any `sources_status` entry with
      `ok: false`.
   f. If `overall_level === 0` and all sources are ok: calm state message.
2. `<RiskBadge level>` SHALL show level as a number, the color associated
   with that level (0=purple, 1=green, 2=yellow, 3=orange, 4=red), and
   the English label (Calm / Watchful / Caution / Danger / Extreme).
3. `<RiskBadge>` SHALL also display the Spanish label beneath the English
   one (Calma / Atento / Precaución / Peligro / Extremo).
4. Each `<AlertCard>` SHALL show: hazard name, level badge, kind badge
   (`official` or `estimated`), source name, and time since `starts_at`.
5. THE app SHALL show a banner if `overall_level` rises during polling
   without a full page reload (in-app notification).

---

### Requirement 6: Alert detail screen

**User story:** As a user, I want to tap an alert to see full details and
recommendations, so I know exactly what to do.

#### Acceptance criteria

1. Tapping an `<AlertCard>` SHALL navigate to `/alert/:id` and display:
   - `<HazardScene hazard level>` (Phase 1: emoji/icon only).
   - Full `description` from the alert.
   - `official_recommendation` if present, labeled "Official advice".
   - `area_name`, `source`, `source_url` and formatted timestamps.
   - Recommendations for this hazard from `/api/v1/recommendations`:
     three labeled sections — **Before**, **During**, **After** — with
     the `source` attribution below each section.
2. IF `official_recommendation` is present in the alert, THE app SHALL
   display it first, before the Before/During/After sections.
3. THE app SHALL show a back button or header link to return to the main
   screen.
4. WHEN `/api/v1/recommendations` returns 404, THE app SHALL show
   "No recommendations available for this hazard" without an error crash.
5. WHEN the last `/api/v1/risk` response already contains recommendations for
   the alert's hazard, THE app MAY use them instead of calling
   `/api/v1/recommendations` again (same data, one request fewer).

---

### Requirement 7: `<RiskBadge>` component contract

**User story:** As a developer working on M6, I want `<RiskBadge>` to
have a stable, minimal prop interface so replacing it in Phase 2 requires
only the internal implementation.

#### Acceptance criteria

1. `<RiskBadge>` SHALL accept exactly one prop: `level: 0 | 1 | 2 | 3 | 4`.
2. `<RiskBadge>` SHALL NOT accept color, label or icon props; it derives
   all visual output from `level` internally.
3. `<RiskBadge>` SHALL be exported from `src/components/RiskBadge.tsx`.
4. THE component SHALL render accessibly: level information must be
   conveyed by color AND text AND an `aria-label`, never color alone.

---

### Requirement 8: `<HazardScene>` component contract

**User story:** As a developer working on M6, I want `<HazardScene>` to
have a stable prop interface so swapping it for an animation in Phase 2
does not touch any screen code.

#### Acceptance criteria

1. `<HazardScene>` SHALL accept two props: `hazard: string` and
   `level: 0 | 1 | 2 | 3 | 4`.
2. In Phase 1, `<HazardScene>` SHALL render a single emoji that
   represents the hazard type (e.g. 🌧️ for `lluvia_intensa`,
   🫨 for `sismo`). It SHALL NOT render any animation.
3. `<HazardScene>` SHALL be exported from `src/components/HazardScene.tsx`.
4. WHEN the `hazard` slug is not recognised, `<HazardScene>` SHALL render
   a generic fallback icon (⚠️) without throwing.
5. `<HazardScene>` SHALL respect `prefers-reduced-motion` even in Phase 1
   (no-op here, but the CSS class or media query hook must already be
   present for Phase 2).

---

### Requirement 9: Error and empty states

**User story:** As a user, I want to see a clear message when something
goes wrong, never a blank screen or false calm.

#### Acceptance criteria

1. WHEN the API returns an error or the network is unreachable, THE app
   SHALL display an error message that includes the HTTP status or error
   type, and a "Retry" button.
2. THE app SHALL NEVER show `overall_level = 0` as the result of an API
   failure; it SHALL instead show the error state described in criterion 1.
3. WHEN at least one entry in `sources_status` has `ok: false`, THE app
   SHALL display a persistent non-blocking banner: "One or more data
   sources are unavailable. Data may be incomplete."
4. WHEN geolocation is unavailable or denied and no city has been selected,
   THE app SHALL show the city search input with a brief explanation.

---

### Requirement 10: Language selector

**User story:** As a judge using the English interface, I want to switch
to English and have all UI chrome in English, so I can evaluate the app
without knowing Spanish.

#### Acceptance criteria

1. THE app SHALL provide a language toggle (English / Español) visible on
   every screen.
2. THE default language SHALL be English.
3. ALL UI chrome text (labels, buttons, error messages, level names) SHALL
   change when the language is switched.
4. Alert content fields (`title`, `description`, `official_recommendation`)
   that come from official sources in Spanish SHALL be displayed as-is
   regardless of the selected language (per the API contract language
   exception).
5. THE selected language SHALL persist across page refreshes
   (use `localStorage`).

---

### Requirement 11: Responsiveness and accessibility

**User story:** As a user on a mobile phone, I want the app to be fully
usable on a small screen, since most people check weather alerts on their
phones.

#### Acceptance criteria

1. THE app SHALL be usable on viewports from 375 px wide (iPhone SE) to
   1440 px wide without horizontal scrolling.
2. ALL interactive elements SHALL be reachable by keyboard and SHALL have
   visible focus indicators.
3. Color contrast for all text SHALL meet WCAG AA (4.5:1 for normal text,
   3:1 for large text).
4. `prefers-reduced-motion` SHALL suppress all CSS transitions and
   animations.
5. THE app SHALL pass a Lighthouse accessibility audit with a score ≥ 85
   on the main screen.
