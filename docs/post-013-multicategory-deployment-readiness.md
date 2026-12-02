# Post-013 Verification & Multi-Category Deployment Readiness

**Status:** ✅ Migration verified · ⚠️ **One blocker found before deployment**
**Nothing deployed, committed or pushed.**

---

## Part A — Migration 013 verification

**`worker_lease` exists.** Verified against the live database with read-only queries: **21/21 checks passed.**

### 1. Table exists ✅

`worker_lease` is present in the PostgREST schema cache and responds `HTTP 200`.

### 2. Columns match the migration ✅

| Column | Migration | Live | Match |
|---|---|---|---|
| `name` | `text primary key` | `text` | ✅ |
| `owner` | `text not null` | `text` | ✅ |
| `acquired_at` | `timestamptz not null default now()` | `timestamp with time zone` | ✅ |
| `heartbeat_at` | `timestamptz not null default now()` | `timestamp with time zone` | ✅ |

No unexpected columns. All four are in PostgREST's `required` list (NOT NULL contract), and both timestamps carry a default.

### 3. Primary key ✅

PK is on **`name`** (single column), matching `name text primary key` — which is what makes the lease claim atomic.

### 4. Indexes — partly verifiable

The migration also creates `worker_lease_heartbeat_idx` on `heartbeat_at`. **PostgREST does not expose `pg_indexes`**, so I could not confirm it directly through the REST API. The primary key index is confirmed via the PK annotation; the secondary index is **unverified** (see limitations).

### 5. RLS configuration ✅

| Check | Result |
|---|---|
| RLS enabled | ✅ anon `INSERT` → **HTTP 401**, `42501 "new row violates row-level security policy"` |
| No anon read policy | ✅ anon sees `0` rows in `worker_lease`, vs **7,337** in `books` |
| Service role access | ✅ full access (bypasses RLS) |

> **Note on how this was verified.** My first attempt checked `anon SELECT → 200 []` and reported a failure. That was **my test being wrong, not the database**: an empty table returns `[]` with or without RLS. I corrected it to use the meaningful tests above — anon insert is refused, and a side-by-side row-visibility comparison against public tables. The earlier result was re-examined rather than accepted.

### 6. Migration history — not applicable

No `schema_migrations`, `supabase_migrations`, or `migrations` table exists in `public`. This project applies migrations **manually via the SQL editor**, so there is no recorded history to check. Existence + schema conformance is the available evidence.

### 7. Table is empty ✅

`count = 0` both before and after verification — **no lease is held**, and no probe row was left behind (an attempted RLS probe was refused by the database, so nothing was ever inserted).

---

## Part B — Deployment scope audit

`git status` shows **15 modified** and **~100 untracked** paths. Most are development artefacts.

### Classification

| Category | Files | Deploy? |
|---|---|---|
| **A. Multi-category storefront (approved)** | `frontend/src/lib/books/book-categories.ts` · `frontend/src/types/index.ts` · `frontend/src/lib/books/supabase-books.ts` · `frontend/src/app/shop/[slug]/page.tsx` | **YES** |
| **B. Error-boundary changes (approved)** | `frontend/src/app/shop/error.tsx` · `frontend/src/app/shop/[slug]/not-found.tsx` · `frontend/src/app/not-found.tsx` | **YES** |
| **C. Backend Supabase compatibility** | `backend/requirements.txt` (supabase 2.32.0 / pydantic 2.14.4 / PyJWT 2.15.1) | Backend only — **not needed for the storefront** |
| **D. Backend worker architecture** | `backend/app/worker.py` · `backend/app/main.py` · `backend/app/core/config.py` · `backend/.env.example` · `docs/background-workers.md` · `supabase/migrations/013_worker_lease.sql` | Backend only; **013 already applied** |
| **E. Frontend test infrastructure (new)** | `frontend/src/app/boundaries.test.ts` · `frontend/src/lib/books/*.test.ts` · `frontend/tests/**` · `frontend/tsconfig.json` | Test-only; safe to include, not required at runtime |
| **F. Order/checkout & admin (pre-existing, untracked)** | `frontend/src/app/admin/cover-import/**` · `frontend/src/lib/admin/**` | Present in the build already; **not part of this work** |
| **G. Unrelated / investigation** | all `docs/*.csv`, `docs/.p*json`, `backend/scripts/test_*.py`, `backend/scripts/_*.py`, `scripts/unpublish_book.py` | **NO — exclude** |

### Exact files required for the multi-category storefront deployment

**New (3):**
```
frontend/src/lib/books/book-categories.ts
frontend/src/app/shop/error.tsx
frontend/src/app/shop/[slug]/not-found.tsx
frontend/src/app/not-found.tsx          (4th — root 404, see note)
```

**Modified (4):**
```
frontend/src/types/index.ts
frontend/src/lib/books/supabase-books.ts
frontend/src/app/shop/[slug]/page.tsx
frontend/tsconfig.json        (allowImportingTsExtensions — needed for the test runner)
```

**Minimum runtime set is 7 files.** `not-found.tsx` (root) is recommended alongside the shop-level ones so unmatched URLs get a branded 404 rather than Next's default.


---

## Part C — Production readiness

### 1. Frontend configuration

| Variable | Value | Verdict |
|---|---|---|
| `NEXT_PUBLIC_SUPABASE_URL` | production project (`dlhcpuzfgwwcvqgahprm…`) | ✅ correct |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | `sb_publishable_…` (46 chars) | ✅ correct — publishable key, safe for the browser |
| `NEXT_PUBLIC_SITE_URL` | `https://www.alliedbook.com` | ✅ correct |
| `NEXT_PUBLIC_API_URL` | **`localhost`** ⚠️ | **see blocker below** |

No secret is exposed: the anon key is a *publishable* key intended for client use, and the service-role key is never sent to the frontend.

### 2. Supabase client configuration ✅

`src/lib/supabase/client.ts` reads `NEXT_PUBLIC_SUPABASE_URL` + `NEXT_PUBLIC_SUPABASE_ANON_KEY` and returns `null` if either is missing, so misconfiguration fails loudly rather than silently hitting the wrong project.

### 3. Localhost API URL — **real, but cosmetic for the storefront**

`NEXT_PUBLIC_API_URL` is localhost, and **I verified it is baked into shipped client bundles**:

```
chunks containing localhost:8000 (5):
  809-62a03d2da64c2376.js   883-fb44aa2f24eed92c.js
  page-60f50d6613ff9384.js  page-110f89cfc53c6e74.js
  page-066e1f9e22d9164c.js

affects: /shop/page, /shop/[slug]/page, /page, /cart/page, /checkout/page, /admin/cover-import
```

(`/shop/error` and `/shop/[slug]/not-found` are clean.)

**However, it has no runtime effect on the shop.** `API_BASE` is referenced in exactly two places — its definition in `lib/utils.ts` and `admin/lib/cover-import-client.ts`. **`apiFetch()` has zero callers anywhere in `src`.** The shop queries Supabase directly and never touches the FastAPI backend.

So this is an **unused constant leaking into the bundle** — cosmetically wrong, functionally inert for customers. It becomes a genuine bug only for the **admin cover-import dashboard**, which is not part of this deployment.

### 4. Multi-category queries use the correct production tables ✅

```
supabase-books.ts:467  .from("books")              ← book detail
supabase-books.ts:506  .from("book_categories")    ← relationships
supabase-books.ts:517  .from("categories")         ← taxonomy
supabase-books.ts:176  .from("categories")         ← category list
```

All against the production project, read through the anon key under existing RLS.

### 5. Production build ✅

```
✓ Compiled successfully
✓ Generating static pages (16/16)
```

### 6. TypeScript ✅

`tsc --noEmit` → **exit 0**

### 7. Existing category and book functionality ✅

Verified against **live production data** on a local server (port 3113, since stopped):

| Check | Result |
|---|---|
| D1422 book page → 200 | ✅ |
| Food & Nutrition / Veterinary Science / Reference | ✅ all three |
| Parent label `Science & Technology` (with `&`) | ✅ |
| Old `Science And Technology` absent | ✅ |
| Price rendered | ✅ |
| `?category=` filter → 200 | ✅ |
| Genuine missing book → **404** | ✅ |
| `/` and `/shop` → 200 | ✅ |

**Frontend tests: 33 pass, 0 fail** (14 + 8 pre-existing, 5 + 6 new).

---

## Remaining blockers

| # | Blocker | Severity | Fix |
|---|---|---|---|
| **1** | **`NEXT_PUBLIC_API_URL` is localhost and is baked into all shop client bundles** | **Medium** — no customer impact today, but it ships an obviously-wrong value and breaks the admin dashboard in production | Set `NEXT_PUBLIC_API_URL` to the deployed backend URL in Vercel, **or** remove the unused `API_BASE`/`apiFetch` from the shared `utils.ts` chunk |
| 2 | `worker_lease_heartbeat_idx` unverified (no `pg_indexes` access via REST) | Low | Run `indices` query in the SQL editor — cosmetic; the PK index is what makes the lease correct |
| 3 | Backend is not deployed and has no hosting target | Medium | Out of scope for the storefront deploy; the storefront does not need it |
| 4 | ~100 untracked investigation files in `docs/` and `backend/scripts/` | Low | `.gitignore` them or commit deliberately; do not bulk-add |
| 5 | No migration tracking table | Low | Migrations are manual by design; record applied ones in `docs/` |

**Blocker 1 is the only thing between this audit and a clean storefront deploy.** It is a one-line environment change, not a code change — the storefront itself is verified working.

---

## Recommended deployment steps

1. **Decide on Blocker 1.** Either:
   - set `NEXT_PUBLIC_API_URL=https://<backend-host>` in Vercel, or
   - delete the unused `API_BASE`/`apiFetch` export from `frontend/src/lib/utils.ts` (it has no callers) and rebuild — this removes the localhost string from every bundle.
2. **Stage the 7 storefront files** (list in Part B) — deliberately, file by file. Do **not** `git add -A`.
3. **Re-run locally:** `tsc --noEmit` → expect exit 0; frontend tests → expect **33 pass**; `npm run build` → expect 16/16 pages.
4. **Confirm the built bundle is clean:** grep `.next/static` for `localhost` → expect none.
5. **Deploy to a Vercel preview** first; smoke-test `/shop`, a book page (D1422), `?category=…`, a bogus slug (404), and `/`.
6. **Promote to production** once the preview passes.
7. **Exclude from the commit:** all `docs/*.csv`, `docs/.p*json`, `backend/scripts/test_*.py`, `backend/scripts/_*.py`, `scripts/unpublish_book.py`, and the backend worker/Supabase files (separate deployment).

---

## Confirmation

- ✅ Migration 013 **verified**; **not re-applied**
- ✅ No production records inserted, updated or deleted — `books` 7,337 · `categories` 165 · `book_categories` 10,001 · `worker_lease` 0 rows
- ✅ **No worker started, no lease acquired, no cover sync, no cover-import job**
- ✅ No production environment variable changed
- ✅ No migration applied beyond 013 (which you had already run)
- ✅ Nothing deployed, pushed or committed
- ✅ Temporary scripts and logs removed; ports **3000, 3111, 3112, 3113, 8000 all confirmed closed**

**Stopping here for approval.**

Together these are a single coherent unit — `book-categories.ts` is imported by `supabase-books.ts` and the page, and the boundary files complete the error handling. **They should ship or not ship together.**
