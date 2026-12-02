# Background Workers

**The API never starts background work.** Starting `uvicorn` serves HTTP and
nothing else. Job recovery, the cover-import watchdog, and cover synchronisation
run only in an explicitly started worker process.

---

## Why the split exists

Before Phase A, `app/main.py`'s `lifespan` did all of this on **every** startup:

```python
await manager.resume_interrupted()     # PATCHes job rows, may restart a cover import
asyncio.create_task(_cover_import_watchdog(...))   # every 3 minutes
asyncio.create_task(run_sync_forever(...))         # writes cover data
```

`manager.shutdown()` on the way out also **wrote** to the database, marking jobs
`interrupted`. So merely starting the app — on a laptop, in staging, or as a
second instance — could rewrite production job state and cover records.

The API and the workers now have separate responsibilities:

| Process | Command | Does |
|---|---|---|
| **API** | `uvicorn app.main:app` | HTTP only. No jobs, no recovery, no sync |
| **Worker** | `python -m app.worker` | Runs the explicitly enabled background work |

---

## 1. Starting the API (the normal case)

```bash
cd backend
.venv\Scripts\python -m uvicorn app.main:app --reload
```

That is all. Logs confirm it:

```
API started — background workers NOT started here. Run `python -m app.worker` to start them
```

No configuration is needed. Every worker flag defaults to `false`.

## 2. Starting workers intentionally

```bash
cd backend

# See what would run — reads config only, writes nothing
.venv\Scripts\python -m app.worker --check

# Run the enabled workers (blocks; Ctrl+C stops them cleanly)
.venv\Scripts\python -m app.worker
```

The worker prints its plan before doing anything:

```
background worker plan:
  recovery  disabled  (disabled by configuration)
  watchdog  disabled  (disabled by configuration)
  sync      ENABLED
  master switch ENABLE_BACKGROUND_WORKERS = on
  lease enabled = True
```

## 3. Enabling or disabling each worker

All settings live in `backend/.env` (see `.env.example`). **A missing value is
the safe value.**

| Variable | Default | What it does |
|---|---|---|
| `ENABLE_BACKGROUND_WORKERS` | `false` | **Master switch.** When false, nothing else runs |
| `ENABLE_JOB_RECOVERY` | `false` | Resume jobs a previous process left running/interrupted |
| `ENABLE_JOB_WATCHDOG` | `false` | Re-attach a bulk import whose task died (~3 min) |
| `ENABLE_COVER_SYNC` | `false` | Periodic cover synchronisation |
| `WORKER_LEASE_ENABLED` | `true` | Postgres lease preventing two workers |
| `WORKER_LEASE_TTL_SECONDS` | `180` | How long a lease survives without a heartbeat |
| `WORKER_ID` | *(auto)* | Label in the lease row and logs (`host:pid:uuid`) |

**Recovery is deliberately the most protected.** It writes job rows and can
restart a cover import, so it needs `ENABLE_BACKGROUND_WORKERS=true` **and**
`ENABLE_JOB_RECOVERY=true`. It never happens implicitly.

### One-shot recovery

To resume interrupted jobs once and exit — without starting a watchdog or sync:

```bash
.venv\Scripts\python -m app.worker --recover-only
```

> Note: `--recover-only` still requires the master switch. It is an explicit
> invocation, but not a bypass — see `resolve_plan()`.

## 4. Cover synchronisation

Cover sync runs **only** inside the worker, and only with
`ENABLE_BACKGROUND_WORKERS=true` + `ENABLE_COVER_SYNC=true`.

A single pass without a long-running worker is still available:

```bash
.venv\Scripts\python -m scripts.sync_covers --all
```

## 5. How duplicate workers are prevented

`JobManager.is_running()` is **process-local** — it cannot see another process.
So the worker takes a lease in Postgres:

- Table `worker_lease` (migration `013_worker_lease.sql`), primary key `name`
- The worker inserts `('background-worker', owner, now)`; the primary key makes
  the claim atomic
- A second worker's insert conflicts → it is ignored → the worker starts
  **nothing** and logs why
- The holder refreshes `heartbeat_at` every TTL/3
- If the holder dies, the stale row is expired and the next worker takes over

If the lease cannot be taken:

```
worker not started: another process already holds the 'background-worker' worker lease
```

`WORKER_LEASE_ENABLED=false` disables this — only do that if you guarantee a
single worker by other means (the worker logs a warning).

## 6. Shutting down workers

**Ctrl+C** — shutdown is ordered:

1. the stop event is set (loops finish their current wait)
2. running tasks are cancelled and awaited
3. the job manager's `shutdown()` marks any started job `interrupted` /
   `auto_start` so it can resume later
4. the lease is released

The worker prints `worker stopped cleanly`. If it is killed hard, the lease goes
stale after `WORKER_LEASE_TTL_SECONDS` and the next worker recovers.

> The **API** deliberately does *not* call `manager.shutdown()`: it never starts
> a job, so it has none to interrupt. That call was itself a database write.

## 7. Where the jobs actually live

`resume_interrupted()`, `watchdog_tick()`, `pause()`, `cancel()` and the HTTP
endpoints on `/admin/cover-import/*` are unchanged. The API can still *manage* a
running job; only the automatic start-on-boot path was removed.

---

## Applying this

1. Run `supabase/migrations/013_worker_lease.sql` in the Supabase SQL editor
   (the worker refuses to run reliability without the table; the API is
   unaffected by its absence).
2. Keep `ENABLE_BACKGROUND_WORKERS=false` in every API environment.
3. In the one environment that should run workers, set
   `ENABLE_BACKGROUND_WORKERS=true` plus the specific roles you want.
4. Start `python -m app.worker` there — never as part of the API process.
