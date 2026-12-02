# Amazon ISBN cover import — project inspection & integration plan

This document records what the existing project already provides (Step 1) and how
the cover-import feature plugs into it (Step 2). It is written **before** the
implementation and updated as the feature lands.

## 1. Inspection results

| Area | What exists | Where |
|---|---|---|
| Frontend | Next.js 14 (App Router), React 18, TypeScript, Tailwind (blue atlas theme: `ink`, `oxblood`, `brass`, `font-display`, `btn-primary`, `map-panel`) | `frontend/` |
| Backend | FastAPI + uvicorn, pydantic-settings, httpx, Pillow, python-multipart, `supabase` python client | `backend/app` |
| Database | Supabase **Postgres** (hosted project `dlhcpuzfgwwcvqgahprm`), accessed through PostgREST with the service-role key | `supabase/` |
| Inventory table | `books` (id uuid, slug, title, author, price_cents, `cover_image_url`, `isbn`, `isbn13`, `stock`, `category_id`, `subject`, `sub_subject`, `publish_year`, `format`, `metadata jsonb`, `cover_source`, `cover_checked_at`, …) | `supabase/schema.sql`, `supabase/migrations/*` |
| How a book is identified | Stock **CODE** is stored in `books.metadata->>'sku'` (written by the stock/subject imports; no dedicated column). ISBN lives in `isbn` / `isbn13` (text) | `scripts/generate_stock_update_sql.js`, `supabase/subject-catalog-2026-11/parts/99_apply.sql` |
| Cover column | `books.cover_image_url` (text) + `books.cover_source` (text) + `books.cover_checked_at` (timestamptz) | `migrations/002_book_cover_metadata.sql` |
| Image storage | **Supabase Storage**, public bucket `book-covers`. Object key = `{book_id}.jpg`, public URL `{SUPABASE_URL}/storage/v1/object/public/book-covers/{book_id}.jpg`. Uploads use `POST /storage/v1/object/...` with `x-upsert: true` | `backend/app/services/cover_pipeline.py` |
| Existing image upload code | `ensure_bucket()`, `upload_cover()`, `storage_public_url()`, `validate_image()` in the cover pipeline (no other storage provider, no Cloudinary/S3) | `backend/app/services/cover_pipeline.py` |
| Existing APIs / services | `/books`, `/categories`, `/cart`, `/orders`, `/memberships`, `/webhooks`, `/admin/books`, `/admin/books/{id}/refresh-cover`; services: `cover_pipeline`, `cover_service`, `cover_generate`, `order_service`, `stripe_service` | `backend/app/routers`, `backend/app/services` |
| Admin dashboard / auth | **None** — the only admin surface is the backend `require_admin` dependency (shared `X-Admin-Key`, plus `DEMO_MODE` fallback). The storefront has no `/admin` route. | `backend/app/routers/admin.py` |
| Excel support | `xlsx` (SheetJS) is already a frontend dependency (`exceljs` too, for export) | `frontend/package.json` |
| Existing Amazon work | `cover_source = 'amazon-isbn'` is already stored on ~872 covers, but no Amazon code exists in the repo today | DB sample (`select cover_source …`) |

## 2. Integration decisions

1. **Everything privileged happens in the FastAPI backend.** The service-role key,
   the storage upload and the `books` UPDATE never touch the browser or the
   Next.js runtime. The Next.js admin page only calls the backend.
2. **No new storage provider / bucket.** Covers go into the existing public
   `book-covers` bucket through the existing `upload_cover()` helper. Object key
   is `{CODE}_{ISBN13}` (e.g. `J4235_9781292219929.jpg`) — the naming convention
   requested — and `cover_source = 'amazon-isbn'`, the value the catalogue
   already uses for Amazon covers.
3. **No schema change to `books`.** The feature needs its own natural key
   (`amazon_isbn_searches`), upload snapshots and item statuses
   (`amazon_isbn_jobs`, `amazon_isbn_items`). Those are **new tables** in a new
   migration (`008_amazon_isbn_cover_jobs.sql`) — no existing column, type or
   constraint changes, so the storefront is unaffected. *Explain + obtain
   approval before applying* — the migration file ships with the code and must
   be run deliberately (see `docs/amazon-cover-import.md`).
4. **Cover-only writes.** The single UPDATE touches
   `cover_image_url`, `cover_source`, `cover_checked_at` on the row whose
   `metadata->>'sku'` (or `isbn`/`isbn13` when `sku` is empty) matches the CODE.
   Every other column is never in the payload. The previous URL is logged in the
   item row first, so it can be restored.
5. **Admin page inside the storefront** at `/admin/cover-import`, styled with the
   existing design tokens, protected by a password → signed token against the
   backend (`ADMIN_PASSWORD` env, `X-Admin-Token` header). The existing
   `X-Admin-Key` dependency only supports a static header, which a browser page
   cannot use safely; the token flow is HMAC-signed, server-side, and never
   stores the password in the browser.
6. **Jobs run in the backend event loop** (FastAPI lifespan), persisted in
   Postgres so an admin can close the page and come back; a job interrupted by a
   restart is marked as interrupted and resumed exactly where it stopped.
7. **Reuse `validate_image()`** from the cover pipeline for every downloaded
   image (magic bytes, minimum size, stub rejection) and add `Pillow` dimension
   checks; the validated bytes are exactly what gets uploaded.


## 3. Source-platform reality (measured on 2026-11-27)

I probed the live sites before writing any scraper, because the rules say never to
bypass anti-bot protection:

| Probe | Result |
|---|---|
| `GET amazon.com/s?k=<isbn>` (desktop UA) | **200**, real results, one `s-search-result` for the ISBN, title + author + cover |
| `GET amazon.com/dp/<asin>` | **200**, `#rpi-attribute-book_details-isbn13`, publisher, edition, and the largest image source |
| `GET amazon.co.uk/s?k=<isbn>` | **HTTP 202 `x-amzn-waf-action` challenge** (empty body) for the same request |
| `GET google.com/search?tbm=shop&q=<isbn>` | JS-interstitial (`enablejs`) |

Consequences for the design (all encoded in the code):

- Amazon.com search + product pages are read with a normal browser user agent,
  one request at a time (serial, configurable delay). A WAF challenge, CAPTCHA,
  HTTP 429 or block page is reported as `blocked` → `Needs Manual Review`; the
  job pauses that marketplace for the configured cooldown. **No bypass, no
  cookie harvesting, no proxy rotation.**
- **Amazon.co.uk is not silently replaced by amazon.com.** Rows pointing at a
  marketplace that is blocked are flagged for review with the reason.
- **Google Shopping is only used to locate the official Amazon product page for
  that exact ISBN** (`amazon.<domain>/.../dp/<ASIN>`). The ASIN is then opened on
  Amazon itself and the cover is taken from that Amazon product page — never from
  Google's thumbnail. Rows whose match came through Google are marked for review
  unless `AMAZON_ALLOW_GOOGLE_ASSISTED=true` (the ISBN is still verified on the
  Amazon page itself before anything is queued).
