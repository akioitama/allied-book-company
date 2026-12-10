# Broken product pages — root cause, catalogue-wide audit, and fix

**Reported:** *Introduction to Robotics: Mechanics and Control, 4th Edition*
appears in search but its detail page shows "We couldn't load this page."

**Status: root cause found, fixed in shared code, verified on all 85 affected
books.** Nothing in the database was modified.

---

## A. Reported issue

| Field | Value |
|---|---|
| **Book title** | INTRODUCTION TO ROBOTICS MECHANICS AND CONTROL 4TH ED |
| **Book ID** | `741af8f1-07d9-45fe-9c71-b8ada6a59abf` |
| **ISBN / SKU** | `9789672864264` / `K0201` |
| **Slug** | `introduction-to-robotics-mechanics-and-control-4th-ed-k0201` |
| **Original URL** | `https://www.alliedbook.com/shop/introduction-to-robotics-mechanics-and-control-4th-ed-k0201` |
| **Symptom** | **HTTP 500** — `app/shop/error.tsx` renders instead of the page |

### Root cause

The record, slug, ISBN, categories and cover are all **valid**. The page failed
after the book loaded, in the "Related titles" step:

```
books by category Bad Request
  at booksBySharedCategories (src/lib/books/supabase-books.ts)
  at getRelatedBooks
  at BookDetailPage (src/app/shop/[slug]/page.tsx)
```

`getRelatedBooks()` collects every book that shares a shelf with the current
book, then fetches them with **one** request:

```ts
supabase.from("books").select(LIST_COLUMNS).in("id", candidates)   // N ids
```

`in.(...)` is encoded **into the query string**. Supabase (behind Vercel's
~25 KB max URI) returns **400 Bad Request** once the value is long enough.

Measured against production, the boundary is:

| ids | URL length | result |
|---:|---:|---|
| 631 | 24,939 | **200** |
| 632 | 24,978 | **400** |

The robotics book is on four busy shelves; it had **758** candidates, so the URL
was **29,636 characters** — far past the limit. PostgREST answered `400`, the
code correctly re-threw it (it must not hide a real failure), and the route
rendered the error boundary.

**It is not a cover, metadata, category or slug problem**, and it is not
specific to this book: every book on a busy enough shelf tripped the same limit.

### Fix implemented

One shared helper, applied to every `in.(...)` list the product page builds.

`frontend/src/lib/books/supabase-books.ts`

```ts
const IN_FILTER_CHUNK = 100;

async function mapInChunks<T>(
  ids: readonly string[],
  load: (chunk: string[]) => Promise<T[]>
): Promise<T[]> {
  const out: T[] = [];
  for (let i = 0; i < ids.length; i += IN_FILTER_CHUNK) {
    out.push(...(await load(ids.slice(i, i + IN_FILTER_CHUNK))));
  }
  return out;
}
```

* `booksBySharedCategories()` — **both** `id` lists (the `book_categories` read
  and the `books` read) now go through `mapInChunks`. This is the actual fix.
* `getBookCategories()` — the `categories.in("id", ids)` read is chunked too, so
  a book with many shelves can never break its own category list.
* Error semantics are unchanged: a genuine database failure still throws (still
  renders the error boundary). Nothing was silenced to make pages "look" fixed.

100 ids ≈ 3.7 KB per request, far inside the limit. The robotics book now makes
8 small requests instead of 1 oversized one.

### Production verification

| Check | Result |
|---|---|
| Reported URL **before** | **500** |
| Same URL **after** (local production build, live production database) | **200** |
| Page contains the real `<h1>` title | **Yes** |
| Cover image renders | **Yes** |
| ISBN row renders | **Yes** |
| Category links render | **Yes** |
| "Related titles" section renders | **Yes** |
| Error-boundary text present | **No** |

> The corrected code is verified against the live production database. It
> reaches `alliedbook.com` when this commit is deployed — see "Deployment".

---

## B. Catalogue-wide audit

Every active book slug was read from production Supabase, and **every** product
URL was requested for real — not a sample.

**Before the fix (production, `docs/product-page-audit-production-before-fix.csv`):**

| Metric | Count |
|---|---:|
| Published books in the catalogue | **6,808** |
| Product URLs tested | **6,808** |
| Working pages (200) | **6,723** |
| **Broken pages (500)** | **85** |
| 200-but-error-page | 0 |
| Elapsed | 1,133 s |

**After the fix (local production build, all 85 formerly-broken URLs):**

| Metric | Count |
|---|---:|
| Broken URLs re-tested | **85** |
| Now working (200) | **85** |
| **Remaining failures** | **0** |

**Regression — previously working pages:**
30 randomly sampled pages that worked before the fix → **30/30 still 200**,
0 error pages.

---

## C. Affected books — all 85, all fixed

All 85 share the identical root cause (the `in.(...)` URL limit) and the same
shared fix. Full list: `docs/product-pages-broken-before-fix.csv`.

Representative examples (all previously **500**, now **200**):

| Book Title | Slug | Issue | Fix Status |
|---|---|---|---|
| LEGACY BEYOND LEADERSHIP… | `legacy-beyond-leadership-…-k1493` | 652 candidates → 400 | **Fixed** |
| HISTORY OF PUNJABI LITERATURE | `history-of-punjabi-literature-j6292` | 655 candidates → 400 | **Fixed** |
| PRACTICAL STRATEGIES FOR TECHNICAL COMMUNICATION 5TH ED | `…-k0397` | 986 candidates → 400 | **Fixed** |
| INTRODUCTION TO SCIENTIFIC COMPUTATION | `…-j9742` | 934 candidates → 400 | **Fixed** |
| DATA SCIENCE AND MACHINE LEARNING… 2ND ED | `…-j9242` | 931 candidates → 400 | **Fixed** |
| COMMUNICATION PATTERNS… | `…-j3360` | 848 candidates → 400 | **Fixed** |
| PROJECT MANAGEMENT A SYSTEMS APPROACH… 13TH ED | `…-j0589` | 828 candidates → 400 | **Fixed** |
| ROBOTICS INTEGRATED DESIGN AND PRACTICE | `…-j9845` | busy shelf → 400 | **Fixed** |

Clusters: project/technical management, data science & statistics, AI,
mathematics/numerical computation, technical communication — i.e. the largest
shelves, exactly as the cause predicts.

### Other failure modes checked (none found)

| Check | Result |
|---|---|
| Books with **no ISBN** (46) | render (fallback pricing path) |
| Books with **no cover** (194) | render, cover fallback chain used |
| Books with **no `book_categories`** (1) | render via legacy `category_id` |
| Book with **most categories** (6 shelves) | render |
| **Missing slug** | still **404** (never silently hidden) |

---

## D. Technical changes

### Files modified

| File | Change |
|---|---|
| `frontend/src/lib/books/supabase-books.ts` | Added `mapInChunks()` + `IN_FILTER_CHUNK`; chunked the `in.(...)` reads in `booksBySharedCategories()` and `getBookCategories()` |
| `frontend/src/lib/books/get-related-books.test.ts` | Two regression tests (13, 13b) + an `onIn` hook on the fake client |

**No application behaviour was changed** other than removing the failure: no
records deleted, no duplicates created, no ISBN/SKU/title/author/publisher/
stock/price/category touched, no migration, no change to recommendation ranking
or search.

### Database records modified

**None.** The database was read-only for this task. Every diagnostic script is
read-only; none issues an `insert`, `update` or `delete`.

### Migrations

**None.**

### Tests

| Check | Result |
|---|---|
| `tsc --noEmit` | clean |
| `next lint` | 0 warnings, 0 errors |
| `npm test` | **73 pass, 0 fail** (71 before + 2 new) |
| `npm run build` | successful |
| New tests **fail** with the fix reverted | confirmed (not vacuous) |

---

## Deployment

This is a source-code fix, so it takes effect when the commit is deployed.
Product pages use ISR (`revalidate = 300`); already-cached broken responses
clear on the next revalidation or immediately on a fresh deploy.

## Scripts added (all read-only)

| Script | Purpose |
|---|---|
| `audit_all_product_pages.py` | HTTP-audits every published product URL; writes a CSV |
| `check_product_urls.py` | Status of a given list of URLs |
| `check_product_page_content.py` | Asserts a page renders a title/cover, not an error |
| `audit_related_in_filter.py` | Static audit of the `in.(...)` limit per book |
| `find_in_filter_boundary.py` | Measures the exact URL-length limit |
| `reproduce_product_page_failure.py` | Reproduces one book's failing queries |
| `compare_page_audits.py` | Compares the static audit with live results |
| `check_search_reaches_book.py` | Confirms search finds the book and the slug resolves |

