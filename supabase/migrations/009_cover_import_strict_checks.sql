-- Strict six-field verification: per-field results of the gate that decides
-- whether a candidate may be applied without a human. `candidates` already
-- exists in 008; this is the companion column that records *why* a row was
-- auto-applied or held for approval. Safe to re-run.
alter table public.amazon_isbn_items
  add column if not exists strict_checks jsonb;

comment on column public.amazon_isbn_items.strict_checks is
  'Per-field result of the strict gate (isbn / title_exact / author / publisher / year / edition / binding)';
