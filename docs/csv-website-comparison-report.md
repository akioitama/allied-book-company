# Stock CSV ↔ website: two-way audit

> **Update (2026-12-02).** The **35** valid-ISBN books listed here have since been
> imported — see [`valid-isbn-books-import-report.md`](valid-isbn-books-import-report.md).
> The figures below are the pre-import snapshot; re-running
> `python -m scripts.audit_csv_vs_website` now reports **95** missing
> (81 no ISBN + 14 invalid ISBN, all held for manual review) and the website at
> **6,807** books.

**Mode: READ-ONLY.** No INSERT, UPDATE, DELETE or UPSERT was issued. No book,
category, subject, stock, price, cover or slug was modified. No migration,
worker or cover-import job was started. Nothing was committed or deployed.

| Field | Value |
|---|---|
| CSV | `WEBSITE LIST 04-11-2026-Sheet1.csv` (1,948,360 bytes) |
| CSV location | `C:\Users\LENOVO\Downloads\WEBSITE LIST 04-11-2026-Sheet1,WEBSITE LIST 04-11-2026-Sheet2\` |
| Website | Supabase `books`, 6,772 rows, paged in full (7 pages × 1,000) |
| Script | `backend/scripts/audit_csv_vs_website.py` (read-only) |

---

## 1. Summary table

| Metric | Count |
|---|---:|
| Total CSV records | **10,768** (10,766 non-blank) |
| Distinct CSV books | **6,894** |
| Total website books | **6,772** |
| Books present in both | **6,764** |
| CSV books missing from website | **130** |
| Website books missing from CSV | **0** |
| Ambiguous CSV matches | **8** |
| Ambiguous website matches | **1** |
| Duplicate ISBNs in CSV | **2,802** (3,808 extra rows) |
| Duplicate ISBNs on website | **8** |

### Records or distinct books?

- **Total CSV records (10,768)** — *rows*, including repeats of one book under
  several subjects, plus 2 blank rows.
- **Distinct CSV books (6,894)** — one per distinct ISBN (or, where the ISBN is
  absent/invalid, per normalised title+author). All other CSV figures use this.
- **Website books (6,772)** — one per database row.
- **Present in both (6,764)** — includes the **8 ambiguous** books, where a match
  exists but two website books claim the same ISBN.
- **Missing (130 / 0)** — the two list files, one row per distinct book.

**Reconciliation:** 6,764 matched + 130 missing = **6,894** distinct CSV books ✔

---

## 2. Methodology

Identical rules applied in **both** directions:

1. **ISBN is primary.** Normalised to ISBN-13 with a checksum test; ISBN-10 is
   converted to its ISBN-13 equivalent. Only checksum-valid values become keys.
2. **Title + author is secondary**, used only when the ISBN is missing or
   invalid on that side. Titles are normalised for case, punctuation,

---

## 3. CSV books missing from the website (130)

Written to **`docs/csv-books-missing-from-website.csv`** with original row
numbers, ISBN, title, author, publisher, category, subject and CODE.

| ISBN state | Count |
|---|---:|
| Valid ISBN-13 / ISBN-10 absent from the website | **35** |
| No ISBN, title+author matched nothing | **81** |
| Invalid ISBN, title+author matched nothing | **14** |
| **Total** | **130** |

**34 of the 130 are School-section books**, excluded from the earlier import by
instruction — their absence is expected and correct.

---

## 4. Website books missing from the CSV (0)

Written to **`docs/website-books-missing-from-csv.csv`** — header only, because
there are none.

Every one of the 6,772 website books traces to a stock-sheet row: 6,764 match on
ISBN (or title+author for the small no-ISBN group) and the remaining 8 are the
duplicate-ISBN pairs in §5. This is the expected consequence of the catalogue
having been built from this sheet and its earlier imports.

---

## 5. Ambiguous matches (9 total)

Written to **`docs/csv-website-ambiguous-matches.csv`**.

**8 CSV-side** — a CSV book whose ISBN is claimed by **two website books**:

| ISBN | Title |
|---|---|
| 9781683835714 | THE ART OF BORDERLANDS 3 |
| 9789696370765 | RAPID REVIEW OF SURGERY 3RD ED |
| 9789819800780 | MATHEMATICS FOR ENGINEERS VOL 2 |
| 9780393974966 | LEAVES OF GRASS |
| 9780393926644 | KING LEAR |
| 9780393979312 | 1 HENRY IV |
| 9780393979046 | COLERIDGE'S POETRY AND PROSE |
| 9780393925333 | KATHERINE MANSFIELD'S SELECTED STORIES |

These are the 8 duplicate-ISBN website books already known from earlier work
(pairs such as "KING LEAR A NORTON CRITICAL EDITION" vs "...CRITICAL ED"). They
are catalogue data-quality issues, not stock discrepancies, and were counted as
matched rather than missing.

**1 website-side** — `FOOD PLANT LAYOUT & SANITATION 3RD ED` (ISBN
9799698543662) has no ISBN in the CSV, and its title+author matches **two** CSV
rows (2878 and 2917). Treated as matched-but-ambiguous, not missing.

---

## 6. Duplicates

**CSV — 2,802 duplicate ISBNs, 3,808 extra rows.** Genuine repeats: one book
listed under several subjects. Collapsed to a single book for all comparisons.

**Website — 8 duplicate ISBNs**, listed in §5.

---

## 7. Limitations

1. **Snapshot.** Measured against the catalogue as it stood during the run
   (6,772 books). A Phase-2 cover-recovery process was writing cover columns
   concurrently; that cannot change book membership.
2. **95 of the 130 missing books (81 no-ISBN + 14 invalid-ISBN)** rest on
   title+author matching alone. They are reported missing only because that key
   found nothing — the weakest evidence band in this audit.
3. **Title normalisation is conservative** (case, punctuation, edition suffix).
   A CSV title differing more substantially from its website counterpart would
   show as missing rather than matched.
4. `Sheet2` is a subject-key legend, not data, and contributes no rows.

---

## 8. Verification

- Both list files were re-opened and their row counts compared to the summary:
  `csv-books-missing-from-website.csv` = **130** rows, matching
  `csv_missing`; `website-books-missing-from-csv.csv` = **0** rows, matching
  `web_missing`. ✔
- The ambiguous file holds exactly **9** rows = 8 CSV-side + 1 website-side. ✔
- Independent spot-checks confirmed the "0 website books missing" result: for
  sample books whose `isbn` was absent from the CSV, the corresponding `isbn13`
  **was** present with an identical title. ✔

   ampersands and edition suffixes; the author key is the leading token.
3. **Different valid ISBNs are never the same book**, even with identical titles.
4. **More than one candidate ⇒ ambiguous**, recorded separately and never
   reported as confirmed missing.
5. **Repeats across shelves collapse to one book**, with every original row
   number retained for traceability.

### A subtlety worth recording

Eight website books carry an `isbn` that differs from their own `isbn13` (e.g.
`isbn=9781119799863` vs `isbn13=9781119799665`). Both fields are checked, so
these match the CSV through whichever value the sheet holds. A check reading
only `books.isbn` would have wrongly reported 78 website books as missing;
verifying `isbn13` confirmed every one really is in the CSV.
