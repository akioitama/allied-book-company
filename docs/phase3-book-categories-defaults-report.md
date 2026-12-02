# Phase 3 — Correct `book_categories` Defaults: Report

**Status:** ✅ Migration prepared and validated. **Not applied.** Awaiting approval.

---

## 1. Exact schema findings

Read from the live PostgREST OpenAPI definition for `dlhcpuzfgwwcvqgahprm.supabase.co`.

### Columns

| Column | Type | Default | Nullable | Key |
|---|---|---|---|---|
| `book_id` | `uuid` | — | **NOT NULL** | **PK (part)**, FK → `books.id` |
| `category_id` | `uuid` | — | **NOT NULL** | **PK (part)**, FK → `categories.id` |
| `id` | `uuid` | **none** ⚠️ | yes | — |
| `created_at` | `timestamptz` | **none** ⚠️ | yes | — |

### The primary key is NOT on `id`

This is the key correction to the earlier assumption. PostgREST marks both `book_id` and `category_id` as `This is a Primary Key.<pk/>`:

```
book_id      "This is a Primary Key.<pk/> ... Foreign Key to books.id"
category_id  "This is a Primary Key.<pk/> ... Foreign Key to categories.id"
id           (no key annotation)
```

So the primary key is **composite `(book_id, category_id)`**, named `book_categories_pkey` — exactly the constraint that rejected the duplicate in the Phase 2 probe. **There is no `id` primary key to preserve or remove.** Migration `012` must respect this, and does.

### Defaults — proof they are missing

| Column | OpenAPI `default` |
|---|---|
| `books.id` | `gen_random_uuid` ✅ |
| `book_categories.id` | **absent** ⚠️ |
| `book_categories.created_at` | **absent** ⚠️ |

The contrast with `books.id` proves the detection method works: the columns really are `uuid` / `timestamptz`, but their defaults were never applied.

### Constraints actually present

| Constraint | Status |
|---|---|
| `book_categories_pkey` on `(book_id, category_id)` | ✅ enforced (rejected a duplicate, `23505`, in Phase 2) |
| FK `book_id` → `books.id` | ✅ enforced (rejected an unknown book, `23503`) |
| FK `category_id` → `categories.id` | ✅ present |
| `book_categories_book_category_key` (unique index from 011) | ❌ **absent** — uniqueness comes from the PK instead |
| RLS + `book_categories_read` SELECT policy | ✅ anon can SELECT |

---

## 2. Root cause

Migration 011 declared the table with `id uuid primary key default gen_random_uuid()`. **On this database the table already existed** — created outside version control, with a composite PK and plain `id`/`created_at` columns. Therefore:

- `create table if not exists` → **did nothing**
- `alter table ... add column if not exists id uuid` → **did nothing** (column already existed)

The `DEFAULT` clauses exist only inside the `create table` statement, so they were **never applied**. 011's backfill `update ... set id = gen_random_uuid() where id is null` ran *before* the 6,936 rows existed, and those rows were then created by 011's own `INSERT`, which omits `id`/`created_at` and relied on the defaults that were never set. Result: every row NULL.

---

## 3. Proposed SQL migration

`supabase/migrations/012_fix_book_categories_defaults.sql`

| Step | Statement | Guard |
|---|---|---|
| 1 | `alter column id set default gen_random_uuid()` | in `DO` block, only if column exists **and** is `uuid` |
| 2 | `alter column created_at set default now()` | in `DO` block, only if column is `timestamp%` |
| 3 | `update ... set id = gen_random_uuid() where id is null` | NULL cells only |
| 4 | `update ... set created_at = now() where created_at is null` | NULL cells only |
| 5 | `alter column id set not null` | after backfill — cannot fail |
| 6 | `alter column created_at set not null` | after backfill — cannot fail |
| 7 | `create unique index if not exists` ×1, `create index if not exists` ×2 | idempotent |

**Deliberately absent:** any `DROP`, `TRUNCATE`, `DELETE`, `CREATE TABLE`, primary-key change, RLS/policy/grant change, or reference to `books`/`categories`. All verified mechanically (§6).

Steps 5–6 are the safety rail: they make it **impossible** for a future insert to write NULL again, which is what protects the importer.

---

## 4. Number of NULL values to backfill

| Column | NULL rows | Total rows |
|---|---|---|
| `id` | **6,936** | 6,936 |
| `created_at` | **6,936** | 6,936 |

**Every single row.** The backfill touches all 6,936 rows — but only the two bookkeeping columns. The `(book_id, category_id)` key of every row is never written, so no relationship can be created, duplicated or deleted.

---

## 5. Existing constraint definitions

Confirmed intact and untouched by `012`:

- **PK:** `book_categories_pkey` — composite `(book_id, category_id)`, preserved verbatim.
- **FKs:** `book_id` → `books.id`, `category_id` → `categories.id`, both preserved.

---

## 6. Tests and validation results

### `test_migration_012` — **38 passed · 0 failed**

**Static analysis of the SQL** (comments stripped first):
- 11 destructive-statement checks — none found
- exactly **2** `UPDATE` statements; each touches **only** `id` or `created_at`, each guarded by `WHERE <col> is null`
- both defaults set inside guarded `DO` blocks (2 blocks total)
- `NOT NULL` proven to appear **after** the backfill in statement order, for both columns
- all indexes use `IF NOT EXISTS`
- **no** primary-key drop or add
- **no** RLS / policy / grant / revoke changes

**Live-database assumption checks** — every premise the migration relies on, re-read from production:
- `id` is `uuid` ✅ · `created_at` is `timestamptz` ✅
- neither currently has a default ✅ (and `books.id` does — proving the detector works)
- live NULL counts are 6,936 / 6,936, equal to the total row count ✅

### Confirmation the migration cannot damage data

| Risk | How it is prevented |
|---|---|
| Deletes relationships | no `DELETE`/`TRUNCATE` in the file |
| Creates duplicate relationships | only `UPDATE`s on two bookkeeping columns; the composite PK still rejects duplicates |
| Modifies books | no statement references `books` (asserted) |
| Modifies categories | no statement references `categories` (asserted) |
| Modifies covers / prices / stock | those live in `books`; untouched |
| Loses the PK | no PK statement at all; the composite PK on `(book_id, category_id)` stays |

### Future inserts populate both columns automatically

Once steps 1–2 run, `INSERT INTO book_categories (book_id, category_id) VALUES (...)` receives `gen_random_uuid()` and `now()` from the column defaults — exactly what the importer sends, since it omits both columns. The `NOT NULL` added in steps 5–6 guarantees a loud failure rather than a silent NULL if a default were ever lost again.

Verification query (H) at the bottom of the migration proves this end-to-end with a throwaway row that is deleted immediately.

### Full regression suite — all green

| Suite | Exit | Checks |
|---|---|---|
| `test_migration_012` | ✅ 0 | 38 |
| `test_import_book_categories` | ✅ 0 | 37 |
| `test_book_categories` | ✅ 0 | 30 |
| `test_strict_verification` | ✅ 0 | 102 |
| `test_phase2_verification` | ✅ 0 | 69 |
| `test_phase6_amazon_isbn` | ✅ 0 | 31 |
| `test_google_quota` | ✅ 0 | 59 |
| `test_eligibility_rules` | ✅ 0 | 49 |
| `test_sources_api` | ✅ 0 | 21 |

---

## 7. Files changed

| File | Change |
|---|---|
| `supabase/migrations/012_fix_book_categories_defaults.sql` | **NEW** — corrective migration + verification block |
| `backend/scripts/test_migration_012.py` | **NEW** — 38 checks |
| `docs/phase3-book-categories-defaults-report.md` | **NEW** (this file) |

No application code was changed.

---

## 8. Confirmation that nothing was applied or modified

| Check | Before | After |
|---|---|---|
| `books` | 7,337 | **7,337** ✅ |
| `categories` | 165 | **165** ✅ |
| `book_categories` | 6,936 | **6,936** ✅ |
| `amazon-isbn` covers | 5,330 | **5,330** ✅ |
| `id` NULLs | 6,936 | **6,936** ✅ still awaiting backfill |
| `created_at` NULLs | 6,936 | **6,936** ✅ still awaiting backfill |

- ❌ Migration 012 **not applied**
- ❌ Category importer **not run**
- ❌ No production insert or update
- ❌ No category assignments modified
- ❌ No categories created
- ❌ Nothing committed, pushed, deployed or restarted

**Limitation disclosed:** Docker Desktop is not running on this machine and no local psql/PG client is installed, so I could **not execute** the migration against a throwaway PostgreSQL. Validation is therefore static SQL analysis plus live-schema assumption checking — strong, but not equal to a live execution. I did not take a shortcut to obtain one, because that would have meant writing to production, which you prohibited.

---

## Recommended next step

1. **Run `012_fix_book_categories_defaults.sql`** in the Supabase SQL editor.
2. **Run verification (A)–(H)** at the bottom of the file — especially (B), which must show `null_ids = 0`, and (H), which proves the defaults fire on insert.
3. **Then approve the importer** (`import_book_categories.py --write`) for the 3,065 assignments.

**Stopping here.** Migration 012 is written but not applied. Awaiting your approval.

- **RLS:** enabled, with the `book_categories_read` SELECT policy.
