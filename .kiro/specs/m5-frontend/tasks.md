# Tasks — M5 · Simple Frontend

Checkbox policy: an item is `[x]` only when the code exists **and** a test, a
build or a recorded check backs it. Items that still need a human or a tool
we did not run stay `[ ]` with a note on how to verify them.

Verification evidence (2026-12-02):

- `npm test` → 104 tests pass (10 files, Vitest 5 + jsdom).
- `npm run build` → `tsc -b` and `vite build` succeed.
- `npm run lint` → 0 errors, 1 warning (`react/set-state-in-effect` for the
  fetch-on-coordinate-change effect in `useRisk`; this is the intended pattern).
- `python manage.py check` → no issues.
- Lighthouse 13.7.0 (Chrome headless, accessibility category) on the production
  build served by `vite preview`: score 100 in every audited state. See Task 14.
- Real backend (Django + live providers) rendered through the Vite proxy in
  headless Chrome for Arequipa, Lima, Miami and Mexico City. See Task 12.

## Task summary

| # | Task | Owner | Status |
|---|------|-------|--------|
| 1 | Vite + React scaffold and proxy | Luciana | Done |
| 2 | TypeScript types and API client | Luciana | Done |
| 3 | Mock data files | Luciana | Done |
| 4 | `useLocation` hook | Luciana | Done |
| 5 | `<RiskBadge>` component | Luciana | Done |
| 6 | `<HazardScene>` component | Luciana | Done |
| 7 | `<AlertCard>` and routing | Luciana | Done |
| 8 | Main screen (mocks) | Luciana | Done |
| 9 | Language context and i18n | Luciana | Done |
| 10 | Alert detail screen | Gabriel | Done |
| 11 | Error and empty states | Gabriel | Done |
| 12 | Connect real API (Milestone B) | Gabriel | Done |
| 13 | Level-rise in-app banner | Gabriel | Done |
| 14 | Responsiveness and accessibility | both | One item pending |
| 15 | Frontend tests (Vitest + RTL) | both | Done |

---

## Task 1 · Vite + React scaffold and proxy

- [x] `frontend/` exists with the Vite + React + TypeScript template.
- [x] `npm run dev` starts at `http://localhost:5173`: the server answered
  HTTP 200 and transformed `src/main.tsx` without errors.
- [x] `vite.config.ts` proxies `/api/` to `http://localhost:8000` (exercised:
  requests to `vite preview` on :4173 reached the backend on :8000, which
  inherits the same proxy setting).
- [x] `react-router-dom` is listed in `package.json` dependencies.
- [x] `frontend/.gitignore` excludes `node_modules/` and `dist/`.

## Task 2 · TypeScript types and API client

- [x] `src/types/api.ts` exports `RiskResponse`, `HazardAlert`, `Recommendation`,
  `EmergencyNumber`, `SourceStatus`, `HazardItem`, `LocationResult` (plus
  `Location`, `Level`, `RecommendationResponse`, `HazardsResponse`,
  `SearchResponse`).
- [x] `src/api/client.ts` exports `fetchRisk`, `searchCities`,
  `fetchRecommendations` and `USE_MOCK`.
- [x] `ApiError` has `status` and `message` (status `0` = server unreachable);
  covered by `client.test.ts`.
- [x] Types match `docs/api-contract.md` and the shape `RiskView` actually
  returns (checked against `apps/alerts/views.py`).

## Task 3 · Mock data files

- [x] `src/mocks/risk.json` exists and is consumed as `RiskResponse` by
  `fetchRisk` (compiled by `tsc -b`).
- [x] The mock has 2 alerts: one `official` (SENAMHI) and one `estimated`.
- [x] The mock has one `sources_status` entry with `ok: false` (`usgs`).
- [x] `src/mocks/hazards.json` has all 23 unique slugs (11 MVP).
- [x] TypeScript compiles with both files imported.

## Task 4 · `useLocation` hook

- [x] Wraps `watchPosition` and returns `{ coords, permissionDenied, loading }`
  (plus `selectManual`, `useGps`, `isManual`).
- [x] Re-emits only when moved > 1 km or 10 min elapsed (`shouldEmit` tests).
- [x] `permissionDenied: true` when permission is denied or geolocation is
  unsupported.
- [x] Clears the watcher on unmount.

## Task 5 · `<RiskBadge>` component

- [x] Exported from `src/components/RiskBadge.tsx`.
- [x] Accepts only `level: 0 | 1 | 2 | 3 | 4`.
- [x] Derives color, English and Spanish labels from the shared lookup.
- [x] Shows both language labels at once (Requirement 5.3).
- [x] `aria-label="Risk level N: <EN label>"`.
- [x] No hard-coded colors in the component: they come from `LEVEL_META` in
  `src/lib/levels.ts` and reach the CSS as custom properties.

## Task 6 · `<HazardScene>` component

- [x] Exported from `src/components/HazardScene.tsx`.
- [x] Accepts `hazard: string` and `level`.
- [x] Phase 1: renders the emoji for each of the 23 slugs (test iterates the
  catalog).
- [x] Unknown slug falls back to ⚠️ without throwing.
- [x] Wrapper carries the `motionSafe` class with a
  `prefers-reduced-motion` guard in its CSS module.
- [x] `<figcaption>` names the hazard. (In `AlertCard` and the detail header it
  is hidden with CSS because an adjacent heading already names the hazard.)

## Task 7 · `<AlertCard>` and routing

- [x] Shows hazard name, level pill (number + name, not color alone), kind
  badge, source and relative time.
- [x] Navigates to `/alert/:id` (id URL-encoded) passing the alert and country
  in router state; reachable by keyboard (it is a link).
- [x] `src/App.tsx` defines `/` and `/alert/:id`.

## Task 8 · Main screen (mocks)

- [x] Renders with mock data when `USE_MOCK = true`. Verified on 2026-12-03: with the
  switch temporarily set to `true`, `fetchRisk` returned `src/mocks/risk.json`
  (Arequipa, level 3) for two distant coordinate pairs without calling `fetch`;
  the same mock rendered in headless Chrome shows "Arequipa, Peru" level 3.
  The switch was restored to `false` (`git diff` is clean). It stays a
  compile-time constant, so no permanent test covers it.
- [x] Layout order: location → badge → "What to do now" (level ≥ 3) → alert
  cards → source warnings → calm state (test checks DOM order).
- [x] "What to do now" comes before the alert list and any decoration.
- [x] `<CitySearch>` is shown when `permissionDenied`.
- [x] `<SourceWarning>` is shown when any source has `ok: false`.
- [x] Loading spinner while the first fetch is in progress.
- [x] Calm state uses neutral wording ("No active alerts" / "Sin alertas
  activas") and is never shown when any source failed.

## Task 9 · Language context and i18n

- [x] `LanguageProvider` provides `lang`/`setLang` (`context/language.ts` holds
  the context object).
- [x] `useTranslation` returns `t(key, vars)` with English fallback.
- [x] `en.json` and `es.json` cover all UI strings, including the 23 hazard
  names.
- [x] Toggle visible on every screen; its accessible name is its visible text
  and it carries a `lang` attribute.
- [x] Default is English; choice persists in `localStorage` and sets
  `<html lang>`.
- [x] Country names are shown in the selected language via
  `Intl.DisplayNames`, with the ISO code as fallback.

## Task 10 · Alert detail screen

- [x] Reads the alert from router state, or from the last risk response in
  `sessionStorage` after a reload.
- [x] Shows hazard, level, description (verbatim source text), area, source,
  timestamps and source link.
- [x] Recommendations: uses those already in the risk response; otherwise calls
  `/api/v1/recommendations`. Before / During / After with source attribution.
- [x] Official advice is shown before the recommendations.
- [x] 404 shows "No recommendations available…"; other errors show the error.
- [x] Back link to the main screen.

## Task 11 · Error and empty states

- [x] API failure shows `ErrorState` with status/message and a Retry button.
- [x] A failed request never shows a level (no fake calm).
- [x] Source-unavailable banner is persistent and non-blocking.
- [x] No geolocation and no city selected → city search with an explanation.

## Task 12 · Connect real API (Milestone B)

- [x] `USE_MOCK` is `false` (a test fails if it is committed as `true`).
- [x] `fetchRisk` and `searchCities` call the real endpoints.
- [x] Real data renders without errors for the four spec cities (headless
  Chrome → Vite proxy → Django → live providers, 2026-12-02):

  | City | Level | Result |
  |---|---|---|
  | Arequipa | 2 | "Arequipa, Peru", 2 alerts (official + estimated) |
  | Lima | 2 | "Lima, Peru", 2 alerts |
  | Miami | 0 | "Miami, United States", calm state (all sources ok) |
  | Mexico City | 1 | "Ciudad de México, Mexico", 1 estimated alert |

  Levels change with the weather; this is a point-in-time record.
- [x] `VITE_API_BASE_URL` is documented in `frontend/.env.example` and
  `frontend/README.md`.

## Task 13 · Level-rise in-app banner

- [x] `useRisk` detects a higher `overall_level` for the same area (and ignores
  drops, equal levels and far-away city changes).
- [x] A dismissible banner ("Risk level has risen to N") appears on the main
  screen.

## Task 14 · Responsiveness and accessibility

Method: headless Chrome (Puppeteer) against the production build, with a
scripted API for the level-3, calm and error states and the real backend for
Task 12. Lighthouse 13.7.0, accessibility category only.

- [x] Main screen and alert detail at 375 px and 1440 px: no horizontal
  scrolling (`scrollWidth == clientWidth`), in English and Spanish, plus the
  calm, error, city-search and search-results states. Screenshots reviewed.
- [x] Keyboard: every Tab stop on those screens shows a visible focus
  indicator (`:focus-visible` with a ≥ 2 px outline) and every focusable element
  is at least 24 × 24 px.
- [x] `prefers-reduced-motion` suppresses all CSS transitions and animations.
  Verified on 2026-12-03 in headless Chrome (Puppeteer) against the production build,
  with the preference emulated and the API scripted. With `reduce`: 0 running
  animations and 0 non-zero transitions on the loading screen (spinner) and on
  the main screen (375 px). Without it (control): the loading spinner and the 2
  background tracks are running. The headless run does not replace a check in
  a real browser.
- [x] Lighthouse accessibility ≥ 85 on the main screen: **100** in navigation
  mode (mobile and desktop) and in snapshot mode for the main (EN/ES), detail
  (EN/ES), calm, error, city-search and search-results states. Caveats: the
  runs used the local production build with a scripted API (not a deployed
  site), and Lighthouse checks only what it can detect automatically.
- [ ] Manual checks Lighthouse cannot do. **Pending:** test on a real phone, and
  with a screen reader (NVDA or VoiceOver) walk through the main screen and one
  alert: the level must be announced as number + name, and the "What to do now"
  block must be read before the alert list.

## Task 15 · Frontend tests (Vitest + RTL)

- [x] `npm test` passes with zero failures (104 tests).
- [x] Covered: `<RiskBadge>` (all 5 levels), `<HazardScene>` (known, unknown and
  all 23 slugs), `<AlertCard>` (click navigation, keyboard), `fetchRisk` error
  paths, `MainScreen` (error state, level-3 order, calm rules, city search,
  rise banner), detail screen, `useLocation`, `useRisk`, `countryName`, and the
  language toggle.

---

## Definition of Done for M5

1. [x] `npm run dev` starts with no errors and the app loads in a browser.
2. [x] The main screen shows real data for Arequipa (PE), Miami (US) and
   Mexico City (MX) (Task 12).
3. [x] `<RiskBadge>` and `<HazardScene>` have the Phase-2-ready prop contracts.
4. [x] The language toggle works for all UI chrome.
5. [x] Error states and source-unavailable warnings are visible.
6. [x] Usable at 375 px (verified in an emulated viewport; real-device check
   pending, see Task 14).
7. [x] `npm test` passes.
8. [x] `python manage.py check` passes.

Open item before closing M5: the manual check in Task 14 (real phone and screen
reader). It needs a person; it cannot be run from a script.
