-- ===========================================================================
-- PATCH for migration 010 — fix `column reference "limit_requests" is ambiguous`
-- ===========================================================================
--
-- SYMPTOM (observed on the live database):
--
--   POST /rest/v1/rpc/reserve_google_quota
--   HTTP 400
--   {"code":"42702",
--    "details":"It could refer to either a PL/pgSQL variable or a table column.",
--    "message":"column reference \"limit_requests\" is ambiguous"}
--
-- CAUSE:
--   `reserve_google_quota` declares `RETURNS TABLE (..., limit_requests integer,
--   ...)`. A RETURNS TABLE column name becomes a PL/pgSQL output parameter, i.e.
--   a variable in the function body. Because it is not also declared in DECLARE,
--   it keeps the default `plpgsql.variable_conflict = error`, so a bare
--   reference that could mean either the column or the variable raises 42702.
--
--   In migration 010 the UPDATE at lines 101-104 was written WITHOUT a table
--   alias, so the WHERE clause compared a bare `limit_requests`. That is the
--   only unqualified reference in the body that collides with an out-parameter:
--     * line 102 `set limit_requests = ...`  -> the assignment target is the
--       column (fine), but it shares the statement with the offending WHERE;
--     * line 128 `q.limit_requests` inside RETURN QUERY -> already qualified.
--
-- FIX (minimal, semantics-preserving):
--   Alias the UPDATE target as `q` and qualify BOTH sides of the WHERE clause
--   with `q.`. Nothing else changes: same signature, same return type, same
--   insert-if-missing, same `SELECT ... FOR UPDATE` row lock, same grant
--   arithmetic, same audit insert, same exhaustion branch, same permissions.
--
-- SCOPE:
--   * `CREATE OR REPLACE FUNCTION` only — no table is created, dropped or
--     altered; no other function is touched.
--   * Safe to re-run. Idempotent.
--   * Does NOT modify any data. It does not read or write a quota row until it
--     is actually called, and calling it is the normal runtime path.
--
-- APPLY: paste this whole file into the Supabase SQL Editor and run it.
--        Then run the verification queries at the bottom of this file.
-- ===========================================================================

create or replace function public.reserve_google_quota(
  p_day date,
  p_amount integer,
  p_limit integer,
  p_job_id uuid default null
)
returns table (
  granted integer,
  requests integer,
  limit_requests integer,
  cooldown_until timestamptz,
  exhausted_at timestamptz
)
language plpgsql
security definer
set search_path = public
as $$
declare
  v_amount integer := greatest(1, coalesce(p_amount, 1));
  v_limit integer := greatest(1, coalesce(p_limit, 900));
  v_used integer;
  v_grant integer;
begin
  -- Create today's row if this is the first request of the day.
  insert into public.cover_import_quota_daily (quota_day, requests, limit_requests)
  values (p_day, 0, v_limit)
  on conflict (quota_day) do nothing;

  -- Lock the day row: concurrent callers are serialised here.
  select q.requests into v_used
  from public.cover_import_quota_daily q
  where q.quota_day = p_day
  for update;

  -- The configured limit wins if it changed since the row was created.
  -- PATCH: the target is now aliased `q` and BOTH references are qualified,
  -- so `limit_requests` can no longer resolve to the RETURNS TABLE parameter.
  update public.cover_import_quota_daily q
  set limit_requests = v_limit, updated_at = now()
  where q.quota_day = p_day
    and q.limit_requests <> v_limit;

  v_used := coalesce(v_used, 0);
  v_grant := least(v_amount, greatest(0, v_limit - v_used));

  if v_grant > 0 then
    update public.cover_import_quota_daily q
    set requests = q.requests + v_grant,
        last_job_id = coalesce(p_job_id, q.last_job_id),
        updated_at = now()
    where q.quota_day = p_day;

    insert into public.cover_import_quota_usage (quota_day, job_id, requests)
    values (p_day, p_job_id, v_grant);
  else
    update public.cover_import_quota_daily q
    set exhausted_at = coalesce(q.exhausted_at, now()),
        updated_at = now()
    where q.quota_day = p_day;
  end if;

  return query
    select v_grant,
           q.requests,
           q.limit_requests,
           q.cooldown_until,
           q.exhausted_at
    from public.cover_import_quota_daily q
    where q.quota_day = p_day;
end;
$$;

-- Permissions are unchanged, but restating them keeps the grant explicit even
-- on a database where CREATE OR REPLACE was run for the first time.
revoke all on function public.reserve_google_quota(date, integer, integer, uuid) from public;
grant execute on function public.reserve_google_quota(date, integer, integer, uuid)
  to service_role;


-- ===========================================================================
-- VERIFICATION — run these AFTER the CREATE OR REPLACE above succeeds
-- ===========================================================================
--
-- (A) The patched source must contain the qualified predicate and no bare one.
--     Expect exactly one row, with `has_qualified = true` and `has_bare = false`.
--
--   select
--     p.oid::regprocedure::text                                as signature,
--     p.prosecdef                                              as security_definer,
--     position('and q.limit_requests <> v_limit' in p.prosrc) > 0 as has_qualified,
--     position('and limit_requests <> v_limit'  in p.prosrc) > 0 as has_bare
--   from pg_proc p
--   join pg_namespace n on n.oid = p.pronamespace
--   where n.nspname = 'public'
--     and p.proname = 'reserve_google_quota';
--
--
-- (B) Permissions: EXECUTE for service_role only (anon/authenticated absent).
--     Expect one row: `service_role` present, `anon` / `authenticated` absent.
--
--   select
--     has_function_privilege('service_role',
--       'public.reserve_google_quota(date,integer,integer,uuid)', 'EXECUTE') as service_role,
--     has_function_privilege('anon',
--       'public.reserve_google_quota(date,integer,integer,uuid)', 'EXECUTE') as anon,
--     has_function_privilege('authenticated',
--       'public.reserve_google_quota(date,integer,integer,uuid)', 'EXECUTE') as authenticated;
--
--
-- (C) Behavioural smoke test on a THROWAWAY day (1900-01-01), so no real quota
--     budget is touched. Expect granted = 2, requests = 2, limit_requests = 5
--     on the first call and granted = 0 on the second (limit reached).
--
--   select * from public.reserve_google_quota('1900-01-01'::date, 2, 5, null);
--   select * from public.reserve_google_quota('1900-01-01'::date, 5, 5, null);
--
--   -- tidy up the throwaway rows afterwards:
--   delete from public.cover_import_quota_usage where quota_day = '1900-01-01';
--   delete from public.cover_import_quota_daily where quota_day in ('1900-01-01','1900-01-02');
--
--
-- (D) Confirm today's real counter is untouched (expect no row, or requests = 0):
--
--   select * from public.cover_import_quota_daily where quota_day = current_date;

