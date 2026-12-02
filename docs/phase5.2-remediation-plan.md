# Phase 5.2 — Remediation Plan & Deployment Readiness Assessment

**Status:** ✅ Planning only. **No code, dependency, or database changes made.**

---

## 1. Executive summary

The multi-category storefront feature is **functionally correct and ready**. Two **backend infrastructure defects** block deploying the API, and both predate the category work:

1. **`supabase-py==2.11.0` rejects the project's `sb_secret_…` key** — every backend database route raises before making a request. A working upgrade target was identified by inspecting published wheels: **every release from 2.16.0 onward removes the JWT-shape check**.
2. **Backend startup runs production background work unconditionally** — `resume_interrupted()` writes job rows, a watchdog polls every 3 minutes, and `run_sync_forever` writes covers by default.

A **new constraint discovered in this phase** affects the upgrade path: the backend virtualenv runs **Python 3.10.0**, but `supabase>=2.34.1` requires **Python ≥3.11**. This narrows the safe upgrade window.

**Bottom line:** the storefront feature could ship today; the backend cannot, and the upgrade must be treated as its own phase with rollback.

---

## 2. The six confirmed outstanding defects

### Defect 1 — Supabase client rejects the production API key

| Field | Detail |
|---|---|
| **Problem** | `create_client()` raises `SupabaseException("Invalid API key")` for an `sb_secret_…` key because 2.11.0 validates the key against a JWT regex **before** any HTTP request |
| **Affected** | `backend/requirements.txt`; `backend/app/core/supabase_client.py`; **every** route using `get_supabase()` — `books`, `categories`, `orders`, `memberships`, `admin`, `order_service`, `book_category_lookup` |
| **Production impact** | **Yes — total.** All backend DB access fails. The storefront is unaffected (it uses the Supabase **JS** client) |
| **Severity** | **Critical** |
| **Root cause** | Pinned dependency predates Supabase's new API-key format. Validation: `re.match(r"^[A-Za-z0-9-_=]+\.[A-Za-z0-9-_=]+\.?…$", key)` |
| **Smallest fix** | Bump `supabase` to a release ≥2.16.0 (see §4) |
| **Side effects** | Swaps `gotrue`→`supabase-auth`, `supafunc`→`supabase-functions`, bumps `postgrest`/`realtime`/`storage3`; client object shape changes slightly |
| **Testing** | Import check, `create_client` smoke test, then every route against read-only queries; RPC `decrement_book_stock` |
| **Migration required** | **No** |
| **Deployment required** | **Yes** |

### Defect 2 — Backend startup performs production writes

| Field | Detail |
|---|---|
| **Problem** | `lifespan` calls `manager.resume_interrupted()` (PATCHes job rows, can restart auto-start cover imports), starts a 3-minute watchdog, and starts `run_sync_forever` when `COVER_SYNC_ENABLED` (default **true**) |
| **Affected** | `backend/app/main.py`; `app/services/cover_pipeline.py`; `app/services/cover_import/jobs.py`; `app/core/config.py` |
| **Production impact** | **Yes.** Every process start mutates job state; on serverless/multi-instance hosting each instance would start its own watchdog → duplicate workers |
| **Severity** | **Critical** |
| **Root cause** | Background work is coupled to process startup with no opt-in flag and no single-writer guard |
| **Smallest fix** | Gate the whole `lifespan` background block behind `ENABLE_BACKGROUND_WORKERS` (default **false**), and log the decision |
| **Side effects** | Cover sync stops running automatically unless enabled — must be turned on deliberately in the worker environment |
| **Testing** | Startup with flag unset → zero writes (assert no PATCH/POST); flag set → workers start; log line in both cases |
| **Migration required** | **No** |
| **Deployment required** | **Yes** |

### Defect 3 — `cover_import_jobs` table absent

| Field | Detail |
|---|---|
| **Problem** | `GET /rest/v1/cover_import_jobs` → **HTTP 404** `PGRST205`; `resume_interrupted()` fails and logs a "run migration 008" warning |
| **Affected** | `supabase/migrations/008_amazon_isbn_cover_jobs.sql` (written, apparently not applied); `main.py` startup; `/admin/cover-import` |
| **Production impact** | **Partial.** Admin cover-import dashboard cannot function; startup logs a warning but does not crash |
| **Severity** | **Medium** |
| **Root cause** | Migration 008 not applied to this Supabase project |
| **Smallest fix** | Apply migration 008, **or** accept the warning if cover import is not yet used |
| **Side effects** | Creates new tables; affects only the admin dashboard |
| **Testing** | Table exists; `resume_interrupted()` runs without exception; dashboard loads |
| **Migration required** | **Yes** (008) |

### Defect 4 — Two independent category implementations

| Field | Detail |
|---|---|
| **Problem** | `getBookCategories()` (frontend, direct Supabase) and `attach_categories()` (backend) both derive parent/leaf from the taxonomy — separately |
| **Affected** | `frontend/src/lib/books/{book-categories,supabase-books}.ts`; `backend/app/services/book_category_lookup.py` |
| **Production impact** | **None today** — verified to agree on identical inputs (Phase 5.1) |
| **Severity** | **Medium** (drift risk, not a current bug) |
| **Root cause** | The storefront never adopted the API; the backend was written in parallel for feature parity |
| **Smallest fix** | Document the pairing + add a shared-conformance test with **identical fixtures** in both suites (no refactor) |
| **Side effects** | None — tests only |
| **Testing** | One fixture asserted by both the Python and TS suites |
| **Migration required** | **No** |
| **Deployment required** | **No** (test-only) |

### Defect 5 — No `error.tsx` / `not-found.tsx` / `loading.tsx`

| Field | Detail |
|---|---|
| **Problem** | `src/app` contains **only `layout.tsx`** (verified). A DB failure in `getBook` is swallowed and returns `null` → `notFound()` → **404**, so a temporary outage looks like "this book does not exist" |
| **Affected** | `frontend/src/app/shop/[slug]/page.tsx` (`getBook` catch block); the `src/app` route tree |
| **Production impact** | **Yes — customer-facing.** Wrong status code, bad SEO (crawlers de-index on 404), no recovery affordance |
| **Severity** | **High** |
| **Root cause** | The `catch` returns `null`, conflating "not found" with "lookup failed"; no error boundary exists |
| **Smallest fix** | Re-throw genuine failures from `getBook`; add `src/app/shop/error.tsx` and `src/app/shop/[slug]/not-found.tsx` |
| **Side effects** | A DB outage now shows an error page instead of 404; needs a branded, non-technical message |
| **Testing** | Force a Supabase error → error page + appropriate status; unknown slug → 404 page; normal page unchanged |
| **Migration required** | **No** |
| **Deployment required** | **Yes** |

### Defect 6 — No browser automation

| Field | Detail |
|---|---|
| **Problem** | No E2E tooling; rendered output verified only via server-rendered HTML + unit/integration tests |
| **Affected** | Repo tooling (`frontend/package.json`) |
| **Production impact** | **None** — test-coverage gap |
| **Severity** | **Low** |
| **Root cause** | Never set up; out of scope so far |
| **Smallest fix** | Add Playwright later, one smoke spec for a book page |
| **Side effects** | New dev dependency + CI time |
| **Testing** | N/A (this *is* the testing) |
| **Migration required** | **No** |
| **Deployment required** | **No** |

---

## 3. Severity and priority table

| # | Defect | Severity | Priority | Blocks storefront? | Blocks backend? | Needs migration? | Needs deploy? |
|---|---|---|---|---|---|---|---|
| 1 | Supabase client rejects key | **Critical** | **P0** | No | **Yes** | No | Yes |
| 2 | Startup writes to production | **Critical** | **P0** | No | **Yes** | No | Yes |
| 5 | No error boundary | **High** | **P1** | No (degrades) | No | No | Yes |
| 3 | `cover_import_jobs` missing | **Medium** | **P2** | No | Partial | Yes | Conditional |
| 4 | Duplicate category logic | **Medium** | **P2** | No | No | No | No |
| 6 | No browser automation | **Low** | **P3** | No | No | No | No |

**Priority rationale:** each P0 independently prevents a safe backend deployment. P1 is customer-visible on failure but does not block a healthy deploy. P2/P3 are quality and hygiene.


---

## 4. Supabase client compatibility findings

### 4.1 Which versions accept the new key format

Determined by downloading each published wheel from PyPI and inspecting `supabase/_sync/client.py` — **no package was installed**.

| Version | JWT-shape check on key | `create_client` present | `requires_python` |
|---|---|---|---|
| 2.11.0 (current) | ❌ **present → rejects `sb_`** | ✅ | `>=3.9,<4.0` |
| 2.12.0 | ❌ present | ✅ | `>=3.9,<4.0` |
| 2.14.0 | ❌ present | ✅ | `>=3.9,<4.0` |
| 2.15.0 | ❌ present | ✅ | `>=3.9,<4.0` |
| **2.16.0** | ✅ **removed** | ✅ | `>=3.9,<4.0` |
| 2.18.0 | ✅ removed | ✅ | `>=3.9` |
| 2.20.0 | ✅ removed | ✅ | `>=3.9` |
| 2.24.0 | ✅ removed | ✅ | `>=3.9` |
| 2.32.0 | ✅ removed | ✅ | `>=3.9` |
| 2.34.1 (latest) | ✅ removed | ✅ | **`>=3.11`** ⚠️ |

**Finding:** the API-key shape check disappears in **2.16.0**. From then on the only regex left is the *URL* check, so any `sb_…` key passes validation and is sent to PostgREST — which accepts it (proven in Phase 5.1: HTTP 200).

### 4.2 The Python version constraint — critical

The backend venv runs **Python 3.10.0**. Releases up to **2.32.0** support `>=3.9`; **2.34.1 requires ≥3.11**.

**Consequence:** the upgrade is safe *without* touching the interpreter only up to **2.32.0**. Going to the latest also requires moving to Python 3.11+.

### 4.3 Transitive dependencies

There is **no lockfile** — only `requirements.txt` — so resolution is unconstrained.

| Component | 2.11.0 (installed) | 2.24.0+ (version-locked set) |
|---|---|---|
| auth | `gotrue 2.12.4` | `supabase-auth` (renamed) |
| functions | `supafunc 0.9.4` | `supabase-functions` |
| postgrest | `0.19.3` | `postgrest==<v>` |
| realtime | `2.5.3` | `realtime==<v>` |
| storage3 | `0.11.3` | `storage3==<v>` |
| extra | — | `yarl>=1.22.0` (from 2.26.0) |

From 2.20.0 the sub-packages are **pinned to the parent version**, which is *more* predictable than today's loose ranges.

### 4.4 Application API surface — small and stable

Every backend call site uses only:

```
create_client(url, key) · .table(n) · .select() .eq() .in_() .limit() .order()
.insert() .upsert(on_conflict=) · .rpc(name, params) · .execute() → .data
```

This surface is unchanged across all candidate versions. Notably:
- **No** `.auth.*` usage in application code
- **No** `.storage.*` usage in application code
- `.rpc()` used only for `decrement_book_stock`
- `.upsert(on_conflict="slug")` only in a one-off script

### 4.5 Other API-key assumptions — **one found**

`backend/app/core/admin_auth.py:59`:

```python
material = f"{_password()}:{settings.supabase_jwt_secret or settings.supabase_service_role_key}"
```

The admin token is HMAC-derived using the **service-role key as a secret**. This works with either key format (it is only hashed), so the upgrade does not break it — but **rotating the service-role key silently invalidates every admin session** (intended per the docstring). Worth knowing during the upgrade.

No other key-format assumptions were found.

### 4.6 Recommended version and approach

| | Recommendation |
|---|---|
| **Target without interpreter change** | **`supabase==2.32.0`** — new-key support, still `>=3.9`, sub-packages version-locked |
| **Target with Python ≥3.11** | `supabase==2.34.1` |
| **Approach** | Change the pin, build a **separate** venv, run the full suite, then swap |
| **Do NOT** | Run `pip install -U supabase` inside the working venv — no rollback |
| **Fallback if upgrade stalls** | Add a legacy JWT `service_role` key to `backend/.env` — zero code change, but uses a deprecated key type |

Also **add a lockfile** (`pip freeze > requirements.lock.txt`) so the next resolution is reproducible.


---

## 5. Backend startup and worker-safety recommendations

### Recommended design: explicit flag + separate worker process

**1. Config** (`app/core/config.py`)
```python
enable_background_workers: bool = False   # ENABLE_BACKGROUND_WORKERS
```
Default **false**, matching the "API must not start jobs" rule.

**2. Lifespan** (`app/main.py`)
- Wrap the entire background block in `if settings.enable_background_workers:`
- Always log the decision, so the state is never ambiguous:
  - `"background workers DISABLED (ENABLE_BACKGROUND_WORKERS=false)"`
  - `"background workers ENABLED: cover_sync=…, cover_import=…"`

**3. Separate worker entrypoint** — how jobs are run *intentionally*
- `python -m app.worker` (dedicated process), or
- the existing `scripts/sync_covers.py --loop` for the sync job
- **Only** the worker environment sets `ENABLE_BACKGROUND_WORKERS=true`

**4. Duplicate-worker guard**
- One worker process per environment, documented in the runbook
- If horizontal scaling is ever needed, take a Postgres advisory lock (or a `workers` heartbeat row) before `watchdog_tick()`

**5. Local development**
- `backend/.env` keeps `ENABLE_BACKGROUND_WORKERS=false`
- A developer pointed at production data can never trigger a job

### Why not the alternatives

| Alternative | Verdict |
|---|---|
| Leave as-is | ❌ Local dev writes production data |
| `COVER_SYNC_ENABLED=false` only | ❌ Does not stop `resume_interrupted()` or the watchdog |
| **Worker process + flag** | ✅ Chosen — explicit, observable, single-writer |
| Distributed lock only | Overkill now; add only when scaling out |

---

## 6. Error-boundary recommendation

### The three cases must be distinguished

| Case | Current behaviour | Correct behaviour |
|---|---|---|
| **Genuinely missing book** | 404 | **404** + `not-found.tsx` |
| **Temporary DB/API failure** | **404** (wrong) | **5xx** error page + retry affordance |
| **Unexpected render error** | Unhandled / generic | Error boundary, no internals exposed |

### Root cause

`frontend/src/app/shop/[slug]/page.tsx`:
```ts
const getBook = cache(async (slug: string) => {
  try {
    return await getBookBySlug(slug);
  } catch (e) {
    console.error(e);
    return null;          // ← conflates failure with absence
  }
});
```
`getBookBySlug` already returns `null` **only** for a real miss, so the extra `catch → null` is what turns an outage into a 404.

### Smallest correct fix

1. **`page.tsx`** — let genuine errors propagate:
   ```ts
   const getBook = cache((slug: string) => getBookBySlug(slug));
   ```
   (`notFound()` already handles the `null` case.)

2. **`src/app/shop/error.tsx`** (new) — client component, branded message, **no stack traces**, a "Try again" button calling `reset()`.

3. **`src/app/shop/[slug]/not-found.tsx`** (new) — friendly "we couldn't find that book", link back to `/shop`.

4. **Optionally** `src/app/shop/loading.tsx` — skeleton while the server component resolves.

**Why this is small:** two new files plus deleting a `try/catch`. No layout, styling, or data-path change.

**Security note:** `error.tsx` runs on the client; it must show a fixed message and must never render `error.message` (which can leak DB details).

---

## 7. Category implementation consistency assessment

### Do they currently agree?

**Yes.** Phase 5.1 ran both implementations against the same production books and compared output: identical parent labels, leaves, ordering and duplicate handling. The shared behaviour (`" · "` label split, `--` parent slug, taxonomy lookup, id/slug de-duplication) is implemented the same way in both.

### Could they drift?

**Yes — plausibly.** Nothing links them. They are separate files in separate languages with separate tests. A future change to one (e.g. a new separator, or handling a three-level slug) would silently diverge, and the backend is not exercised by the storefront, so drift would be invisible.

Additional drift pressure: the backend returns `parent_slug`/`is_root` in its schema; the frontend computes them. Different failure modes on malformed data are possible.

### Is consolidation necessary now?

**No.** Both are correct today, and consolidating means picking a winner (either the storefront adopts the API — an architecture change — or the backend adopts frontend logic — meaningless). That is not justified by the current risk.

### Smallest way to prevent divergence

**A shared conformance fixture** (no refactor):
- One JSON file, e.g. `docs/fixtures/book-categories.json`, containing category rows + expected output for: single, multiple, root+child, duplicate rows, missing parent, malformed slug.
- The **existing** Python test and the **existing** TS test both load it and assert the same expectations.
- Any drift fails one side immediately.

This is **test-only** — no runtime code changes, no deployment.


---

## 8. Recommended implementation phases

### Phase A — Worker safety (Defect 2) · **do first**

| | |
|---|---|
| **Scope** | Gate all startup background work behind `ENABLE_BACKGROUND_WORKERS` (default false); log the state |
| **Files** | `backend/app/core/config.py`, `backend/app/main.py`, `backend/.env.example` (if present), `docs/cover-system.md` |
| **Tests** | New offline test: import `main` with the flag false → assert no task creation; with true → assert tasks created. Manual: start server, grep logs for the DISABLED line |
| **Production data affected** | **No** (nothing runs) |
| **Deployment required** | Yes (backend) |
| **Acceptance** | Server starts with **zero** DB writes; log states which workers are on/off; enabling the flag restores today's behaviour exactly |

> Rationale for ordering: this unblocks **safe local and staging verification of the dependency upgrade**. Doing the upgrade first means testing it in an environment that still mutates production on startup.

### Phase B — Supabase client upgrade (Defect 1)

| | |
|---|---|
| **Scope** | `supabase==2.11.0` → **`2.32.0`** (Python-3.10-compatible); add a lockfile |
| **Files** | `backend/requirements.txt`, new `backend/requirements.lock.txt` |
| **Tests** | `create_client()` no longer raises; smoke-test each route (`/books`, `/books/{slug}`, `/categories`, orders read path); `rpc("decrement_book_stock")` **in a transaction that is rolled back** or against a staging DB; full existing suite |
| **Production data affected** | **No** for reads; the RPC test must not be run against production stock |
| **Deployment required** | Yes |
| **Acceptance** | All backend tests pass; every previously-failing route returns 200; no auth/storage usage broken; `pip check` clean |

### Phase C — Error boundary (Defect 5)

| | |
|---|---|
| **Scope** | Stop swallowing DB errors; add `shop/error.tsx` + `[slug]/not-found.tsx` |
| **Files** | `frontend/src/app/shop/[slug]/page.tsx`, **new** `frontend/src/app/shop/error.tsx`, **new** `frontend/src/app/shop/[slug]/not-found.tsx` |
| **Tests** | Force a Supabase failure → 5xx page, no internals; unknown slug → 404 page; normal book page byte-identical |
| **Production data affected** | **No** |
| **Deployment required** | Yes (frontend) |
| **Acceptance** | Outage ≠ 404; no error text or stack leaked; existing pages unchanged |

### Phase D — Category conformance fixture (Defect 4)

| | |
|---|---|
| **Scope** | Shared JSON fixture asserted by both test suites |
| **Files** | **new** `docs/fixtures/book-categories.json`; `backend/scripts/test_book_category_api.py`; `frontend/src/lib/books/book-categories.test.ts` |
| **Tests** | Both suites read the same fixture |
| **Production data affected** | **No** |
| **Deployment required** | **No** — test-only |
| **Acceptance** | Deliberately changing one implementation makes the other suite fail |

### Phase E — Migration 008 / cover-import jobs (Defect 3) · **only if the admin dashboard is needed**

| | |
|---|---|
| **Scope** | Apply `008_amazon_isbn_cover_jobs.sql` |
| **Files** | None (migration already written) |
| **Tests** | Table exists; `resume_interrupted()` runs clean; dashboard loads |
| **Production data affected** | **Yes — schema only** (new tables, no row changes) |
| **Deployment required** | No (DB only) |
| **Acceptance** | 404 `PGRST205` gone; startup warning gone |

### Phase F — Browser automation (Defect 6) · **optional, later**

| | |
|---|---|
| **Scope** | Playwright + one book-page smoke spec |
| **Files** | `frontend/package.json`, new `frontend/e2e/` |
| **Tests** | Renders categories for D1422 in a real browser |
| **Production data affected** | **No** |
| **Deployment required** | **No** |
| **Acceptance** | Spec passes in CI |

### Recommended order

```
A (worker safety)  →  B (client upgrade)  →  C (error boundary)  →  D (conformance)
                                                      ↘  E (only if dashboard needed)
                                                      ↘  F (optional)
```

A before B is deliberate: B needs safe local verification, which A provides.

---

## 9. Testing strategy

### Per phase

| Phase | Automated | Manual / exploratory |
|---|---|---|
| A | Flag-off → no tasks; flag-on → tasks; log assertions | Start server, confirm no PATCH/POST in DB logs |
| B | `create_client` smoke; route table test; full suite; `pip check` | Hit every route once against production **read-only** |
| C | Unit test for error propagation; page render tests | Force a DB failure, confirm 5xx + no leak |
| D | Cross-language fixture | — |
| E | Table presence; dashboard load | — |
| F | Playwright smoke | — |

### Guardrails for the whole remediation

1. **Every phase keeps the existing 443 tests green** — no weakening, no deletions.
2. **Baseline before/after counts** on `books` / `categories` / `book_categories` for any phase that could touch data (A, B, E).
3. **Read-only by default**: any test needing a write must run against a non-production database.
4. **Rollback per phase**: requirement pin and venv can be reverted independently of code.

### Known testing gaps to state plainly

- No browser automation yet (Defect 6).
- Phase B's `decrement_book_stock` RPC cannot be exercised against production without writing stock — it needs a staging project or a rolled-back transaction.
- No CI pipeline was observed; these runs are manual.


---

## 10. Deployment dependencies and risks

### Dependencies

| Dependency | Status |
|---|---|
| `NEXT_PUBLIC_API_URL` | Still localhost — must point at the deployed backend |
| `CORS_ORIGINS` | Still `http://localhost:3000` — must include the production origin |
| Backend host | **Undefined** — Vercel is a poor fit for long-running workers; needs a decision |
| Feature files in git | Ledgered as untracked in earlier phases — must be committed before deploy |
| Migration 008 | Not applied (only matters for the admin dashboard) |

### Risks

| Risk | Phase | Mitigation |
|---|---|---|
| Upgrade breaks a route silently | B | Route-by-route smoke test; keep the old venv for instant rollback |
| Sub-package rename conflicts | B | Fresh venv, `pip check`, lockfile |
| `decrement_book_stock` untested | B | Staging DB or rolled-back transaction |
| Cover sync stops after gating | A | Explicitly enable in the worker environment; verify once |
| Error page leaks internals | C | Never render `error.message` |
| Worker duplicates on multi-instance | A | Single worker + advisory lock if scaled |
| Admin sessions invalidated | B | Rotating the service-role key resets admin tokens — expected, announce it |

---

## 11. Items that do **not** require database changes

- **Phase A** — worker gating (code/config only)
- **Phase B** — dependency upgrade (code/config only)
- **Phase C** — error boundary (frontend only)
- **Phase D** — conformance fixture (tests only)
- **Phase F** — browser automation (dev tooling only)

**Only Phase E (migration 008) touches the database**, and it creates tables — it does not modify existing rows.

---

## 12. Final deployment readiness assessment

### A. Storefront feature readiness — ✅ **READY**

The multiple-category feature is technically complete:
- `book_categories` holds 10,001 relationships; 2,312 books are multi-category
- D1422 renders Food & Nutrition, Reference and Veterinary Science correctly
- Parent labels now come from the taxonomy (`Science & Technology`, not `Science And Technology`)
- No duplicate entries, no `Other` heading, no stuttered parent+child labels
- 14 unit + 8 integration tests; `tsc` clean; production build succeeds
- The storefront reads Supabase **directly** and is unaffected by the backend's broken client

**Caveat:** Defect 5 (error boundary) means a database outage currently presents as a 404. That degrades failures but does not block the feature. Recommended before — not instead of — launch.

### B. Backend readiness — ❌ **NOT READY**

Both P0 defects are open:
- Every DB route raises `Invalid API key` with the pinned client → the API is **non-functional** today
- Startup writes to production and would spawn duplicate watchdogs if hosted serverless

Neither is fixed. **No backend route can be considered safe or functional until Phases A and B are complete.**

### C. Overall production readiness — ❌ **NOT READY**

| Gate | Status |
|---|---|
| Storefront feature | ✅ Ready |
| Backend database access | ❌ Blocked (Defect 1) |
| Safe startup / workers | ❌ Blocked (Defect 2) |
| Error handling | ⚠️ Defect 5 open |
| Environment config (`NEXT_PUBLIC_API_URL`, `CORS_ORIGINS`) | ❌ Still localhost |
| Backend hosting target | ❌ Undefined |
| Feature code committed | ❌ Reported untracked |

**A successful `npm run build` proves only that the frontend compiles.** It says nothing about the backend, the environment configuration, hosting, or runtime safety — all of which are currently unready.

### Path to "ready"

```
A (worker safety) → B (client upgrade) → C (error boundary) → D (conformance)
then: set NEXT_PUBLIC_API_URL + CORS_ORIGINS · choose backend host · commit feature files
then: E (only if the admin dashboard ships) · F (optional)
```

---

## 13. Classification of findings

**Confirmed defects (verified by inspection/execution):** 1, 2, 3, 4, 5, 6.

**Recommendations (not defects):** add a lockfile; add `loading.tsx`; adopt the worker-process split; set `NEXT_PUBLIC_API_URL`/`CORS_ORIGINS`; decide the backend host; commit feature files.

**Future improvements (out of scope):** consolidate the two category implementations into one; adopt Tooling/CI with automated E2E; move to Python ≥3.11 so the latest client is available.

**No additional defects were invented.** Everything above traces to the Phase 5.1 report or to direct inspection performed in this phase.

---

**Stopping here.** No source code, dependency, database record or production setting was changed. Awaiting approval before implementing any phase.

| **Deployment required** | Only if the admin dashboard is used |
