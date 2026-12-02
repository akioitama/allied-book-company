# Amazon ISBN cover import — how to run it

Upload the stock sheet, let the backend search each book's ISBN on the
marketplace named in its **WEB LINK**, and replace the cover only when the
source listing verifies. Covers land in the existing `book-covers` bucket; the
only column written on `books` is the cover.

- Admin page: `/admin/cover-import` (storefront, password-gated)
- API: `backend/app/routers/cover_import.py` → `POST/GET /admin/cover-import/*`
- Job engine: `backend/app/services/cover_import/` (`runner.py` = one row)
- Design notes and inspection: `docs/cover-import-system.md`

## 1. One-time setup

### 1.1 Database — approval needed

`supabase/migrations/008_amazon_isbn_cover_jobs.sql` adds **three new tables**
(`amazon_isbn_jobs`, `amazon_isbn_items`, `amazon_isbn_searches`) for job state,
per-row status and the verified ISBN → ASIN cache. It does **not** change
`books`, any existing column, type or constraint, and it enables RLS with no
policies (service role only). **Review and run it deliberately** in
Supabase → SQL Editor. The feature refuses to run until the tables exist, with
a message that names this file.

### 1.2 Backend environment (`backend/.env`)

```env
ADMIN_PASSWORD=<a long password for /admin/cover-import>   # required
AMAZON_BATCH_SIZE=20               # rows committed per batch
AMAZON_REQUEST_DELAY=2.5           # seconds between marketplace requests
AMAZON_MAX_ATTEMPTS=3              # retries on 5xx / network errors
AMAZON_BLOCK_COOLDOWN_MINUTES=30   # pause after a bot challenge or 429
AMAZON_GOOGLE_ASSIST=true          # Google may locate the Amazon page
AMAZON_ALLOW_GOOGLE_ASSISTED=false # auto-approve Google-located matches?
AMAZON_REUSE_SEARCH_CACHE=true     # reuse verified ASINs across jobs
```

### 1.3 Frontend

Nothing to configure: the page calls `NEXT_PUBLIC_API_URL` (already set) and
keeps the signed token in `sessionStorage`. Optional: `pip install openpyxl`
to accept `.xlsx` directly (CSV works without it).

## 2. Running a job

1. Open `/admin/cover-import`, sign in with `ADMIN_PASSWORD`.
2. Upload the CSV (or `.xlsx`) exactly as supplied. The file is parsed in memory
   and never modified; ISBN and CODE stay text; all 14 columns are kept.
3. **Preview** — every row is listed with CODE, ISBN, title, author, publisher,
   year, binding and WEB LINK. Invalid rows are marked `Failed` with the reason
   (missing ISBN, ISBN checksum, unsupported WEB LINK, invalid CODE) and are
   skipped by the run.
4. Press **Start processing**. Nothing is written until you do.
5. Watch the tiles (Total / Processed / Updated / Pending / Manual review / Not
   found / Failed). You may close the page; progress lives in Postgres.
6. **Pause** stops after the current row; **Resume** continues at the first
   `Pending` row — finished rows are never repeated.
7. **Download report (CSV)** — every row with retrieved title/ISBN, previous and

## 3. What happens to one row

| Stage | What the code does |
|---|---|
| Validating | CODE/ISBN/WEB LINK checks; finds the book by `metadata->>'sku' = CODE` (ISBN only when the row has no sku). No match → `Failed`, cover untouched. |
| Searching Source | `GET https://www.<web-link-host>/s?k=<ISBN>&i=stripbooks`, one request at a time. Multiple closely-titled hits → `Needs Manual Review`. Nothing found → optional Google locate (see §6) → `Not Found`. |
| Match Found | Opens `/dp/<ASIN>` on the same marketplace and reads title, author, publisher, date, edition, binding, ISBN-13/10 and the largest image URL. |
| ISBN Verified | ISBN must match (13 ↔ 10 forms accepted). A different ISBN is never auto-approved. |
| Image Downloaded | Downloads the full-size image, validates format, ≥150×200 px, cover-like aspect (0.45–1.05) and non-blank artwork. |
| Image Uploaded | Uploads to `book-covers` as `{CODE}_{ISBN13}.jpg`, then reads the public URL back. |
| Database Updated | `PATCH /rest/v1/books?id=eq.<book id>` with **only** `cover_image_url`, `cover_source`, `cover_checked_at`. |

Automatic replacement happens only when **all** of these hold: the ISBN is
verified, title/author/publisher/year/binding show no material difference, the
listing came from the marketplace's own search, and the image passes
validation. Anything else waits in **Needs manual review**, where the admin sees
the existing cover beside the retrieved cover with CODE, ISBN, title, source
platform, retrieved title, ISBN verification and the reason, and can
**Approve / Reject / Skip / Retry**. Approve stays disabled when the ISBN is not
verified.

## 4. Testing (do this first)

```powershell
cd backend
.venv\Scripts\python.exe -m scripts.test_cover_import_parsers   # parsers, real CSV
.venv\Scripts\python.exe -m scripts.live_lookup_probe --skill 9781292219929 9781435480742
```

Then test the workflow with **5–10 real rows** before the full sheet. The
quickest way is the bundled fixture (see §4.1); or cut your own small CSV with
the same 14 headers (rows that have a CODE, a valid ISBN and a WEB LINK) and run
it through the dashboard. Check:

1. the preview shows all 14 columns and the right total;
2. rows whose CODE does not exist in `books` fail without changing anything;
3. a verified row's new cover opens in the browser and the shop page shows it;
4. a different-edition ISBN (e.g. `9780128031339`, whose marketplace listing is
   `9780128031483`) lands in **Needs manual review**, not in `Database Updated`;
5. the CSV report lists every row, with previous and new cover URLs;
6. pausing and resuming continues from the first pending row.

`scripts/test_cover_import_api.py` is an API-level smoke test. Without an argument
it prefixes every CODE with `ZTEST-`, so the runs fail at the inventory lookup
while upload → start → progress → review → report are exercised for real:

```powershell
.venv\Scripts\python.exe -m scripts.test_cover_import_api
.venv\Scripts\python.exe -m scripts.test_cover_import_api scripts\fixtures\cover-import-test-5.csv
```

The second form really updates those five books (they are ordinary inventory
rows; covers can be re-run at any time).

### 4.1 Five-book end-to-end test

The fixture `backend/scripts/fixtures/cover-import-test-5.csv` holds five real
inventory rows with the exact 14-column header (nothing edited). Run it either
from the dashboard or from the API test:

```powershell
cd backend
.venv\Scripts\python.exe -m scripts.test_cover_import_api scripts\fixtures\cover-import-test-5.csv
.venv\Scripts\python.exe -m scripts.test_cover_import_api    # same flow, CODEs prefixed with ZTEST-
```

The second form prefixes every CODE with `ZTEST-`, so the runs fail at the
inventory lookup while upload → start → progress → review → report are still
exercised for real.

### 4.2 What the 5-book run verified (2026-11-28)

| CODE | ISBN | Results |
|---|---|---|
| `C8206` | 9780470659434 | **Needs manual review** — amazon.com's listing for this ISBN is a different edition (`9781118553879`), so nothing was written |
| `A0233` | 9781435480742 | **Database Updated** — ISBN verified, cover stored as `A0233_9781435480742.jpg` |
| `A2309` | 9781845934989 | **Database Updated** — `A2309_9781845934989.jpg` |
| `A8793` | 9780813820248 | **Database Updated** — `A8793_9780813820248.jpg` (384×500 JPEG, read back from storage) |
| `F1520` | 9781780641454 | **Database Updated** — `F1520_9781780641454.jpg` |

Also confirmed in that run: login (wrong password 401, token accepted), upload →
preview of all 14 columns, explicit start, live counters, per-row status/history,
review actions, and a CSV report with previous/new cover URLs. Only
`cover_image_url` / `cover_source` / `cover_checked_at` changed — price, stock,
category, subjects and every other column were left alone.

## 5. Takedown / restoring a cover

- **Hide a book** while its cover is under review:
  `python scripts/unpublish_book.py J4235 --reason "cover under review"` (moves
  it out of every price range, remembers the old price in `metadata`).
  `--restore` puts it back; `--list` shows every hidden book.
- **Restore a cover**: every item stores `previous_cover_url`, so the old URL is
  in the report. Approve is never destructive; the previous file is not deleted
  when a new cover is applied, and nothing is deleted at all by this feature.
- To return a book to its previous cover, use a job whose `New Cover URL` is
  that previous URL, or edit the row in Supabase.


## 6. Source-platform rules as implemented

| Rule | Implementation |
|---|---|
| Always use the WEB LINK host | Only hosts in `validate.MARKETPLACE_DOMAINS` (amazon.com, .co.uk, .in, .de, .ca, .com.au) are fetched; anything else is "unsupported source platform". `amazon.co.uk` is **never** silently replaced by amazon.com. |
| ISBN, not title, is the search | The query is the strip-ised ISBN. Title/author are only used to pick between results and to flag differences. |
| No random first result | A listing is used only if it is the closest match; two similarly-titled hits → manual review; an unrelated page (title similarity < 35 % and no ISBN) → `Not Found`. |
| Google is not a cover source | Google Shopping is only used to *find* `amazon.<domain>/dp/<ASIN>` when the marketplace's own search is blocked. The ASIN is then opened on that marketplace and the image comes from its product page; a Google-only hit with no marketplace link is discarded. |
| Respect access restrictions | Desktop browser user agent, **one request at a time**, `request_delay` between requests (2.5 s by default), exponential backoff on 5xx. Any WAF challenge (`x-amzn-waf-action`, the Akamai `bm-verify` interstitial, HTTP 202), CAPTCHA page, 401/403 or 429 pauses that marketplace for `AMAZON_BLOCK_COOLDOWN_MINUTES` and the row goes to manual review with the reason. No CAPTCHA solving, no cookie/verification harvesting, no proxy rotation. |

## 7. Bulk run — what the marketplace actually allows (measured 2026-11-28)

| Finding | Consequence |
|---|---|
| `amazon.com` answered normally in short bursts, then served Akamai's bot-verification interstitial (`bm-verify`) after roughly 30–40 directory requests | Long unattended runs pause every 30 min and mostly end in *Needs manual review*. Amazon's Product Advertising API (PA-API 5.0) with your associate credentials is the compliant way to raise throughput. |
| `amazon.co.uk` answers **HTTP 202 with an empty body** (WAF) for every request, from the product page too | Rows whose WEB LINK is amazon.co.uk cannot be fetched from their specified platform. They are **skipped per run** (`--skip-domains amazon.co.uk`) and stay re-runnable, instead of being burned as "Not found". |
| ~25–40 % of the catalogue's ISBNs are not listed on amazon.com (Pakistani/local editions) | No source cover exists for those rows; they are recorded as `Not found` with the reason. |
| Many books already carry a marketplace cover (`cover_source = 'amazon-isbn'`, written by the earlier import on 2026-11-09) | `--only-missing` skips them so a run spends its requests on books that still need one. Use `--all-rows` to re-verify everything. |

Command used for the first bulk run (kept for reference):

```powershell
cd backend
.venv\Scripts\python.exe -m scripts.run_cover_import_job `
  "c:\Users\LENOVO\Downloads\WEBSITE LIST 04-11-2026-Sheet1,WEBSITE LIST 04-11-2026-Sheet2\WEBSITE LIST 04-11-2026-Sheet1.csv" `
  --label "Catalogue cover update 2026-11-28" --delay 2.5 `
  --skip-domains amazon.co.uk --only-missing
```

The same run can be produced from the dashboard (upload → *Only books that still need a
marketplace cover* → *Start processing*). `python -m scripts.run_cover_import_job --resume <job id>`
continues an interrupted job.

## 7b. A long bulk run — the one running now

`Full re-verify 2026-11-28 (amazon.com)` — job **c7f96250** — was started with:

```
upload:          the client's exact 14-column CSV (unchanged)
request_delay:   4 s  (one request at a time)
only_missing:    false  → re-verifies EVERY row on amazon.com
skipped_domains: amazon.co.uk → those rows stay a separate, later run
```

It runs inside the API process with a watchdog: if its task stops (process
restart, machine sleep, an unhandled error) the job is picked up again from its
first `Pending` row within ~3 minutes. A finished row is never repeated, and a
cover is only written after its image was downloaded, validated and read back
from storage.

Monitor / control it (`backend/`, API on `http://127.0.0.1:8000`):

```powershell
.venv\Scripts\python.exe -m scripts.cover_import_ctl status c7f96250-06e7-46b8-90f5-351f16cd278a
.venv\Scripts\python.exe -m scripts.cover_import_ctl pause  c7f96250-06e7-46b8-90f5-351f16cd278a
.venv\Scripts\python.exe -m scripts.cover_import_ctl start  c7f96250-06e7-46b8-90f5-351f16cd278a --resume
.venv\Scripts\python.exe -m scripts.cover_import_ctl report c7f96250-06e7-46b8-90f5-351f16cd278a > report.csv
```

or open `/admin/cover-import` (Start / Pause / Resume, per-row review, report).

What the run will produce, and why some rows get no new cover:

| Result | Which rows | Why |
|---|---|---|
| `Database Updated` | amazon.com rows Amazon still lists | fresh image from that product page, stored as `{CODE}_{ISBN}.jpg` |
| `Needs Manual Review` | listing is a different edition, title differs a lot, or Amazon challenged the request | the tool never swaps a cover on an ISBN mismatch |
| `Not found` | ISBNs amazon.com does not list (many Pakistani/local editions) | the source has no cover for that ISBN |
| `Skipped` | amazon.co.uk rows | their platform blocks automated access; run them separately later |
| `Failed` | no WEB LINK, missing/invalid ISBN, invalid CODE | nothing to search for; the sheet itself says so |

When it finishes, download the report and work through `Needs manual review` with
the before/after comparison — those are the only rows that need a decision.

## 7c. Limits and notes

- **Throughput** is governed by politeness: roughly one directory request every
  `AMAZON_REQUEST_DELAY` seconds, so ~1,200 rows/hour at the default 2.5 s
  (search + product + image per row). Lower the delay only if Amazon allows it.
- **One job at a time.** A second job cannot start while one is running
  (checked server-side) because the marketplace rate limit is process-wide.
- **Restarts.** A job interrupted by an API restart is marked `interrupted`;
  if it was running it is resumed on the next boot from the first `Pending` row.
- **Idempotency.** Rows are keyed `(job_id, line_number)`; a row that reached
  `Database Updated` is never re-processed, and re-uploading the same file
  creates a new job rather than touching the old one.
- **Verification source.** A verified ISBN → ASIN pair is stored in
## 8. Multi-source retrieval (added 2026-11-28)

Priority for every row, all ISBN-first with the same `matching.compare` check:

1. **Amazon** — the marketplace named in WEB LINK (unchanged rules: only a
   verified ISBN with no material difference is written automatically).
2. **Google Books API** — `isbn:` lookup; only volumes whose
   `industryIdentifiers` carry our ISBN are considered.
3. **Open Library** — `/isbn/{isbn}.json` + largest cover; **off until the
   admin confirms its usage terms** (`COVER_FALLBACK_OPENLIBRARY_ENABLED`).
4. **Manual upload** — admin-supplied image per book, validated and stored like
   any retrieved cover (`{CODE}_{ISBN}_manual.jpg`).

A candidate that is a different edition, ambiguous, or offers no image goes to
**Needs manual review** — never written automatically. Every source tried is
recorded on the row ("Sources tried") and in the report.
### Approved matching rules (2026-11-28)

* **An exact ISBN is mandatory** for every source; it is the only identity.
* **Shortened main titles are accepted as candidates.** When the source
  publishes only the main title (`Fruit Crops`) and the sheet has the full title
  (`FRUIT CROPS DIAGNOSIS AND MANAGEMENT OF NUTRIENT CONSTRAINTS`), the titles
  agree **only if the full title starts with the source's whole title phrase**
  (at least two words, with a real continuation). A single generic word is not
  enough (`Wheat` does not match `WHEAT AN EXCEPTIONAL CROP`).
* **A title prefix alone never approves anything**: author, publisher,
  publication year and edition are still compared, and any contradiction sends
  the row to **Needs manual review**.
* **Work-level Open Library covers are never used automatically** — only the
  edition's own cover is, and a work cover is recorded for review.
* Rules live in `backend/app/services/cover_import/title_match.py`; tests in
  `scripts/test_multi_source_unit.py`.

### Google Books measurement, strict vs approved rules — same 40 ISBNs

| Rule set | Auto-match | Review (edition/year/publisher) | No cover | Wrong ISBN | Not in Google | API errors |
|---|---|---|---|---|---|---|
| Strict (before) | **28 / 40 = 70 %** | 11 | 1 | 0 | 0 | 0 |
| Approved main-title rule | **35 / 40 = 87.5 %** | 4 | 1 | 0 | 0 | 0 |

The 7 extra auto-matches are rows where Google publishes only the main title and
author/publisher/year all agreed. The 4 that still go to review are genuine:
`9781258768928` (sheet 1948 vs Google 2013), `9783030966133` (2006 vs 2023),
`9783035616699` (publisher De Gruyter vs Birkhäuser) and `9781780643540`
(`ALMONDS BOTANY…` vs `Almonds` — a one-word main title, deliberately not
accepted). Files: `docs/google-fallback-test-2026-11-28.json` (strict) and
`docs/google-fallback-test-improved-2026-11-28.json` (approved).



### Measured success rate before bulk use (2026-11-28)

`scripts/test_fallback_sources.py`, real unresolved ISBNs from the catalogue,
Google Books **without a key** (so it reports *unavailable*, not "not found"):

| Test set | Verified ISBN + cover | Review | No source |
|---|---|---|---|
| 20 Google-hosted covers | 4 / 20 = **20 %** | 0 | 16 |
| 25 missing/branded covers | 9 / 25 = **36 %** | 1 (title mismatch, held) | 15 |
| 30 Google-hosted covers (written to `docs/fallback-test-2026-11-28.json`) | 7 / 30 = **23 %** | 0 | 23 |

All verified matches came from **Open Library**; the google-path and
open-library rows overlap, so combined coverage is ≈ 25–36 % of unresolved
rows. Google Books is invisible until `GOOGLE_BOOKS_API_KEY` is set; with a key
it is expected to add the titles Amazon.com does not carry.

### Amazon Creators API

PA-API 5.0 is **deprecated** (403 `AccessDenied`). Creators API requires an
Amazon Associates account **with ≥10 qualifying sales in the last 30 days**.
It is therefore implemented as a flag that stays **off**; until
`AMAZON_CREATORS_ENABLED=true`, `AMAZON_CREATORS_ELIGIBILITY_CONFIRMED=true`
and credentials are present, the API reports it as *not eligible — not used*
(`GET /admin/cover-import/sources`) instead of substituting another source.

### Manual cover upload

`POST /admin/cover-import/manual-cover` (multipart: `file`, `code`, `isbn`,
optional `item_id`/`note`) — or the "Last resort" panel inside any row. It
refuses an unknown CODE, an ISBN that does not belong to that CODE, and any
file that fails image validation; it only writes the three cover columns and
only if the book's cover is still the one that was shown.

  `amazon_isbn_searches`; later jobs still fetch the product page (so the image
  is current) but skip the search request. Delete the row to force a re-search.
- **Covers are not deleted.** Old files stay in `book-covers`; the previous URL
  is kept on the item. Re-uploads overwrite `{CODE}_{ISBN13}` only.
- **Security.** `ADMIN_PASSWORD` is compared in constant time; tokens are
  HMAC-signed with an expiry (`ADMIN_SESSION_HOURS`, default 12 h) and are
  invalidated by changing the password. Service-role and storage keys stay in
  the backend. Uploads are capped at 12 MB / 20,000 rows. WEB LINK values are
  rejected if they use a non-http(s) scheme or point at private/loopback hosts.
- **Manual review never writes** until *Approve* is pressed, and *Approve* is
  refused server-side when the ISBN is not verified.

## 9. Files added

```
backend/app/services/cover_import/   sheet.py validate.py matching.py amazon.py
                                     google_locator.py images.py http.py store.py
                                     runner.py jobs.py report.py statuses.py text.py
backend/app/routers/cover_import.py  API
backend/app/core/admin_auth.py       password -> signed token
backend/scripts/test_cover_import_parsers.py, live_lookup_probe.py, test_cover_import_api.py
frontend/src/app/admin/cover-import/ page.tsx + CoverImportDashboard.tsx
frontend/src/lib/admin/cover-import-client.ts
scripts/unpublish_book.py            hide/restore a book around a cover review
supabase/migrations/008_amazon_isbn_cover_jobs.sql
```

Touched for integration: `backend/app/core/config.py` (settings),
`backend/app/main.py` (router + lifespan), `backend/app/services/cover_pipeline.py`
(`upload_cover_object`, `storage_object_exists`, `storage_object_url`),
`backend/.env.example`, `backend/requirements.txt` (openpyxl).

   new cover URL, status, verification, error and timestamp (plus a group label).
