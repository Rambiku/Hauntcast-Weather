# M8 · Tasks

Legend: [x] done and verified in this repository, [ ] needs access to Render, Vercel or Supabase.

## Backend
- [x] 1. gunicorn pinned, `render.yaml`, `.python-version`
- [x] 2. CORS, hosts, HTTPS settings from the environment; `.env.example`
- [x] 3. `/healthz`
- [x] 4. Remove the diagnostic endpoint; generic error details
- [x] 5. `check --deploy` (2 documented warnings on `*.onrender.com`, 0 with custom-domain flags)
- [x] 6. `/api/v1/hazards` limited to the 23 canonical slugs

## Recommendations in Spanish
- [x] 7. Migration + `seed_recommendations_es.sql` (300 translations), tested in an isolated PostgreSQL (new install, upgrade, re-run, tampered rows)
- [x] 8. `translations.es` in `/recommendations` and `/risk`, fallback when the column or a text is missing
- [x] 9. Frontend renders the active language at once (main block, carousel, detail)
- [ ] 10. Apply the migration and the seeder to the live Supabase project

## Demo
- [x] 11. "Simulated"/"Simulada" on main, secondary and detail; parameters preserved; rebuild from URL

## Frontend deployment
- [x] 12. `vercel.json`, Node 24.x, `VITE_API_BASE_URL` guard, SPA fallback emulated with the real `vercel.json`
- [ ] 13. Create the Vercel project and verify the real rewrite

## Supabase verification
- [x] 14. Data audit against the live project (`check_data.py`)
- [x] 15. RLS audit SQL and public-key probe, validated on an isolated PostgreSQL / mocked HTTP
- [ ] 16. Run `rls_audit.sql` in the SQL editor and `verify_public_access.py` with the publishable key
- [ ] 17. Smoke tests against the deployed backend (docs/deployment.md section 4)