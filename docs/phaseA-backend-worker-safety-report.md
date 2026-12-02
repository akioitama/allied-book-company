# Phase A — Backend Worker Safety: Report

**Status:** ✅ Implemented, tested, documented. **Not deployed.**

---

## 1. Architecture before / after

### Before

```
uvicorn app.main:app
  └─ lifespan
       ├─ asyncio.create_task(run_sync_forever(...))      ← writes cover data
       ├─ await manager.resume_interrupted()              ← PATCHes job rows,
       │                                                     may restart an import
       ├─ asyncio.create_task(_cover_import_watchdog(...)) ← polls every 3 min
       └─ on shutdown: await manager.shutdown()            ← PATCHes jobs "interrupted"
```

Every API start — laptop, staging, second instance — performed database writes.
There was no flag to stop it.

### After

```
uvicorn app.main:app                      python -m app.worker
  └─ lifespan                               └─ resolve_plan()  (master switch first)
       ├─ init_manager()  (no I/O)                ├─ lease "background-worker"
       ├─ log "workers NOT started"               ├─ recovery   (opt-in, one-shot)
       └─ on shutdown: close_client() only        ├─ watchdog   (opt-in, loop)
                                                  └─ sync       (opt-in, loop)
```

**The API can no longer start any background work.** It only creates the job
manager (an in-memory object, no DB call) so the admin dashboard's request
handlers still work.

---

## 2. Every startup write path that was traced

The plan named three. Inspection found a **fourth**, on shutdown:

| # | Path | Where | Now |
|---|---|---|---|
| 1 | `resume_interrupted()` | `main.py` lifespan | Worker only, behind two flags |
| 2 | `_cover_import_watchdog` → `watchdog_tick()` | `main.py` lifespan | Worker only, opt-in |
| 3 | `run_sync_forever()` | `main.py` lifespan | Worker only, opt-in |
| 4 | **`manager.shutdown()` — PATCHes jobs to `interrupted`** | `main.py` lifespan teardown | **Removed from API**; the API never starts a job, so it has none to interrupt. Still called by the worker. |

Also checked and found to be non-issues:
- `init_manager()` — builds an `httpx.AsyncClient` only; no request is made
- Route registration at import time — no I/O
- `scripts/sync_covers.py` — a CLI, never imported by the app

---

## 3. Changed files

| File | Change |
|---|---|
| `backend/app/worker.py` | **NEW** — worker entry point: `resolve_plan()`, `run_plan()`, `Lease`, CLI (`--check`, `--recover-only`) |
| `backend/app/main.py` | Lifespan reduced to manager creation + a log line. Removed `resume_interrupted`, watchdog, `run_sync_forever`, `manager.shutdown()` and the `run_sync_forever` import |
| `backend/app/core/config.py` | `cover_sync_enabled` (default **True**) → `enable_cover_sync` (default **False**); added `enable_background_workers`, `enable_job_recovery`, `enable_job_watchdog`, `worker_lease_*`, `worker_id` |
| `backend/.env.example` | Documents all seven worker settings, all defaulting off |
| `supabase/migrations/013_worker_lease.sql` | **NEW** — `worker_lease` table + verification queries |
| `backend/scripts/test_worker_safety.py` | **NEW** — 52 checks covering Tests A–G |
| `docs/background-workers.md` | **NEW** — operator guide |
| `docs/cover-system.md` | Corrected: sync now documented as worker-only |
| `backend/scripts/sync_covers.py` | Docstring corrected (misleading `COVER_SYNC_ENABLED` reference) |

**Not changed:** `supabase==2.11.0`, any dependency, any API key, `admin_auth.py`,
the frontend, RLS, category relationships, book data.

---

## 4. Configuration

| Variable | Default | Meaning |
|---|---|---|
| `ENABLE_BACKGROUND_WORKERS` | **false** | Master switch — false means nothing runs |
| `ENABLE_JOB_RECOVERY` | **false** | Resume interrupted jobs (writes) |
| `ENABLE_JOB_WATCHDOG` | **false** | Re-attach a dead bulk import |
| `ENABLE_COVER_SYNC` | **false** | Periodic cover sync (writes) |
| `WORKER_LEASE_ENABLED` | true | One worker per role across processes |
| `WORKER_LEASE_TTL_SECONDS` | 180 | Lease lifetime without heartbeat |
| `WORKER_ID` | auto | `host:pid:uuid` label in lease/logs |

**Safety properties**
- A **missing** variable means `false` (pydantic defaults) — the safe answer.
- A stray `ENABLE_JOB_RECOVERY=true` **does nothing** without the master switch.
- Missing credentials block every worker even with all flags on.

---

## 5. Duplicate-worker protection

`JobManager.is_running()` reads a **process-local dict** — it cannot see another
process, so it was never a cross-process guard.

Added a Postgres lease (`worker_lease`, PK on `name`):

1. Worker deletes any row with `heartbeat_at < now − TTL` (recovers a crashed holder)
2. Worker inserts `(name, owner, now)`; the **primary key makes the claim atomic**
3. A conflicting insert is ignored (`resolution=ignore-duplicates`) and returns no
   rows → the worker **starts nothing** and logs why
4. Holder refreshes `heartbeat_at` every TTL/3
5. Released on clean shutdown

Existing job concurrency protections were **not weakened** — `_spawn()` still
refuses a second task for the same job.

> **Trade-off:** if two workers start simultaneously, the loser exits entirely
> rather than retrying. Intentional — a second worker adds nothing, and silent
> failover would mask a misconfiguration.

---

## 6. Tests

`python -m scripts.test_worker_safety` → **52 passed · 0 failed**

Every test forces `SUPABASE_URL=""` and `SUPABASE_SERVICE_ROLE_KEY=""` and builds
settings with `_env_file=None`, so **no test can reach production**.

| Test | Covers | Highlights |
|---|---|---|
| **A** | Import safety | `lifespan` source contains no `resume_interrupted`, `_cover_import_watchdog`, `run_sync_forever`, `.shutdown()`; `main.py` has no `create_task` |
| **B** | API lifespan | `TestClient` start/stop: `/health` 200, manager's calls list stays `[]` |
| **C** | Default config | All four flags false; `resolve_plan` enables nothing; **credentials alone do not enable workers** |
| **D** | Explicit execution | Sync-only plan starts exactly one task, creates no manager, takes exactly one lease, releases it |
| **E** | Recovery control | Blocked when master off (reason names the switch); runs **once** when properly enabled; blocked without credentials |
| **F** | Duplicates + shutdown | Refused worker: **0 tasks, 0 recovery calls**; successful run: tasks done, lease released, `shutdown()` called |
| **G** | Regression | All 8 route prefixes present; cover-import endpoints registered; `resume_interrupted`/`watchdog_tick` still on `JobManager` |

### Runtime proof (beyond unit tests)

Started the **real** app (real lifespan, real `backend/.env` pointing at the
production project) inside `TestClient`, recording every outbound httpx request:

```
SUPABASE_URL configured: True
ENABLE_BACKGROUND_WORKERS: False
GET /health -> 200
outbound requests during startup+health: 1   (  GET http://testserver/health  )
PASS: no POST/PATCH/PUT/DELETE issued by API startup
```

**Zero** requests to Supabase on startup. The old code would have called
`resume_interrupted()` here.

CLI verified:
```
$ python -m app.worker --check
background worker plan:
  recovery  disabled  (disabled by configuration)
  watchdog  disabled  (disabled by configuration)
  sync      disabled  (disabled by configuration)
  master switch ENABLE_BACKGROUND_WORKERS = off
```
(exit 0, no writes, no secrets printed)


### Full suite

| Suite | Result |
|---|---|
| `test_worker_safety` (new) | ✅ 52 |
| `test_book_category_api` | ✅ 30 |
| `test_import_book_categories` | ✅ 42 |
| `test_migration_012` | ✅ 40 |
| `test_book_categories` | ✅ 30 |
| `test_strict_verification` | ✅ 102 |
| `test_phase2_verification` | ✅ 69 |
| `test_phase6_amazon_isbn` | ✅ 31 |
| `test_google_quota` | ✅ 59 |
| `test_eligibility_rules` | ✅ 49 |
| `test_sources_api` | ✅ 21 |
| **Total** | **525 checks · 0 failed** |

No test was weakened, deleted or skipped.

**Two failures occurred during development and were fixed, not suppressed:**
1. `RefusingLease` subclassed `FakeLease`, so it appended to the shared instance
   list and a stale entry broke the assertion → made it standalone.
2. Test G asserted a bare `/cart` route, but those routers expose only child
   routes (`/cart/checkout-session`) → assertion now matches on prefix.

---

## 7. Acceptance criteria

| # | Criterion | Result |
|---|---|---|
| 1 | Importing the API application is safe | ✅ no `create_task`, no I/O |
| 2 | Starting the API does not launch workers | ✅ proven by request recording |
| 3 | Default configuration disables every background process | ✅ all four default false |
| 4 | Recovery requires explicit authorization | ✅ master + flag, or `--recover-only` |
| 5 | Worker execution available via controlled entry point | ✅ `python -m app.worker` |
| 6 | Duplicate worker execution addressed | ✅ Postgres lease |
| 7 | Shutdown is clean | ✅ ordered teardown, lease released |
| 8 | Relevant tests pass | ✅ 525 / 0 |
| 9 | Existing API routes remain intact | ✅ Test G + `/health` 200 |
| 10 | No production data or settings changed | ✅ §9 |

---

## 8. Remaining risks

| # | Risk | Severity | Notes |
|---|---|---|---|
| 1 | **`worker_lease` table does not exist yet** — migration 013 written, **not applied** | Medium | A worker with leasing enabled fails to start (logged, no crash). `WORKER_LEASE_ENABLED=false` works meanwhile. **The API is unaffected.** |
| 2 | Lease covers the worker process, not jobs started manually via the API | Low | Those are operator-initiated, not automatic |
| 3 | `--recover-only` still requires the master switch | Low | Deliberate: explicit invocation, not a bypass |
| 4 | Simultaneous worker start → loser exits rather than waiting | Low | Intentional; documented |
| 5 | **Cover sync now requires deliberate opt-in — it runs nowhere until a worker is started** | **High — operational** | Expected consequence of this phase. Deploying without a worker means no automatic covers |
| 6 | `test_cover_import_resume.py` / `test_cover_import_api.py` are DB-backed scripts, not run here | Low | Need a database; out of scope for an offline phase |

---

## 9. Confirmation

- ❌ No production database writes — verified: `books` 7,337 · `categories` 165 · `book_categories` 10,001, unchanged
- ❌ No migration applied (013 is written only)
- ❌ No dependency change — `supabase==2.11.0` unchanged in both `requirements.txt` and the venv
- ❌ No API key or environment variable changed in production
- ❌ No admin authentication change
- ❌ No cover-import job started
- ❌ No deployment, push, commit or service restart
- ❌ No frontend change

All database access during this phase was **read-only** `GET` for counts. No
backend server was started against production; the only app start was inside
`TestClient` under request recording, which made zero outbound calls.

**Phase A complete. Awaiting approval before Phase B (Supabase client upgrade).**

- No secret is ever logged (`describe()` prints booleans only).
