# Quantity Surveying (Civil) — new catalogue record created

**Objective:** create the one authorised catalogue record for the book whose
photograph had no matching record, attach the client's photograph as its cover,
and verify it against live production.

**Status: completed and verified against production.**

---

## 1. The record

| Field | Value |
|---|---|
| **Database record ID** | `5a0e9453-0a11-442b-b666-a12828b8d61f` |
| **Title** | QUANTITY SURVEYING (CIVIL232) |
| **Author** | ENGR. MUHAMMAD ASIF SHEIKH |
| **Generated CODE** | **L0001** |
| **Slug** | `quantity-surveying-civil232-l0001` |
| **ISBN** | **null** — not visible on the cover, deliberately not invented |
| ISBN-13 | null |
| Price | `price_cents` 100000 = **PKR 1,000** (supplied by the client) |
| Currency | PKR |
| Stock | **5** — the catalogue's own established default |
| Format | paperback |
| Subject / sub-subject | Engineering / Civil Engineering |
| Category | `engineering--civil-engineering` (`1284a992-36ba-4a19-9e17-6f70463487fc`) |
| Active | yes (`is_active = true`) |
| **Cover source** | **`client-image`** |
| **Photograph** | `WhatsApp Image 2026-12-08 at 8.47.34 PM (1).jpeg` |
| Created | 2026-12-08T19:45:58Z |

**Cover URL**

```
https://dlhcpuzfgwwcvqgahprm.supabase.co/storage/v1/object/public/book-covers/L0001_noisbn_client-image.jpg
```

The `noisbn` segment is the established `safe_key()` behaviour for a book with
no ISBN, not a placeholder.

---

## 2. Duplicate check before creating

The record was only created after proving nothing equivalent existed.

| Probe | Rows found |
|---|---:|
| `title ilike '%QUANTITY SURVEYING%'` | **0** |
| `author ilike '%ASIF%SHEIKH%'` | **0** |
| `slug ilike '%quantity-surveying%'` | **0** |
| CODE `L0001` | **0** |
| slug `quantity-surveying-civil232-l0001` | **0** |
| `title ilike '%SURVEYING%'` | 2 — a different book (see below) |

The two rows that mention "surveying" are
**`SURVEYING (VOLUME-1) 4TH ED` (E1703)** and **`SURVEYING (VOLUME-2) 4TH ED` (C 163)**,
both by DUGGAL. Different title, different author, different book — they were
**not** used and **not** modified.

---

## 3. How the CODE was assigned

The catalogue's CODE format is **one letter + four digits** (5,919 of 5,972 codes).

I tested whether the letter encodes the subject shelf and **disproved it**: the
142 Civil Engineering books are spread across all eleven letters in use
(J 27, I 23, G 20, H 13, F 11, E 10, D 6, K 6, B 6, C 4, A 3). The letter is an
**import-batch identifier**, not a taxonomy code, so no shelf letter exists to
inherit.

Letters **A–K are in use; L–Z are entirely unused.** `L0001` is therefore the
first free code in the established shape — unique, no collision, and it passes
the project's own `CODE_RE = ^[A-Za-z0-9][A-Za-z0-9._/-]{0,31}$`.

---

## 4. Fields deliberately left unset

Nothing was invented. Where the book's own cover gave no answer, the column is
`null`, matching how the existing catalogue stores unknown values:

| Field | Value | Why |
|---|---|---|
| `isbn`, `isbn13` | null | Cover shows no ISBN. **45 existing books have no ISBN.** |
| `description` | null | Not on the cover; 0 words invented. |
| `publisher` / `publish_year` | not set | Not visible on the cover. |
| `pages`, `weight_grams`, `subtitle` | not set | Not visible on the cover. |

The only text stored about the book came from the photograph itself, read by OCR
at 0.95–1.00 confidence:

> According to the New Syllabus / **QUANTITY SURVEYING** / **(CIVIL232)** /
> For **2nd Year** / **(Civil and Architecture Technologies)** / By
> **Engr. Muhammad Asif Sheikh**

The audience is preserved verbatim in `metadata.audience`.


---

## 5. Price and stock — the two values that needed a decision

`books.price_cents` is `NOT NULL`, so it could not simply be omitted.

* **Price — PKR 1,000.** Supplied by the client. The catalogue's own rule is
  `price_cents = round(PKR × 100)`, so **100000**. No price appears on the cover,
  and no catalogue-wide default exists — every one of the 6,807 pre-existing books
  carries a real price (minimum Rs 50). Writing a made-up default was therefore
  not an option, and record creation was held until the client supplied the figure.
* **Stock — 5.** The catalogue's established default: `set_zero_stock_to_five.py`
  deliberately lifted all 729 zero-stock rows to 5, and **no book is left at 0**.
  The client did not specify a quantity, so the established default applies rather
  than a guess.

---

## 6. Verification (re-read from production, not bookkeeping)

| Check | Result |
|---|---|
| Record exists and fields match | **PASS** |
| CODE is `L0001` and unique (1 row) | **PASS** |
| `cover_source = client-image` | **PASS** |
| Cover URL inside `book-covers` bucket | **PASS** |
| Price is exactly PKR 1,000 | **PASS** |
| ISBN null (none invented) | **PASS** |
| `is_active` true | **PASS** |
| **Cover HTTP status** | **200** |
| Content-Type | `image/jpeg` |
| Stored size | 259,233 bytes |
| **Image decodes** | **JPEG 1095×1600, mode RGB** |
| Catalogue before / after | 6,807 → **6,808** (**+1**, nothing else added) |
| Appears on the Civil Engineering shelf | **Yes — Rs 1000, stock 5** |
| Product slug resolves | **Yes** |

The stored image was re-encoded from the original by the same rules the other 82
client covers used (EXIF-rotated, RGB, long edge capped at 1600 px, JPEG q88).
**The original photograph on disk is untouched.**

**"ALL CHECKS PASSED."**

---

## 7. Scope — exactly one record

* **Created:** 1 record (`5a0e9453-…`). Catalogue 6,807 → 6,808, difference verified as +1.
* **Uploaded:** 1 object, `L0001_noisbn_client-image.jpg`.
* **Modified:** nothing else. No other book's cover, price, stock, category or
  ISBN was touched; no existing cover was overwritten.

**One thing noticed and left alone:** two CODEs are duplicated in the catalogue —
`I6648` (*AVIAN MEDICINE*) and `J2077` (*LAROUSSE PATISSERIE AND BAKING*), each a
pair of same-title rows created 2026-07-29 and 2026-12-02. These **pre-date this
task** and are unrelated to it; fixing them is outside this authorisation and is
flagged here only so it is not mistaken for fallout from this insert.

---

## 8. Scripts

| Script | Purpose |
|---|---|
| `backend/scripts/create_quantity_surveying_book.py` | Preflight (duplicate/CODE/slug checks), insert, upload cover, set `cover_source`. Dry-run by default; `--apply` writes. |
| `backend/scripts/verify_quantity_surveying_book.py` | Re-reads the row, fetches the public cover, decodes it, re-counts the catalogue. |

```powershell
cd backend
.venv\Scripts\python.exe -m scripts.create_quantity_surveying_book            # dry run
.venv\Scripts\python.exe -m scripts.create_quantity_surveying_book --apply    # write
.venv\Scripts\python.exe -m scripts.verify_quantity_surveying_book            # verify
```

---

## 9. Effect on the 98-photo reconciliation

This closes the last open item. The reconciliation reported
**89 unique books: 82 updated + 8 needing a corrected link + 1 missing record**.
With this record created, that becomes **82 updated + 8 still needing a corrected
photo→record link + 1 now created**. The 8 mis-linked/missed covers remain
outstanding and unchanged by this task.
