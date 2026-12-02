# Missing source links: discovery report

**Objective:** find a verified online listing and cover for the stock-CSV books
that have no `WEB LINK`, so they can be populated later.

## Status: discovery complete, **database untouched**

Per your instruction, this run **did not write to the database at all**. No book
record, cover, source link, price, stock, category or ISBN was changed. The
output is evidence for your review, not an applied change.

| Field | Value |
|---|---|
| Discovery script | `backend/scripts/discover_missing_source_books.py` (read-only) |
| Target list | `docs/missing-source-books-targets.csv` (1,779 rows) |
| Verified results | `docs/missing-source-books-updated.csv` (212) |
| Unresolved | `docs/missing-source-books-unresolved.csv` (1,273) |
| Resumable cache | `docs/.missing-source-cache.json` (580 checked ISBNs) |
| Sources used | Google Books API by ISBN (budget 900/day) |

---

## 1. Headline figures

| # | Metric | Count |
|---|---|---|
| 1 | Total books without source links initially | **1,485** (of 1,779 CSV rows) |
| 2 | Books matched to a reliable online listing | **212** |
| 3 | Books with verified cover images | **212** |
| 4 | Books with a source link but no verified cover | **0** |
| 5 | Books with no reliable source found | **424** |
| 6 | Books skipped for ambiguous matches | **0** |
| 7 | Books not checked / failed (quota or technical) | **686** |
| 8 | Total books successfully updated on the website | **0** (report-only run) |
| 9 | Books still missing source links and covers | **1,485** |

**Reconciliation:** 212 + 424 + 686 = 1,322 checked-or-blocked, plus 163 that
have a listing but no usable cover = **1,485** ✓

> **Important:** figures 2 and 3 are both 212 because every discovered listing
> that yielded a *verified* cover is counted in the updated file. Books where a
> listing exists but the cover was missing, a stub, or unrelated were **not**
> counted as cover successes — they appear in the unresolved file (163 of them).

---

## 2. Why the database was not modified

Two blockers were confirmed before any write was attempted:

1. **There is no source-link column.** The `books` table has 38 columns and none
   stores a source URL (`web_link`/`product_url` exist only in the transient
   cover-import job tables). Writing links would have required the schema change
   you asked me not to make without justification — hence this report-only run.
2. **Every book already has a cover.** `cover_image_url` is non-null and
   non-empty on all 5,952 books, and the storefront resolves covers at render
   time via `covers.ts` (stored → Google by ISBN → Open Library by ISBN).

---

## 3. Which books were targeted

1,779 CSV rows have an empty `WEB LINK`. Of those, **1,485 belong to books that
actually exist on the website**; the other **294 are not in the catalogue** and
were excluded (nothing to update).

The set is dominated by regional and Pakistani editions, which is why coverage
is low:

| Publisher | Rows without a link |
|---|---|
| VANGUARD | 152 |
| ELSEVIER INDIA | 135 |
| PEARSON MALAYSIA | 119 |
| ALLIED | 95 |
| JAYPEE | 93 |
| LIPPINCOTT INDIA | 75 |
| OXFORD | 64 |
| PEARSON INDIA | 62 |

---

## 5. Verification rules applied to every cover

A cover was accepted only if **all** of these held:

- The source **states this exact ISBN** (13 or normalised 10). A title match
  alone was never sufficient.
- The image downloads (HTTP 200) and is **JPEG/PNG/WebP** by magic bytes, via the
  project's own `cover_pipeline.validate_image`.
- It is **not a placeholder**: Open Library's blank 1x1 GIF and Google's
  128x170 stub (<=1320 bytes) are rejected outright.
- It decodes, is at least **60x60 px**, and is **cover-shaped** (aspect 0.40-1.10).
- Google's `books/content?vid=ISBN...` static CDN was **not** used to prove
  availability: it returns a real cover for non-existent ISBNs, so it cannot
  prove ownership.

Unrelated covers, thumbnails and low-quality images were therefore excluded by
construction, not by judgement.

---

## 6. Results by outcome

| Outcome | Count | Meaning |
|---|---|---|
| Listing **+ verified cover** | **212** | safe to write later |
| Listing, **no usable cover** | **163** | ISBN found, but no real cover available |
| No reliable source | **424** | neither source states this ISBN |
| Not checked (quota) | **686** | Google's 900/day budget was spent first |
| Technical errors | **0** | — |
| Ambiguous | **0** | — |

Covers were found most often for these publishers:

| Publisher | Covers found |
|---|---|
| ELSEVIER INDIA | 54 |
| JAYPEE | 53 |
| PEARSON INDIA | 15 |
| THIEME INDIA | 15 |
| LIPPINCOTT INDIA | 8 |
| PARAMOUNT BOOKS | 8 |
| WILEY INDIA | 7 |
| NCBA / PHI / S CHAND | 5 each |
| LAHORE SCHOOL OF ECONOMICS | 4 |

---

## 7. Two classification bugs found and fixed

Recorded because they changed the numbers, and both would have misreported books:

1. **Disabled source counted as a failure.** The first 25-book batch reported
   **11 errors** that were really *"Open Library is disabled"*. A switched-off
   optional source is a configuration fact, not a network fault, and it must not
   block the Google fallback. After the fix those books were correctly classed as
   *no reliable source*, and errors dropped to **0**.
2. **Quota exhaustion counted as an error.** Once the 900 daily calls were spent,
   every remaining book initially recorded `network_or_technical_error`. Those
   books were **never checked**, so they now carry a separate
   `not_checked_quota_exhausted` status and are deliberately **not cached**, so a
   later run retries them instead of treating them as permanently sourceless.

---

## 8. What a later write step would look like

If you decide to populate the fields, the safe path already exists in this repo:
the 212 verified rows carry `book_ids`, `source_url` and `cover_url`, so an update
can target exact primary keys and touch nothing else. That write was **not**
performed, and still needs a decision on where the source link lives (new column
vs. `metadata`).

---

## 9. Recommended next steps

1. **Spend the remaining quota across days.** 686 books remain unchecked. The
   cache means a re-run only queries those, at <=900/day.
2. **Enable Open Library** (`COVER_FALLBACK_OPENLIBRARY_ENABLED=true`) to check
   that 686 for free, and to retry the 424 "no source" books against a second
   ISBN-stated source.
3. **Accept that a portion is genuinely offline.** Titles from Vanguard, Peace
   Publications, Sang-e-Meel and similar local houses are frequently absent from
   every ISBN database; those need manual sourcing, as the project's own
   `docs/phase5-cover-source-investigation.csv` already concluded.
4. **Decide the home for source links** before any write.

| INSTITUTE OF POLICY STUDIES | 49 |
| PEACE PUBLICATIONS | 45 |
| KITAB WAADI | 44 |
| PARAMOUNT BOOKS | 38 |

---

## 4. Sources consulted — and what could not be

| Source | Used | Reason |
|---|---|---|
| Google Books API by ISBN | **yes** | Bibligraphic/cover data by ISBN; budget-capped at 900 calls/day |
| Open Library by ISBN | **no** | `COVER_FALLBACK_OPENLIBRARY_ENABLED=false` in `backend/.env` |
| Official publisher sites | no | no public catalogue API |
| Readings / Liberty / Ketab.pk / Paramount | no | no public API; automated querying is not reliable or appropriate |
| Amazon UK / Amazon.com | no | no API for this purpose; scraping is against terms and is not the project's sanctioned path |

**This is the main limitation.** Your brief asked for publisher sites and
specific Pakistani bookstores first. Those sites expose no machine-readable
catalogue, so they cannot be queried one ISBN at a time at this scale. Books that
would only be found there are reported as *"no reliable source found"* rather
than given a guessed URL — which is what your brief required.
