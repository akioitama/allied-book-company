# Book-cover availability audit

**Question:** how many books in the catalogue have no book-cover image
available online?

**Mode:** read-only. Nothing was written to `books`, nothing was uploaded,
no cover-import job or worker was started, and no code was committed. The only
side effect is this report and the raw JSON it is built from.

| Field | Value |
|---|---|
| Audit script | `backend/scripts/audit_cover_availability.py` |
| Raw results | `backend/scripts/cover-audit-raw.json` (full per-book detail) |
| Catalogue read from | Supabase `books` table (select only) |
| Sources consulted | Google Books API by ISBN, Open Library by ISBN |
| Sources deliberately not used | Google static `books/content` CDN (see "Why one source was excluded") |

---

## 1. Headline numbers

<!--HEADLINE-->

---

## 2. How each status is decided

Each book was classified by actually fetching the image and decoding it, not by
trusting a filename or a URL's HTTP 200.

| Status | Meaning |
|---|---|
| **Valid cover stored** | `cover_image_url` downloads, validates with the project's own `cover_pipeline.validate_image` (magic bytes, provider-stub size limits, minimum size), decodes as JPEG/PNG/WebP, is at least 60×60 px and cover-shaped (width/height 0.40–1.10). |
| **Cover available online, not stored** | The stored URL is missing or unusable, but a source that **states the ISBN** returned a cover that downloads and validates the same way, and — for Google Books — also passed the project's strict ISBN/metadata gate. |
| **No cover found online** | Every source that states an ISBN answered for this book and none had a cover. Confirmed coverless (as far as these sources can tell). |
| **Broken / invalid stored URL** | A `cover_image_url` is stored but 404s, times out, is a placeholder, or does not decode as a cover-shaped image. |
| **Could not check** | A source could not be reached at all (network error, HTTP 429, quota exhausted, timeout, no ISBN to query). These books are **not** known to be coverless; they are simply unknown. |

### Why one source was excluded

The cover pipeline contains a provider that fetches
`books.google.com/books/content?vid=ISBN{isbn}…`. During this audit that URL was
tested with a deliberately invalid ISBN (`9789999999991`, not a real book) and it
returned **HTTP 200 with a real, unrelated cover** (*The Civil War: A
Constitutional Conflict*, a 1200×1714 JPEG). Only genuinely absent ISBNs return
Google's 128×170 placeholder. Because that endpoint cannot prove a cover belongs
to *this* book, counting it would violate the rule "do not count unrelated images
as available covers", so it was excluded from the availability decision. (This is
worth reviewing separately: the pipeline uses the same URL, so a wrong ISBN can
silently produce a wrong cover.)

### Image URLs with no ISBN to verify against

A stored cover URL can be served (e.g. from our own `book-covers` bucket) yet
belong to a different book — the audit cannot detect that without an ISBN or a
title match. Those images were judged only on "is this a real, cover-shaped
image", which is stated explicitly in section 5.

---

## 3. Sources that were consulted

| Source | How it was asked | Cost | Counted as proof? |
|---|---|---|---|
| Our storage | The stored `cover_image_url`, downloaded and decoded | free | yes — it is what the storefront shows |
| Google Books API | `volumes?q=isbn:{isbn}` with the project's own client, then the largest `imageLinks` rendition | one quota unit per ISBN (budget-capped) | yes — but only for volumes that state this ISBN **and** pass the strict metadata gate |
| Open Library | `openlibrary.org/isbn/{isbn}.json`, then only the edition's own `covers` ids | free, paced | yes — edition-level cover only (work-level covers are never used automatically) |
| Google static CDN | **excluded** | free | no — cannot prove ownership of the image (see above) |
| Amazon | **not used in this audit** | scraping | no — needs marketplace pages; none of these books lost their cover because of Amazon |

### Google quota

The audit treated `GOOGLE_BOOKS_DAILY_LIMIT` (set to 900 in `backend/.env`) as a
hard ceiling and stopped calling Google once that many requests had been made,
marking the rest "could not check" rather than guessing. Requests were spaced
one second apart, as the production client does. The exact number of Google
requests used is reported in section 5.

Requests to Google's *cover image CDN* are not API calls and consume no quota;
they were not used here for the ownership reason above.

---

## 4. Limitations — what this audit cannot tell you

1. **A missing ISBN is untestable.** The whole chain is ISBN-based. A book with
   no ISBN cannot be checked against a source that states an ISBN, so it is
   reported as "could not check", never as "no cover".
2. **Amazon-only covers are invisible here.** Some trade books only ever had an
   Amazon product image; the audit did not scrape Amazon, so a book that had an
   Amazon cover could only show up as "available online" if Google or Open
   Library also has it.
3. **Region/edition covers.** A cover can exist for the international edition and
   not for the local reprint (or vice versa). A "no cover found" result means
   "no cover under this exact ISBN", not "no cover exists anywhere in the world".
4. **Stored-image ownership.** See section 2 — an image that downloads and
   looks like a cover is counted as valid even though it could, in principle, be
   the wrong artwork.
5. **Time snapshot.** Availability was measured once, on the date at the top of
   section 5; sources add and remove covers over time.
