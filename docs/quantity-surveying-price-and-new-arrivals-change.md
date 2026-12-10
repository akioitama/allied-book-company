# Quantity Surveying (Civil232) — price change + off the New Arrivals shelf

**Request:** price it at **PKR 350**, and replace it on **New Arrivals** with
another book.

**Status: done and verified against production.**

---

## 1. Price — PKR 1,000 → PKR 350

| Field | Before | After |
|---|---|---|
| `price_cents` | 100000 | **35000** |
| `metadata.pak_rs` | 1000 | **350** |

Record: `5a0e9453-0a11-442b-b666-a12828b8d61f` · CODE `L0001` ·
slug `quantity-surveying-civil232-l0001`.

`price_cents` is the single source of truth: the shelf, the product page and the
cart all read it, so the new price shows everywhere. The sitewide 15% promo is
applied on top at display time, exactly as for every other title — the stored
list price is **350** (`frontend/src/lib/books/pricing.ts`).

**Nothing else changed.** The update sent only `price_cents` and `metadata`
(with `pak_rs` replaced, every other key preserved), targeted one row id, and
was guarded by a `metadata->>sku == L0001` check. The row read back afterwards
still shows the same cover, `cover_source = client-image`, stock 5,
`is_active = true`, subject Engineering / Civil Engineering, and ISBN null.

---

## 2. New Arrivals — replaced with CODING WITH AI

The shelf is built in `frontend/src/lib/books/supabase-books.ts`:

* `NEW_ARRIVAL_PICKS` — curated titles, shown first, matched by ISBN;
* then the 40 most recently created rows that have a stored cover, filtered by
  `hasProperCover`, school ISBNs and `HIDDEN_NEW_ARRIVAL_TITLES`, capped at 10.

Quantity Surveying was position **4**, by the *recent* rule (it was created
2026-12-08, the newest stocked row with a cover). `is_new` is `false` and it is
not one of the curated picks, so the documented `HIDDEN_NEW_ARRIVAL_TITLES`
list is the right lever — not a database write.

**Changes:**

* added `"quantity surveying civil232"` to `HIDDEN_NEW_ARRIVAL_TITLES`;
* added **CODING WITH AI** (ISBN `9781633437272`, CODE `J9700`) as a curated
  pick so a replacement leads the shelf.

CODING WITH AI was chosen because it is the next most-recent stocked title with
a verified stored cover (HTTP 200, 7,291 bytes), and it was not already on the
shelf.

**Shelf before → after**

| # | Before | After |
|---|---|---|
| 1–3 | Congenital cardiac surgery, Surgery for congenital heart defects, 1984 | *(unchanged)* |
| 4 | **QUANTITY SURVEYING (CIVIL232)** | **AVIAN MEDICINE…** |
| 5 | AVIAN MEDICINE… | **CODING WITH AI** |
| 6–9 | Veterinary titles | *(unchanged)* |
| 10 | ANATOMY AND PHYSIOLOGY OF FARM ANIMALS 8TH ED | CLINICAL LABORATORY ANIMAL MEDICINE 3RD ED |

Shelf stays at 10 items. **The book is still on sale** — in the shop, on the
Civil Engineering shelf, and at its own URL — it is only off the home shelf.

---

## 3. Verification

| Check | Result |
|---|---|
| `price_cents` = 35000 (PKR 350) read back from production | **PASS** |
| `metadata.pak_rs` = 350 | **PASS** |
| Cover, stock, category, subject, ISBN, `is_active` unchanged | **PASS** |
| Cover still serves (HTTP 200, JPEG 1095×1600) | **PASS** |
| Catalogue size unchanged by this task (6,808) | **PASS** |
| Shelf preview: QS absent, CODING WITH AI present | **PASS** |
| `tsc --noEmit` | **clean** |
| `next lint` | **0 warnings, 0 errors** |
| `npm test` (71 tests) | **71 pass, 0 fail** |
| `npm run build` | **successful** |

---

## 4. Scripts

| Script | Purpose |
|---|---|
| `backend/scripts/set_quantity_surveying_price.py` | Sets `price_cents` + `metadata.pak_rs` on this one row. Dry-run by default; `--apply` writes. |
| `backend/scripts/preview_new_arrivals.py` | Read-only: prints the home New Arrivals shelf exactly as the site builds it. Accepts `--hidden <titles>` to preview a proposed change. |
| `backend/scripts/verify_quantity_surveying_book.py` | Updated: now asserts the PKR 350 price. |

```powershell
cd backend
.venv\Scripts\python.exe -m scripts.set_quantity_surveying_price           # dry run
.venv\Scripts\python.exe -m scripts.set_quantity_surveying_price --apply   # write
.venv\Scripts\python.exe -m scripts.preview_new_arrivals                   # what ships
.venv\Scripts\python.exe -m scripts.verify_quantity_surveying_book         # verify
```

---

## 5. To see the changes live

* **Price** — a database read, no deploy needed. The product page is cached for
  60 seconds, so it refreshes within a minute.
* **New Arrivals** — the home page is static with `revalidate = 300`
  (`frontend/src/app/page.tsx`), so it needs a deploy (or 5 minutes of ISR) for
  the code change to take effect.
