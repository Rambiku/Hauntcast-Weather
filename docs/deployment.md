# Deployment runbook (M8)

Django API on **Render**, React/Vite app on **Vercel**, data in the existing **Supabase** project.
The browser talks only to Django. Django talks to Supabase with the **server key**; nothing in
Vercel ever holds that key.

```
Browser --https--> Vercel (static app)  --https, CORS--> Render (Django + Gunicorn) --server key--> Supabase
```

Status of every step is tracked in `.kiro/specs/m8-deploy/tasks.md` and `.kiro/specs/m7-saved-places/tasks.md`.
Steps marked **needs access** cannot be done from the repository.

## 0. First launch checklist (no Web Push yet)

The first deploy ships the dashboard, saved places and the in-app "risk rose" notices. Web Push
(alerts with the app closed) stays off and is activated later (section 7). Nothing in this list
needs VAPID keys, the push tables or GitHub Actions settings.

1. Supabase: apply `migrations/20261204000000_add_recommendation_description_es.sql`, then `seed_recommendations_es.sql` (section 1.1). Do **not** apply the M7 push migration yet (it is harmless, but not needed).
2. Supabase: run `supabase/checks/rls_audit.sql` QUERY 1 (all tables `OK`) and `python supabase/checks/check_data.py` (section 1.2-1.3).
3. Render: create the service from `render.yaml` and fill in only `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `SUPABASE_URL`, `SUPABASE_KEY` (section 2). The Blueprint asks for no push value.
4. Vercel: root `frontend`, `VITE_API_BASE_URL=https://<render-host>` (section 3), deploy, then put the Vercel URL in Render `CORS_ALLOWED_ORIGINS` and redeploy Render.
5. Smoke tests (section 4) plus `curl -s https://<render-host>/api/v1/push/config` -> `{"enabled":false,"public_key":null}`.
6. In a browser on the Vercel URL: save a place, open an alert detail and `/scenes`, reload, open the place from the saved list. The "Alerts when the app is closed" panel must say the feature is not available and must **not** show a permission prompt.
7. GitHub Actions: nothing to configure. The `push-dispatch` workflow is skipped while the repository variable `PUSH_ENABLED` is not `true`.

## 1. Supabase (do this first)

### 1.1 Order of SQL files

| Situation | Order |
|---|---|
| **New project** | `schema.sql` (already contains `description_es` and the M7 push tables) -> `seed_hazards.sql` -> `seed_recommendations.sql` -> `seed_recommendations_es.sql` |
| **Existing project** (English recommendations already loaded; this is the live project) | `migrations/20261204000000_add_recommendation_description_es.sql` -> `seed_recommendations_es.sql` -> later, when Web Push is activated: `migrations/20261205000000_add_push_alerts.sql` (section 7) |

Run them in the Supabase SQL editor (or `supabase db push` for the migration). The migration is
`ADD COLUMN IF NOT EXISTS description_es text` and is safe to repeat. The seeder runs in one
transaction and is idempotent: re-running changes nothing.

`seed_recommendations_es.sql` finds each row by **hazard code + country + phase + exact English
text** and writes only `description_es`; the English text, title and source are never touched.
Read its output:

* `NOTICE translations=300, matched_once=300, unmatched=0, ambiguous=0` is the expected result.
* `WARNING UNMATCHED: ...` a translation matched no row (the English text changed or the row is missing). Nothing is written for it.
* `WARNING AMBIGUOUS (n rows): ...` the key matches more than one row. It is reported and **not** applied; remove the duplicate row and run again.
* The final `SELECT` shows `rows_with_es` / `rows_without_es`.

Until the migration is applied the API keeps working: it serves English and `translations.es`
repeats the English text (`42703 undefined_column` is caught in `RecommendationRepository`).
Apply the migration **before or together with** the deploy; the order does not break anything.

### 1.2 Verify data

```
python supabase/checks/check_data.py          # needs SUPABASE_URL / SUPABASE_KEY (server key), SELECT only
```

Compares the tables with the seeds: counts, duplicates, missing and unexpected rows, Spanish
coverage, and the hazard x country combinations the seed leaves out on purpose (e.g. `huayco` in
US/MX, `tornado` in PE/MX).

Optional cleanup (not applied automatically). The live `weather_categories` also holds 8 legacy
rows with upper-case codes (`HEAVY_RAIN`, `THUNDERSTORM`, `HEATWAVE`, `EXTREME_COLD`,
`STRONG_WIND`, `FLOOD`, `HAIL`, `SNOW`). Nothing references them, and `/api/v1/hazards` already
ignores them. To remove them (irreversible, review first):

```sql
DELETE FROM public.weather_categories wc
WHERE wc.code IN ('HEAVY_RAIN','THUNDERSTORM','HEATWAVE','EXTREME_COLD','STRONG_WIND','FLOOD','HAIL','SNOW')
  AND NOT EXISTS (SELECT 1 FROM public.prevention_recommendations r WHERE r.category_id = wc.id)
  AND NOT EXISTS (SELECT 1 FROM public.weather_alerts a WHERE a.category_id = wc.id);
```

### 1.3 Verify RLS and public access (needs access)

Expected design: every table has RLS **on**, there are **no policies** for `anon`/`authenticated`,
and only Django (server key = `service_role`, bypasses RLS) reads and writes.

1. Dashboard -> SQL Editor: run the queries of `supabase/checks/rls_audit.sql` one at a time.
   QUERY 1 must show `OK: closed to anon and authenticated` for all 10 tables (12 after the M7 migration: `push_subscriptions` and `push_watched_places`); QUERY 2 must be empty.
2. With the **publishable** key (Project Settings -> API Keys):

   ```
   SUPABASE_URL=https://<ref>.supabase.co SUPABASE_PUBLISHABLE_KEY=sb_publishable_... \
   python supabase/checks/verify_public_access.py
   ```

   It refuses a server key. It sends only harmless requests (empty insert, NULL-poisoned update,
   delete that matches nothing), so it cannot change data even on a misconfigured project.
   DELETE can only be proven blocked at the privilege level from outside; QUERY 1 is authoritative.

If a table is not closed: `ALTER TABLE public.<t> ENABLE ROW LEVEL SECURITY;` and drop the
offending policy / `REVOKE INSERT, UPDATE, DELETE ON public.<t> FROM anon, authenticated;`.
Do not add write policies for `anon`: Django does not need them.

## 2. Render (Django)

Use the Blueprint `render.yaml` (New -> Blueprint) or create the Web Service by hand with the same values.

| Setting | Value |
|---|---|
| Runtime / Python | Python **3.14.3** (`.python-version`, `PYTHON_VERSION`) |
| Build command | `pip install -r requirements.txt` |
| Start command | `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT` |
| Health check path | `/healthz` |

Environment variables (set in the dashboard; `render.yaml` marks the secret ones `sync: false`):

| Variable | Production value |
|---|---|
| `DEBUG` | `False` |
| `SECRET_KEY` | long random string (the Blueprint generates it) |
| `ALLOWED_HOSTS` | the Render host, e.g. `hauntcast-api.onrender.com` (`RENDER_EXTERNAL_HOSTNAME` is also trusted automatically) |
| `SUPABASE_URL` | `https://<project-ref>.supabase.co` |
| `SUPABASE_KEY` | the **server** key (`sb_secret_...`). Only here. |
| `CORS_ALLOWED_ORIGINS` | the exact HTTPS origin of Vercel, e.g. `https://hauntcast.vercel.app` (comma-separated for several, no trailing slash) |
| `SECURE_SSL_REDIRECT` | `True` (default on Render because `RENDER=true`) |

Notes

* CORS is exact-match. A Vercel preview URL (`https://hauntcast-git-xyz.vercel.app`) is a different origin: add it explicitly if you want previews to work.
* `python manage.py check --deploy` with this configuration reports two warnings, both intentional on a `*.onrender.com` host: `security.W005` (HSTS include-subdomains) and `security.W021` (HSTS preload). Both disappear with `SECURE_HSTS_INCLUDE_SUBDOMAINS=True` and `SECURE_HSTS_PRELOAD=True`, which only make sense on a custom apex domain you control. HSTS lasts one year by default; set `SECURE_HSTS_SECONDS=3600` for the first deploy if you want an easy way back.
* The Blueprint assumes the **free** plan, which sleeps when idle: the first request after a pause is slow (Open-Meteo, SENAMHI and SMN calls add to it). Change `plan` if that matters for the demo.
* `requirements.txt` also lists test tools (pytest, hypothesis); they are installed on Render too and are harmless.
* Logs (including the Supabase errors that are no longer sent to clients) go to Render's log stream.

## 3. Vercel (React)

| Setting | Value |
|---|---|
| Root Directory | `frontend` |
| Framework preset | Vite |
| Node.js version | `24.x` (also pinned in `frontend/package.json` `engines`) |
| Install command | `npm ci` |
| Build command | `npm run build` |
| Output directory | `dist` |
| Environment variable (Production) | `VITE_API_BASE_URL=https://hauntcast-api.onrender.com` (origin only, no path, no secrets) |

`frontend/vercel.json` repeats the install/build/output settings and adds the SPA fallback
(`/(.*)` -> `/index.html`, files are served first), so reloading `/scenes` or `/alert/:id` works.
The build **fails on Vercel** when `VITE_API_BASE_URL` is missing, is not `https://`, or has a
path, instead of publishing an app that calls its own static host. Local development keeps the
Vite proxy (`/api` -> `http://localhost:8000`) and `USE_MOCK = false`.

Order: deploy Render -> copy its URL into Vercel `VITE_API_BASE_URL` -> deploy Vercel -> copy the
Vercel URL into Render `CORS_ALLOWED_ORIGINS` -> redeploy Render.

## 4. Smoke tests after deploying (needs access)

```
curl -i https://<render-host>/healthz                                   # 200 {"status":"ok"}
curl -s https://<render-host>/api/v1/hazards | jq '.hazards|length'     # 23
curl -s "https://<render-host>/api/v1/recommendations?hazard=lluvia_intensa&country=PE" | jq '.translations.es.before[0]'
curl -s "https://<render-host>/api/v1/risk?lat=-16.409&lon=-71.537" | jq '{overall_level, sources_status}'
curl -si -H "Origin: https://<vercel-host>" https://<render-host>/api/v1/hazards | grep -i access-control-allow-origin
curl -si https://<render-host>/api/v1/locations/test-connection/ | head -1   # 404 (endpoint removed)
```

Try Arequipa (-16.409,-71.537), Miami (25.7617,-80.1918), Ciudad de Mexico (19.4326,-99.1332) and
Madrid (40.4168,-3.7038). In Arequipa `sources_status` lists `senamhi`; when it fails the response
still carries the estimated Open-Meteo alerts and marks `senamhi` as not ok (never a fake calm).
In the browser: open `https://<vercel-host>/?demo=huayco&level=3`, open the alert, reload, go back.

## 5. Local development

`cp .env.example .env` (keeps `DEBUG=True`), `python manage.py runserver`, and in `frontend/`
`npm run dev`. With `DEBUG` unset or `False` the HTTPS redirect stays **off** unless `RENDER=true`
or `SECURE_SSL_REDIRECT=True`, so `http://localhost:8000` keeps working.

## 6. Saved places and in-app alerts (M7, part of the first launch)

**Works without login and without Web Push.** Saved places live in the user's browser
(`localStorage`). The in-app notice ("<place>: the risk level rose from X to Y") needs nothing but
the normal `/api/v1/risk` and works as soon as the frontend is deployed.

* The monitoring and the notices live in the app shell (`frontend/src/context/PlacesProvider.tsx`),
  so they keep working on the dashboard, the alert detail and `/scenes`. Each notice can be closed
  and can open its place from any screen; when the alert is known it also opens the alert detail.
* On the dashboard the answer the screen already loaded is used for the place it shows; on other
  screens that place is checked like any other saved place. One scheduler for the whole app checks
  each saved place at most every 10 minutes, one query at a time, so navigating or coming back to
  the tab never starts overlapping queries or duplicate notices.
* The first valid reading of a place is its reference; only a confirmed rise creates a notice.
  Failed, insufficient (a source down) or simulated (demo) answers never create a notice and never
  change the reference (rule in `docs/api-contract.md`, "Saved places and risk-rise alerts").
* Demo mode (`?demo=...`) stops the monitoring completely.

Without Web Push activated, `GET /api/v1/push/config` answers `{"enabled": false, "public_key": null}`,
the "Alerts when the app is closed" panel says the feature is not available, and the browser is
never asked for notification permission (the button only appears once the server says
`enabled: true`). `POST /api/v1/push/subscriptions` and `POST /api/v1/push/dispatch` answer 503
without touching the database, so the missing push tables are never queried.

## 7. Activate Web Push after the launch

Do the steps in this order: the tables must exist before the keys turn the feature on (keys first
would make subscriptions fail with a generic 503 until the migration is applied).

### 7.1 Supabase: tables and permissions (needs access)

1. SQL editor: run `supabase/migrations/20261205000000_add_push_alerts.sql`. It creates
   `push_subscriptions` and `push_watched_places`, enables RLS, defines **no** policy, revokes
   everything from `anon` and `authenticated` and grants exactly `SELECT, INSERT, UPDATE, DELETE`
   to `service_role` (the role of the server key Django uses). It is safe to run twice.
2. Audit with `supabase/checks/rls_audit.sql`:
   * QUERY 1: 12 tables, all `OK: closed to anon and authenticated` (including the two new ones).
   * QUERY 2: no rows (no policies).
   * QUERY 4: `service_role` has `push_subscriptions_crud = true`, `push_watched_places_crud = true`;
     `anon` and `authenticated` have `any_push_privilege = false`. (Before the migration these
     three columns are empty: that means the tables do not exist yet.)
3. Optional: `python supabase/checks/verify_public_access.py` with the publishable key must report
   the two push tables as blocked.

### 7.2 Render: keys and dispatch token (needs access)

1. Locally: `python manage.py generate_vapid_keys`. Generate the pair **once** and keep it in a
   password manager: a new pair invalidates every existing subscription.
2. Render -> `hauntcast-api` -> Environment, add:
   `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` (secret, backend only), `VAPID_SUBJECT`
   (`mailto:you@example.com` or an `https://` URL) and `PUSH_DISPATCH_TOKEN` (a long random
   string, e.g. `python -c "import secrets; print(secrets.token_urlsafe(32))"`). Optional:
   `PUSH_DISPATCH_BUDGET_SECONDS` (default 20, keep it below Gunicorn's 30 s worker timeout),
   `PUSH_ENDPOINT_HOSTS`. Save -> Render redeploys.
3. Check: `curl -s https://<render-host>/api/v1/push/config` -> `"enabled":true` and a public key;
   `curl -si -X POST https://<render-host>/api/v1/push/dispatch | head -1` -> `401`.
4. Nothing is needed in Vercel: the public key comes from the API, the private key never leaves Render.

### 7.3 GitHub Actions: the scheduler (needs access)

The dispatch must run about every 15 minutes. A free Render web service sleeps and has no
scheduler and Render Cron Jobs are a paid service type, so `.github/workflows/push-dispatch.yml`
calls `POST /api/v1/push/dispatch`.

1. GitHub -> Settings -> Secrets and variables -> Actions:
   secret `PUSH_DISPATCH_TOKEN` (same value as in Render), variable `API_BASE_URL`
   (`https://<render-host>`, no trailing slash) and, last, variable `PUSH_ENABLED=true`.
2. Actions -> push-dispatch -> Run workflow. The log shows the JSON summary
   (`checked`, `notified`, ...). Without `PUSH_ENABLED=true` or `API_BASE_URL` the job is skipped;
   without the token, or while the backend still reports `enabled: false`, it ends with a warning
   instead of calling the dispatch; `401` (token differs) and `503` (keys or tables missing) fail
   the run.
3. GitHub schedules are best effort (they may be delayed several minutes) and are paused after
   60 days without repository activity. Alternatives: a Render Cron Job running
   `python manage.py dispatch_push` (commented block in `render.yaml`) or Supabase `pg_cron` +
   `pg_net`.

To turn Web Push off again: set `PUSH_ENABLED` to anything but `true` (stops the scheduler) and/or
remove the VAPID variables in Render (the app goes back to "not available", existing
subscriptions stay in the table and are used again if the same keys come back).

### 7.4 Verify a notification with the app closed (needs access)

Use a browser that supports Web Push (desktop Chrome, Edge or Firefox; on iPhone/iPad only a web
app added to the Home Screen, iOS 16.4+).

1. Open the Vercel URL, save a place, press **Turn on alerts on this device** and accept the prompt.
   The panel says alerts are on; `push_subscriptions` and `push_watched_places` get one row each.
2. Close every tab of the app (the browser itself can stay open).
3. To force a rise without waiting for a real one, in the SQL editor lower the stored level of that
   place, for example `UPDATE push_watched_places SET last_level = 0 WHERE place_key = '<id>';`
   (only valid when the place's real level is above 0).
4. Run the workflow by hand: `notified: 1` and a system notification "Risk rose in <place>" appears.
   Clicking it opens the app on that place.
5. Run it again: `notified: 0` (no duplicate).
6. Open the app, press **Turn off alerts**: the row disappears from `push_subscriptions` and the
   next run reports `checked: 0` for that device.

### 7.5 What the user sees

| Situation | Result |
|---|---|
| Saved place, app open (any screen) | Checked on opening, every 10 minutes and when the tab becomes visible. A confirmed rise shows one notice (place, previous and new level, open the place, open the detail, close). |
| Web Push not activated | Panel: "not available right now". No permission prompt, no button. |
| User presses "Turn on alerts on this device" | The browser asks for permission **only then**. Granted -> the device is registered with its saved places. |
| User denies the permission (or it was blocked before) | The panel says notifications are blocked and how to allow them; no push is sent; in-app notices keep working. |
| Browser without service worker / Push API / Notification API (many in-app browsers, iOS Safari outside an installed web app) | The panel says this browser cannot receive alerts with the app closed; in-app notices keep working. |
| User turns alerts off | The device is deleted on the server and unsubscribed in the browser. Clearing site data also ends it: the push service answers `410` on the next push and the server deletes the subscription. |
| Source down at dispatch time | A degraded answer never creates a rise and never lowers the stored level (same rule as the browser). |

Limits: at most one push per rise (the rise is claimed before sending and rolled back if the push
service is temporarily unreachable); a push arrives up to one scheduler interval plus the provider
caches (10-15 minutes) after the change; a user who clears the browser data loses the manage token
and must turn alerts on again.