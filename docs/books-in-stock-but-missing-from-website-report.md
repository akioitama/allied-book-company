# Books in stock but missing from the website

**Question:** how many books are present in the stock CSV but do **not** exist on
the Allied Book Company production website?

**Mode: READ-ONLY.** Nothing was inserted, updated or deleted. No migration, no
worker, no application-code change, and nothing was committed, pushed or deployed.
The only side effects are this report and the CSV lists it references.

| Field | Value |
|---|---|
| Stock sheet | `WEBSITE LIST 04-11-2026-Sheet1.csv` |
| Comparison tool | `backend/scripts/compare_stock_csv.py` (read-only, pre-existing) |
| Website catalogue | Supabase `books`, read via service role, paged to exhaustion |
| Snapshot | 5,952 books (state after this session's earlier removals) |
| Missing-books list | `docs/stock-rows-missing-from-website.csv` |
| Ambiguous list | `docs/website-books-excluded-from-deletion.csv` |

---

## 1. Headline figures

| # | Metric | Count |
|---|---|---|
| 1 | Total book records in the CSV | **10,766** (10,768 raw rows) |
| 2 | Total books in the website catalogue | **5,952** |
| 3 | Books present in both | **5,928** |
| 4 | **Books in the CSV but missing from the website** | **1,498** |
| 5 | Percentage of CSV books missing | **13.91%** |
| 6 | Ambiguous records (held separately) | **24** |

**Reconciliation:**

- CSV: 5,928 matched + 1,498 missing + 24 ambiguous = **10,766** OK
- Website: 5,928 matched + 24 ambiguous = **5,952** OK

---

## 2. An important nuance: rows vs. distinct books

The stock sheet lists the same book more than once (it appears under several
subject shelves). So the missing figure can be read two ways, and both are true:

| Measure | Count |
|---|---|
| Missing CSV **rows** | **1,498** |
| Missing **distinct ISBNs** | **869** |
| Missing **distinct titles** | **950** |

384 ISBNs appear on more than one of the missing rows, accounting for 519
duplicate rows. **1,498** is the correct answer to "how many CSV records are
missing"; **869** is the number of individual books that would need adding if
they are to be imported once each.

---

## 3. Matching rules applied

Applied in this order, deliberately conservative:

1. **ISBN is the primary key.** Every ISBN is normalised to ISBN-13 with a
   **checksum test**, so an ISBN-10 and the ISBN-13 of one book can never look
   like two different books.
2. **Title + author is the secondary key**, used **only** when the website row
   has no valid ISBN. Title alone is never accepted: the key is the normalised
   title (case, punctuation and edition suffixes stripped) **plus** the leading
   author token.
3. **A valid ISBN absent from the CSV means the book is missing** - a title
   coincidence never overrides it. This is what prevents different editions
   being treated as matches.
4. **More than one candidate becomes ambiguous**, reported separately and never
   counted as a confident match.

---

## 4. Validation performed

A plausible-looking number can hide a matching bug, so the result was checked
three ways:

- **Zero false positives.** All **1,368** missing entries carrying a valid ISBN
  were re-checked against the website's full set of 5,888 ISBN keys: **0** of
  them exist in the database.
- **Set-level check.** Missing rows were compared against website ISBN keys
  independently of the matching loop - same answer, 0 overlaps.
- **Arithmetic.** The totals reconcile exactly, in both directions (section 1).

---

## 5. Composition of the 1,498 missing rows

| ISBN state | Rows | Note |
|---|---|---|
| Valid ISBN-13 / ISBN-10 | **1,368** | high confidence - the ISBN simply is not on the site |
| Invalid ISBN (failed checksum) | **20** | matched on title+author only, lower confidence |
| No ISBN at all | **110** | matched on title+author only, lower confidence |

The 130 rows in the bottom two bands were reported as missing only because their
title+author matched no website book. They are the least certain entries and are
worth a manual glance before any import.

---

## 6. Duplicates and ambiguous records

**Ambiguous - 24 records, excluded from the missing list.**
These website books have no valid ISBN, and their title+author matched **more
than one** CSV row, so they were not guessed either way:

| Title (first 46 chars) | Candidates |
|---|---|
| WOMEN FULL HUMAN BEINGS OR LESS THAN MEN... | 3 CSV rows |
| EXPOSITORY WRITING FOR ADP, BS & LL.B... | 2 |
| CONSTRUCTION BID MANAGEMENT | 2 |
| ISLAMIC JURISPRUDENCE. | 2 |
| ENGINEERING FLOW AND HEAT EXCNAHGE REVISED ED | 2 |
| INFERTILITY MALADY TO REMEDY (URDU VERSION) | 2 |
| SINGAPORE MIRACLE OF A MENTOR STUDY... | 2 |
| MANUAL OF DRUG LAWS IN PAKISTAN | 2 |
| HINDUSTANI VOCAL MUSIC (AS SEEN OUTSIDE INDIA) | 2 |
| PAKISTAN ECONOMIC SURVEY 2022-2023 | 3 |
| COMPANY SECRETARIAL PRACTICE... | 2 |
| PHARMAGUIDE A COMPLETE GUIDE TO MEDICINES... | 3 |

*(12 of 24 shown; full list in `docs/website-books-excluded-from-deletion.csv`.)*

**Duplicates in the CSV - 2,802 duplicate ISBNs (3,808 extra rows).**
Genuine repeats in the sheet: the same CODE and title listed under different
subjects (2,053 appear twice, some up to 6 times). They do not affect
correctness, because matching uses set membership.

**Duplicates on the website - 8 duplicate ISBNs** (pre-existing data-quality
issue, unrelated to this comparison).

---

## 7. Complete list of missing books

All 1,498 rows are in **`docs/stock-rows-missing-from-website.csv`**, with these
columns: `line` (CSV row number), `code`, `isbn_raw`, `isbn` (normalised),
`isbn_status`, `title`, `author`, `category`, `subject`, `publisher`, `year`,
`binding`.

Sample:

| CSV line | ISBN | Title | Author |
|---|---|---|---|
| 11 | 9781292073064 | INTRODUCTION TO AGRICULTURAL ECONOMICS 6TH ED GLOBAL ED | PENSON |
| 38 | 9781789243178 | PLANT PATHOLOGY AND PLANT DISEASES | TRONSMO |
| 72 | 9789819912094 | PLANT DISEASE FORECASTING SYSTEMS... | CHAKRABARTI |
| 81 | 9780241343265 | ENCYCLOPEDIA OF PLANTS AND FLOWERS... | BRICKELL |
| 89 | 9780241339923 | TREES, LEAVES, FLOWERS & SEEDS... | JOSE |

---

## 8. Limitations

1. **Snapshot in time.** Measured against the catalogue as it stands (5,952
   books). If records change, the figure changes.
2. **130 low-confidence rows.** The 20 invalid-ISBN and 110 no-ISBN rows rest on
   title+author matching only. They are reported, not hidden, but deserve review.
3. **This does not judge desirability.** "Missing" means absent from the website,
   not "should be sold". Whether these titles are imported is a separate decision.
4. **Sheet2 is a legend**, not data (subject keys), so it contributes no rows.

---

## 9. Conclusion

> **1,498 CSV book records (869 distinct ISBNs / 950 distinct titles) are present
> in the stock sheet but do not exist on the website - 13.91% of the CSV.**
>
> 5,928 books match between the two sources, and 24 records were ambiguous and
> are reported separately rather than guessed.
