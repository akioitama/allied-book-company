# Stock books → production import report

**Objective:** import high-confidence books from the stock CSV that were missing
from the website, excluding the entire School section.

**Result: 820 books imported. 0 duplicates created. 0 existing records modified.**

| Field | Value |
|---|---|
| Stock sheet | `WEBSITE LIST 04-11-2026-Sheet1.csv` |
| Planner | `backend/scripts/plan_stock_import.py` (read-only) |
| Importer | `backend/scripts/import_stock_books.py` (**insert-only**) |
| Category backfill | `backend/scripts/backfill_import_categories.py` |
| Verifier | `backend/scripts/verify_stock_import.py` |
| Imported list | `docs/stock-books-imported.csv` (820 rows) |
| Held for review | `docs/stock-books-held-for-review.csv` (128 rows) |

---

## 1. The twelve required figures

| # | Metric | Count |
|---|---|---|
| 1 | Original CSV rows (non-blank) | **10,766** |
| 2 | Distinct candidate books in CSV | **6,894** |
| 3 | Group A — eligible for import | **820** |
| 4 | Group B — low confidence, held back | **94** |
| 5 | Group C — ambiguous, held back | **24** existing + **0** new |
| 6 | School-section rows excluded | **89** |
| 7 | Distinct School books excluded | **34** |
| 8 | **Actual books inserted** | **820** |
| 9 | Skipped (already existed) | **2** |
| 10 | Failed imports | **0** |
| 11 | Remaining eligible missing books | **2** (both genuine slug collisions) |
| 12a | Books with verified covers | **0** |
| 12b | Books without covers | **820** |
|   | Category relationships created | **820** |

**Reconciliation**

- Pre-import: 6,894 distinct CSV books = 5,944 already on site + 950 missing.
- 950 missing = 820 Group A + 94 Group B + 34 School (+ 2 that proved to already
  exist under a different slug).
- Production: 5,952 → **6,772** books (+820).
- `book_categories`: 8,964 → **9,784** (+820).
- `categories`: 165 → **165** (unchanged).

---

## 2. School exclusion — how it was decided

Two independent signals were combined, because they disagree:

| Source | School flag |
|---|---|
| CSV `CATEGORY = "BOOKS FOR SCHOOL"` | 34 missing books / 89 rows |
| Project resolver (`build_subject_catalog.js`) shelf `books-for-school*` | 14 books |

**20 books had `CATEGORY = BOOKS FOR SCHOOL` but resolved to a non-School shelf**
(e.g. `science-and-technology--computer-science`, `social-sciences--geography`).

The brief says: *"If a book belongs to School and another section, exclude the
entire book."* Authority is therefore **category OR shelf**, which excludes all
**34 books / 89 rows**. Using the shelf alone would have wrongly imported 20
School books. All 34 are listed in `stock-books-held-for-review.csv`.

No School category or subject was created.

---

## 3. Confidence groups

**Group A — imported (820).** Valid checksum-verified ISBN, confirmed absent from
production at the moment of insert, at least one existing shelf, not School.

**Group B — held (94).** Invalid or missing ISBN, so the "missing" verdict rests
on title+author alone. Not imported, per instruction. Listed for manual review.

**Group C — ambiguous (24).** The previously identified records whose
title+author matched more than one CSV row. Not imported. **No new ambiguous
cases were found.**

---

## 4. How each book was written

Conventions were taken from the project's own stock importer
(`scripts/generate_stock_update_sql.js`) and **verified against live rows before
use** — 40/40 price calculations matched production exactly.

| Field | Rule applied |
|---|---|
| `title`, `author` | CSV; author defaults to `N/A` when blank |
| `isbn` / `isbn13` | Checksum-validated, normalised to 13 |
| `price_cents` | `round(PKR × 100)`; PKR = LIST PRICE × conversion |
| `format` | from `BINDING` (PB→paperback, HB→hardcover) |
| `publish_year` | from `YEAR`, only if 1800–2100 |
| `subject` / `sub_subject` | canonical taxonomy names (CHECK-constrained) |
| `metadata.publisher` | from `PUBLISHERS` |
| `stock` | **0** — see limitation 1 |

### A data trap worth recording

The sheet's `QTY` and `CONVERSION` columns are **shifted for foreign titles**:
`CONVERSION` holds `1`, while `QTY` holds the FX rate (e.g. 314.55). Treating
`QTY` as stock would have written 314 units for a single-copy book. The importer
therefore uses `QTY` only as the conversion rate for non-RS currencies and never
as stock.

---

## 5. Safety measures

- **Insert-only.** `INSERT` is used throughout; the pre-existing
  `scripts/import_books.py` uses `upsert(on_conflict="slug")` and was therefore
  **not** used, since an upsert could overwrite an existing book.
- **Per-row re-check.** Every candidate was re-tested for slug and ISBN against
  production immediately before insertion, so an existing record cannot be
  overwritten.
- **2 skips are genuine.** `LAROUSSE PATISSERIE AND BAKING` already exists under
  ISBN `600636208`; the CSV carries its ISBN-13 form. Correctly skipped.
- **Resumable.** Progress is saved to `docs/.stock-import-state.json` every 25
  rows; a re-run resumes rather than duplicating.
- **Verified after writing:** 0 duplicate ISBNs, 0 duplicate slugs, 820/820 with
  a category, 0 with a zero price.
- No migration, worker, cover-import job or application code was changed.

---

## 6. Covers — none were available

**0 of 820 books received a cover.** This is not a pipeline failure: the Google
Books API quota (`900/day`) had been consumed earlier in the session by the
cover-discovery run, and every call now answers **HTTP 429 "Quota exceeded"**.

The importer calls the project's existing `fetch_cover_url()` and degrades
gracefully — a cover failure never blocks the book from importing, as your brief
specifies. The storefront already falls back through its own cover chain, and
`scripts/sync_covers.py` is the sanctioned backfill, so these 820 can be covered
later without touching the import.

---

## 7. Limitations and open items

1. **Stock is 0 for all imported books.** The sheet's stock column is unreliable
   for foreign titles (it holds FX rates), and inventing a quantity was not
   acceptable. Stock needs setting from a trustworthy source before these titles
   go on sale.
2. **No covers yet** (section 6) — run `sync_covers.py` when quota resets.
3. **94 Group B books await manual review** (invalid/missing ISBN).
4. **34 School books were excluded by instruction** and are listed, not lost.
5. **2 books remain "missing"** only because an existing book already occupies
   their slug; they are in the catalogue already under that record.

---

## 8. Conclusion

> **820 high-confidence stock books were imported into production.**
>
> The entire School section was excluded (34 books / 89 rows), 94 low-confidence
> and 24 ambiguous records were held for manual review, and no existing record
> was modified, overwritten or deleted.
>
> Production grew from **5,952 to 6,772 books**, with **820 category
> relationships** created and **0 duplicates**.
>
> Outstanding: stock quantities and cover images are still to be populated.

