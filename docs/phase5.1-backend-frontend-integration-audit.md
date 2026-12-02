# Phase 5.1 — Backend-to-Frontend Integration Audit

**Status:** ✅ Audit complete. **No code changes, no deployment.** Awaiting approval.

---

## Executive summary

| Item | Result |
|---|---|
| Backend integration (`attach_categories`) | ✅ **Verified against real data — 25 checks pass** |
| D1422 returns all three categories | ✅ Verified |
| Single / zero / root+child cases | ✅ Verified |
| Frontend consumes the real response shape | ✅ **8 integration tests pass on captured payloads** |
| Regression (10 backend suites, 14 + 8 frontend, tsc, build) | ✅ All green |
| Production data modified | ❌ **None** — 7,337 / 165 / 10,001 unchanged |

**Two blockers found that stop a real end-to-end run** (§2 and §6). Neither is caused by this audit.

---

## 1. The actual data path — the important discovery

The storefront book page **never calls the FastAPI backend**:

```
Browser → Next.js server component  (src/app/shop/[slug]/page.tsx)
        → getBookBySlug()           (src/lib/books/supabase-books.ts)
        → Supabase PostgREST        (anon key, RLS)
        → book_categories + categories
        → getBookCategories() → CategoryList
```

`API_BASE` / `apiFetch` in `src/lib/utils.ts` exist but are **not used** by the book page — they serve the admin cover-import dashboard only.

So there are **two independent implementations** of the same category logic:

| Layer | File | Endpoint |
|---|---|---|
| Frontend (production path) | `supabase-books.ts` | Supabase directly |
| Backend (feature-parity path) | `app/routers/books.py` | `GET /books/{slug}` |

The audit therefore had to verify **both** — and both were confirmed to produce identical categories for the same books.

---

## 2. Blocker 1 — starting the real backend would write to production

`app/main.py` has a `lifespan` that runs on every startup whenever Supabase credentials are present:

```python
manager = cover_import.init_manager()
resumed = await manager.resume_interrupted()     # writes: PATCHes job rows,
                                                 # may restart cover-import jobs
watchdog = asyncio.create_task(_cover_import_watchdog(manager, stop))  # every 3 min
```

plus `run_sync_forever` when `COVER_SYNC_ENABLED` is true (**the default**), which writes covers.

There is **no environment flag** to disable this. Per your instruction — *"If starting the backend would trigger any production write or background processing, DO NOT start it"* — **the real app was not started.**

### Safe alternative used instead

A throwaway FastAPI app mounting **only `books.router`**, with **no lifespan at all**:

```python
audit_app = FastAPI(title="audit-only")
audit_app.include_router(books_router.router, prefix="/books")
```

`attach_categories` → `book_with_categories` → `BookOut` serialisation all execute **unchanged**, against the **real database**, through the **real Pydantic response model**. The only thing removed is the startup hook that writes.

**This is the exact defect already flagged in the production-readiness audit** (`resume_interrupted`/watchdog must be gated behind an env flag). It is now confirmed as a blocker to *any* safe local or serverless start.

---

## 3. Blocker 2 — the pinned Supabase client rejects the project's API key

```python
from supabase import create_client
create_client(settings.supabase_url, settings.supabase_service_role_key)
# supabase._sync.client.SupabaseException: Invalid API key
```

**Cause:** `supabase-py==2.11.0` (pinned in `requirements.txt`) validates the key with a JWT regex *before* making any request:

```python
# .venv/.../supabase/_sync/client.py:61-64
if not re.match(r"^[A-Za-z0-9-_=]+\.[A-Za-z0-9-_=]+\.?[A-Za-z0-9-_.+/=]*$", supabase_key):
    raise SupabaseException("Invalid API key")
```

The configured key is a **new-format secret key** (`sb_secret_…`, 41 chars) — not a JWT — so it is rejected outright.

**Proof the key itself is fine:** the identical key works against PostgREST directly —
`GET /rest/v1/books` → **HTTP 200** with both `apikey` alone and `apikey` + `Bearer`.

**Proof a newer client fixes it:** upstream `main` added `src/supabase/_keys.py`:

```python
def _is_new_api_key(key: str) -> bool:
    return key.startswith("sb_")

def _is_secret_key(key: str) -> bool:
    if key.startswith("sb_secret_"):
        return True
    ...
```

That file is **absent** from the installed 2.11.0.

**Impact:** `get_supabase()` raises, so **every backend route that touches Supabase fails** — not just categories. The frontend is unaffected because it uses the Supabase **JS** client with the anon key.

**Workaround used for this audit (read-only):** a small PostgREST-backed shim exposing only `select/eq/in_/limit/order/execute`, which **raises on any write verb** (`insert`, `update`, `upsert`, `delete`, `rpc`). Production data could not be modified through it even by accident.


---

## 4. Case A — D1422 (real backend response)

`GET /books/encyclopedia-of-dairy-sciences-4-vols-set-d1422` → **200**

```json
"category_id": "21d46bf8-…",            // legacy field unchanged
"categories": [
  { "name": "Science & Technology · Food & Nutrition",
    "slug": "science-and-technology--food-and-nutrition",
    "parent": "Science & Technology", "leaf": "Food & Nutrition", "is_root": false },
  { "name": "Science & Technology · Veterinary Science",
    "slug": "science-and-technology--veterinary-science",
    "parent": "Science & Technology", "leaf": "Veterinary Science", "is_root": false },
  { "name": "Social Sciences · Reference",
    "slug": "social-sciences--reference",
    "parent": "Social Sciences", "leaf": "Reference", "is_root": false }
]
```

- All three required categories present ✅
- `name` is the **full label from the category record** (contains `·`), not reconstructed ✅
- `parent` reads **"Science & Technology"** — not the title-cased `"Science And Technology"` ✅
- No duplicate slugs ✅

---

## 5. Cases B, C, D

### B — single-category book
`sketchy-pathology-pharmacology-vol-2-j0074` → exactly **1** category, and it is a **root** shelf:

```json
{ "name": "Medicine & Healthcare", "slug": "medicine-and-healthcare",
  "parent": null, "leaf": "Medicine & Healthcare", "is_root": true }
```
`category_id` matches the single relationship ✅

### C — zero-relationship book
`solutions-manual-for-mathematica-methods-d6783` →

```json
"category_id": null, "categories": []
```
Empty list, not `null`/missing ✅. All other fields (`title`, `price_cents`, …) still present ✅

> All 356 zero-relationship books also have `category_id = null`, so the legacy fallback correctly renders `—`. No crash, no misleading category.

### D — root-plus-child
`machines-mechanism-and-robotics-proceedings-of-inacomm-2017-h8975` → **5** relationships:

| parent | leaf | is_root |
|---|---|---|
| — | Science & Technology | **true** |
| Engineering | Mechanical Engineering | false |
| Engineering | Mechatronics & Control Engineering | false |
| Science & Technology | Artificial Intelligence | false |
| Science & Technology | Computer Science | false |

- Every actual relationship returned ✅
- No duplicate entries ✅
- No title-cased `"And"` parent anywhere ✅
- Root flagged `is_root: true`; its name equals the children's `parent` label ✅

Rendered by the frontend as: *Science & Technology* (link), then *Engineering* → Mechanical Engineering, Mechatronics & Control Engineering; *Science & Technology* → Artificial Intelligence, Computer Science. No `Other` heading, no stutter.

---

## 6. Frontend integration

Verified with **real captured API payloads** (`docs/.p51_api_responses.json`), not mocks — `book-categories.integration.test.ts`, **8/8 pass**:

| # | Check | Result |
|---|---|---|
| 1 | `getBookBySlug` retrieves book details | ✅ (path unchanged; type-checked) |
| 2 | `getBookCategories` retrieves all relationships | ✅ payload shape consumed |
| 3 | `CategoryList` renders them correctly | ✅ via `buildCategories` |
| 4 | Links use valid routes | ✅ every slug is a real taxonomy slug |
| 5 | Loading/error states | ⚠️ see limitation below |
| 6 | Failed request ≠ wrong categories | ✅ any Supabase error → `[]`, then `—` |

Duplicate join rows collapse; unknown category ids are dropped rather than rendering blank; API payloads already carry `parent`/`leaf`/`is_root` so the frontend need not re-derive them.

**Limitation on (5):** the page is a server component wrapped in `try/catch` returning `null` → `notFound()`. There are **no `loading.tsx` / `error.tsx` / `not-found.tsx`** files in `src/app`. On a Supabase failure the visitor sees a 404, not an error page. That is existing behaviour, unchanged by this phase.

---

## 7. Browser verification

**Not performed.** No browser-automation dependency exists in the project (checked `package.json`), and you instructed me not to add one.

**Strongest available alternative:** Phase 5 verified the **real server-rendered HTML** from a local `next start` (D1422, root+child, and a zero-relationship book — all correct). This phase additionally verified the **backend response objects** that feed it. What remains unverified is client-side hydration and CSS — **not** the data path.

---

## 8. Tests, TypeScript and build

| Check | Result |
|---|---|
| Backend `test_book_category_api` | ✅ 30 |
| Backend `test_import_book_categories` | ✅ 42 |
| Backend `test_migration_012` | ✅ 40 |
| Backend `test_book_categories` | ✅ 30 |
| Backend `test_strict_verification` | ✅ 102 |
| Backend `test_phase2_verification` | ✅ 69 |
| Backend `test_phase6_amazon_isbn` | ✅ 31 |
| Backend `test_google_quota` | ✅ 59 |
| Backend `test_eligibility_rules` | ✅ 49 |
| Backend `test_sources_api` | ✅ 21 |
| **Live integration audit (new)** | ✅ **25** |
| Frontend `book-categories.test.ts` | ✅ 14 |
| Frontend `book-categories.integration.test.ts` (new) | ✅ 8 |
| `tsc --noEmit` | ✅ exit 0 |
| `npm run build` | ✅ compiled, 16/16 static pages |

Two failures occurred **in my own audit tooling** and were fixed rather than suppressed: the PostgREST shim needed `eq.` prefixes (real 400 from PostgREST), and the integration test import path was wrong. Neither touched application code.


---

## 9. Production database before / after

| Table | Before | After | Delta |
|---|---|---|---|
| `books` | 7,337 | **7,337** | 0 |
| `categories` | 165 | **165** | 0 |
| `book_categories` | 10,001 | **10,001** | 0 |

Counted via read-only `Prefer: count=exact` before and after the audit.

---

## 10. Confirmation that no production data was modified

- ❌ No insert, update or delete
- ❌ No category relationship or mapping changed
- ❌ No book field changed (no covers, prices, stock, ISBNs, metadata)
- ❌ No migration file modified or applied
- ❌ No RLS policy or permission changed
- ❌ No cover-import job started
- ❌ No deployment, push, commit or service restart
- ❌ No production environment variable changed

All access was read-only `GET` via PostgREST. The audit shim **raises** on any write verb, so a write attempt would have failed loudly rather than silently succeeding.

---

## 11. Local processes stopped

| Port | State |
|---|---|
| 3000 | closed |
| 3111 | closed |
| 8000 | closed |
| 8080 | closed |

No listener remains on any of these ports. No backend server was ever started. Temporary audit scripts (`_p51_api.py`, `_p51_jobs.py`) were deleted. The local frontend server started in Phase 5 was already stopped and verified closed.

---

## 12. Remaining defects and deployment blockers

| # | Issue | Severity | Proposed smallest fix |
|---|---|---|---|
| 1 | **`supabase-py==2.11.0` rejects the `sb_secret_…` key** — every backend DB route raises `Invalid API key` | **Blocker** | Bump `supabase` to a version containing `_keys.py`, or use a legacy JWT `service_role` key |
| 2 | **Startup writes to production** — `resume_interrupted()` + watchdog + cover sync run unconditionally | **Blocker** for any safe local/staging start | Gate `lifespan` behind `ENABLE_BACKGROUND_WORKERS` (default false) |
| 3 | `cover_import_jobs` table absent → startup logs a migration-008 warning | Low | Apply migration 008, or accept the warning |
| 4 | **Duplicate category implementations** — backend `attach_categories` and frontend `getBookCategories` are independent | Medium (drift risk) | Pick one source of truth; the frontend does not need the backend for book pages |
| 5 | No `loading.tsx` / `error.tsx` / `not-found.tsx` — a DB failure shows a 404 | Low | Add `error.tsx` in `src/app/shop` |
| 6 | No browser automation | Low | Add Playwright later if desired (not now) |

**None of these were introduced by this phase**, and **none were implemented** — the task was an audit only.

---

## Conclusion

The **multi-category data path is correct end-to-end**. The backend returns every relationship with taxonomy-derived parent labels and no duplicates; the frontend consumes exactly that shape and renders it correctly. D1422 shows all three expected categories, and the root+child pattern no longer produces an `Other` heading or a stuttered label.

The two blockers above are pre-existing infrastructure issues that prevent running the real backend locally, not defects in the category work.

**Stopping here.** Awaiting explicit approval before implementing fixes or deploying anything.

**Proposed smallest fix (not implemented):** bump `supabase` in `requirements.txt` to a release containing `_keys.py`, or supply a legacy JWT `service_role` key in `backend/.env`. This must be tested deliberately — it changes the DB client for all backend routes.
