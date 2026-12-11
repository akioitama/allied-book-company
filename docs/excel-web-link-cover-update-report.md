# Excel WEB LINK cover update — `allied_book_co_new.xlsx`

**Task:** visit the `WEB LINK` supplied for every row of the new client workbook,
extract the book cover from that page, verify the book, validate the image, and
update the matching production cover on Allied Book Company — without ever
overwriting a cover the previous Amazon automation had already applied.

**Outcome:**

| | |
|---|---|
| Workbook | `C:\Users\LENOVO\Downloads\allied_book_co_new.xlsx` (original untouched, sha256 unchanged) |
| Excel rows read | **207** |
| Unique books / ISBNs / CODEs | **207 / 207 / 207** (no duplicates) |
| Rows with a WEB LINK | **207** (no blank links) |
| Amazon-automation books protected | **892** books (1,347 job items) — **0** of them appear in this workbook |
| **Covers successfully updated in production** | **21** |
| Books that already had exactly the same cover | **110** |
| Links unavailable / inaccessible (not bypassed) | **24** |
| ISBN / edition mismatches | **2** |
| Images rejected by validation | **5** |
| Books requiring manual review | **43** (all resolved in the second pass — see below) |
| Production updates failed | **0** |
| Book fields other than the cover changed | **0** |

> **Update — the 43 manual-review books have since been processed.** The client
> approved the supplied row-to-link association for all 43. That second pass
> updated **39**, found **1** already serving the correct cover, and rejected
> **3** whose supplied image fails the project's own validation (one 128×169 px
> thumbnail, two AVIF-only files with no decodable rendition). All 39 updates are
> verified in production and on the live site; 892 protected Amazon covers are
> untouched. Full detail:
> [`docs/excel-web-link-manual-review-report.md`](excel-web-link-manual-review-report.md).

Every one of the 21 updates was re-read from production and re-downloaded
independently: **21 / 21 verified** (HTTP 200, image decodes, bytes identical to
the upload, `cover_source = client-excel`).

Nothing was committed, pushed or deployed; no background worker was started and
no image was deleted. Only `cover_image_url`, `cover_source` and
`cover_checked_at` were written.

### Headline metrics

| Metric | Result |
|---|---|
| Total workbook rows | **207** |
| Unique books | **207** |
| Rows with valid web links | **207** (0 blank, 0 pointing at our own shop) |
| Previously Amazon-updated books skipped | **0** in this workbook — 892 books are protected and none appears here |
| Books successfully updated | **21** |
| Books already having the same cover | **110** |
| Links unavailable or inaccessible | **24** (CAPTCHA 8, HTTP 202 interstitial 6, HTTP 403 5, HTTP 429 5) |
| ISBN / title mismatches | **2** (a third ISBN could not be resolved at all: `E9421`) |
| Images rejected by validation | **5** |
| Books requiring manual review | **43** (42 bare image URLs + 1 page without cover artwork) |
| Production updates failed | **0** |

---

## 1. The workbook (Phase 1)

File: `C:\Users\LENOVO\Downloads\allied_book_co_new.xlsx`
(sha256 `17185ae61f6af46eeac8f7c39ce55f0597fc89d7136253e9ab64a626ea22cea8`,
45,608 bytes), one sheet `allied book`, the familiar 14 columns:

`CATEGORY, SUBJECT, CODE, ISBN, AUTHOR, TITLE, BINDING, YEAR, PUBLISHERS, CUR,
LIST PRICE, CONVERSION, QTY, WEB LINK`

The seven columns this task needs (`CODE`, `ISBN`, `TITLE`, `AUTHOR`,
`PUBLISHERS`, `YEAR`, `WEB LINK`) are all present.

| Metric | Result |
|---|---|
| Rows with a CODE, ISBN and TITLE | 207 |
| Unique books | 207 |
| Unique ISBNs | 207 |
| Duplicate ISBNs | 0 |
| Duplicate CODEs | 0 |
| Rows with a WEB LINK | 207 |
| Rows with a blank WEB LINK | 0 |
| Rows with an invalid ISBN (fails the check digit) | 1 (`B8465`, `97881701750033`) |

The workbook was opened with `read_only=True`, never written to, and its sha256
was compared before and after reading. It was not copied into the repository.

A per-row manifest was created so every book can be tracked individually:
`docs/.excel-web-link-manifest.json` (and a CSV twin,
`docs/.excel-web-link-manifest.csv`). Each record carries the Excel line number,
all 14 sheet columns, the normalised CODE/ISBN, the ISBN check result, the link
classification and the production record the row resolves to.

### What the links are

| Link type | Rows |
|---|---|
| Direct image URL (Shopify/publisher CDN, Amazon image host, ABE, Sapna, Google, …) | 130 |
| External product page (`vanguardbooks`, `oup.com.pk`, `kitaabnow`, `daraz`, `amazon.*`, …) | 77 |
| Our own storefront page (`alliedbook.com`) | 0 |

### Production matching

All 206 rows with a valid ISBN resolved to exactly one production `books` row:
**189** by CODE **and** ISBN (`metadata.sku` + `isbn`/`isbn13`), **17** by ISBN
alone (the book has no CODE, or the sheet's CODE differs but the ISBN is unique).
The one invalid-ISBN row (`B8465`) could not be resolved by ISBN and its CODE is
not in the catalogue, so no book could be identified.

The row `E9421` resolves to **no** production record: its ISBN `9780199400416`
belongs to the book carrying CODE `E9121`. It was skipped rather than guessed.

---

## 2. Protection of previously updated books (Phase 2)

The protected set is **not** inferred from `books.cover_source`. 5,331 books
hold `amazon-isbn`, from several different events, so that value proves nothing.

`backend/scripts/excel_web_link_protection.py` re-read **live** production for
every automation job item and required all three of:

1. `amazon_isbn_items.status = 'Database Updated'` (the terminal success state,
   written only after the image was downloaded, validated, uploaded and read back);
2. the item carries the uploaded `new_cover_url` (and `uploaded_path`);
3. `books.cover_image_url` is, right now, exactly that URL.

| Measure | Result |
|---|---|
| Items with status `Database Updated` | 1,347 |
| …still holding that exact cover in production | 1,347 |
| …dropped (unresolvable book or cover since replaced) | 0 |
| **Distinct protected books** | **892** |
| **Workbook rows that are protected** | **0** — checked by `book_id`, ISBN-13 and ISBN-10 |

Six of the 21 updated books previously carried `cover_source = 'amazon-isbn'`
(B8244, D3796, H0256, H2812, H4206, J1903). Each was checked individually: none
is on the protection list, none appears in `docs/.amazon-cover-exclusions.json`,
and none is referenced by a `Database Updated` job item — their covers came from
the *earlier* 2026-11-09 import, not from the automation this task must protect.

After the run the whole protection list was re-verified: **892 / 892 still hold
the exact URL the automation uploaded**; 0 broken.

---

## 3. Visiting the links, extracting and verifying (Phases 3–5)

`backend/scripts/validate_excel_web_link_covers.py` visits the **exact URL in the
sheet**, one request at a time, with the project's pacing (4 s between requests
to the same host; `REQUEST_DELAY` can be raised with `--delay`). Timeouts,
non-200 answers, blocked sites and undecodable images are recorded, never
retried in a loop.

### Extraction order

1. product-specific structured data — JSON-LD `image` (also `@graph`,
   `mainEntity` and `offeredItem` nodes);
2. Open Graph / Twitter product image (`og:image`, `og:image:secure_url`,
   `twitter:image`);
3. the main product image element (gallery/zoom containers, including
   data-attribute galleries such as Amazon's `landingImage`
   `data-a-dynamic-image` map);
4. other clearly identifiable, **same-site**, ISBN-named or largest cover-shaped
   artwork on the page.

Logos, icons, sprites, banners, author photos, payment/partner tiles,
thumbnails, lazy placeholders and generic promotional images are skipped by name,
by path (`/graphics/`, `/logos/`, `/ui/`, …) and by tag context (`alt`, `class`,
`id`). A cover-sized image is also refused when the `<img>` states a thumbnail
width (`< 120 px`). Off-site artwork is ignored on a shop page, so a partner
banner can never become a cover.

Direct image links are used as the artwork itself; nothing was substituted from a
web search. Where a link *is* the artwork and the same publisher publishes that
file at a larger rendition (Google Books `zoom` sizes of the same image id), the
larger rendition of that same URL was used — and still validated in full.

### Verifying the book before using its image

ISBN first, ISBN-10/13-aware (checksum-validated conversions, never a
look-alike), then title, author, publisher, year and edition. A page that names a
**different** ISBN is rejected; a page that publishes **no** ISBN is only
accepted on independent bibliographic agreement (title ≥ 90 % **and** an author
match) and is then flagged for manual review rather than written.

### Image validation

`cover_import.images.validate_cover` (the project's own rules): downloads,
real format (JPEG/PNG/WebP), decodes with Pillow, ≥ 150×200 px, cover-shaped
aspect 0.45–1.05, not a blank/placeholder tile, not a provider stub. A landscape
image is *inspected*: it is accepted only when its ratio still falls inside the
cover range, otherwise it is recorded with the exact reason. No image is cropped,
stretched or re-encoded — the uploaded bytes are the source bytes.

---

## 4. Upload and production update (Phase 6)

Following the existing cover-import conventions
(`backend/scripts/apply_excel_web_link_covers.py`):

* uploaded to the existing **`book-covers`** bucket as
  **`{CODE}_{ISBN}_client.jpg`** through `cover_pipeline.upload_cover_object`;
* the stored object was **read back** and compared with the bytes written before
  the database was touched;
* **only** `cover_image_url`, `cover_source` (`client-excel`) and
  `cover_checked_at` were written, through `Store.update_cover_if_unchanged`, so
  a cover that changed underneath since validation is refused instead of
  overwritten;
* the row was re-read afterwards and the production URL fetched independently:
  HTTP 200, image type, decodes, bytes identical;
* a book whose live cover already *was* this exact image was **not** touched
  (recorded as *already same cover*).

| Metric | Result |
|---|---|
| Rows identified as `ready` | 131 |
| …already serving exactly that image | 110 |
| …uploaded and written | **21** |
| …failed | 0 |
| Concurrent-change skips | 0 |
| Refused because the book is Amazon-protected | 0 |
| Previous covers replaced | client-image 5, amazon-isbn (2026-11-09 import) 6, client-excel 3, google 2, generated 1, none 4 |

Verification of the live result (`verify_excel_web_link_covers.py`):

| Check | Result |
|---|---|
| Applied books re-read from production | 21 |
| `cover_image_url` still equals the written URL | 21 / 21 |
| URL answers HTTP 200, image content type, decodes | 21 / 21 |
| Served bytes identical to the uploaded image | 21 / 21 |
| `cover_source = client-excel` | 21 / 21 |
| Title / author / ISBN / CODE unchanged; no record inserted, deleted or renamed | 21 / 21 |
| Amazon-automation protected books still intact | 892 / 892 |

---

## 5. Why the other rows were not updated

| Reason | Rows |
|---|---|
| Already serving exactly the same cover image | 110 |
| Bare image URL: no ISBN, title or author is published on an image host, so the book cannot be proven | 42 |
| Site served a CAPTCHA / bot challenge (not bypassed) | 8 |
| Anti-bot interstitial, HTTP 202 (not bypassed) | 6 |
| HTTP 403 — site refuses automated access (not bypassed) | 5 |
| HTTP 429 — site rate-limiting this client (not retried) | 5 |
| Image rejected: too small (127–128 px) / AVIF not a supported cover format | 5 |
| Page names a different ISBN (different edition or book) | 2 |
| Invalid ISBN on the sheet line (`B8465`) | 1 |
| ISBN resolves to a book with a different CODE (`E9421` → `E9121`) | 1 |
| Product page offers no identifiable cover image (`J8717`) | 1 |

None of the inaccessible links was worked around: no CAPTCHA solved, no
authentication or access control bypassed, no proxy/User-Agent rotation, and the
429/403 hosts were not hammered — one paced attempt per run, then the row was
recorded.

The 42 bare-image rows **cannot** be verified from the supplied link alone: an
image URL carries no bibliographic data, the catalogue stores no source-page URL
that names them, and this task does not substitute a different source or a web
search. They need either a product-page link or a human decision; their image
URLs are in the appendix so they can be reviewed quickly.

> **Resolved.** The client has since authorized using the supplied row-to-link
> association for all 43 manual-review rows. That second pass updated **39**,
> found **1** already correct, and rejected **3** on image validity grounds.
> See [`docs/excel-web-link-manual-review-report.md`](excel-web-link-manual-review-report.md).

---

## 6. Scripts and artefacts

New scripts (all under `backend/scripts/`, runnable as `python -m scripts.<name>`):

| Script | Role |
|---|---|
| `inspect_excel_web_link_workbook.py` | Phase 1 — read the workbook (read-only, sha256-checked), build the manifest, resolve production records |
| `excel_web_link_protection.py` | Phase 2 — re-verify the Amazon automation's covers against live production |
| `validate_excel_web_link_covers.py` | Phases 3–5 — visit, extract, verify the book, validate the image, write the plan |
| `debug_excel_web_link_links.py` | diagnostics for one link (what the page serves, which images were found) |
| `apply_excel_web_link_covers.py` | Phase 6 — upload `{CODE}_{ISBN}_client.jpg`, read back, conditional write, verify |
| `reconcile_excel_web_link_state.py` | housekeeping — drops superseded failure records, marks already-matching rows |
| `verify_excel_web_link_covers.py` | independent live verification + protection re-check |
| `build_excel_web_link_report.py` | builds the report numbers and the row-by-row table |

Reused existing code (no duplication of business rules):
`app.services.cover_import.images.validate_cover`,
`app.services.cover_import.matching` (ISBN-10/13 variants, title/author matching),
`app.services.cover_import.publishers`, `app.services.cover_import.store`
(`Store.update_cover_if_unchanged`, `get_live_cover`, and the new shared
`BookLookup`), `app.services.cover_pipeline` (`upload_cover_object`,
`storage_object_exists`, `ensure_bucket`, `CoverHit`).

Artefacts:

* `docs/.excel-web-link-manifest.json` / `.csv` — every Excel row, normalised, with its production record
* `docs/.excel-web-link-protection.json` — the 892 protected books with their job-item and URL evidence
* `docs/.excel-web-link-plan.json` — per-row decision, extracted image URL, match fields, validation result
* `docs/.excel-web-link-apply-state.json` — applied (with previous URL and source), already-matching, failed
* `docs/.excel-web-link-verification.json` — independent live verification, incl. the 892-book protection re-check
* `docs/.excel-web-link-report-data.json`, `docs/.excel-web-link-report-rows.md` — the numbers and the row table
* `logs/excel-web-link-*.log` — raw run logs

To resume or repeat:

```powershell
cd backend
.venv\Scripts\python.exe -m scripts.inspect_excel_web_link_workbook --xlsx "C:\Users\LENOVO\Downloads\allied_book_co_new.xlsx" --resolve
.venv\Scripts\python.exe -m scripts.excel_web_link_protection
.venv\Scripts\python.exe -m scripts.validate_excel_web_link_covers --resume --checkpoint-every 25
.venv\Scripts\python.exe -m scripts.apply_excel_web_link_covers            # dry run
.venv\Scripts\python.exe -m scripts.apply_excel_web_link_covers --apply --resume
.venv\Scripts\python.exe -m scripts.reconcile_excel_web_link_state
.venv\Scripts\python.exe -m scripts.verify_excel_web_link_covers
.venv\Scripts\python.exe -m scripts.build_excel_web_link_report
```

---

## 7. The 21 books updated

| # | CODE | ISBN | Title | Cover | Replaced |
|---:|---|---|---|---|---|
| 1 | `A4087` | 9788131204542 | COULSON & RICHARDSON'S CHEMICAL ENGINEERING SOLUTIONS T… | 198×282 | client-image |
| 2 | `A6214` | 9789332518193 | MULTINATIONAL BUSINESS FINANCE 13TH ED | 263×342 | no cover |
| 3 | `A8936` | 9788177581805 | VOGEL'S TEXTBOOK OF QUANTITATIVE CHEMICAL ANALYSIS 6TH… | 800×1060 | google |
| 4 | `B8244` | 9788173815850 | PRACTICAL MANUAL OF FORENSIC MEDICINE AND TOXICOLOGY | 244×342 | amazon-isbn (2026-11-09) |
| 5 | `C6258` | 9788131791189 | INTERNATIONAL MARKETING AND EXPORT MANAGEMENT 7TH ED | 342×342 | no cover |
| 6 | `D1444` | 9789332508231 | BUILDING CONSTRUCTION METRIC (VOLUME-1) .5TH ED | 500×500 | client-image |
| 7 | `D3796` | 9780198086949 | DESIGN OF REINFORCED CONCRETE STRUCTURES | 269×342 | amazon-isbn (2026-11-09) |
| 8 | `E5833` | 9789351526490 | MASTERING THE BDS 3RD YEAR (LAST 20 YEARS SOLVED QUESTI… | 320×429 | client-image |
| 9 | `F8853` | 9788177588712 | ENGINEERING MATERIALS PROPERTIES AND SELECTION 8TH ED. | 278×342 | no cover |
| 10 | `G3053` | 9780195472196 | OXFORD ENGLISH FOR UNDERGRADUATES REVISED AND UPDATED | 406×548 | client-excel |
| 11 | `H0256` | 9781632404886 | THE SCIENCE OF SAFETY VOL 1 | 253×342 | amazon-isbn (2026-11-09) |
| 12 | `H2598` | 9789352867042 | THE OFFICIAL GUIDE TO PTE ACADEMIC PEARSON TEST OF ENGL… | 263×342 | no cover |
| 13 | `H2812` | 9789332584662 | POWER SYSTEM ANALYSIS A DYNAMIC PERSPECTIVE | 247×342 | amazon-isbn (2026-11-09) |
| 14 | `H4206` | 9789386250131 | MUSSOLINI | 225×342 | amazon-isbn (2026-11-09) |
| 15 | `I2909` | 9789673498369 | SOFTWARE ENGINEERING 10TH ED. | 2045×2560 | client-image |
| 16 | `I2910` | 9789673498185 | COMPILERS PRINCIPLES, TECHNIQUES, AND TOOLS, 2ND ED | 1200×1200 | client-image |
| 17 | `J1033` | 9789694026497 | ANGLO-INDIAN LIVES IN PAKISTAN | 233×350 | google |
| 18 | `J1903` | 9789697834594 | POLITICS ECONOMY AND SOCIETY — ESSAYS ON PAKISTAN | 600×928 | amazon-isbn (2026-11-09) |
| 19 | `J3131` | 9786277521080 | HARVESTING SUCCESS — A COMPREHENSIVE GUIDE TO AGRONOMY… | 720×1012 | generated |
| 20 | `J3995` | 9780199408771 | DESTINED TO FAIL — DEMOCRACY AND STATE BUILDING… | 265×265 | client-excel |
| 21 | `K0828` | 9780190704247 | COVER POINT — IMPRESSIONS OF LEADERSHIP IN PAKISTAN | 265×265 | client-excel |

Every row above was downloaded from the client's own link, ISBN-verified against
the page, validated, uploaded as `{CODE}_{ISBN}_client.jpg`, read back, written
conditionally, and then verified live. The exact cover URLs are in
`docs/.excel-web-link-apply-state.json`.

---

## 8. Row-by-row report

**Every one of the 207 Excel rows** — Excel row number, CODE, ISBN, book title,
WEB LINK, extracted image URL, match-verification result, image-validation
result, production-update result and the exact reason for every skipped or
failed book — is in the generated appendix:

### [`docs/excel-web-link-row-report.md`](excel-web-link-row-report.md)




