# Hauntcast Weather — frontend

Vite + React + TypeScript app for the Phase 1 UI (module M5). It only talks to
the project's own Django API under `/api/v1/`; it never calls weather providers
or Supabase directly.

Commands below are for **PowerShell on Windows**. The project folder name has a
space, so always quote paths.

## Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Node.js | 22.12 or newer (developed on 24.14) | The strictest requirement comes from Vitest 5 (`^22.12 \|\| ^24 \|\| >=26`) |
| npm | 10 or newer (developed on 11.9) | Ships with Node |
| Python | 3.12 or newer (the project's `.venv` uses 3.14.3) | Needed for the backend; Django 6.1 requires a recent Python |

Check what you have:

```powershell
node --version
npm --version
& "C:\Huntercast Weather\.venv\Scripts\python.exe" --version
```

## 1. Start the backend (http://localhost:8000)

From the repository root:

```powershell
Set-Location "C:\Huntercast Weather"
.\.venv\Scripts\Activate.ps1
python manage.py runserver 8000
```

If PowerShell refuses to run `Activate.ps1` (execution policy), either allow it
for this session only:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

or skip activation and call the virtual environment's Python directly:

```powershell
& ".\.venv\Scripts\python.exe" manage.py runserver 8000
```

If the `.venv` folder does not exist yet:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Quick check that the API answers (any coordinates work):

```powershell
Invoke-RestMethod "http://localhost:8000/api/v1/risk?lat=-16.409&lon=-71.537" | Select-Object overall_level, updated_at
```

### Backend `.env` for real data

The backend reads its settings from a `.env` file in the repository root
(never committed). Create it from the template and fill in your own values:

```powershell
Copy-Item "C:\Huntercast Weather\.env.example" "C:\Huntercast Weather\.env"
```

| Variable | What it is for | Needed for the UI? |
|---|---|---|
| `SECRET_KEY` | Django secret key. Any long random string for local development | Yes |
| `SUPABASE_URL` | URL of the project's Supabase instance | For recommendations and emergency numbers |
| `SUPABASE_KEY` | Server-side (`service_role`) key. Backend only: it must never be placed in the frontend | For recommendations and emergency numbers |
| `DEBUG` | Set to `True` for local development (the default is `False`) | Optional |
| `ALLOWED_HOSTS` | Comma-separated hosts. Empty defaults to `localhost,127.0.0.1`, which is enough for the Vite proxy | Optional |

Without `SUPABASE_URL` / `SUPABASE_KEY` the server still starts and
`/api/v1/risk` still returns alerts from the weather providers, but the
response reports `recommendations` and `emergency_numbers` as unavailable in
`sources_status`, so the UI shows its "data may be incomplete" banner and the
"What to do now" block has no recommendations. `/api/v1/hazards` and
`/api/v1/recommendations` answer `503`.

The weather providers need internet access and need no API keys.

## 2. Start the frontend (http://localhost:5173)

In a second terminal:

```powershell
Set-Location "C:\Huntercast Weather\frontend"
npm install
npm run dev
```

Open <http://localhost:5173>. The browser asks for location permission
(`localhost` counts as a secure context). If you refuse, the app offers a city
search instead.

### How the `/api/` proxy works

In development the app calls relative URLs such as `/api/v1/risk`. The Vite dev
server (`vite.config.ts`) forwards every request starting with `/api` to
`http://localhost:8000`, so the browser only ever talks to port 5173 and **no
CORS setup is needed**. The backend must be running, otherwise requests fail
and the app shows its error state with a **Retry** button.

Production builds do not use the proxy. Set the backend origin when building:

```powershell
$env:VITE_API_BASE_URL = "https://your-backend.example.com"
npm run build
```

The backend's `CORS_ALLOWED_ORIGINS` environment variable (read in `config/settings.py`)
must then include the frontend's exact origin. `frontend/.env.example` documents
`VITE_API_BASE_URL`. On Vercel the build **fails** if it is missing, is not `https://`
or has a path. Vercel settings (root `frontend`, Node 24.x, `npm ci`, `npm run build`,
`dist`, SPA fallback) live in `frontend/vercel.json`; the full runbook is
[`docs/deployment.md`](../docs/deployment.md).

## Saved places and risk-rise alerts (M7)

The save button is in the location bar; the list of saved places appears under the dashboard. They are kept in `localStorage` (key `hauntcast.places`) and need no account. The app checks the saved places while it is open, on every screen (the monitoring and the notices live in `src/context/PlacesProvider.tsx`, mounted above the routes in `main.tsx`), and shows a notice when the level rises. `public/sw.js` is the service worker that shows Web Push notifications with the app closed; the permission prompt appears only after the user presses *Turn on alerts on this device*. The button only appears when `/api/v1/push/config` says `enabled: true`, so before Web Push is activated the browser is never asked for permission. Rules, API and deployment: `docs/api-contract.md` and `docs/deployment.md` (sections 6 and 7).

## Scripts

| Command | What it does |
|---|---|
| `npm run dev` | Dev server with HMR at `http://localhost:5173` |
| `npm run build` | Type-check (`tsc -b`) and production build into `dist/` |
| `npm run preview` | Serve the production build locally |
| `npm test` | Run the Vitest suite once (no backend needed) |
| `npm run lint` | Run oxlint |

## Trying the UI with mock data (`USE_MOCK`)

To work on the UI without the risk engine, open `src/api/client.ts` and change:

```ts
export const USE_MOCK = true
```

With `USE_MOCK = true`:

- `fetchRisk()` returns `src/mocks/risk.json` (Arequipa, level 3, one failed
  source) for **any** coordinates, without calling `/api/v1/risk`.
- **Still needs the backend:**
  - `searchCities()` always calls `/api/v1/locations/search`. If you deny
    location permission, the city search will fail without the backend.
  - `fetchRecommendations()` calls `/api/v1/recommendations` only when the last
    risk response has no recommendations for that hazard. The bundled mock
    includes them for its two hazards (`huayco`, `lluvia_intensa`), so the
    detail screen works offline; if you add alerts for other hazards to the
    mock, include their `recommendations` too or that call will go to the
    backend.
- The browser still needs location permission (or a city selection) before any
  risk is requested.

### Going back to the real API

1. Set `export const USE_MOCK = false` in `src/api/client.ts`.
2. Make sure the backend is running (section 1).
3. Reload the page. If an old mock response lingers in the alert detail screen,
   clear it with the browser's *Application → Session storage* or open the app
   in a new tab.

Never commit `USE_MOCK = true`: `src/api/client.test.ts` asserts it is `false`,
so `npm test` fails if it is left on.

## Project layout

See `.kiro/specs/m5-frontend/design.md` for the file structure and the Phase 2
rules. The two components Phase 2 will replace are `RiskBadge` and
`HazardScene`; their props (`level`, and `hazard` + `level`) must not change.
