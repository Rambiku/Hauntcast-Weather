-- 20261205000000_add_push_alerts.sql
-- M7: Web Push alerts when the risk level of a saved place rises.
--
-- Two new tables, independent of auth.users (a device subscribes without an account):
--   push_subscriptions   one row per browser push subscription (endpoint + keys + hash of the manage token)
--   push_watched_places  the places a subscription wants to be warned about, with their last valid level
--
-- Row Level Security is ENABLED and there are NO policies: the public (anon) and
-- authenticated roles cannot read or write anything. Only the Django backend, which
-- uses the server key (role service_role, which bypasses RLS), touches these tables. The REVOKE
-- below also removes the table privileges of anon and authenticated, so the PostgREST API does not
-- expose the tables to them. service_role gets its privileges EXPLICITLY: bypassing RLS does not grant
-- table privileges, and a project created with "automatically expose new tables" turned off would
-- otherwise leave Django unable to read or write them.
--
-- Safe to run more than once.

CREATE TABLE IF NOT EXISTS public.push_subscriptions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    endpoint text NOT NULL,
    p256dh text NOT NULL,
    auth text NOT NULL,
    token_hash text NOT NULL,
    lang text DEFAULT 'en'::text NOT NULL,
    user_agent text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    last_success_at timestamp with time zone,
    failure_count integer DEFAULT 0 NOT NULL,
    CONSTRAINT push_subscriptions_pkey PRIMARY KEY (id),
    CONSTRAINT push_subscriptions_endpoint_key UNIQUE (endpoint),
    CONSTRAINT push_subscriptions_lang_check CHECK ((lang = ANY (ARRAY['en'::text, 'es'::text]))),
    CONSTRAINT push_subscriptions_failure_count_check CHECK ((failure_count >= 0))
);

CREATE TABLE IF NOT EXISTS public.push_watched_places (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    subscription_id uuid NOT NULL,
    place_key text NOT NULL,
    name text NOT NULL,
    region text,
    country_code character(2) NOT NULL,
    latitude numeric(10,7) NOT NULL,
    longitude numeric(10,7) NOT NULL,
    last_level smallint,
    last_checked_at timestamp with time zone,
    last_notified_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT push_watched_places_pkey PRIMARY KEY (id),
    CONSTRAINT push_watched_places_subscription_id_place_key_key UNIQUE (subscription_id, place_key),
    CONSTRAINT push_watched_places_subscription_id_fkey FOREIGN KEY (subscription_id)
        REFERENCES public.push_subscriptions(id) ON DELETE CASCADE,
    CONSTRAINT push_watched_places_place_key_check CHECK (((char_length(place_key) >= 1) AND (char_length(place_key) <= 80))),
    CONSTRAINT push_watched_places_latitude_check CHECK (((latitude >= ('-90')::numeric) AND (latitude <= (90)::numeric))),
    CONSTRAINT push_watched_places_longitude_check CHECK (((longitude >= ('-180')::numeric) AND (longitude <= (180)::numeric))),
    CONSTRAINT push_watched_places_last_level_check CHECK (((last_level >= 0) AND (last_level <= 4)))
);

-- The dispatch reads the places least recently checked first.
CREATE INDEX IF NOT EXISTS idx_push_watched_places_checked
    ON public.push_watched_places USING btree (last_checked_at);
CREATE INDEX IF NOT EXISTS idx_push_watched_places_subscription
    ON public.push_watched_places USING btree (subscription_id);

ALTER TABLE public.push_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.push_watched_places ENABLE ROW LEVEL SECURITY;

-- No policy is defined on purpose: with RLS enabled and no policy, anon and authenticated see nothing.
REVOKE ALL ON TABLE public.push_subscriptions FROM anon, authenticated;
REVOKE ALL ON TABLE public.push_watched_places FROM anon, authenticated;

-- The backend (server key) needs exactly these four privileges. GRANT is idempotent.
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.push_subscriptions TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.push_watched_places TO service_role;
