-- Multiple categories per book — canonical many-to-many assignment table.
--
-- WHY: a single book can belong to several category/subject shelves. The stock
-- sheet assigns e.g. D1422 (ENCYCLOPEDIA OF DAIRY SCIENCES) to
--   SCIENCE & TECHNOLOGY > FOOD & NUTRITION
--   SOCIAL SCIENCES      > REFERENCE
--   SCIENCE & TECHNOLOGY > VETERINARY SCIENCE
-- while `books.category_id` can only hold one. The live database already has a
-- `book_categories(book_id, category_id)` table (created outside version control,
-- currently empty), so this migration makes that table canonical and complete
-- instead of introducing a parallel system.
--
-- WHAT IT DOES NOT DO: it never touches `books`. `category_id`, `subject` and
-- `sub_subject` stay exactly as they are for backward compatibility, and no
-- inventory, price, stock, ISBN or cover column is read or written here.
--
-- Run once in the Supabase SQL editor. Safe to re-run.

-- ---------------------------------------------------------------------------
-- 1. The assignment table.
--    A row is one (book, leaf category) assignment. The leaf category already
--    encodes the parent + subject ("science-and-technology--veterinary-science"),
--    so a separate subject_id would duplicate the taxonomy that exists.
-- ---------------------------------------------------------------------------
create table if not exists public.book_categories (
  id uuid primary key default gen_random_uuid(),
  book_id uuid not null references public.books(id) on delete cascade,
  category_id uuid not null references public.categories(id) on delete cascade,
  created_at timestamptz not null default now()
);

-- The live table predates this migration; add the columns it is missing so the
-- shape is identical whether or not it already existed.
alter table public.book_categories add column if not exists id uuid;
alter table public.book_categories add column if not exists created_at timestamptz;
update public.book_categories set id = gen_random_uuid() where id is null;
update public.book_categories set created_at = now() where created_at is null;

-- One assignment per (book, category): re-running an import can never duplicate.
create unique index if not exists book_categories_book_category_key
  on public.book_categories (book_id, category_id);

-- Fast "all categories of this book" and "all books in this category" reads.
create index if not exists book_categories_book_idx
  on public.book_categories (book_id);
create index if not exists book_categories_category_idx
  on public.book_categories (category_id);

-- ---------------------------------------------------------------------------
-- 2. Access. The storefront reads with the anon key, so a SELECT policy is
--    required; writes stay service-role only (no INSERT/UPDATE policy).
-- ---------------------------------------------------------------------------
alter table public.book_categories enable row level security;

do $$
begin
  if not exists (
    select 1 from pg_policies
    where schemaname = 'public'
      and tablename = 'book_categories'
      and policyname = 'book_categories_read'
  ) then
    create policy book_categories_read on public.book_categories
      for select using (true);
  end if;
end
$$;

-- ---------------------------------------------------------------------------
-- 3. Backfill: give every book that already has a `category_id` one assignment,
--    so the storefront never shows fewer categories than it shows today.
--    Idempotent thanks to the unique index.
-- ---------------------------------------------------------------------------
insert into public.book_categories (book_id, category_id)
select b.id, b.category_id
from public.books b
where b.category_id is not null
on conflict (book_id, category_id) do nothing;
