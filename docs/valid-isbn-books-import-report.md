# Valid-ISBN books added to the website — import report

**Objective:** add the stock-sheet books that have a **valid ISBN** but were not
on the website.

**Result: all 35 were inserted. 0 duplicates, 0 existing records modified.**

| Field | Value |
|---|---|
| Stock sheet | `WEBSITE LIST 04-11-2026-Sheet1.csv` (10,768 rows / 6,894 distinct books) |
| Source list | `docs/csv-books-missing-from-website.csv` (130 missing; 35 in the valid-ISBN band) |
| Importer | `backend/scripts/import_missing_isbn_books.py` (**insert-only**, dry-run by default) |
| Verifier | `backend/scripts/verify_missing_isbn_import.py` (read-only) |
| State | `docs/.missing-isbn-import-state.json` |
| Verification | `docs/missing-isbn-import-verification.json` |
| Stock backup | `docs/zero-stock-before-update-restricted.csv` (35 rows, `stock_before`) |

---

## 1. Figures

| Metric | Count |
|---|---:|
| Distinct books in the sheet | **6,894** |
| Website books before the import | **6,772** |
| Missing books in total (audit) | **130** |
| **Missing with a valid ISBN** | **35** |
| Inserted | **35** |
| Skipped (already existed) | **0** |
| Failed | **0** |
| Website books after the import | **6,807** (+35) |
| `book_categories` rows after the import | **9,819** (+35) |
| `categories` | **165** (unchanged) |
| Duplicate ISBNs created | **0** |
| Valid-ISBN books still missing | **0** |

**Reconciliation:** the audit's "valid ISBN missing" count dropped from **35 to
0**. The remaining **95** missing books are the out-of-scope set — 81 with no ISBN
and 14 with an invalid ISBN — whose absence rests on title+author matching alone
and which were deliberately left for manual review.

---

## 2. What was in scope, and what was not

Scope is exactly the valid-ISBN band of `scripts/audit_csv_vs_website.py`:

| Band | Count | Action |
|---|---:|---|
| Valid ISBN-13 / ISBN-10, absent from the site | **35** | **imported** |
| No ISBN, title+author matched nothing | 81 | held (unchanged) |
| Invalid ISBN, title+author matched nothing | 14 | held (unchanged) |

33 of the 35 are DK / Usborne / Pearson titles filed under `BOOKS FOR SCHOOL`
(they also sit on Science, Social Sciences or Medicine shelves). **They were
imported rather than excluded**: the earlier "exclude the School section" rule
belonged to a different brief, and these titles were explicitly requested here.

---

## 3. How each book was written

Conventions were taken from the project's existing importer
(`scripts/import_stock_books.py` + `scripts/generate_stock_update_sql.js`) and
**re-verified against live rows before use** (398 catalogue rows re-checked:
prices matched exactly, so the rule is the catalogue's own).

| Field | Rule applied |
|---|---|
| `title`, `author` | CSV; author defaults to `N/A` |
| `isbn` / `isbn13` | checksum-validated, normalised to ISBN-13 |
| `price_cents` | `round(PKR × 100)`; PKR = `LIST PRICE × QTY` for foreign currency, `LIST PRICE` for RS/PAK |
| `stock` | `QTY` **only** when the sheet's currency is RS/PAK; otherwise 0 (§5) |
| `format` | from `BINDING` (HB→hardcover, PB→paperback) |
| `publish_year` | from `YEAR`, only when 1800–2100 |
| `subject` / `sub_subject` | canonical taxonomy names from the project's own resolver (CHECK-constrained) |
| `slug` | `<title-slug>-<code>`, with a numeric suffix if it were ever taken |
| `metadata` | `source: "stock-csv-import"`, `sku`, `pak_rs`, `source_price`, `conversion_rate`, `source_currency`, `publisher_name`, `bind_raw`, `subject`, `sub_subject`; School rows also carry `school_section: true` |
| Shelves | primary `category_id` **and** one `book_categories` row per resolved shelf |

### The `QTY` trap, again

For imported titles the sheet's `QTY` column holds the **FX rate** (314.55,
422.90, 3.21 …), not a quantity. The importer therefore treats `QTY` as stock
only for RS/PAK rows, and only as a conversion rate otherwise.

### Two duplicates avoided, one pairing completed

- `9780600636878` (LAROUSSE PATISSERIE AND BAKING) already existed as
  `larousse-patisserie-and-baking-j2077` under ISBN `600636208`, and
  `9780963699657` (AVIAN MEDICINE) already existed as
  `…-i6648` under its ISBN-10 `963699652`. **The site carries some books under two
  ISBNs**, so the new rows are slugged `larousse-patisserie-and-baking-j2077-2`
  and `avian-medicine-principles-and-application-abridged-ed-i6648-2`.
- `9781292496924` (Pearson IGCSE Physics eBook) was **already listed** in
  `SCHOOL_BOOK_ISBNS` (`frontend/src/lib/shipping.ts`) but had never been added to
  the catalogue — the missing half of the pairing. It now exists, so the e-book
  rules apply to a book that is actually on the site.

---

## 4. Safety measures

- **Insert-only.** `INSERT` throughout; no upsert, no content update, no delete.
- **Per-row re-check** of ISBN, ISBN-13 and slug against production immediately
  before insertion, so an existing record can never be overwritten.
- **Resumable.** Progress is written to `docs/.missing-isbn-import-state.json`
  every 10 rows; a re-run skips what is already inserted.
- **Stock follow-up scoped.** The catalogue had **0** zero-stock books before the
  import, so any zero-stock row afterwards could only be a newly inserted one. The
  existing `set_zero_stock_to_five.py` gained an `--ids` filter and was run with
  it, updating **only** the 35 new ids and writing its own backup file.
- **Verified after writing** (not inferred from the API response): 35/35 present,
  35/35 shelved, 35/35 priced, 35/35 active, 0 duplicate ISBNs, 0 zero-price
  books; `books` 6,772 → 6,807, `book_categories` 9,784 → 9,819, `categories`
  165 unchanged.

---

## 5. Stock

Rows arrived at stock 0 (no trustworthy quantity for foreign titles) and were then
lifted to **5** by the project's existing zero-stock policy — the same rule
already applied to the 729 books of the previous import. **5 is a blanket floor,
not a verified inventory count**; real quantities should come from a trustworthy
source before the storefront relies on them.

---

## 6. Covers

**34 of 35 books received a cover.** Unlike the previous import (Google Books
quota exhausted, 0/820 covers), the Google Books API answered normally here.

The verifier re-downloads every stored cover and rejects the storefront's own
"missing cover" signatures (1×1 gif, Google's 128×170 stub). Result:
**34 ok (≈300×230–452 px), 0 stubs, 0 broken.**

The one book without a cover is `AVIAN MEDICINE PRINCIPLES AND APPLICATION
ABRIDGED ED` (ISBN 9780963699657, a small-publisher Wingers title with no Google
Books image). The storefront shows its "Cover uncharted" placeholder, and
`scripts/refresh_covers_google.py` / `scripts/sync_covers.py` can retry later.

---

## 7. Items worth knowing (not defects, not changed)

1. **Two sheets, two ISBNs.** The LAROUSSE and AVIAN MEDICINE titles are now
   present under both the sheet's ISBN-13 and the catalogue's original ISBN.
   That is the site's pre-existing convention.
2. **95 missing books remain** (81 no ISBN + 14 invalid ISBN) and still need
   manual review; they were out of scope here.
3. **School books and the e-book rule.** Only the 15 Pearson eBook ISBNs in
   `SCHOOL_BOOK_ISBNS` are treated as e-books. The DK / Usborne School titles are
   physical books, so they correctly keep cash-on-delivery and delivery charges.

---

## 8. Conclusion

> **All 35 valid-ISBN books missing from the website are now live.**
>
> The catalogue grew from **6,772 to 6,807 books**, with **35 shelf assignments**,
> **34 verified covers** and **0 duplicates**. No existing record was modified,
> overwritten or deleted, and the audit now reports **0 valid-ISBN books missing**.
