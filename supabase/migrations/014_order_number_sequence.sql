-- ===========================================================================
-- 014 — Guaranteed-unique order numbers (`ABC-0042`)
-- ===========================================================================
--
-- WHY
--   Order emails carried no reference, so the store could not say "the order
--   from Bahishta Khan" apart from any other. A sequential number fixes that,
--   but it has to be UNIQUE: two orders sharing `ABC-0007` is worse than no
--   number at all.
--
--   A counter held in the Next.js route handler is not good enough. It is a
--   plain variable, so:
--     * a cold start begins again at 1 and re-issues numbers already used;
--     * two serverless instances count independently and collide;
--     * an in-flight request that is retried gets a second number.
--
--   Orders are emailed and never written to a table, so there is no row to
--   draw a number from. A Postgres SEQUENCE is exactly the right primitive: it
--   is atomic across every process, never hands out the same value twice, and
--   survives restarts.
--
-- WHAT THIS CREATES
--   1. `public.order_number_seq` — the sequence (starts at 1).
--   2. `public.next_order_number()` — SECURITY DEFINER function returning the
--      next formatted number, e.g. 'ABC-0001'.
--
-- WHY A FUNCTION RATHER THAN SEQUENCE ACCESS
--   PostgREST cannot `nextval()` a sequence directly, and the storefront calls
--   with the public anon key and has no write grants. The function is the same
--   pattern as `decrement_book_stock` (004): SECURITY DEFINER exposes the one
--   operation and nothing else.
--
-- SCOPE
--   * Creates ONE sequence and ONE function. Nothing else is created, altered
--     or dropped.
--   * Never touches books, categories, orders, covers, stock or prices.
--   * Safe to re-run: the sequence is guarded and the function is replaced.
--
-- APPLY: paste into the Supabase SQL editor and run. Then run the
--        verification queries at the bottom.
-- ===========================================================================

-- ---------------------------------------------------------------------------
-- 1. The sequence. Uniqueness comes from here — `nextval` is atomic.
--    `if not exists` is not available for sequences, so guard with a DO block
--    to keep the migration re-runnable.
-- ---------------------------------------------------------------------------
do $$
begin
  if not exists (
    select 1 from pg_class
    where relkind = 'S' and relname = 'order_number_seq'
      and relnamespace = 'public'::regnamespace
  ) then
    create sequence public.order_number_seq start with 1 increment by 1;
  end if;
end
$$;

-- ---------------------------------------------------------------------------
-- 2. The formatter. Zero-pads to four digits, and grows past 9999
--    (`ABC-12345`) — it never truncates or wraps, because either would reuse
--    a number.
-- ---------------------------------------------------------------------------
create or replace function public.next_order_number()
returns text
language plpgsql
security definer
set search_path = public
as $$
declare
  v_seq bigint;
  v_text text;
begin
  -- Atomic and collision-free across every connection and every instance.
  v_seq := nextval('public.order_number_seq');

  v_text := v_seq::text;

  -- Pad only when the number is SHORTER than four digits. `lpad` TRUNCATES
  -- when the string is longer than the target width, so lpad('12345', 4, '0')
  -- returns '1234' — that would silently re-issue an earlier number. Guarding
  -- on the length keeps ABC-12345 intact.
  if char_length(v_text) < 4 then
    v_text := lpad(v_text, 4, '0');
  end if;

  return 'ABC-' || v_text;
end;
$$;

comment on function public.next_order_number() is
  'Next guaranteed-unique order number (ABC-0001). Atomic across all callers; never repeats.';

-- Expose only this function; callers still cannot read or write the sequence.
revoke all on function public.next_order_number() from public;
grant execute on function public.next_order_number()
  to anon, authenticated, service_role;

-- ===========================================================================
-- VERIFICATION — run AFTER the migration succeeds. Every check must PASS.
-- ===========================================================================

-- (A) The sequence exists and starts at 1 (expect last_value = 1, is_called = false).
--
--   select last_value, is_called from public.order_number_seq;

-- (B) Formatting is correct and monotonic (expect 'ABC-0001', then 'ABC-0002').
--     NOTE: this consumes two numbers, which is harmless — gaps are allowed.
--
--   select public.next_order_number();
--   select public.next_order_number();

-- (C) The function is SECURITY DEFINER with a pinned search_path.
--
--   select p.proname, p.prosecdef as security_definer,
--          p.proconfig as settings
--   from pg_proc p
--   where p.pronamespace = 'public'::regnamespace
--     and p.proname = 'next_order_number';
--   -- expect security_definer = true, settings = {search_path=public}

-- (D) Permissions: anon/authenticated/service_role may EXECUTE (expect 3 rows).
--
--   select r, has_function_privilege(r, 'public.next_order_number()', 'EXECUTE') as can_execute
--   from unnest(array['anon','authenticated','service_role']) as r;

-- (E) 1000 calls are all distinct — the whole point of the sequence (expect 1000).
--
--   select count(distinct n) as distinct_numbers,
--          count(*)          as total_calls
--   from (select public.next_order_number() as n from generate_series(1, 1000)) s;
--   -- expect both columns = 1000

-- (F) Past 9999 the number GROWS, it does not truncate (expect 'ABC-10000').
--     `lpad` truncates a longer string, so this is the check that catches the
--     regression that would make ABC-12345 collide with ABC-1234.
--
--   select setval('public.order_number_seq', 10000);
--   select public.next_order_number();   -- expect 'ABC-10000', NOT 'ABC-1000'
--
--   -- reset afterwards so real orders start low again:
--   select setval('public.order_number_seq', 1, false);

-- (G) Advancing the counter (optional). Run this ONCE before going live if you
--     have already issued numbers by hand and want the next order to continue
--     after them. `setval(seq, N)` makes the NEXT call return N.
--
--   select setval('public.order_number_seq', 41);   -- next order = ABC-0042
--   select public.next_order_number();              -- expect 'ABC-0042'
