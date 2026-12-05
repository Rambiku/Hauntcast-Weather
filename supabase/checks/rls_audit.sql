-- rls_audit.sql
-- READ-ONLY audit of Row Level Security, policies and privileges in `public`.
--
-- How to run: Supabase dashboard -> SQL Editor -> paste ONE query at a time and Run
-- (the editor only shows the result of the last statement). None of them writes anything.
--
-- What the project expects: the frontend never talks to Supabase; only Django does,
-- with the server key (role `service_role`, which bypasses RLS). So for the roles
-- reachable with the PUBLIC key (`anon`) and with a signed-in user (`authenticated`):
--   * every table has RLS enabled;
--   * no policy lets them INSERT / UPDATE / DELETE;
--   * ideally no policy lets them SELECT either.
-- Query 1 gives the verdict per table. Queries 2-4 are the evidence behind it.


-- ---------------------------------------------------------------------------
-- QUERY 1 · Verdict per table (effective access = privilege AND (RLS off OR a permissive policy))
-- ---------------------------------------------------------------------------
WITH tables AS (
  SELECT c.oid, c.relname, c.relrowsecurity AS rls_enabled, c.relforcerowsecurity AS rls_forced
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
),
roles AS (SELECT unnest(ARRAY['anon', 'authenticated']) AS role_name),
privs AS (SELECT unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE']) AS priv),
matrix AS (
  SELECT t.relname, t.rls_enabled, r.role_name, p.priv,
         has_table_privilege(r.role_name, t.oid, p.priv) AS granted,
         EXISTS (
           SELECT 1 FROM pg_policies pol
           WHERE pol.schemaname = 'public' AND pol.tablename = t.relname
             AND pol.permissive = 'PERMISSIVE'
             AND pol.cmd IN (p.priv, 'ALL')
             AND (r.role_name = ANY (pol.roles) OR 'public' = ANY (pol.roles))
         ) AS policy_allows
  FROM tables t CROSS JOIN roles r CROSS JOIN privs p
),
effective AS (
  SELECT relname, rls_enabled, role_name, priv,
         (granted AND (NOT rls_enabled OR policy_allows)) AS allowed
  FROM matrix
),
per_table AS (
  SELECT relname AS table_name,
         bool_or(rls_enabled) AS rls_enabled,
         bool_or(allowed) FILTER (WHERE role_name = 'anon' AND priv = 'SELECT') AS anon_can_read,
         bool_or(allowed) FILTER (WHERE role_name = 'anon' AND priv <> 'SELECT') AS anon_can_write,
         bool_or(allowed) FILTER (WHERE role_name = 'authenticated' AND priv = 'SELECT') AS authenticated_can_read,
         bool_or(allowed) FILTER (WHERE role_name = 'authenticated' AND priv <> 'SELECT') AS authenticated_can_write
  FROM effective
  GROUP BY relname
)
SELECT table_name,
       rls_enabled,
       (SELECT count(*) FROM pg_policies p WHERE p.schemaname = 'public' AND p.tablename = per_table.table_name) AS policies,
       anon_can_read, anon_can_write, authenticated_can_read, authenticated_can_write,
       CASE
         WHEN anon_can_write OR authenticated_can_write THEN 'FAIL: public/authenticated write access'
         WHEN NOT rls_enabled THEN 'FAIL: RLS is off'
         WHEN anon_can_read OR authenticated_can_read THEN 'WARN: readable without the server key'
         ELSE 'OK: closed to anon and authenticated'
       END AS verdict
FROM per_table
ORDER BY (CASE WHEN anon_can_write OR authenticated_can_write OR NOT rls_enabled THEN 0 ELSE 1 END), table_name;


-- ---------------------------------------------------------------------------
-- QUERY 2 · Every policy that exists in `public`
-- Expected for this project: no rows (RLS on, no policies = nothing for anon/authenticated).
-- ---------------------------------------------------------------------------
SELECT tablename, policyname, permissive, roles, cmd, qual AS using_expr, with_check
FROM pg_policies
WHERE schemaname = 'public'
ORDER BY tablename, policyname;


-- ---------------------------------------------------------------------------
-- QUERY 3 · Privileges (grants) per role and table, before RLS is applied
-- A grant alone is harmless while RLS is on and no policy exists; it is what a
-- missing RLS would expose.
-- ---------------------------------------------------------------------------
SELECT c.relname AS table_name,
       r.role_name,
       string_agg(p.priv, ', ' ORDER BY p.priv) FILTER (WHERE has_table_privilege(r.role_name, c.oid, p.priv)) AS granted_privileges
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public' AND c.relkind IN ('r', 'p')
CROSS JOIN (VALUES ('anon'), ('authenticated'), ('service_role')) AS r(role_name)
CROSS JOIN (VALUES ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE')) AS p(priv)
GROUP BY c.relname, r.role_name
ORDER BY c.relname, r.role_name;


-- ---------------------------------------------------------------------------
-- QUERY 4 · The role Django uses (server key = service_role): it must bypass RLS,
-- read the catalog, write `locations` (place cache) and, after the M7 migration, have
-- SELECT + INSERT + UPDATE + DELETE on the two push tables.
-- Expected: service_role = all true. anon and authenticated = false everywhere except
-- what Supabase grants by default on the old tables (RLS still blocks them: see QUERY 1).
-- The push_* columns are NULL while the M7 migration has not been applied yet.
-- ---------------------------------------------------------------------------
SELECT r.rolname AS role_name,
       r.rolbypassrls AS bypasses_rls,
       has_table_privilege(r.rolname, 'public.weather_categories', 'SELECT') AS can_read_catalog,
       has_table_privilege(r.rolname, 'public.prevention_recommendations', 'SELECT') AS can_read_recommendations,
       has_table_privilege(r.rolname, 'public.emergency_numbers', 'SELECT') AS can_read_emergency_numbers,
       has_table_privilege(r.rolname, 'public.countries', 'SELECT') AS can_read_countries,
       has_table_privilege(r.rolname, 'public.locations', 'INSERT') AS can_insert_locations,
       has_table_privilege(r.rolname, 'public.locations', 'UPDATE') AS can_update_locations,
       -- Each privilege separately: has_table_privilege('A,B') is true when ANY of them is held.
       -- to_regclass() is NULL when the table does not exist, and the function then returns NULL.
       (has_table_privilege(r.rolname, to_regclass('public.push_subscriptions'), 'SELECT')
        AND has_table_privilege(r.rolname, to_regclass('public.push_subscriptions'), 'INSERT')
        AND has_table_privilege(r.rolname, to_regclass('public.push_subscriptions'), 'UPDATE')
        AND has_table_privilege(r.rolname, to_regclass('public.push_subscriptions'), 'DELETE')) AS push_subscriptions_crud,
       (has_table_privilege(r.rolname, to_regclass('public.push_watched_places'), 'SELECT')
        AND has_table_privilege(r.rolname, to_regclass('public.push_watched_places'), 'INSERT')
        AND has_table_privilege(r.rolname, to_regclass('public.push_watched_places'), 'UPDATE')
        AND has_table_privilege(r.rolname, to_regclass('public.push_watched_places'), 'DELETE')) AS push_watched_places_crud,
       (has_table_privilege(r.rolname, to_regclass('public.push_subscriptions'), 'SELECT')
        OR has_table_privilege(r.rolname, to_regclass('public.push_subscriptions'), 'INSERT')
        OR has_table_privilege(r.rolname, to_regclass('public.push_subscriptions'), 'UPDATE')
        OR has_table_privilege(r.rolname, to_regclass('public.push_subscriptions'), 'DELETE')
        OR has_table_privilege(r.rolname, to_regclass('public.push_watched_places'), 'SELECT')
        OR has_table_privilege(r.rolname, to_regclass('public.push_watched_places'), 'INSERT')
        OR has_table_privilege(r.rolname, to_regclass('public.push_watched_places'), 'UPDATE')
        OR has_table_privilege(r.rolname, to_regclass('public.push_watched_places'), 'DELETE')) AS any_push_privilege
FROM pg_roles r
WHERE r.rolname IN ('anon', 'authenticated', 'service_role')
ORDER BY r.rolname;
