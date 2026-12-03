# Design — M5 · Simple Frontend

## Summary

M5 builds the entire Phase 1 UI on top of the backend that M0–M4 deliver.
No Halloween styling. The two non-negotiable constraints are:
(1) `<RiskBadge>` and `<HazardScene>` are the only Phase 2 swap points —
everything else stays in M6; (2) the app must work without an account.

---

## Tech stack decisions

Versions are the ones installed by `npm install` on 2026-12-02 (see
`frontend/package.json`); they came from the current Vite template.

| Concern | Choice | Reason |
|---|---|---|
| Framework | Vite 8 + React 19 + TypeScript 7 | Already specified in steering; versions come from the current Vite `react-ts` template |
| Routing | `react-router-dom` 7 | Standard. v7 still exports `BrowserRouter`, `Routes`, `Route`, `Link`, `useParams` and `useLocation` from `react-router-dom`, which are the only APIs used, so there is no code difference from v6 |
| Styling | Plain CSS modules | No build step, no dependency; easy to override in M6 |
| State | React `useState` + `useContext` | No complexity needed yet; Redux would be YAGNI |
| i18n | Manual `useTranslation` hook + JSON dictionaries | Avoids `i18next` dependency; two languages only |
| HTTP | Native `fetch` via typed wrapper | No `axios`; Vite proxy handles CORS |
| Testing | Vitest 5 + React Testing Library 16 + jsdom | Same runner as Vite; zero config |
| Runtime | Node ≥ 22.12 | The strictest `engines` among the dev tools is Vitest 5 (`^22.12 \|\| ^24 \|\| >=26`) |

TypeScript is configured with `erasableSyntaxOnly` and `verbatimModuleSyntax`
(template defaults): no parameter properties or enums, and type-only imports
must use `import type`.

---

## File structure

```
frontend/
├── index.html
├── package.json
├── tsconfig.json
├── vite.config.ts                  API proxy to localhost:8000
└── src/
    ├── main.tsx                    ReactDOM.createRoot + BrowserRouter
    ├── App.tsx                     Routes definition
    ├── types/
    │   └── api.ts                  All API response interfaces
    ├── api/
    │   └── client.ts               fetchRisk(), searchCities(), fetchRecommendations(),
    │                               ApiError, USE_MOCK, URL building (no separate endpoints file)
    ├── lib/
    │   ├── levels.ts               LEVEL_META: Skull Scale colors and names (single source)
    │   ├── alerts.ts               pickTopAlert()
    │   ├── country.ts              countryName(): ISO code -> readable name via Intl.DisplayNames
    │   ├── geo.ts                  haversineKm()
    │   ├── time.ts                 formatRelative(), formatDateTime()
    │   └── riskStore.ts            Last risk response in sessionStorage (detail survives reload)
    ├── mocks/
    │   ├── risk.json               Follows /api/v1/risk contract
    │   └── hazards.json            Follows /api/v1/hazards contract
    ├── hooks/
    │   ├── useLocation.ts          watchPosition wrapper + 1km/10min guard
    │   ├── useRisk.ts              Fetches /api/v1/risk, polls on move/timer
    │   └── useTranslation.ts       Returns t(key) for current language
    ├── context/
    │   ├── language.ts             Lang type + LanguageContext object
    │   └── LanguageContext.tsx     LanguageProvider: state + localStorage persistence
    ├── components/
    │   ├── RiskBadge.tsx           Props: level (0-4). Derives everything else.
    │   ├── HazardScene.tsx         Props: hazard, level. Phase 1: emoji only.
    │   ├── AlertCard.tsx           Props: alert (HazardAlert). Tap → detail.
    │   ├── SourceWarning.tsx       Props: sources (SourceStatus[]). Banner.
    │   ├── CitySearch.tsx          Props: onSelect(location). Open-Meteo search.
    │   ├── LoadingSpinner.tsx
    │   └── ErrorState.tsx          Props: message, onRetry.
    ├── screens/
    │   ├── MainScreen.tsx          / — main risk view
    │   └── AlertDetailScreen.tsx   /alert/:id
    │                               Styles live next to each component as `*.module.css`;
    │                               global rules (focus ring, reduced motion) are in `index.css`.
    └── i18n/
        ├── en.json
        └── es.json
```

---

## Routing

```
/                   MainScreen
/alert/:id          AlertDetailScreen
```

`react-router-dom` `BrowserRouter` at the root. The alert `:id` matches
`HazardAlert.id` from the risk response; the detail screen reads it from
`useParams()` and finds the alert in `location.state` (set by the card click).
After a page reload the router state is gone, so the screen falls back to the
last risk response kept in `sessionStorage` (`lib/riskStore.ts`); if the alert is
not there either, it shows "alert no longer available" with a back link.
Recommendations are taken from that stored risk response when it already
contains them for the alert's hazard; `/api/v1/recommendations` is only called
when they are missing.

---

## Data flow

```
navigator.geolocation.watchPosition
    └─► useLocation (debounce: 1km or 10min)
            └─► useRisk(lat, lon)
                    └─► api/client.fetchRisk(lat, lon)   (or mock)
                            └─► /api/v1/risk
                    └─► RiskResponse state
                            └─► MainScreen renders
                                    ├─► RiskBadge (overall_level)
                                    ├─► AlertCard[] (alerts)
                                    ├─► SourceWarning (sources_status)
                                    └─► CalmState (level 0)
```

---

## Component specifications

### `<RiskBadge level>`

```tsx
// Props
interface RiskBadgeProps {
  level: 0 | 1 | 2 | 3 | 4;
}

// Internal lookup (never accept these as props). It lives in src/lib/levels.ts
// so AlertCard can show a level pill without depending on RiskBadge internals.
// Colors were darkened/lightened from the first draft so every text/background
// pair meets WCAG AA (yellow uses dark text).
const LEVEL_META = {
  0: { color: '#6d28d9', textColor: '#ffffff', en: 'Calm',     es: 'Calma'      },
  1: { color: '#15803d', textColor: '#ffffff', en: 'Watchful', es: 'Atento'     },
  2: { color: '#facc15', textColor: '#1f2937', en: 'Caution',  es: 'Precaución' },
  3: { color: '#c2410c', textColor: '#ffffff', en: 'Danger',   es: 'Peligro'    },
  4: { color: '#b91c1c', textColor: '#ffffff', en: 'Extreme',  es: 'Extremo'    },
};
```

Renders: a colored circle or badge with the number, the English label
(large), and the Spanish label (small). `aria-label="Risk level 3: Danger"`.

### `<HazardScene hazard level>`

```tsx
// Props
interface HazardSceneProps {
  hazard: string;
  level: 0 | 1 | 2 | 3 | 4;
}

// Phase 1 emoji map
const HAZARD_EMOJI: Record<string, string> = {
  lluvia_intensa: '🌧️',  huayco: '🏔️',      inundacion: '🌊',
  tormenta_electrica: '⛈️', granizo: '🧊', deslizamiento: '⛰️',
  helada: '🥶',           ola_calor: '🌡️',  radiacion_uv: '☀️',
  nevada: '❄️',           friaje: '🌬️',     viento_fuerte: '💨',
  ciclon_tropical: '🌀',  tornado: '🌪️',   oleaje: '🌊',
  tsunami: '🌊',          sismo: '🫨',       incendio_forestal: '🔥',
  volcan: '🌋',           niebla: '🌫️',     polvo: '🌵',
  calidad_aire: '😷',     sequia: '🏜️',
};
// Unknown slug → '⚠️'
```

Phase 1 renders only the emoji inside a `<figure>` with an `<figcaption>`
for screen readers. The `prefers-reduced-motion` media query CSS class is
attached to the wrapper even though Phase 1 has no animation.

### `<AlertCard alert>`

Shows hazard name, `<RiskBadge level>` (compact variant), kind badge,
source name, relative time (e.g. "2 hours ago"). Clicking navigates to
`/alert/:id` passing the alert object via `location.state`.

### `<SourceWarning sources>`

Renders a dismissible yellow banner for each source with `ok: false`.
"⚠ senamhi data unavailable. Risk may be underestimated."

---

## `useLocation` hook

```ts
// Returns the current coords and permission state.
// Calls watchPosition; re-emits only when moved > 1 km or 10 min elapsed.

const DISTANCE_THRESHOLD_KM = 1.0;
const TIME_THRESHOLD_MS = 10 * 60 * 1000;

function useLocation(): {
  coords: { lat: number; lon: number } | null;
  permissionDenied: boolean;
  loading: boolean;
}
```

Distance check uses the Haversine formula (copy from `gdacs.py` logic,
~5 lines of JS).

---

## `useRisk` hook

```ts
// Calls fetchRisk whenever coords change (from useLocation).
// Also re-fetches on window focus after > 10 min.
// Exposes: data, loading, error, lastFetched.
function useRisk(coords: { lat: number; lon: number } | null): {
  data: RiskResponse | null;
  loading: boolean;
  error: string | null;
  lastFetched: Date | null;
}
```

Level-rise detection: compares previous `overall_level` to new one; if
the new value is higher, sets a `levelRose` boolean that `MainScreen`
uses to show the in-app banner.

---

## Mock → real API transition (Milestone B)

`src/api/client.ts` exports `USE_MOCK = false`. Before Milestone B, Luciana
sets it to `true` in her local branch. Gabriel flips it to `false` when
connecting the real API, in a single commit on the Milestone B PR.

The mock files remain in the repo permanently — they are used in Vitest
tests even after the real API is connected.

---

## i18n strategy

Two JSON files (`en.json`, `es.json`) with flat key-value pairs. The hook:

```ts
function useTranslation() {
  const { lang } = useContext(LanguageContext);
  const dict = lang === 'es' ? es : en;
  return { t: (key: string) => dict[key] ?? key };
}
```

Alert content fields (`title`, `description`, `official_recommendation`)
are **never translated** — they are displayed verbatim per the API
contract language exception.

---

## Vite proxy config

```ts
// vite.config.ts
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
});
```

---

## Phase 2 preparation checklist

These constraints must be met before M5 is considered done:

- [x] `<RiskBadge>` accepts only `level` prop — no color or label props.
- [x] `<HazardScene>` accepts only `hazard` and `level` props.
- [x] `prefers-reduced-motion` CSS class exists on `<HazardScene>` wrapper.
- [x] No hard-coded risk colors in components — all colors come from the
  `LEVEL_META` lookup in `src/lib/levels.ts` (`RiskBadge` forwards them to CSS
  variables).
- [x] Animation folder `src/animations/<slug>/` path is documented in a
  `README.md` comment inside `HazardScene.tsx`.

---

## Testing strategy

| Test | File | What it checks |
|---|---|---|
| `<RiskBadge>` renders correct color and label | `RiskBadge.test.tsx` | All 5 levels |
| `<HazardScene>` renders emoji for known slug | `HazardScene.test.tsx` | 3 slugs + unknown |
| `<AlertCard>` navigates on click | `AlertCard.test.tsx` | Router mock |
| `useLocation` debounces correctly | `useLocation.test.ts` | 1km/10min guards |
| `fetchRisk` throws `ApiError` on 503 | `client.test.ts` | Error path |
| `MainScreen` shows error state on API failure | `MainScreen.test.tsx` | Error + retry |
| `MainScreen` shows "What to do now" before badge | `MainScreen.test.tsx` | Level ≥ 3 order |
| Language toggle changes all labels | `App.test.tsx` | EN/ES |

> **M5b update.** See .kiro/specs/m5b-weather-home/design.md: the home screen is weather-first (location bar, current weather, featured alert with a recommendation stepper), "Update location" uses getCurrentPosition with maximumAge 0, and the Rambiku theme with a pausable scrolling background replaces the neutral Phase 1 look.
