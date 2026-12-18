# Allied Book Co.

Online bookstore with an **Old Map & Atlas House** identity — browsing feels like charting an expedition, not shopping a generic catalog.

## Stack

| Layer | Tech |
|---|---|
| Frontend | Next.js 14 (App Router), TypeScript, Tailwind CSS |
| Backend | FastAPI (Python) |
| Data / Auth | Supabase (Postgres + Auth + Storage) |
| Payments | Stripe Checkout + webhooks |

## Project layout

```
frontend/          Next.js app
backend/           FastAPI API
supabase/          schema.sql + seed.sql
```

## Quick start (demo mode)

Works without Supabase or Stripe — catalog and cart use local data; checkout creates a demo voyage log entry.

### Frontend

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

### Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --port 8000
```

API docs: [http://localhost:8000/docs](http://localhost:8000/docs).

## Design system

- **Colors:** parchment, ink, forest, oxblood, brass (Tailwind tokens)
- **Fonts:** Playfair Display · EB Garamond · Jost
- **Compass companion:** fixed wayfinding widget — label + needle update by route and homepage section
- **Motifs:** waypoint routes, territory coordinates, wax seals, map-grid parchment

Unique interactive pieces:

- Live **atlas board** (hover territories for bearings)
- Cursor **ink-trail** blooms on parchment (`prefers-reduced-motion` respected)
- Header **search bar** with live title/author suggestions
- Compass companion across routes
- Checkout steps as log entries: Departure Details → Cargo Review → Set Sail

## Supabase setup

1. Create a project and run `supabase/schema.sql`, then `supabase/seed.sql`.
2. Create a public Storage bucket named `book-covers`.
3. Copy URL + anon key into `frontend/.env.local`.
4. Copy URL + service role key + JWT secret into `backend/.env`.
5. Set `DEMO_MODE=false` when ready for real auth-gated writes.

## Stripe setup

1. Add `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET` to `backend/.env`.
2. Point webhook to `POST /webhooks/stripe` (checkout.session.completed).
3. Checkout will redirect to Stripe-hosted payment instead of the demo order path.

## Order emails

Placing an order calls `POST /api/orders` (`frontend/src/app/api/orders/route.ts`), which
emails the order to the store inbox. Configure **one** authenticated sender in
`frontend/.env.local` (and in the Vercel project's environment variables):

| Variable | Purpose |
|---|---|
| `GMAIL_USER` | Gmail address used to send (e.g. `info@alliedbook.com`) |
| `GMAIL_APP_PASSWORD` | Google **App Password** for that account (2-Step Verification required) |
| `RESEND_API_KEY` | Alternative to Gmail — [Resend](https://resend.com) API key |
| `ORDER_FROM_EMAIL` | Resend sender, e.g. `Allied Book Co. <orders@alliedbook.com>` (domain must be verified) |
| `ORDER_NOTIFY_EMAIL` | Where orders go (default `info@alliedbook.com`; comma-separate for several inboxes) |

Sending order: Gmail SMTP → Resend → free FormSubmit relay (last resort; needs a one-time
activation and may be blocked — if it is used, the success page asks the customer to also
message WhatsApp).

### Order numbers

Every order email carries a unique sequential number in the **subject** and the body, so orders
are easy to sort and quote over the phone:

```
Subject: Order ABC-0042 — Bahishta Khan — Allied Book Co.
```

**Uniqueness is guaranteed by Postgres, not by the app.** Numbers come from the
`public.order_number_seq` sequence via `public.next_order_number()`
(`supabase/migrations/014_order_number_sequence.sql`). A counter held in the route handler would
not be safe: a cold start restarts it at 1 and two serverless instances count independently, so
two customers could receive the same number. `nextval()` is atomic across every connection.

**Apply migration 014** in the Supabase SQL editor before deploying — without it every order
falls back to a local number (and logs `Order number fallback: …`).

If Supabase is unreachable the order still goes out with a random `ABC-X7K2M9`-style number,
flagged as `orderNumberAuthoritative: false` in the response. That fallback can never collide
with a sequence number, because `parseSequentialOrderNumber` refuses to read it as a counter.

Numbering lives in `frontend/src/lib/orders/order-number.ts` and `payment.ts`, covered by
`src/lib/orders/order-number.test.ts`.

Diagnose a deployment (no dashboard access needed):

- `GET  /api/orders` — shows which sender is configured
- `POST /api/orders` with body `{"test": true}` — sends a test email to `ORDER_NOTIFY_EMAIL`

If no sender is configured, checkout shows an error instead of a false "order confirmed",
so orders are never silently lost.
## Stock

Placing an order reduces `books.stock` for every **physical** title (e-books hold no
stock). This happens in `POST /api/orders` via `decrementStockForOrder()`
(`frontend/src/lib/books/stock.ts`), and the result is printed in the order email
(`Stock updated · <title>: −1 → 4 left`).

Stock cannot be written directly from the storefront: `books` has only a SELECT policy
(`supabase/schema.sql`), so a plain `UPDATE` with the anon key is silently ignored. The
write goes through an atomic `SECURITY DEFINER` function instead:

```sql
-- Run once in Supabase → SQL Editor (also required before stock starts updating)
-- supabase/migrations/004_decrement_book_stock.sql
select * from public.decrement_book_stock('<book-uuid>', 1);  -- smoke test
```

The function validates the quantity (1–1000), never lets stock fall below zero, and is
the same one used by the FastAPI backend (`order_service.py`) so both paths stay atomic.
Optional: set `SUPABASE_SERVICE_ROLE_KEY` in Vercel to bypass RLS entirely.

## E-books (Books for school)

Books whose ISBN is in `SCHOOL_BOOK_ISBNS` (`frontend/src/lib/shipping.ts`, re-exported by
`frontend/src/lib/data/school-books.ts`) are sold as **e-books**. The rules live in one
place — `cartPricing()` in `frontend/src/lib/shipping.ts` — and are enforced again
server-side in `POST /api/orders`:

| Cart | Delivery | Payment |
|---|---|---|
| E-books only | **Free** — no delivery charge | **Upfront payment only** |
| Physical only | Rs 350 if under Rs 8,000, else free | Cash on delivery or upfront |
| E-book **+** physical | Rs 350 when the **combined** subtotal is under Rs 8,000, else free | **Upfront only** |

To make another book an e-book, add its ISBN (digits only) to `SCHOOL_BOOK_ISBNS`.
Unknown/missing ISBNs are treated as physical, so delivery is never given away by accident.

## Routes

| Route | Purpose |
|---|---|
| `/` | Homepage — hero, heritage |
| `/shop` | Catalog + search/filters |
| `/shop/[slug]` | Book detail |
| `/cart` | Manifest |
| `/checkout` | Shipping → review → pay |
| `/account` | Voyage log |
| `/account/orders/[id]` | Order detail |
| `/login`, `/signup` | Supabase Auth |
| `/about` | Heritage |

## Book covers

`books.cover_image_url` stores a validated HTTPS cover URL (no image upload). All
display-side resolution lives in `frontend/src/lib/books/covers.ts`, which builds an
ordered fallback chain per book:

1. **Stored URL** — upgraded at render time (Google URLs get `fife=w800` for the
   largest real image; Open Library URLs get `default=false` so missing covers 404
   instead of returning a blank 1×1 gif).
2. **Google Books by ISBN** — high-res content endpoint (`zoom=1&fife=w800`).
   Never use `zoom=2/3`: they return generic placeholder scans, not covers.
3. **Open Library by ISBN** — `-L` (largest) size.

`<BookCover>` walks the chain on load error or when it detects a "missing cover"
stub image (OL 1×1 gif, Google 128×170 near-white stub), and renders a styled
placeholder only when every source fails. Covers are optimized and cached
long-term by the Next.js image pipeline (`minimumCacheTTL` 31 days).

Maintenance scripts (run from repo root, need `backend/.env`):

- `python scripts/refresh_covers_google.py --all` — replace blank Open Library
  ISBN covers with validated Google Books images.
- `python scripts/recover_missing_covers.py --apply` — find covers for books whose
  stored URL is dead, via Open Library title/author search.

Backend admin endpoints:

- **Create book:** `POST /admin/books` (header `X-Admin-Key`) — fetches cover before insert
- **Refresh one cover:** `POST /admin/books/{id}/refresh-cover`
- **Bulk import:** `python -m scripts.import_books scripts/sample_isbns.json --delay 0.35`

Optional env: `GOOGLE_BOOKS_API_KEY`, `ADMIN_API_KEY`, `REDIS_URL` (shared cover cache).

Run `supabase/migrations/001_books_isbn.sql` to add the `isbn` column on existing DBs.

## Amazon ISBN cover import (admin)

Upload the stock sheet and let each row's cover be taken from the marketplace in
its **WEB LINK**, verified by **ISBN**, and written back to the matching
**CODE**. Only `books.cover_image_url` (plus `cover_source` / `cover_checked_at`)
is touched; images go to the existing `book-covers` bucket.

- Page: **`/admin/cover-import`** (sign in with `ADMIN_PASSWORD`)
- Run `supabase/migrations/008_amazon_isbn_cover_jobs.sql` once first
  (three new job tables — no change to `books`).
- Full guide: [`docs/amazon-cover-import.md`](docs/amazon-cover-import.md);
  inspection & design notes: [`docs/cover-import-system.md`](docs/cover-import-system.md).
- Test with 5–10 real rows before the full sheet — see §4 of the guide.

## Valid-ISBN stock books

Books in the stock sheet whose ISBN passes the checksum test but which are absent
from `books` are imported by an **insert-only** script (dry-run by default, so it
never overwrites an existing record):

```bash
cd backend
python -m scripts.import_missing_isbn_books --csv "<path>"          # preview
python -m scripts.import_missing_isbn_books --csv "<path>" --apply  # insert
python -m scripts.verify_missing_isbn_import --csv "<path>"         # re-check
```

Prices follow the sheet (`LIST PRICE × QTY` for foreign currency, `LIST PRICE` for
RS/PAK); `QTY` is an FX rate for imported titles and **never** a quantity, so new
foreign rows arrive at stock 0 and are lifted by
`set_zero_stock_to_five.py --ids docs/.missing-isbn-import-state.json`. Full
detail: [`docs/valid-isbn-books-import-report.md`](docs/valid-isbn-books-import-report.md).

## Meat science titles (two new records)

`scripts/add_meat_science_books.py` creates **only** the two client-supplied
University of Agriculture Faisalabad titles and assigns each its cover from
`book_covers/` (dry-run by default — it refuses to run if a record, CODE or slug
already exists):

```bash
cd backend
python -m scripts.add_meat_science_books           # preview
python -m scripts.add_meat_science_books --apply   # insert + upload cover
python -m scripts.verify_meat_science_books        # read back and check
```

| CODE | Title | Author | Year | Price |
|---|---|---|---|---|
| L0002 | A Laboratory Manual for Meat Science & Technology | M. Issa Khan | 2022 | RS 480 |
| L0003 | An Introductory Text on Meat Processing | Masood | 2016 | RS 540 |

Both are `paperback`, shelf **Science & Technology · Food & Nutrition**, currency
PKR, publisher `UNIVERSITY OF AGRICULTURE FAISALABAD`. No ISBN or description was
supplied, so those stay at their defaults (NULL) rather than being invented.
Covers are re-encoded q92 with **no crop or resize** and live in the
`book-covers` bucket as `{CODE}_noisbn_client-image.jpg`.

Stock was later set to **5** for exactly these two rows (client instruction) by
`scripts.set_meat_science_books_stock`, which reuses the guarded stock engine in
`scripts/set_food_nutrition_books_stock.py` (dry-run by default, `--apply` to
write):

```bash
python -m scripts.set_meat_science_books_stock           # preview
python -m scripts.set_meat_science_books_stock --apply   # write stock = 5
```

## Food & Nutrition titles (three new records)

`scripts/add_food_nutrition_books.py` creates **only** the three client-supplied
food/nutrition titles and assigns each its cover from `book_covers/` (dry-run by
default — it refuses to run if a record, ISBN, CODE or slug already exists):

```bash
cd backend
python -m scripts.add_food_nutrition_books           # preview
python -m scripts.add_food_nutrition_books --apply   # insert + upload cover
python -m scripts.verify_food_nutrition_books        # read back and check
```

| CODE | Title | Author | Year | ISBN | Price | Publisher |
|---|---|---|---|---|---|---|
| L0004 | Assessment of Nutritional Status | Allah Rakha | NULL | 9789692310727 | RS 1,000 | University of Agriculture Faisalabad |
| L0005 | Food Analysis Manual 5th Ed | Awan | 2020 | 9789698543600 | RS 200 | Unitech Communication |
| L0006 | Fundamentals of Halal Foods | Awan | 2019 | 9789698543501 | RS 500 | Unitech Communication |

All three are `paperback`, shelf **Science & Technology · Food & Nutrition**,
currency PKR, publisher names as supplied. The publication year of L0004 was not
supplied and stays **NULL** — it is not invented. No description was supplied,
so it stays NULL. Covers are re-encoded q92 with **no crop or resize** and live
in the `book-covers` bucket as `{CODE}_{ISBN}_client-image.jpg`.

Stock was later set to **6** for exactly these three rows (client instruction) by
`scripts/set_food_nutrition_books_stock.py` — dry-run by default, guarded on
"still 0 and created by this task", one row per statement with the service-role
key (`decrement_book_stock` can only reduce stock, never raise it):

```bash
python -m scripts.set_food_nutrition_books_stock           # preview
python -m scripts.set_food_nutrition_books_stock --apply   # write stock = 6
```

## Deploy

- **Frontend:** Vercel (`frontend/`)
- **Backend:** Railway / Render / Fly.io (`backend/`, start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`)
- **Supabase:** hosted project
