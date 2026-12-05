-- Shared daily Google Books quota — one counter for the whole application.
--
-- WHY A NEW MIGRATION: the 900-request/day safety limit used to be stored in
-- each job's `params['google_quota']`, so two jobs running on the same day each
-- received their own 900-request allowance. This migration adds a single
-- day-keyed row per quota day and an atomic RPC that *allocates* requests, so
-- total usage across every job is bounded by GOOGLE_BOOKS_DAILY_LIMIT.
--
-- WHAT THIS DOES NOT DO: it counts only requests this application sends. It
-- cannot see other clients of the same Google Cloud project, so reaching 900
-- application requests does NOT guarantee staying under a 1,000 project quota.
--
-- Historical job rows are left exactly as they are: their existing
-- `params['google_quota']` blobs are never rewritten or reinterpreted.
--
-- Nothing here is reachable from the storefront: RLS is enabled with no
-- policies, so only the service-role key (FastAPI backend) can read or write.
--
-- Run once in the Supabase SQL editor. Safe to re-run.

-- ---------------------------------------------------------------------------
-- Daily usage — one row per quota day (in GOOGLE_BOOKS_QUOTA_TIMEZONE).
-- ---------------------------------------------------------------------------
create table if not exists public.cover_import_quota_daily (
  quota_day date primary key,
  requests integer not null default 0 check (requests >= 0),
  limit_requests integer not null default 900 check (limit_requests > 0),
  -- Persisted so a worker restart honours an active 429 cool-down.
  cooldown_until timestamptz,
  exhausted_at timestamptz,
  last_job_id uuid,                    -- informational: last job that spent quota
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Audit trail: the row above is the counter; this keeps the history of what
-- each job consumed, so daily usage can be explained after the fact.
create table if not exists public.cover_import_quota_usage (
  id uuid primary key default gen_random_uuid(),
  quota_day date not null,
  job_id uuid,                          -- not a FK: jobs are historical records
  requests integer not null default 0,
  method text not null default 'google-books',
  created_at timestamptz not null default now()
);

create index if not exists cover_import_quota_usage_day_idx
  on public.cover_import_quota_usage (quota_day desc, created_at desc);
create index if not exists cover_import_quota_usage_job_idx
  on public.cover_import_quota_usage (job_id);

alter table public.cover_import_quota_daily enable row level security;
alter table public.cover_import_quota_usage enable row level security;


-- ---------------------------------------------------------------------------
-- reserve_google_quota — atomically spend `amount` requests from today's budget.
--
-- The day row is locked (insert-if-missing + SELECT ... FOR UPDATE) for the
-- duration of the update, so two workers racing for the last request cannot
-- both be granted it: the second caller blocks until the first commits, then
-- reads the fresh counter. A day rollover is handled by inserting today's row.
-- The function never raises when the budget is exhausted — it returns
-- granted = 0 so the caller can defer the row (never "Not Found").
-- ---------------------------------------------------------------------------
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
  update public.cover_import_quota_daily
  set limit_requests = v_limit, updated_at = now()
  where quota_day = p_day
    and limit_requests <> v_limit;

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

revoke all on function public.reserve_google_quota(date, integer, integer, uuid) from public;
grant execute on function public.reserve_google_quota(date, integer, integer, uuid)
  to service_role;

-- ---------------------------------------------------------------------------
-- set_google_quota_cooldown — persist a 429 cool-down across restarts.
-- ---------------------------------------------------------------------------
create or replace function public.set_google_quota_cooldown(
  p_day date,
  p_until timestamptz
)
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.cover_import_quota_daily (quota_day, cooldown_until)
  values (p_day, p_until)
  on conflict (quota_day) do update
    set cooldown_until = excluded.cooldown_until,
        updated_at = now();
end;
$$;

revoke all on function public.set_google_quota_cooldown(date, timestamptz) from public;
grant execute on function public.set_google_quota_cooldown(date, timestamptz)
  to service_role;
