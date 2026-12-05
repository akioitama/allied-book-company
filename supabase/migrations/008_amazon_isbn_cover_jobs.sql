-- Amazon ISBN cover import — job, item and lookup-cache tables.
--
-- WHY A NEW MIGRATION: the feature needs persistent job/item state (resume an
-- interrupted run), an upload snapshot for before/after review, and a place to
-- remember verified ISBN -> ASIN/product matches so a resumed job never repeats
-- completed work. None of that belongs on `books`, and `books` itself is NOT
-- changed by this migration — the feature only ever writes
-- cover_image_url / cover_source / cover_checked_at there (see
-- backend/app/services/cover_import/store.py).
--
-- Nothing here is reachable from the storefront: RLS is enabled with no
-- policies, so only the service-role key (FastAPI backend) can read or write.
--
-- Run once in the Supabase SQL editor. Safe to re-run.

create extension if not exists "pgcrypto";

-- ---------------------------------------------------------------------------
-- Jobs — one row per uploaded CSV
-- ---------------------------------------------------------------------------
create table if not exists public.amazon_isbn_jobs (
  id uuid primary key default gen_random_uuid(),
  label text not null default '',
  filename text,
  status text not null default 'pending',
    -- preview | running | paused | interrupted | completed | cancelled | failed
  params jsonb not null default '{}'::jsonb,
  source_headers jsonb,
  missing_headers jsonb,
  total integer not null default 0,
  processed integer not null default 0,
  succeeded integer not null default 0,
  needs_review integer not null default 0,
  not_found integer not null default 0,
  failed integer not null default 0,
  skipped integer not null default 0,
  cursor_line integer not null default 0,
  token_fingerprint text,
  created_by text,
  error text,
  created_at timestamptz not null default now(),
  started_at timestamptz,
  finished_at timestamptz,
  updated_at timestamptz not null default now()
);

create index if not exists amazon_isbn_jobs_created_idx
  on public.amazon_isbn_jobs (created_at desc);

-- ---------------------------------------------------------------------------
-- Items (one row per CSV line, all 14 columns kept as text) + jobs table
-- follow. `books` is NOT altered by this migration.
-- ---------------------------------------------------------------------------
create table if not exists public.amazon_isbn_items (
  id uuid primary key default gen_random_uuid(),
  job_id uuid not null references public.amazon_isbn_jobs(id) on delete cascade,
  line_number integer not null,
  code text,
  isbn text,
  isbn10 text,
  category text,
  subject text,
  author text,
  title text,
  binding text,
  year text,
  publishers text,
  cur text,
  list_price text,
  conversion text,
  qty text,
  web_link text,
  source_domain text,
  status text not null default 'Pending',
  stage_detail text,
  verification text,
  review_reason text,
  attempts integer not null default 0,
  -- DB book this row maps to (matched by CODE => metadata.sku)
  book_id uuid,
  book_title text,
  book_author text,
  book_isbn text,
  matched_by text,               -- sku | isbn | null
  match_note text,
  previous_cover_url text,
  previous_cover_source text,
  -- what the source platform returned
  product_title text,
  product_author text,
  product_publisher text,
  product_year text,
  product_binding text,
  product_isbn text,
  product_asin text,
  product_url text,
  product_image_url text,
  match_via text,                -- amazon-search | amazon-dp | google-shop-assist
  candidates jsonb,
  temperature numeric,           -- average brightness 0-1 (placeholder detector)
  image_width integer,
  image_height integer,
  image_bytes integer,
  image_content_type text,
  -- our storage result
  uploaded_path text,
  new_cover_url text,
  upload_key text,
  error_message text,
  history jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  processed_at timestamptz,
  unique (job_id, line_number)
);

create index if not exists amazon_isbn_items_job_status_idx
  on public.amazon_isbn_items (job_id, status);
create index if not exists amazon_isbn_items_job_code_idx
  on public.amazon_isbn_items (job_id, code);

-- ---------------------------------------------------------------------------
-- Searches — verified marketplace results, reused by later jobs
-- ---------------------------------------------------------------------------
create table if not exists public.amazon_isbn_searches (
  isbn text not null,
  domain text not null,
  status text not null,            -- ok | not_found | blocked | error
  asin text,
  product_title text,
  product_author text,
  product_publisher text,
  product_year text,
  product_binding text,
  product_isbn text,
  product_url text,
  product_image_url text,
  match_via text,
  candidates jsonb,
  verified boolean not null default false,
  error text,
  job_id uuid,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (isbn, domain)
);

create index if not exists amazon_isbn_searches_status_idx
  on public.amazon_isbn_searches (status, updated_at desc);

-- ---------------------------------------------------------------------------
-- Lock it down: service role only (no anon/authenticated policies at all)
-- ---------------------------------------------------------------------------
alter table public.amazon_isbn_jobs enable row level security;
alter table public.amazon_isbn_items enable row level security;
alter table public.amazon_isbn_searches enable row level security;

comment on table public.amazon_isbn_jobs is
  'Resumable Amazon ISBN cover-import jobs (backend only; see docs/amazon-cover-import.md)';
comment on table public.amazon_isbn_items is
  'Per-CSV-line state of an Amazon ISBN cover-import job';
comment on table public.amazon_isbn_searches is
  'Verified ISBN -> Amazon product matches, reused by later jobs (reset a row to force a re-search)';
