# Phase 5 — Storefront Multiple Categories: Report

**Status:** ✅ Implemented and verified. **Not deployed.**

---

## 1. Files inspected

| File | Finding |
|---|---|
| `frontend/src/app/shop/[slug]/page.tsx` | `CategoryList` already rendered `book.categories` with a legacy fallback |
| `frontend/src/lib/books/supabase-books.ts` | `getBookBySlug` already called `getBookCategories` |
| `frontend/src/types/index.ts` | `BookCategory` / `Book.categories` types existed |
| `backend/app/services/book_category_lookup.py` | Batched lookup already wired into `/books` |
| `backend/app/schemas/models.py` | `BookCategoryOut` / `BookOut.categories` existed |
| `backend/app/routers/books.py` | `attach_categories` / `book_with_categories` in use |
| `frontend/package.json`, `tsconfig.json` | **no test runner present** |

**The wiring already existed.** Rather than assume it was correct, I built the app and read the **actual rendered HTML**.

---

## 2. Defects found in the existing implementation

Rendering real production pages exposed three problems that no unit test was catching:

### 2a. Wrong parent label — visible to customers

`categories` is a **flat** table: `parent_id` is `NULL` on all 165 rows, and `categories.name` already holds the full label:

```
slug: science-and-technology--veterinary-science
name: "Science & Technology · Veterinary Science"      ← contains "&"
```

Both the frontend and backend derived the parent by title-casing the slug fragment, producing **`"Science And Technology"`** — "And" instead of "&", disagreeing with the rest of the storefront.

### 2b. Redundant parent + child rows

The page rendered the **full label** as the link text under a **parent heading** that repeated it. Actual pre-fix output for D1422:

```
Science And Technology
  Science & Technology · Food & Nutrition
  Science & Technology · Veterinary Science
Social Sciences
  Social Sciences · Reference
```

### 2c. A root shelf dumped into a fake "Other" group

A book assigned both `Engineering` and `Engineering · Broadcasting` rendered:

```
Other                                     ← root shelf relabelled "Other"
  Business & Management Sciences
Business And Management Sciences          ← the parent of the line below
  Business & Management Sciences · Business Studies
```


---

## 3. Files changed

| File | Change |
|---|---|
| `frontend/src/lib/books/book-categories.ts` | **NEW** — pure category builder: parent/leaf derivation, dedupe, sort, legacy fallback |
| `frontend/src/lib/books/book-categories.test.ts` | **NEW** — 14 unit tests (node:test) |
| `frontend/src/lib/books/supabase-books.ts` | `getBookCategories` uses the real taxonomy for parent labels; optional `all` param; `getBookBySlug` passes the taxonomy it already fetched |
| `frontend/src/app/shop/[slug]/page.tsx` | `CategoryList` rewritten: leaf labels, root shelves rendered as links (no "Other"), stale fallback removed |
| `frontend/src/types/index.ts` | `BookCategory` gains optional `leaf`, `parentSlug`, `isRoot` |
| `frontend/tsconfig.json` | `allowImportingTsExtensions: true` (required by node:test; legal because `noEmit` is already set) |
| `backend/app/services/book_category_lookup.py` | Parent label from the parent's own category row; duplicate guard; `leaf` / `parent_slug` / `is_root`; pure `build_category_entries` |
| `backend/app/schemas/models.py` | `BookCategoryOut` gains `leaf`, `parent_slug`, `is_root` |
| `backend/scripts/test_book_category_api.py` | **NEW** — 30 offline checks |
| `docs/phase5-storefront-multiple-categories-report.md` | **NEW** (this file) |

---

## 4. How relationships are retrieved

Unchanged in shape — `getBookBySlug` → `getBookCategories`:
1. one query for the book,
2. one for its `book_categories` rows,
3. one for the referenced `categories` rows,
4. the taxonomy (already cached) supplies the **parent's own row** for correct labels.

No per-book queries; no extra round trip was added beyond what already existed.

---

## 5. How multiple categories are displayed

Each assignment renders as `Parent — Leaf`. The parent comes from the taxonomy row, the leaf from the label suffix. Groups are ordered by parent then leaf.

**D1422, verified in rendered HTML:**

```
Science & Technology
  Food & Nutrition
  Veterinary Science
Social Sciences
  Reference
```

Links preserved: `/shop?category=<slug>` for every entry.

---

## 6. Single and zero-category books

| Case | Behaviour |
|---|---|
| **1 relationship** | One plain link, no nesting (unchanged behaviour) |
| **Several** | Grouped list as above |
| **0 relationships** | Falls back to the legacy `books.category_id` shelf **only if** relationships are empty; otherwise an em dash `—` |
| **Root shelf + its child** | Root renders as a link, child nests under it — no "Other" bucket, no stutter |

The fallback is **never merged** into the relationship list. Every book has a `category_id`, so merging would duplicate the primary shelf on all 7,337 books. Test `E2` asserts this.

---

## 7. D1422 verification

| Source | Result |
|---|---|
| Database | 3 rows: food-and-nutrition, veterinary-science, social-sciences--reference |
| Rendered page | `Science & Technology` → *Food & Nutrition*, *Veterinary Science*; `Social Sciences` → *Reference* |
| Links | all three `/shop?category=…` hrefs present |
| Duplicates | none |
| Page status | HTTP 200, title/price/cover/cart all intact |

---

## 8. Tests executed

| Suite | Result |
|---|---|
| **`book-categories.test.ts`** (new, frontend) | **14 passed · 0 failed** |
| **`test_book_category_api`** (new, backend) | **30 passed · 0 failed** |
| `test_import_book_categories` | ✅ 42 |
| `test_migration_012` | ✅ 40 |
| `test_book_categories` | ✅ 30 |
| `test_strict_verification` | ✅ 102 |
| `test_phase2_verification` | ✅ 69 |
| `test_phase6_amazon_isbn` | ✅ 31 |
| `test_google_quota` | ✅ 59 |
| `test_eligibility_rules` | ✅ 49 |
| `test_sources_api` | ✅ 21 |

**Frontend tests** run with Node's built-in runner — no dependency added:

```
node --experimental-strip-types --test src/lib/books/book-categories.test.ts
```

Covers all required cases: A (single), B (multiple, no duplicates), C (D1422), D (none), E/E2 (legacy compatibility), F/F2 (fetched data shape, "&" preserved), plus G/G2 (root+child), H (ordering), I (malformed rows), J (graceful degradation).

**Backend tests** cover the response shape, duplicate join rows, parent labels, root shelves and D1422, and assert `BookOut` still emits `category_id` alongside `categories`.

---

## 9. TypeScript and production build

| Check | Result |
|---|---|
| `tsc --noEmit` | ✅ **exit 0** |
| `npm run build` | ✅ **Compiled successfully**, 16/16 static pages generated |

One failure was found and fixed during this work: `tsc` rejected the `.ts` import extension needed by `node:test` (`TS5097`). Rather than delete the test or let the build step hide it, I enabled `allowImportingTsExtensions` — valid because `noEmit` is already set. `tsc` and the build both pass afterwards, and the rendered pages were re-verified **after** that final build.


---

## 10. Remaining issues and limitations

1. **The 4 unresolved cross-parent pairs remain excluded** — untouched, as required. Some 353 assignments are still not represented.
2. **16 books** are assigned both a parent shelf and one of its children. They now render sensibly (root as a link, child nested), but this is a *data* pattern. The importer produced it by mapping `CATEGORY`+`SUBJECT` literally. Whether those books should hold the parent assignment is a taxonomy decision I did not make.
3. **Backend `attach_categories` is untested against a live API** — the routers are exercised only via offline unit tests; no running backend was started in this phase.
4. **No browser rendering test.** Verification read server-rendered HTML, so client-side hydration and CSS are not covered.
5. **Legacy `subject` / `sub_subject` untouched.** They are not used by the category list, so no duplication arises from them.
6. **List/card pages unchanged** — they still use `books.category_id`. Only the detail page shows relationships, per the objective.
7. **`node:test` requires an experimental flag** on Node < 23.8; the project builds and runs on Node 24 without issue.

---

## 11. Confirmation

**No production database records were changed.**

| Check | Before | After |
|---|---|---|
| `books` | 7,337 | **7,337** ✅ |
| `categories` | 165 | **165** ✅ |
| `book_categories` | 10,001 | **10,001** ✅ |

- ❌ No insert, update or delete
- ❌ No `book_categories` relationship modified
- ❌ `books.category_id` / `subject` / `sub_subject` untouched
- ❌ No category or mapping changed
- ❌ No migration created or applied
- ❌ No cover, cover URL, cover source, price, stock, ISBN or metadata changed
- ❌ No cover-import job started
- ❌ No auth, RLS or permission change
- ❌ **Nothing deployed, pushed, committed, published or restarted**

All database access was read-only (PostgREST `GET`). The only processes started were a local `next start` on port 3111 for verification — stopped afterwards, with the port confirmed closed.

**Stopping here.** Awaiting your review and explicit approval before deployment.

**16 books** are affected by this root+child pattern.
