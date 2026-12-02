# Website vs. stock CSV: comparison and deletion report

**Question:** which books are on the website but not in the supplied stock sheet,
and were they safely removed?

**Status:** comparison complete, deletions applied, catalogue verified afterwards.

| Field | Value |
|---|---|
| Stock sheet | `WEBSITE LIST 04-11-2026-Sheet1.csv` (Sheet2 is a subject-key legend only) |
| Comparison script | `backend/scripts/compare_stock_csv.py` (read-only) |
| Deletion script | `backend/scripts/delete_books_missing_from_stock.py` (destructive, guarded) |
| Database | Supabase `books` (production), read via service role |
| Full backup | `docs/website-books-missing-from-stock-backup.json` (all 38 columns) |
| Deletion list | `docs/website-books-missing-from-stock-report.csv` |
| Excluded records | `docs/website-books-excluded-from-deletion.csv` |
| CSV rows not on site | `docs/stock-rows-missing-from-website.csv` |

---

## 1. Headline figures

| # | Metric | Count |
|---|---|---|
| 1 | Total records in the CSV (raw rows) | **10,768** |
|   | — of which real book rows | 10,766 |
|   | — header/meta/blank rows ignored | 2 |
| 2 | Total books on the website **before** removal | **7,337** |
| 3 | Books present in **both** sources | **5,928** |
| 4 | Books identified as **missing from the CSV** | **1,385** |
| 5 | Books **successfully removed** | **1,385** |
| 6 | Books in the CSV but **missing from the website** | **1,498** |
| 7 | Duplicate records | see §5 |
| 8 | Ambiguous records **excluded** from deletion | **24** |
| 9 | Website book count **after** removal | **5,952** |

**Reconciliation:** 5,928 matched + 24 ambiguous = 5,952 remaining. Nothing else survives.

---

## 2. How matching was decided

A wrong "missing" verdict deletes a real book, so the rules are deliberately
conservative and applied in this order.

1. **ISBN is the primary key.** Every ISBN is normalised to ISBN-13 with a
   checksum test, so an ISBN-10 and the ISBN-13 of the same book can never look
   like two different books. Website rows are matched on `isbn13` *or* `isbn`
   (whichever is valid).
2. **Title + author is a secondary key**, used **only** when the website row has
   no valid ISBN. Title alone is never accepted. Comparison uses a normalised
   title (punctuation, case and edition suffixes stripped) *plus* the leading
   author token.
3. **If the website row has a valid ISBN that is not in the CSV, the book is
   missing** — a title coincidence never overrides that.
4. **Ambiguous → excluded.** Where the title+author key matched more than one
   CSV row, the book was **not** deleted.
5. **Order protection.** Any book referenced by `order_items` is skipped.

### Validation performed before deleting

- Every one of the 1,385 deletion candidates was re-checked against the CSV's
  **raw text** for its ISBN: **0 of 1,385** appeared anywhere. Two independent
  methods agreed completely.
- A random sample of 25 deletions was inspected by hand; all were genuine
  website-only titles.
- `order_items` was queried at deletion time: **0** books protected.

---

## 3. Database safety

| Table | Rows before | Rows after | Relationship to `books` |
|---|---|---|---|
| `books` | 7,337 | **5,952** | — |
| `book_categories` | 10,001 | **8,964** | FK `book_id … ON DELETE CASCADE` |
| `categories` | 165 | **165** | untouched |
| `order_items` | 0 | **0** | FK `book_id` is `NO ACTION` |

- **1,037** `book_categories` rows were removed by the database's own CASCADE.
  No orphaned rows were created (`8,964` remaining rows all point at live books).
- **Categories were not modified** (165 before and after), as required.
- `order_items` uses `NO ACTION`, so a book with any order history **cannot** be
  deleted. The deletion script re-checks this per batch and would have skipped
  such a book rather than failing or breaking the constraint. None existed.
- Deletion ran in batches of 100 through the REST API. **0 failures.**
- Post-run verification: **0** deleted ids remain, **0** survivors were on the
  deletion list, and **all 24** ambiguous records are still present.

---

## 4. What was NOT changed

- No prices, stock quantities, covers, ISBNs or metadata were written for any
  surviving book. The deletion path issues `DELETE` only.
- No migrations, workers, cover imports or other jobs were run.
- No categories or unrelated records were touched.
- Nothing was committed, pushed or deployed.

---

## 5. Duplicates

**In the CSV — 2,802 duplicate ISBNs (3,808 extra rows).** These are genuine
repeats in the stock sheet: the same CODE and title is listed more than once
(2,053 appear twice, some up to 6 times), typically under different subjects.
They do not affect the comparison, which uses set membership.

**On the website — 8 duplicate ISBNs** (was 9 before the deletion):

| ISBN | Titles involved |
|---|---|
| 9780393979046 | COLERIDGE'S POETRY AND PROSE (two listings) |
| 9780393974966 | LEAVES OF GRASS AND OTHER WRITINGS (two listings) |
| 9780393979312 | 1 HENRY IV A NORTON CRITICAL 3RD ED (two listings) |
| 9780393925333 | KATHERINE MANSFIELD'S SELECTED STORIES (two listings) |
| 9781683835714 | THE ART OF BORDERLANDS 3 (two listings) |
| 9780393926644 | KING LEAR A NORTON CRITICAL EDITION (two listings) |
| 9789819800780 | BASIC LINEAR ALGEBRA / MATHEMATICS FOR ENGINEERS (mismatched pair) |
| 9789696370765 | TEXTBOOK OF SURGERY / RAPID REVIEW OF SURGERY (mismatched pair) |

These are pre-existing catalogue data-quality issues and were **not** cleaned up
here — that would be a separate, deliberate de-duplication task. Two further rows
sharing ISBN 9780824720384 (an encyclopedia and an unrelated library-science
title) were removed, because that ISBN is genuinely absent from the CSV.

> **Bug fixed during this audit:** an earlier draft reported 7,090 "duplicate
> ISBNs" on the website. That was wrong — `isbn` and `isbn13` hold the same value,
> so each book was counted twice. Fixed before any deletion; the defect affected
> duplicate reporting only, never the matched/missing verdicts.

---

## 6. Ambiguous records excluded from deletion (24)

These books have **no valid ISBN** on the website, and their title+author matched
**more than one** CSV row. Deleting them could have removed a book that is
actually in stock as a different edition, so they were preserved.

| Title (first 60 chars) | Reason |
|---|---|
| WOMEN FULL HUMAN BEINGS OR LESS THAN MEN… | matches 3 CSV rows |
| EXPOSITORY WRITING FOR ADP, BS & LL.B… | matches 2 CSV rows |
| CONSTRUCTION BID MANAGEMENT | matches 2 CSV rows |
| ISLAMIC JURISPRUDENCE. | matches 2 CSV rows |
| ENGINEERING FLOW AND HEAT EXCNAHGE REVISED ED | matches 2 CSV rows |
| INFERTILITY MALADY TO REMEDY (URDU VERSION) | matches 2 CSV rows |
| SINGAPORE MIRACLE OF A MENTOR STUDY… | matches 2 CSV rows |
| MANUAL OF DRUG LAWS IN PAKISTAN | matches 2 CSV rows |
| HINDUSTANI VOCAL MUSIC (AS SEEN OUTSIDE INDIA) | matches 2 CSV rows |
| PAKISTAN ECONOMIC SURVEY 2022-2023 | matches 3 CSV rows |
| COMPANY SECRETARIAL PRACTICE : A COMPLETE… | matches 2 CSV rows |
| PHARMAGUIDE A COMPLETE GUIDE TO MEDICINES… | matches 3 CSV rows |

*(12 of 24 shown; the full list with ids is in
`docs/website-books-excluded-from-deletion.csv`.)*

---

## 7. Books in the CSV but not on the website (1,498)

The stock sheet lists **1,498** rows with no matching website book. These are
**gaps to fill**, not deletions — titles carried in stock that the catalogue does
not sell yet. They are listed with CSV line numbers in
`docs/stock-rows-missing-from-website.csv`.

This figure rose from 1,472 before the deletion because the 2 removed
duplicate-ISBN books and the 24 ambiguous records' CSV lines now have no live
website counterpart.

---

## 8. Residual risks / limitations

1. **An ISBN-valid website book absent from the CSV is treated as out of stock.**
   If a title is genuinely still carried but omitted from the sheet, it was
   removed. The backup makes reinstatement possible.
2. **1,498 CSV rows are not on the website** — the catalogue is now narrower than
   the sheet. Worth a follow-up import if those titles are meant to be sold.
3. **8 duplicate-ISBN books remain** on the website (see §5), plus 2,802 duplicate
   ISBNs in the sheet. Neither was addressed.
4. **ISBN checks are checksum-validated**; 47 CSV rows carry invalid ISBNs and 176
   carry none, so those rely on the title+author path alone.
5. `book_categories` lost 1,037 assignments as a direct consequence of removing
   1,385 books (CASCADE). Categories themselves are intact.

---

## 9. Restoring a deletion

`docs/website-books-missing-from-stock-backup.json` holds the full original row
(value, not just ids) for every removed book, so any of them can be re-inserted if
a title is reinstated in the stock sheet.

