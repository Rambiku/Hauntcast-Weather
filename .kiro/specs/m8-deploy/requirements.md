# M8 · Deployment adjustments · Requirements

Scope: deploy Hauntcast Weather with Django on Render, React/Vite on Vercel and the existing
Supabase project, plus Spanish recommendations and honest labeling of simulated (demo) alerts.

## R1 Backend on Render
1. `gunicorn` is a pinned dependency; start command `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT`; build `pip install -r requirements.txt`; Python 3.14.3.
2. `CORS_ALLOWED_ORIGINS` is read from the environment (comma-separated exact origins); default `http://localhost:5173`.
3. `.env.example` documents `DEBUG`, `SECRET_KEY`, `ALLOWED_HOSTS`, `SUPABASE_URL`, `SUPABASE_KEY`, `CORS_ALLOWED_ORIGINS` with production values and no real credentials.
4. `GET /healthz` returns 200 without touching Supabase or providers.
5. The public diagnostic endpoint that returned table rows and exception text is removed; 503 bodies and `sources_status[].error` never contain exception text.
6. `check --deploy` is run with production-like settings and its remaining warnings are recorded.

## R2 Frontend on Vercel
1. Root `frontend`, Node 24.x, `npm ci`, `npm run build`, output `dist`.
2. `VITE_API_BASE_URL` is the Render HTTPS origin; local Vite proxy and `USE_MOCK = false` stay; no server key in the frontend.
3. SPA fallback to `/index.html` so `/scenes` and `/alert/:id` survive a reload.

## R3 Spanish recommendations
1. Migration adds nullable `prevention_recommendations.description_es`; translations live in a versioned, idempotent seeder; order documented for a new and for an existing database.
2. The seeder matches by hazard + country + phase + English text, keeps the English text and source, and reports unmatched and ambiguous rows.
3. `/api/v1/recommendations` and `/api/v1/risk` return `before/during/after/source` unchanged plus `translations.es` with the same order and length; a missing translation repeats the English action.
4. "What to do now", the carousel, the detail and the shown recommendations follow the active language immediately, also from cached data. `official_recommendation` is not translated.

## R4 Simulated alerts
1. `source === "demo"` is labeled "Simulated"/"Simulada" on the main card, secondary cards and the detail; the detail never says a national weather service issued it.
2. `demo`, `level` and `also` survive opening the detail and going back; the label survives when they are missing if the loaded alert is a simulation. Real alerts keep Official/Estimated.

## R5 Supabase verification
1. Catalog (23 slugs), countries (PE, US, MX), recommendations by hazard/country/phase and Spanish coverage, emergency numbers: counts, duplicates, missing vs omitted by design.
2. RLS, policies and privileges for `anon`, `authenticated` and the Django role are audited; public-key writes are tested without risk of writing.
3. The public flow works through Django: catalog, recommendations, emergency numbers and the `locations` write.