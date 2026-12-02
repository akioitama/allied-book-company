# Phase B — Supabase Python Client Upgrade: Report

**Status:** ✅ Complete and verified. **Not deployed.**

---

## 1. Versions before / after

| | Before | After |
|---|---|---|
| Python (venv) | 3.10.0 | **3.10.0 — unchanged** |
| `supabase` | 2.11.0 | **2.32.0** |
| `postgrest` | 0.19.3 | **2.32.0** |
| `realtime` | 2.5.3 | **2.32.0** |
| `storage3` | 0.11.3 | **2.32.0** |
| `gotrue` / `supafunc` | 2.12.4 / 0.9.4 | **replaced by `supabase-auth` / `supabase-functions` 2.32.0** |
| `pydantic` | 2.10.4 | **2.14.4** *(forced)* |
| `PyJWT` | 2.10.1 | **2.15.1** *(forced)* |
| `yarl` | — | **1.25.1** *(new)* |
| `httpx` | 0.28.1 | **0.28.1 — unchanged** |

Python 3.10 compatibility preserved: 2.32.0 declares `requires_python >=3.9`.

---

## 2. Why two "unrelated" packages moved

`supabase==2.32.0` pins its sub-packages exactly, and those require newer siblings:

- `realtime==2.32.0` → `pydantic>=2.11.7`
- `storage3==2.32.0` → `pydantic>=2.11.7`
- `supabase-auth==2.32.0` → `pyjwt[crypto]>=2.12.0`

Our pins were `pydantic==2.10.4` and `PyJWT==2.10.1`, so both had to rise. **This was unavoidable** — it is not an opportunistic upgrade.

**Verified safe before installing:**
- `fastapi 0.115.6` declares `pydantic <3.0.0` → 2.14.4 OK
- `pydantic-settings 2.7.0` declares `pydantic>=2.7.0` → OK
- `dependencies.py` uses only `jwt.decode(..., algorithms=["HS256"], audience=...)` and `jwt.PyJWTError` — stable across 2.10→2.15
- `admin_auth.py` imports **no** JWT library, so PyJWT cannot affect it (§5)

---

## 3. Dependency changes recorded

`requirements.txt` — **one line changed**, nothing else touched (`openpyxl` preserved):

```diff
- supabase==2.11.0
+ supabase==2.32.0
```

`pip check` → **"No broken requirements found."**

### ⚠️ Install incident (fully resolved)

The first `pip install` was interrupted mid-transaction by the shell, leaving the venv **inconsistent**:
- `pydantic`/`PyJWT` upgraded, but `supabase` still 2.11.0
- an orphaned `~illow-12.3.0.dist-info` (truncated dir from an interrupted Pillow move)

I detected this by checking the installed state rather than trusting the command, re-ran the install to completion (**exit 0**), then removed the orphaned directory. Final state verified: `pillow 11.1.0` intact, `pip list` emits no warnings, `pip check` clean.

---

## 4. Compatibility findings for 2.32.0

| Check | Result |
|---|---|
| `requires_python` | `>=3.9` → **Python 3.10 supported** |
| Sub-package pins | Exact `==2.32.0` (tighter than 2.11.0's loose ranges) |
| `create_client` exported | ✅ |
| JWT-shape key validation | **Absent** — only `Invalid URL` remains |
| `sb_secret_…` acceptance | ✅ |
| Resolution on Python 3.10 | ✅ (validated in a throwaway target dir before touching the venv) |

**Source-level guard** (new test): `'Invalid API key' not in <client source>` while `'Invalid URL' in <client source>` — this exact assertion would have failed on 2.11.0.

---

## 5. API-key acceptance — the core fix

```
key present        : True
key format         : sb_secret_* (new)
key length         : 41 chars
looks like a JWT   : False

create_client()    : SUCCESS — no API-key error
```

The key is never printed. No rotation, no new key, no env change.

---

## 6. Read-only database connectivity

**Through the Python client** (not raw PostgREST):

```
table('books').select('id,slug,title').limit(2) -> 2 row(s)
   id=d3bdde92… title_len=38
   id=000e3ced… title_len=43
```

Builder surface exercised live (all read-only):

| Builder | Result |
|---|---|
| `select+eq+limit` | ✅ 0 rows (expected for a fake slug) |
| `select+in_` | ✅ 2 rows |
| `select+order+limit` | ✅ 3 rows |
| `select+limit` (uuid col) | ✅ 1 row |

**No INSERT, UPDATE, DELETE, UPSERT or RPC was executed at any point.**

---

## 7. Admin authentication regression — unchanged

Captured a behaviour baseline **before** the upgrade and re-ran it after, comparing 14 non-version keys:

```
VERSION pydantic   2.10.4 -> 2.14.4
VERSION pyjwt      2.10.1 -> 2.15.1

non-version keys compared: 14
RESULT: behaviour IDENTICAL for every non-version key
```

Covered: token issuance shape/prefix/verifiability, rejection of garbage/empty/tampered tokens, password accept/reject, fingerprint length, deterministic token body, and JWT decode + rejection of bad signature / bad audience / malformed token.


---

## 8. Backend test results

| Suite | Result |
|---|---|
| **`test_supabase_client_compat`** (new) | ✅ **30** |
| `test_worker_safety` (Phase A) | ✅ 52 |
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
| **Total** | **555 checks · 0 failed** |

**Every suite that passed on 2.11.0 still passes on 2.32.0** — no test was weakened, deleted or skipped. `test_worker_safety` (52/52) confirms Phase A isolation survived the upgrade untouched.

The new `test_supabase_client_compat` is permanent: it will fail if the client ever re-introduces key-shape validation, if `pydantic`/`PyJWT` fall below the sub-package minimums, or if the builder surface the app relies on changes.

**Three of my own test assertions were wrong and were corrected, not loosened:**
1. `import pyjwt` → PyJWT's import name is `jwt`
2. Asserted `.eq()`/`.in_()` on the *table* handle — in postgrest 2.x they live on the **select builder**
3. Asserted `.execute()` on the table handle — it lives on the insert/upsert/update/delete builders

Each was verified against the real API before changing the assertion.

**Frontend:** untouched by this phase; no TypeScript or frontend build was run (no frontend files changed).

---

## 9. Actual API startup verification

Real app, real `.env`, real upgraded client, **every outbound HTTP request recorded**:

```
workers master switch      : False
recovery / watchdog / sync : False / False / False

  ok   /health returns 200   [200]

outbound requests during startup + /health: 1
  GET    http://testserver/health

  ok   no write request during startup
  ok   no Supabase call during startup
```

Then a read through the **application's own** `get_supabase()`:

```
  ok   app get_supabase() returns a client
  ok   app client read-only query succeeded   [1]

requests for that read: 1
  GET    https://<project>/rest/v1/books
  ok   read used GET only
```

**Verdict: PASS.** The API starts cleanly on the upgraded client, reads successfully, and contacts nothing at startup.

---

## 10. Worker isolation verification (Phase A intact)

| Check | Result |
|---|---|
| No Supabase call during startup | ✅ |
| No recovery (`enable_job_recovery=False`) | ✅ |
| No watchdog (`enable_job_watchdog=False`) | ✅ |
| No cover sync (`enable_cover_sync=False`) | ✅ |
| No POST/PATCH/PUT/DELETE | ✅ |
| `test_worker_safety` | ✅ 52/52 |

Local processes: ports **3000, 3111, 8000, 8080 all closed**. No server left running.

---

## 11. Remaining limitations

1. **`worker_lease` table absent** (migration 013 intentionally not applied). A worker with leasing enabled would refuse to start; the API is unaffected.
2. **Cover sync stays off** until Phase A's worker is started deliberately — unchanged by Phase B.
3. **`pydantic` 2.14.4 and `PyJWT` 2.15.1 moved beyond their pins** in `requirements.txt` (still 2.10.4 / 2.10.1), because supabase 2.32.0 requires newer. **A fresh `pip install -r requirements.txt` would downgrade them and break the install.** This must be fixed before anyone rebuilds the venv.
4. **No lockfile.** Resolution is still unconstrained; a lockfile would prevent exactly the class of surprise in (3).
5. **Python 3.10 ceiling:** going beyond supabase 2.32.0 to ≥2.34.1 requires Python ≥3.11.
6. **`.rpc()` and write builders were verified structurally only** — never executed against production, per the constraints.
7. `pip 21.2.3` is old (no `--dry-run`/`--report`); upgrading pip is unrelated to this phase.

> **Item 3 is the one to act on soon.** It is a direct consequence of a legitimate constraint bump, and it means the pinned file no longer describes a working environment.

---

## 12. Confirmation

- ❌ **Migration 013 not applied** — `worker_lease` still returns 404
- ❌ **No workers started** — no recovery, watchdog, sync or cover-import job
- ❌ **No production data modified** — `books` 7,337 · `categories` 165 · `book_categories` 10,001, identical before and after; all access was `GET`
- ❌ No RPC / INSERT / UPDATE / DELETE executed
- ❌ Key not rotated, not recreated, not printed; no environment variable changed
- ❌ `admin_auth.py` not modified
- ❌ No migration applied, no RLS/permission change
- ❌ No frontend change
- ❌ Nothing deployed, pushed, committed or restarted

**Phase B complete. Awaiting approval before Phase C. Migration 013 remains unapplied.**

`admin_auth.py` was **not modified** — it uses stdlib `hmac`/`hashlib` only, which is exactly why these results are identical.
