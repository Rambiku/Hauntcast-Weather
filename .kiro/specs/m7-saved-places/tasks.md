# M7 · Tasks

Legend: [x] done and verified in this repository, [ ] needs access to Render, Vercel, Supabase or a push-capable browser.

- [x] 1. Fix backend test isolation (M0 import test left a second copy of `core.supabase_client`); suite result checked in normal, reversed and two shuffled orders
- [x] 2. Shared rule cases (`tests/fixtures/place_level_cases.json`) + backend rule (`services/notification_service.py`) + tests
- [x] 3. Migration, `schema.sql`, RLS audit and data-check updates for the two push tables (tested on text; see 10)
- [x] 4. Push API (config, subscribe, places, unsubscribe, dispatch), settings, `dispatch_push`, `generate_vapid_keys`
- [x] 5. Frontend: saved places (store, hook, UI, deep link `?place=`)
- [x] 6. Frontend: level watcher, in-app notices, demo exclusion, no duplicate with the generic banner
- [x] 7. Frontend: service worker, push settings (states: unsupported, denied, server off, on, error), API client
- [x] 8. Docs: contract, environment variables, deployment guide, README, bitácora, GitHub Actions schedule
- [x] 9. Browser verification: save / remove / reload, rise notice, service worker push display (see docs/bitacora-kiro.md)
- [ ] 10. Apply `20261205000000_add_push_alerts.sql` in Supabase and run `rls_audit.sql`
- [ ] 11. VAPID keys + `PUSH_DISPATCH_TOKEN` in Render, GitHub secret/variable for the scheduler
- [ ] 12. Real delivery with the app closed through FCM / Mozilla / Apple from the deployed backend

## Closing adjustments before the first deploy
- [x] 13. Monitoring and notices moved to the app shell (`PlacesProvider`): they work on the dashboard, the alert detail and `/scenes`; one scheduler, no overlapping queries, dashboard answer reused
- [x] 14. Notice can open its place from any screen (`?place=` handled also when the dashboard is already mounted)
- [x] 15. Push off by default: `checking` state, button only after `enabled: true`, no permission prompt otherwise
- [x] 16. `render.yaml` without push variables; workflow gated by `PUSH_ENABLED`, `API_BASE_URL`, the token and the backend's `enabled` answer
- [x] 17. Explicit `GRANT SELECT, INSERT, UPDATE, DELETE ... TO service_role` in the migration and `schema.sql`; `rls_audit.sql` QUERY 4 checks the four privileges (verified on an isolated PostgreSQL in two grant setups)
- [x] 18. Regression tests across routes, demo, first deploy without push; deployment guide sections 0, 6 and 7
