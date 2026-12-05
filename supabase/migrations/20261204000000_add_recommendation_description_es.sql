-- 20261204000000_add_recommendation_description_es.sql
-- M8: Spanish text for the prevention recommendations.
--
-- Adds a NULLABLE column next to the English `description`. Nothing else changes:
-- the English text, the title (phase / country / source) and every existing row
-- stay exactly as they are, and rows without a translation keep working (the API
-- repeats the English text for them).
--
-- Safe to run more than once. Apply it BEFORE supabase/seed_recommendations_es.sql.
-- Row Level Security: the column belongs to the table, so the policies and grants
-- already defined on prevention_recommendations apply to it unchanged.

ALTER TABLE public.prevention_recommendations
  ADD COLUMN IF NOT EXISTS description_es text;

COMMENT ON COLUMN public.prevention_recommendations.description_es IS
  'Spanish translation of description (same action). NULL = not translated yet; the API falls back to English.';