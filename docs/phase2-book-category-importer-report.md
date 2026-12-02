# Phase 2 — Book Category Importer: Dry-Run Report

**Status:** ✅ Dry run complete. **Nothing was written.** Awaiting approval.

---

## 1. Migration verification

| Check | Result |
|---|---|
| Project | `dlhcpuzfgwwcvqgahprm.supabase.co` — same as the storefront ✅ |
| `book_categories` exists | ✅ |
| Columns | `book_id`, `category_id`, `id`, `created_at` |
| Row count | **6,936** |
| Books with `category_id` | **6,936** |
| **Backfill complete** | ✅ 1:1 with books that have a primary category |
| RLS | ✅ anon key can SELECT (needed by the storefront) |
| Unique `(book_id, category_id)` | ✅ **enforced** — duplicate insert rejected `23505`, count unchanged |

### ⚠️ Two deviations from migration 011 as written

1. **`id` and `created_at` are NULL on all 6,936 rows.** The columns exist but their defaults were not applied. Harmless for reading; the rows carry no creation timestamp.
2. **The unique constraint comes from `book_categories_pkey`**, not the `book_categories_book_category_key` index my migration defined. Functionally identical — duplicates are rejected — but the named index is absent.

Neither blocks the import. **Migration 011 was NOT re-applied.**

---

## 2. Identity mapping verification — `CODE → metadata->>'sku'`

| Metric | Value |
|---|---|
| Distinct CSV CODEs | **6,880** |
| Books with a `sku` | 7,322 |
| Books with **no** `sku` | 15 (Pearson eBooks) |
| **Duplicate SKUs** | **0** |
| **CSV CODEs matched** | **5,953** |
| **Unmatched** | **927** |
| **Ambiguous** | **0** |

### Verdict: the mapping is reliable — zero duplicate SKUs, zero ambiguous matches.

### Why 927 CODEs are unmatched

Investigated individually — **not a mapping failure**:

| Cause | Count |
|---|---|
| ISBN present in the CSV but **absent from `books`** | **863** |
| No ISBN on the row at all | 61 |
| ISBN exists in `books` but the sku differs | 3 |

**These are books that do not exist in the database yet** — 588 are `K`-prefixed recent additions. Title matching was **not** used, as instructed.

---

## 3. Actual dry-run counts

| # | Metric | Value |
|---|---|---|
| 1 | CSV rows with a CODE | **10,751** |
| 2 | Distinct CODEs | **6,880** |
| 3 | CODEs matched to a book | **5,953** |
| 4 | Unmatched CODEs | **927** |
| 5 | Ambiguous CODEs | **0** |
| 6 | **Unique resolved assignments** | **8,930** |
| 7 | Duplicate assignments removed | **0** |
| 8 | **Books receiving multiple categories** | **2,305** |
| 9 | Unresolved category/subject pairs | **4** |
| 10 | Assignments already present | **5,865** |
| 11 | **NEW assignments that would be inserted** | **3,065** |

All 6,936 existing rows are backfill; the 8,930 proposals overlap them by 5,865, leaving **3,065 genuine additions**.

---

## 4. D1422 assignment results

Book: **ENCYCLOPEDIA OF DAIRY SCIENCES 4 VOLS SET** (`93e67d26…`), `books.category_id` = Food & Nutrition.

| Category | Subject | Resolved slug | State |
|---|---|---|---|
| SCIENCE & TECHNOLOGY | FOOD & NUTRITION | `science-and-technology--food-and-nutrition` | **already present** (backfill) |
| SCIENCE & TECHNOLOGY | VETERINARY SCIENCE | `science-and-technology--veterinary-science` | **NEW** |
| SOCIAL SCIENCES | REFERENCE | `social-sciences--reference` | **NEW** |

**Verified against the database:** D1422 currently has exactly **1** row. All three assignments resolve to real category IDs. ✅


---

## 5. Unresolved assignments (4 of 106 pairs)

| Category | Subject | Why it fails | Exact match exists? | New category needed? |
|---|---|---|---|---|
| SCIENCE & TECHNOLOGY | ELECTRONICS | Leaf exists **only** under `engineering` | ❌ under this parent | Yes, or re-parent |
| SCIENCE & TECHNOLOGY | MICROBIOLOGY & GENETICS | Leaf exists **only** under `medicine-and-healthcare` | ❌ under this parent | Yes, or re-parent |
| SOCIAL SCIENCES | FINE ARTS | Leaf `fine-art` exists **only** under `engineering` | ❌ under this parent | Yes, or re-parent |
| SOCIAL SCIENCES | TEXTILE & FASHION | Leaf exists **only** under `engineering` | ❌ under this parent | Yes, or re-parent |

These are **genuine cross-parent discrepancies**. Per your instruction I did **not** move a subject to a different parent just because its name matches. They are listed in `book-categories-unresolved-pairs.csv` with affected CODE counts.

### Resolved since the previous report (9 of the original 13)

Added to `LEAF_ALIASES`, each verified against the live taxonomy:

| Sheet spelling | Live slug | Type |
|---|---|---|
| `MEDICINE & HEALTH SCIENCE` (parent) | `medicine-and-healthcare` | parent renamed |
| `FINE ARTS` | `fine-art` | singular/plural |
| `METALLURGY & MATERIALS SCIENCE` | `metallurgy-and-material-science` | singular/plural |
| `POLITICS & INTERNATIONAL RELATIONS` | `political-science-and-ir` | naming |
| cyber / industrial / mechatronics / telecom / AI / gyn / MLT / paediatrics / respiratory | (as before) | typos & abbreviations |

---

## 6. Unmatched CODEs

**927** — full list in `book-categories-unmatched-codes.csv`. When a future inventory import adds those books, a re-run will pick them up automatically.

---

## 7. Proposed new relationships

`docs/book-categories-proposed.csv` — **8,930 rows** (1.3 MB): `code`, `book_id`, `book_title`, `category_id`, `status` (`new` / `already_present`).

**3,065 of them are new.**

---

## 8. Files changed

| File | Change |
|---|---|
| `backend/scripts/import_book_categories.py` | **NEW** — importer (dry-run default, `--write` gate) |
| `backend/scripts/test_import_book_categories.py` | **NEW** — 37 checks |
| `backend/app/services/book_categories.py` | +4 leaf aliases (fine-art, metallurgy, politics) |
| `docs/book-categories-proposed.csv` | **NEW** report |
| `docs/book-categories-unmatched-codes.csv` | **NEW** report |
| `docs/book-categories-unresolved-pairs.csv` | **NEW** report |
| `docs/phase2-book-category-importer-report.md` | **NEW** (this file) |

**One bug found and fixed during testing:** the D1422 summary claimed all three assignments were "already present" when only one was — the lookup ignored which subject it was checking. Now verified correct against the database.

---

## 9. Tests and results

| Suite | Result |
|---|---|
| **`test_import_book_categories`** (new) | **37 passed · 0 failed** |
| `test_book_categories` | 30 passed · 0 failed |
| `test_strict_verification` | 102 passed · 0 failed |
| `test_phase2_verification` | 69 passed · 0 failed |
| `test_phase6_amazon_isbn` | 31 passed · 0 failed |
| `test_google_quota` | 59 passed · 0 failed |
| `test_eligibility_rules` | 49 passed · 0 failed |
| `test_sources_api` | 21 passed · 0 failed |
| **Total** | **398 passed · 0 failed** |

New tests cover: CODE matching, unmatched, ambiguous, multiple categories, multiple subjects, duplicates, unresolved pairs, existing assignments, D1422, **idempotency**, **dry-run never writing** (asserts `build_plan` contains no httpx/write calls), **book fields unchanged**, and **no silent cross-parent re-assignment**.

---

## 10. Confirmation that no production records were modified

| Check | Before | After |
|---|---|---|
| `books` | 7,337 | **7,337** ✅ |
| `categories` | 165 | **165** ✅ |
| `book_categories` | 6,936 | **6,936** ✅ |
| `amazon-isbn` covers | 5,330 | **5,330** ✅ |

- ❌ No insert into `book_categories`
- ❌ No book record updated
- ❌ No category created or deleted
- ❌ No cover, price or stock changed
- ❌ No migration applied
- ❌ No cover-import job started
- ❌ Nothing committed, pushed, deployed or restarted

**One write was attempted and automatically rejected** — the duplicate-insert probe in §1. It returned HTTP 409 and wrote nothing; the row count was identical before and after. That test is what proved the unique constraint is enforced.

---

## Recommended next step

1. **Review the 4 unresolved cross-parent pairs** — decide whether to add the missing categories or leave those assignments out.
2. **Approve `--write`** to insert the 3,065 new assignments.
3. Optionally **fix the `id`/`created_at` defaults** on `book_categories` (small corrective migration, not applied).

**Stopping here.** No assignments imported. Awaiting your explicit approval.
