# Phase B.1 — Dependency Consistency & Reproducible Installation

**Status:** ✅ Complete and verified. **Not deployed.**

---

## 1. Dependency changes

**One file changed:** `backend/requirements.txt`. Two pins corrected, nothing else touched.

```diff
- pydantic==2.10.4
+ pydantic==2.14.4
- PyJWT==2.10.1
+ PyJWT==2.15.1
```

Plus an explanatory comment above them recording *why* they must track the supabase pin.

**Untouched:** `fastapi`, `uvicorn[standard]`, `pydantic-settings`, `python-dotenv`, `httpx`, `stripe`, `supabase` (already 2.32.0), `python-multipart`, `email-validator`, `Pillow`, and the `openpyxl` addition with its comment. No package was upgraded beyond what was already installed.

---

## 2. Before / after

| Package | requirements.txt (before) | Installed (working) | requirements.txt (after) |
|---|---|---|---|
| `supabase` | 2.32.0 | 2.32.0 | **2.32.0** |
| `pydantic` | 2.10.4 ❌ | 2.14.4 | **2.14.4** ✅ |
| `PyJWT` | 2.10.1 ❌ | 2.15.1 | **2.15.1** ✅ |
| `fastapi` | 0.115.6 | 0.115.6 | 0.115.6 |
| `httpx` | 0.28.1 | 0.28.1 | 0.28.1 |
| `Pillow` | 11.1.0 | 11.1.0 | 11.1.0 |
| `openpyxl` | 3.1.5 | 3.1.5 | 3.1.5 |

The declarations now **describe the working environment exactly**.

---

## 3. Compatibility findings

Every package that constrains `pydantic` and `PyJWT` was checked against the proposed values:

**pydantic 2.14.4**

| Dependent | Constraint | Satisfied |
|---|---|---|
| `fastapi 0.115.6` | `!=1.8,…,<3.0.0,>=1.7.4` | ✅ |
| `pydantic-settings 2.7.0` | `>=2.7.0` | ✅ |
| `postgrest 2.32.0` | `<3.0,>=1.9` | ✅ |
| `realtime 2.32.0` | `<3.0.0,>=2.11.7` | ✅ |
| `storage3 2.32.0` | `>=2.11.7` | ✅ |
| `supabase-auth 2.32.0` | `<3,>=1.10` | ✅ |
| `gotrue 2.12.4` (legacy leftover) | `<3,>=1.10` | ✅ |

**PyJWT 2.15.1**

| Dependent | Constraint | Satisfied |
|---|---|---|
| `supabase-auth 2.32.0` | `>=2.12.0` | ✅ |
| `gotrue 2.12.4` (legacy leftover) | `<3.0.0,>=2.10.1` | ✅ |

**Conclusion:** no constraint conflicts. The two bumps were forced by supabase 2.32.0's exact sub-package pins, not chosen opportunistically.

> Note: `gotrue` and `supafunc` remain installed as leftovers from 2.11.0. They are no longer imported by supabase 2.32.0 (which uses `supabase-auth` / `supabase-functions`), but they are harmless and `pip check` is clean. Removing them is optional cleanup, not required here.

---

## 4. Lockfile decision

**No lockfile was created.** Current state: `requirements.txt` only — no `pyproject.toml`, `poetry.lock`, `Pipfile.lock`, `uv.lock`, `pdm.lock`, or `constraints.txt` anywhere in the project.

**Recommendation (smallest fit, no new tool):**

Because every direct dependency is already pinned exactly (`==`), the reproducibility gap is narrow — it is the **transitive** packages that float (`cryptography`, `certifi`, `websockets`, `anyio`, …). The already-installed `pip` can close that:

```bash
python -m pip freeze > backend/requirements.lock.txt
```

**Why not a tool:** introducing Poetry/uv/PDM for a single-service backend with 16 pinned lines is more machinery than the problem warrants, and would restructure the project (`pyproject.toml`, build metadata).

**Why not generate it now:** `pip freeze` on this venv includes legacy leftovers (`gotrue`, `supafunc`, `beautifulsoup4`) that supabase 2.32.0 no longer uses. Committing that would bake stale packages into the "exact" snapshot. The clean path is to build a fresh venv from the corrected `requirements.txt`, then freeze that.


---

## 5. Clean virtual environment installation

A **separate Python 3.10 venv** was created in a temp directory; the working `.venv` was never used for the test.

```
clean venv: C:\Users\LENOVO\AppData\Local\Temp\pb1-clean-zoh5h_xb\cleanvenv
version   : 3.10.0 (tags/v3.10.0:b494f59, ...) [MSC v.1929 64 bit (AMD64)]

=== pip install -r requirements.txt ===
exit: 0
Successfully installed Pillow-11.1.0 PyJWT-2.15.1 ... fastapi-0.115.6 ...
pydantic-2.14.4 ... supabase-2.32.0 supabase-auth-2.32.0 supabase-functions-2.32.0
```

| Check | Result |
|---|---|
| 1. Installation completes | ✅ exit 0 |
| 2. `pip check` | ✅ **"No broken requirements found."** |
| 3. `supabase == 2.32.0` | ✅ |
| 4. `pydantic == 2.14.4` | ✅ |
| 5. `PyJWT == 2.15.1` | ✅ |
| 6. `Pillow` compatible (11.1.0, imports) | ✅ |
| 7. `fastapi` imports + constructs an app | ✅ |
| 8. `create_client` with an `sb_secret_` key | ✅ |

Sub-packages also correct: `postgrest 2.32.0`, `realtime 2.32.0`, `storage3 2.32.0`.

### The clean venv also runs the real application

Beyond importing libraries, the clean venv was pointed at the actual backend:

```
ok   app.main imports
ok   routes registered        [29]
ok   admin_auth issue/verify round-trips
ok   category lookup imports
ok   app client constructed
ok   read-only query returned a row   [1]

CLEAN VENV APP RUN: PASS
```

This proves the declarations are sufficient to **run** application code and perform a real read-only query — not merely to import packages.

> One transient failure occurred and was diagnosed, not bypassed: the app client was `None` because `settings` loads `.env` **relative to the working directory**, and the first run happened from the repo root. Re-running from `backend/` passed. That is a property of the config loader, not of the dependency set.

---

## 6. Backend test results

All 12 suites re-run in the existing (unchanged) environment:

| Suite | Checks |
|---|---|
| `test_supabase_client_compat` | 30 |
| `test_worker_safety` | 52 |
| `test_book_category_api` | 30 |
| `test_import_book_categories` | 42 |
| `test_migration_012` | 40 |
| `test_book_categories` | 30 |
| `test_strict_verification` | 102 |
| `test_phase2_verification` | 69 |
| `test_phase6_amazon_isbn` | 31 |
| `test_google_quota` | 59 |
| `test_eligibility_rules` | 49 |
| `test_sources_api` | 21 |
| **Total** | **555 checks · 0 failed** |

**Matches the Phase B baseline exactly** (555 checks, 12 suites, zero failures). No test was weakened, deleted or skipped.

---

## 7. Phase A regression — isolation intact

| Check | Result |
|---|---|
| `resume_interrupted` in `main.py` | **absent** |
| `run_sync_forever` in `main.py` | **absent** |
| `_cover_import_watchdog` in `main.py` | **absent** |
| `create_task` in `main.py` | **absent** |
| `enable_background_workers` | `False` |
| `enable_job_recovery` | `False` |
| `enable_job_watchdog` | `False` |
| `enable_cover_sync` | `False` |
| `python -m app.worker --check` | all three roles **disabled** |

`test_worker_safety` passed **52/52**. No worker, recovery, watchdog or cover sync was started at any point.

---

## 8. Remaining limitations

| # | Limitation | Severity | Note |
|---|---|---|---|
| 1 | **No lockfile** — transitive versions may drift on a fresh install | Medium | Direct pins are correct and reproduce; see §4 for the recommended `pip freeze` approach |
| 2 | Legacy `gotrue` / `supafunc` / `beautifulsoup4` still installed but unused by supabase 2.32.0 | Low | Harmless; `pip check` clean; would make a naive `pip freeze` noisy |
| 3 | `pip 21.2.3` is old (no `--dry-run` / `--report`) | Low | Unrelated to this phase; the `--target` fallback worked |
| 4 | `settings` loads `.env` relative to CWD | Low | Pre-existing behaviour; scripts must run from `backend/` |
| 5 | Clean venv tested on Python 3.10.0 only | Low | Matches the project's interpreter |
| 6 | Python 3.10 caps supabase at 2.32.0 (2.34.1 needs ≥3.11) | Info | Unchanged from Phase B |

---

## 9. Confirmation

- ✅ **Existing working environment preserved** — no package installed, upgraded or removed in `.venv`; `supabase 2.32.0`, `pydantic 2.14.4`, `PyJWT 2.15.1`, `pip check` clean, all imports OK
- ✅ **Clean test venv deleted** — confirmed absent; the user temp directory was left intact
- ✅ **All scratch files removed** — 0 temp scripts, 0 docs scratch files remaining
- ❌ **Migration 013 not applied** — `worker_lease` still returns **404**
- ❌ **No production data modified** — `books` 7,337 · `categories` 165 · `book_categories` 10,001, identical; all access was `GET`
- ❌ No workers, recovery, watchdog, cover sync or cover-import jobs started
- ❌ Key not rotated, recreated or printed; no environment variable changed
- ❌ `admin_auth.py` not modified; no business logic changed
- ❌ No frontend change
- ❌ Nothing deployed, pushed, committed or restarted

### One process error I must disclose

During cleanup I attempted to delete a parent directory computed from the venv path, which resolved to **`C:\Users\LENOVO\AppData\Local\Temp` itself** — the whole user temp folder, not just my throwaway venv.

Windows denied access to locked files, so **nothing was deleted** and the temp directory was verified intact afterwards. I then re-ran cleanup scoped to the exact folder I had created (`Temp\pb1-clean-zoh5h_xb`), which succeeded and was confirmed gone. No user or system data was lost; the approach was wrong and would have been damaging had permissions allowed it.

---

**Phase B.1 complete. Awaiting approval before Phase C. Migration 013 remains unapplied.**

**Trade-off stated plainly:** until a lockfile exists, a fresh install may pick different *transitive* versions than the tested environment. The direct pins — which are what broke Phase B — are now correct and will reproduce.
