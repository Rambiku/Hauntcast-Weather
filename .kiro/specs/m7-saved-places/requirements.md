# M7 · Saved places and risk-rise alerts · Requirements

The public flow stays **without an account**. Login (Supabase Auth) is NOT implemented: no concrete need requires it. Favorites live in the browser; Web Push is per device.

## R1 Test isolation (prerequisite)
1. The full backend suite gives the same result in any order. The M0 import test must not leave a second copy of `core.supabase_client` behind (two `SupabaseNotConfiguredError` classes made the public 503 fail in a full run).
2. The public answer for missing Supabase credentials stays HTTP 503.

## R2 Saved places (browser)
1. The user saves and removes a city from the existing flow (the location bar of the current place, which can come from the city search or from the device position).
2. The list of saved places is shown and each one can be opened or removed. No duplicates (same stable id).
3. Each place keeps: stable id, name, region, country code, coordinates, save time. It survives a reload (localStorage). Maximum 10.
4. Saved places are personal and local. They are different from the table `locations`, which is the backend's cache of resolved places and is shared by everybody.
5. Coordinates are rounded (3 decimals, about 100 m) before they are stored, and the id uses 2 decimals.

## R3 Notice when the risk level rises
1. The existing risk engine and `/api/v1/risk` are reused. The last VALID level per place is the reference; the first valid reading sets it.
2. One notice per confirmed rise. Equal levels, drops, repeated readings, request errors and degraded (insufficient) readings never create a notice, never erase the reference and never create a false rise. The rule is the same in the browser and in the backend and is tested with one shared file of cases (`tests/fixtures/place_level_cases.json`).
3. The in-app notice shows the place, the previous and the new level and opens the detail. Demo (simulated) data never creates a notice and never sets a reference.
4. While the app is open every saved place is checked on opening, every 10 minutes and when the tab becomes visible again.

## R4 Notices with the app closed (Web Push)
1. Per-device subscription, no account. The browser asks for permission only after an explicit click. The user can turn it off, which removes the subscription from the server.
2. A backend dispatch job (management command and a token-protected endpoint called by a scheduler) checks the watched places with the same engine and rule, and sends one push per confirmed rise. Retries and double runs never duplicate a push.
3. Private keys (VAPID, dispatch token) exist only in the backend environment. New tables have RLS enabled and no policies; only Django (server key) reads and writes them.
4. Denied permission, no browser support and a server without keys leave the in-app notices working and say so.

## R5 Verification and documentation
1. Tests: save, remove, reload, first reading, equal level, rise, drop, source down, retry without a second notice, unsubscribe, dispatch.
2. Contract, environment variables and deployment guide are updated; what cannot be verified without Render, Vercel or Supabase is listed.