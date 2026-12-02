# Zero-stock books set to 5 — production update

**Objective:** set `books.stock = 5` for every book currently at exactly 0.

**Status: completed and verified against the production database.**

| Field | Value |
|---|---|
| Column | `books.stock` (`integer default 0`, nullable, no CHECK) |
| Access | Existing Supabase service-role credentials (`backend/.env`) |
| Script | `backend/scripts/set_zero_stock_to_five.py` (dry-run by default) |
| Backup of changed rows | `docs/zero-stock-before-update.csv` (729 rows, `stock_before`) |
| Execution | 8 batches of 100, filter re-asserted per batch, 2.9 s total |

---

## 1. Required metrics

| Metric | Count |
|---|---:|
| Total books before update | **6,772** |
| Books with stock 0 before update | **729** |
| Books updated to stock 5 | **729** |
| Books with stock 0 remaining | **0** |
| Books with stock 5 after update | **880** |
| Existing positive-stock books left unchanged | **6,043** |

**Arithmetic:** 729 updated + 151 already at 5 = **880** books now at 5.
880 + 5,892 (still other positive values) = **6,772** total. ✔

---

## 2. Before and after, as measured by the database

| Query | Before | After |
|---|---:|---:|
| `count(*)` (total) | 6,772 | 6,772 |
| `stock = 0` | **729** | **0** |
| `stock = 5` | 151 | **880** |
| `stock > 0` | 6,043 | 6,772 |
| `stock IS NULL` | 0 | 0 |
| `stock < 0` | 0 | 0 |

---

## 3. Independent verification

Three checks were run against production after the update, not inferred from
the API's own response:

1. **Every targeted row is now 5.** All 729 backup ids re-queried:
   **0** rows did not equal 5.
2. **Nothing outside the target set changed.** The full catalogue was scanned
   (6,772 rows): **5,892** rows have a stock value other than 5, and **0** of
   them were in the target set. Every previously-positive book keeps its
   original value.
3. **No structural drift.** `books` 6,772 (no creates/deletes),
   `categories` 165, `book_categories` 9,784, `order_items` 0 — all unchanged.

The filter was `stock = 0` exactly, applied both when selecting the targets and
again inside each `UPDATE`. NULL and negative values were therefore excluded by
construction; the catalogue happens to contain none of either.

---

## 4. What was not touched

- No book created, deleted, or deduplicated.
- Prices, ISBNs, titles, authors, covers, categories, slugs and all other
  columns left as they were — the update payload was `{"stock": 5}` only.
- No migration, worker, or background job was run.
- The CSV was not modified.
- Nothing was committed, pushed, or deployed.

---

## 5. Note on scope

The 729 zero-stock books included the **820 books imported from the stock CSV
earlier in this session**, which had been deliberately imported at stock 0
because the sheet's stock column holds FX conversion rates for foreign titles
rather than real quantities.

Setting them to 5 is consistent with this instruction, but the value **5 is a
blanket floor, not a verified inventory count**. If real stock figures matter
for these titles, they should still be sourced from a trustworthy inventory
system before the storefront relies on them.

---

## 6. Rollback

`docs/zero-stock-before-update.csv` records `id`, `slug`, `title`, `isbn` and
`stock_before` for all 729 changed rows, so the previous state (all zeros) can
be restored exactly if required.
