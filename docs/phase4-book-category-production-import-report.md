# Phase 4 — Production Import of Book Categories: Report

**Status:** ✅ Import complete and verified. **Not deployed.**

---

## 1. Migration 012 verification (pre-write gate) — 12/12 passed

| # | Check | Result |
|---|---|---|
| 1 | `id` UUID default applied | ✅ all 6,936 rows had an `id` |
| 2 | `created_at` timestamp default applied | ✅ all had timestamps |
| 3 | Both columns NOT NULL | ✅ |
| 4 | Composite PK `(book_id, category_id)` intact | ✅ `id` is **not** the PK |
| 5 | RLS + policy intact | ✅ anon SELECT `200`, anon INSERT `401` |
| 6 | NULL ids | **0** ✅ |
| 7 | NULL `created_at` | **0** ✅ |
| 8 | Total rows | **6,936** ✅ |

All 6,936 rows share one `created_at` (`2026-11-29T21:40:22.556407+00:00`), confirming the backfill ran as a single statement.

**Independent confirmation after the run:** `test_migration_012` reads the live schema and now sees `id default = gen_random_uuid()` and `created_at default = now()` — the exact values that were *absent* before. That test went from 5 failures (stale pre-migration expectations) to 40/40 passing.

---

## 2. Rebuilt plan — matched the approved 3,065 exactly

| Metric | Approved | Rebuilt |
|---|---:|---:|
| Distinct CSV CODEs | 6,880 | **6,880** |
| Matched books | 5,953 | **5,953** |
| Ambiguous CODEs | 0 | **0** |
| Duplicate SKUs | 0 | **0** |
| Unique resolved assignments | 8,930 | **8,930** |
| Already present | 5,865 | **5,865** |
| **New assignments** | **3,065** | **3,065** |
| Books with multiple categories | 2,305 | **2,305** |
| Unresolved pairs (excluded) | 4 | **4** |

No title-only matching is used anywhere in the importer.

---

## 3. Write-path defect found and fixed before writing

The original write path would have **misreported the import**. It counted rows *sent* rather than rows the database *accepted*, and PostgREST returns `201` with an empty body for conflict-skipped rows — so "3,065 inserted" could have been printed regardless of reality.

Fixes applied before any write:

1. **`return=representation`** — count only rows the database echoes back.
2. **Canary row** — one insert verified first, so a permission/schema problem aborts before bulk damage.
3. **`on_conflict=book_id,category_id`** with `resolution=ignore-duplicates` — probed live on this project with a duplicate pair (`201 []`, row count unchanged), confirming the header is honoured.
4. **Reconciliation** — `final_count − initial_count` must equal reported inserts, otherwise the run exits non-zero.

`test_import_book_categories` gained 5 checks asserting these properties: **42/42 passing**.

---

## 4. Import results

```
canary: HTTP 201, returned 1 row(s)
batches 0..2800 (15 batches): sent 200, inserted 200, skipped 0
batch 3000: sent 64, inserted 64, skipped 0

inserted (per database response) : 3065
skipped  (already existed)       : 0
batch errors                     : 0
book_categories rows             : 6936 -> 10001 (+3065)
reconciliation                   : OK
```

---

## 5. Post-import verification

| # | Metric | Value |
|---|---|---|
| 1 | Total `book_categories` rows | **10,001** |
| 2 | Relationships inserted | **3,065** |
| 3 | Duplicate conflicts skipped | **0** |
| 4 | Books with **multiple** categories | **2,312** |
| 5 | Books with **exactly one** category | **4,669** |
| 6 | Books with **zero** categories | **356** |
| 7 | NULL ids | **0** |
| 8 | NULL `created_at` | **0** |
| 9 | Original 6,936 relationships intact | ✅ **all present, 0 missing** |

**Distribution:** 1→4,669 · 2→1,749 · 3→457 · 4→71 · 5→31 · 6→4 books.

4,669 + 2,312 + 356 = **7,337** — every book accounted for. Duplicate pairs: **0**.

> **On item 4:** the plan predicted 2,305 books receiving multiple categories; the measured figure is 2,312. The plan counted only books the *CSV* pushes into multi-category. The extra 7 were already multi-category from the 6,936 backfill rows. No relationship was created outside the approved set — inserted = 3,065 exactly.

### D1422 — all three assignments present ✅

```
ENCYCLOPEDIA OF DAIRY SCIENCES 4 VOLS SET -> 3 assignment(s)
  - science-and-technology--food-and-nutrition    (pre-existing)
  - social-sciences--reference                    (inserted)
  - science-and-technology--veterinary-science    (inserted)
```


---

## 6. Nothing unrelated changed

SHA-256 digests over full row data, before vs after:

| Object | Count | Before | After | Verdict |
|---|---|---|---|---|
| `books` (id, slug, title, isbn, isbn13, price_cents, stock, category_id, cover_image_url, cover_source, metadata) | 7,337 | `372475b7c8fcad4f` | `372475b7c8fcad4f` | ✅ **identical** |
| `categories` (taxonomy) | 165 | `f9d48014eeb6670a` | `f9d48014eeb6670a` | ✅ **identical** |

**Cover sources unchanged:** `amazon-isbn` 5,330 · `google` 1,115 · `generated` 276 · `openlibrary` 208 · `internet_archive` 3 · null 405 — identical.

The books digest covers titles, ISBNs, prices, stock and cover URLs, so **no book record, cover, price or stock value was modified.**

---

## 7. Storefront readiness

```
anon SELECT for D1422 -> HTTP 200, 3 row(s)
anon INSERT           -> HTTP 401 (denied)
```

Multiple relationships are retrievable through the anon key under the existing RLS policy, and writes remain blocked.

---

## 8. Files changed

| File | Change |
|---|---|
| `backend/scripts/import_book_categories.py` | Write path hardened: representation counting, canary, `on_conflict`, reconciliation |
| `backend/scripts/test_import_book_categories.py` | +5 write-path checks (37 → 42) |
| `backend/scripts/test_migration_012.py` | Now asserts the **post**-migration state (38 → 40 checks) |
| `docs/phase4-book-category-production-import-report.md` | **NEW** (this file) |

Migration 012 was **not modified** — it was applied by you exactly as written.

---

## 9. Tests

| Suite | Result |
|---|---|
| `test_import_book_categories` | ✅ 42 passed |
| `test_migration_012` | ✅ 40 passed |
| `test_book_categories` | ✅ 30 passed |
| `test_strict_verification` | ✅ 102 passed |
| `test_phase2_verification` | ✅ 69 passed |
| `test_phase6_amazon_isbn` | ✅ 31 passed |
| `test_google_quota` | ✅ 59 passed |
| `test_eligibility_rules` | ✅ 49 passed |
| `test_sources_api` | ✅ 21 passed |
| **Total** | **443 passed · 0 failed** |

---

## 10. Restrictions honoured

- ❌ No additional migration applied
- ❌ Category taxonomy unmodified (digest identical)
- ❌ **No unresolved assignment imported** — the 4 cross-parent pairs stayed excluded
- ❌ No book record changed (digest identical)
- ❌ No cover image changed
- ❌ No price or stock changed
- ❌ Nothing deployed or pushed
- ❌ No service restarted
- ❌ No cover-import job started

The import was authorised by this phase after you chose "harden the write path first, then import". That is the only write performed.

---

## Recommended next step

1. Wire the storefront `CategoryList` to `getBookCategories()` on category and product pages (code exists, not deployed).
2. Decide the 4 unresolved cross-parent pairs — add the missing categories, or leave those ~353 assignments out permanently.
3. Revisit the 927 unmatched CODEs once those books are imported; a re-run picks them up automatically and idempotently.

**Stopping here. Nothing deployed.**

`books.category_id` for D1422 is **unchanged**.
