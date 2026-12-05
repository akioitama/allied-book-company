-- ===========================================================================
-- 012 — Fix `book_categories.id` and `book_categories.created_at` defaults
-- ===========================================================================
--
-- SYMPTOM (measured on the live database, 2026-11-30):
--
--   book_categories has 6,936 rows and EVERY ONE has id = NULL and
--   created_at = NULL. The columns exist but behave as plain nullable uuid /
--   timestamptz with no DEFAULT.
--
--   Proof (PostgREST OpenAPI for the table):
--       book_categories.id         -> {"format":"uuid","type":"string"}      <- no "default"
--       book_categories.created_at -> {"format":"timestamp with time zone"}  <- no "default"
--   while books.id correctly advertises:
--       books.id                   -> {"default":"gen_random_uuid", ...}
--   So the columns really are `uuid` / `timestamptz`, but their defaults were
--   never applied.
--
-- CAUSE
--   Migration 011 created the table with `id uuid primary key default
--   gen_random_uuid()`. On THIS database the table already existed (created
--   outside version control) with a **composite primary key on
--   (book_id, category_id)** and plain `id`/`created_at` columns. `create table
--   if not exists` therefore did nothing, and the two `alter table ... add
--   column if not exists` lines did nothing because the columns already existed.
--   The DEFAULT clauses from the create-table statement were never applied, and
--   the 6,936 rows came from 011's own INSERT, which omits id/created_at and so
--   relied on those missing defaults.
--
-- WHAT THIS MIGRATION DOES
--   1. Sets DEFAULT gen_random_uuid() on `id` (guarded: only if the column is uuid).
--   2. Sets DEFAULT now() on `created_at` (guarded: only if it is a timestamp).
--   3. Backfills the existing NULLs.
--   4. Adds NOT NULL afterwards, so a future insert cannot silently write NULL.
--   5. Guarantees the unique (book_id, category_id) index from 011 exists.
--
-- WHAT IT DOES NOT DO
--   * It does NOT drop or recreate the primary key. The PK is the composite
--     `(book_id, category_id)` and is preserved exactly as-is. There is no
--     standalone `id` primary key to preserve or remove.
--   * It does NOT create, alter or delete any book or category row.
--   * It does NOT touch covers, prices, stock, ISBNs or any `books` column.
--   * It does NOT modify any book/category relationship — it only fills two
--     bookkeeping columns on rows that already exist.
--   * It does NOT change RLS, policies, grants or triggers.
--
-- IDEMPOTENT: safe to run repeatedly; every step is guarded.
--

-- ---------------------------------------------------------------------------
-- 1. DEFAULT on `id`.
--    Guarded on "column exists AND is uuid", so this is a no-op where `id` is
--    already correct.
-- ---------------------------------------------------------------------------
do $$
begin
  if exists (
    select 1 from information_schema.columns
    where table_schema = 'public'
      and table_name   = 'book_categories'
      and column_name  = 'id'
      and data_type    = 'uuid'
  ) then
    alter table public.book_categories
      alter column id set default gen_random_uuid();
  else
    raise notice 'book_categories.id missing or not uuid - default not set';
  end if;
end
$$;

-- ---------------------------------------------------------------------------
-- 2. DEFAULT on `created_at`.
--    Matches any timestamp flavour so the guard cannot misfire.
-- ---------------------------------------------------------------------------
do $$
begin
  if exists (
    select 1 from information_schema.columns
    where table_schema = 'public'
      and table_name   = 'book_categories'
      and column_name  = 'created_at'
      and data_type like 'timestamp%'
  ) then
    alter table public.book_categories
      alter column created_at set default now();
  else
    raise notice 'book_categories.created_at missing or not a timestamp - default not set';
  end if;
end
$$;

-- ---------------------------------------------------------------------------
-- 3. Backfill. Only NULL cells are written; the (book_id, category_id) key of
--    every row is untouched, so no relationship can be created, duplicated or
--    removed here.
-- ---------------------------------------------------------------------------
update public.book_categories
   set id = gen_random_uuid()
 where id is null;

update public.book_categories
   set created_at = now()
 where created_at is null;

-- ---------------------------------------------------------------------------
-- 4. Make the NULLs impossible in future (after the backfill, so this cannot
--    fail on existing data).
-- ---------------------------------------------------------------------------
alter table public.book_categories alter column id set not null;
alter table public.book_categories alter column created_at set not null;

-- ---------------------------------------------------------------------------
-- 5. The unique (book_id, category_id) index from 011. On this database
--    uniqueness is already provided by the composite primary key, so this is
--    belt-and-braces: on a database whose PK is `id`, it is the only thing
--    preventing duplicate assignments. It cannot destroy rows, because any
--    conflict would already have been rejected by the PK.
-- ---------------------------------------------------------------------------
create unique index if not exists book_categories_book_category_key
  on public.book_categories (book_id, category_id);

-- Lookup indexes from 011, restated so this migration is self-sufficient.
create index if not exists book_categories_book_idx
  on public.book_categories (book_id);
create index if not exists book_categories_category_idx
  on public.book_categories (category_id);

-- APPLY: paste this whole file into the Supabase SQL Editor and run it, then run
--        the verification block at the bottom. Expected: every check PASSes.


-- ===========================================================================
-- VERIFICATION - run AFTER the migration succeeds. Every check must PASS.
-- ===========================================================================

-- (A) Defaults are present on the live columns.
--     Expect 2 rows, both with a non-null column_default, is_nullable = NO.
--
--   select column_name, data_type, is_nullable, column_default
--   from information_schema.columns
--   where table_schema = 'public' and table_name = 'book_categories'
--     and column_name in ('id','created_at')
--   order by column_name;

-- (B) No NULLs remain. Before: null_ids = 6936, null_created_at = 6936.
--     After:  both 0, total_rows still 6936.
--
--   select
--     count(*) filter (where id is null)         as null_ids,
--     count(*) filter (where created_at is null) as null_created_at,
--     count(*)                                   as total_rows
--   from public.book_categories;

-- (C) No duplicate assignments were introduced (expect 0).
--
--   select count(*) as duplicate_pairs from (
--     select book_id, category_id
--     from public.book_categories
--     group by book_id, category_id
--     having count(*) > 1
--   ) d;

-- (D) The primary key is unchanged and still composite.
--     Expect book_categories_pkey on (book_id, category_id).
--
--   select conname, pg_get_constraintdef(oid) as definition
--   from pg_constraint
--   where conrelid = 'public.book_categories'::regclass and contype = 'p';

-- (E) All constraints and indexes on the table, to confirm nothing was dropped.
--
--   select conname, contype, pg_get_constraintdef(oid)
--   from pg_constraint where conrelid = 'public.book_categories'::regclass;
--
--   select indexname, indexdef from pg_indexes
--   where schemaname = 'public' and tablename = 'book_categories';

-- (F) Relationship counts unchanged.
--     Expect books = 7337, categories = 165, assignments = 6936,
--     books_with_category = 6936.
--
--   select
--     (select count(*) from public.books)                               as books,
--     (select count(*) from public.categories)                          as categories,
--     (select count(*) from public.book_categories)                     as assignments,
--     (select count(*) from public.books where category_id is not null) as books_with_category;

-- (G) RLS still on and the read policy still present.
--
--   select relrowsecurity from pg_class where oid = 'public.book_categories'::regclass;
--   select policyname, cmd from pg_policies
--   where schemaname = 'public' and tablename = 'book_categories';

-- (H) End-to-end proof that a future INSERT gets both values automatically.
--     This inserts ONE throwaway assignment that did not previously exist and
--     then deletes it by the id returned, so no real relationship is created.
--     Run the two statements one after the other, copying the id from RETURNING.
--
--   insert into public.book_categories (book_id, category_id)
--   select b.id, c.id
--   from public.books b
--   join public.categories c
--     on c.id = b.category_id
--   where b.category_id is not null
--     and not exists (
--       select 1 from public.book_categories x
--       where x.book_id = b.id and x.category_id = c.id
--     )
--   limit 1
--   returning id, created_at;        -- expect BOTH non-null
--
--   -- remove the throwaway row (substitute the id printed above):
--   delete from public.book_categories where id = '<id from RETURNING>';
--
--   -- then re-run (B) and confirm total_rows is back to 6936.


-- ===========================================================================
