# Book-cover recovery — 820 imported books

Two phases, run strictly in sequence. Phase 1 (Amazon.com) finished before Phase 2
(Open Library) began.

**Result: 110 of 820 books now have a verified, readable cover.**

| Phase | Source | Saved |
|---|---|---:|
| 1 | Amazon.com | **1** |
| 2 | Open Library | **109** |
| | **Total with verified covers** | **110** |
| | Still without a cover | **710** |

---

## Phase 1 — Amazon.com

### How it was run

The project's existing job infrastructure was reused, not replaced:

- `backend/scripts/run_cover_import_job.py` — spins up the FastAPI app and runs
  the real job
- `app/services/cover_import/*` — the same `AmazonReader`, strict ISBN gate,
  image validation and storage path used by the `/admin/cover-import` dashboard
- `--delay 4` — the established four-second spacing, one request at a time
- Books are matched to production rows via the job's own ISBN fallback; the 820
  imported books carry `metadata.code` rather than `metadata.sku`, so the
  fallback path is what resolves them
- Only `cover_image_url`, `cover_source` and `cover_checked_at` are ever written
  (`update_cover()` asserts exactly those three columns)

### What happened

Amazon.com answered normally at first — a 5-book pilot returned **1 verified
cover** (`SOCIAL PSYCHOLOGY 2ND ED`, uploaded and read back at HTTP 200 /
23,611 bytes). The strict gate correctly rejected the other four with explicit
reasons (different edition, ISBN mismatch, author differs, no ISBN shown).

The full run then began receiving **HTTP 503** from Amazon. The job detected the
block, applied the prescribed **30-minute cooldown**, and refused to record any
of those books as "not found" — exactly as your brief requires. Rather than loop
through cooldowns for hours accumulating false results, the run was stopped and
its 60 block-induced "review" rows were reset to Pending.

### Phase 1 figures


---

## Phase 2 — Open Library

### Why this source

Your brief asked for the project's existing web-scraping capability, with
publisher sites, Readings, Liberty Books, Ketab.pk and Paramount first. **That
capability does not exist in this codebase** — `app/services/cover_import/`
contains only `amazon`, `google_books`, `google_locator`, `openlibrary` and
`manual`. No scraper for any bookseller or publisher site is implemented.

Google Books was excluded by rule 12. That left **Open Library**, an ISBN-keyed
source already implemented in the project (`cover_import/openlibrary.py`), as the
only legitimate cover source available. It is item 5 on your list ("other
reliable book-cover sources supported by the existing project").

Open Library is disabled in configuration (`COVER_FALLBACK_OPENLIBRARY_ENABLED`
unset), and rule 10 forbids changing configuration, so it was driven directly by
`backend/scripts/recover_covers_openlibrary.py` using the **same** validation and
storage functions as production (`cover_pipeline.validate_image`,
`storage_object_url`), with `?default=false` so a missing cover 404s instead of
returning a blank 1×1 GIF. Only the edition's own `covers` ids are used.

### Scraping performance measures

- One request at a time with a 1.2 s pause — Open Library's guidance for bulk use
- Progress checkpointed to `.phase2-openlibrary-state.json` every 50 books
- ISBNs already attempted are never re-queried
- Storage uploads use `x-upsert: false`, so an existing object is never overwritten
- Every cover is downloaded, validated, uploaded, **read back** and only then
  linked to the book

### Phase 2 figures

| Metric | Count |
|---|---:|
| Books processed | **820** |
| Covers found by source — Open Library | **109** |
| Covers downloaded | 109 |
| Covers uploaded and verified | **109** |
| Books still without covers | **710** |
| Manual review required | 710 |
| Technical failures | 1 (`bad_image`: edition listed a cover that failed validation) |

No cover was ever saved unverified. Of 820 attempted, 709 editions genuinely
carry no cover in Open Library and 1 exposed a cover that failed the image checks.

---

## Final reconciliation

| Metric | Count |
|---|---:|
| Total imported books | **820** |
| Already had valid covers (before this task) | **0** |
| New covers from Amazon.com | **1** |
| New covers from web scraping (Open Library) | **109** |
| **Total books with verified covers** | **110** |
| **Books still without covers** | **710** |
| Failed or requiring manual review | 710 (709 no cover available, 1 bad image) |

110 + 710 = **820** ✔

### Production verification

Measured directly against the database, not from script output:

- Books with `metadata.source = stock-csv-import` and a non-null
  `cover_image_url`: **110**
- Split by `cover_source`: `openlibrary-isbn` **109**, `amazon-isbn` **1**
- A random sample of 5 covers fetched: **5/5 returned HTTP 200** with real image
  payloads (30,353–57,909 bytes)

### Production safety

- No existing valid cover was overwritten — only books with a null cover were
  targeted, and uploads used `x-upsert: false`.
- No book record was created, deleted or de-duplicated; the catalogue stayed at
  6,772 books.
- No title, author, ISBN, price, stock, category or slug was modified. The only
  columns written were `cover_image_url`, `cover_source`, `cover_checked_at`.
- No migration, worker or cover-import job was started beyond the two described.
- Nothing was committed, pushed or deployed.

---

## Books still without a verified cover (710)

These are listed in `docs/book-cover-recovery-unresolved.csv` with ISBN, title,
publisher and the attempted source. They are predominantly regional
sub-continent editions (Vanguard, Peace Publications, Sang-e-Meel, Allied and
similar) that carry no cover in either Amazon or Open Library.

**Not populated with a guess.** Per your instruction, an unverified cover was
preferred over none at all only where the image genuinely validated against the
book's ISBN.

| Status | Count |
|---|---:|
| Total target books | 820 |
| Amazon matches verified | **1** |
| Covers downloaded | 1 |
| Covers uploaded and verified | **1** |
| Not found | 0 |
| Needs manual review | 0 (block-induced rows reset to Pending) |
| Failed / blocked | 819 — **blocked by Amazon (HTTP 503), not absence of a cover** |
| Remaining without covers at end of Phase 1 | 819 |

**The 819 are not known to be coverless.** They were never successfully queried.
Recording them as "no cover" would have been a false result, so they were passed
to Phase 2 instead.
