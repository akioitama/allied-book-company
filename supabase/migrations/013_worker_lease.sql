-- ===========================================================================
-- 013 — Worker lease: one background worker per role, never two.
-- ===========================================================================
--
-- WHY
--   Background workers (job recovery, the cover-import watchdog, cover sync)
--   were moved out of the API process into an explicit `python -m app.worker`
--   (app/worker.py). Starting the same worker twice — two deploys, a laptop
--   plus staging, a duplicated container — would resume jobs and rewrite cover
--   data concurrently. `JobManager.is_running()` cannot help: it reads a
--   process-local dict, so it knows nothing about other processes.
--
--   This table is the cross-process guard. A worker claims a row by `name`
--   (currently "background-worker") and heartbeats it. The primary key makes
--   the claim atomic: a second worker's INSERT conflicts and is ignored, so it
--   starts nothing. A crash leaves a stale heartbeat; the next worker expires
--   it (heartbeat_at < now - TTL) and takes over.
--
-- SCOPE
--   * Creates ONE new table. Nothing else is created, altered or dropped.
--   * Never touches books, categories, book_categories, orders or covers.
--   * No RLS policies: the table is internal and only the service role reaches
--     it. RLS stays enabled so an anon key cannot read it.
--   * Safe to re-run (CREATE TABLE IF NOT EXISTS + guarded policy block).
--
-- APPLY: paste into the Supabase SQL editor and run. Then use the verification
--        queries at the bottom.
-- ===========================================================================

create table if not exists public.worker_lease (
  -- Worker role name, e.g. 'background-worker'. Primary key = atomic claim.
  name         text primary key,
  -- Who holds it: "<hostname>:<pid>:<short-uuid>".
  owner        text        not null,
  acquired_at  timestamptz not null default now(),
  -- Refreshed every TTL/3 by the holder; a stale value means it died.
  heartbeat_at timestamptz not null default now()
);

-- Lets the "expire a stale lease" delete scan cheaply.
create index if not exists worker_lease_heartbeat_idx
  on public.worker_lease (heartbeat_at);

alter table public.worker_lease enable row level security;

-- No policies are defined on purpose: RLS blocks every non-service role, and
-- the service role bypasses RLS. Nothing on the storefront reads this table.

-- ===========================================================================
-- VERIFICATION — run AFTER the migration succeeds.
-- ===========================================================================
--
-- (A) Table exists with the expected columns (expect 4 rows).
--
--   select column_name, data_type, is_nullable
--   from information_schema.columns
--   where table_schema = 'public' and table_name = 'worker_lease'
--   order by ordinal_position;
--
-- (B) Primary key is on `name` (expect worker_lease_pkey on (name)).
--
--   select conname, pg_get_constraintdef(oid)
--   from pg_constraint
--   where conrelid = 'public.worker_lease'::regclass and contype = 'p';
--
-- (C) RLS is on and there are no policies (expect rowsecurity = true, 0 rows).
--
--   select relrowsecurity from pg_class where oid = 'public.worker_lease'::regclass;
--   select policyname from pg_policies
--   where schemaname = 'public' and tablename = 'worker_lease';
--
-- (D) Empty after creation (expect 0). Workers add a row only while running.
--
--   select count(*) from public.worker_lease;
