# Multi-Category Recommendation Upgrade — Report

**Status:** ✅ Implemented and tested. **Not committed or deployed.**

---

## 1. Existing vs. new selection logic

### Before

`getRelatedBooks(book, limit = 6)` — three tiers, each returning as soon as 6 were collected:

| Tier | Query |
|---|---|
| 1 | `.eq("category_id", book.category_id)` — **one legacy column** |
| 2 | `.ilike("author", book.author)` |
| 3 | `.or("metadata->>publisher_name.ilike.%X%,metadata->>publisher.ilike.%X%")` |

`book_categories` was **never read**. A book on six shelves was recommended against only its primary shelf.

### After

| Tier | Query |
|---|---|
| 1 | **Two queries:** the book's own shelves from `book_categories`, then every book linked to *any* of them — ranked by shared-shelf count |
| 2 | `.ilike("author", …)` — **unchanged** |
| 3 | `.or(… publisher …)` — **unchanged** |

Priority order (category → author → publisher) is preserved exactly. Only Tier 1 changed meaning.

---

## 2. Files changed

| File | Change |
|---|---|
| `frontend/src/lib/books/supabase-books.ts` | **modified** — new `bookCategoryIds()`, `booksBySharedCategories()`, `throwOnError()`; Tier 1 rewritten; Tiers 2–3 now check `error` |
| `frontend/src/lib/books/get-related-books.test.ts` | **new** — 14 tests |

**No other file touched.** The storefront display, `getBookBySlug`, `book-categories.ts`, types and the backend are all unchanged.

---

## 3. Ranking and fallback behaviour

### Tier 1 — category (new)

1. Read every `category_id` for the book from `book_categories`.
   *Legacy fallback:* if the book has **no relationship rows at all**, `books.category_id` is used, so pre-migration books still get a shelf tier instead of jumping to author matches.
2. One query over `book_categories.in("category_id", ids)` collects candidate book ids **and counts how many of the book's shelves each shares**.
3. One query over `books.in("id", candidates)` fetches the rows.
4. Exclude the current book (by id *and* by normalised title).
5. Rank:
   ```
   min(shared, 3) desc      → 3+ shelves, then 2, then 1
   bookDedupeScore(b) desc  → existing quality signal (stock, cover, isbn, author, discount)
   title asc                → deterministic tie-break
   ```
   `min(shared,3)` caps the band so 3, 4, 5 and 6 shared shelves rank equally — exactly as specified ("three or more").
6. `dedupeBooksByTitle()` collapses near-duplicate listings (one per normalised title, best score wins).

### Tiers 2 and 3 — unchanged semantics

Both still run only when `related.length < limit`, both exclude `book.id` at the query (`.neq("id", …)`) and anything already collected via the shared `seen` set. The author match is still `ilike` (substring), the publisher match still hits both `metadata` keys. **No change to matching behaviour** — only an added error check.

### Errors (Step 6)

New `throwOnError()` logs and throws. Applied to all Tier 1 queries plus Tiers 2 and 3. A database failure now surfaces as an error rather than an empty recommendation list — matching the `getBookBySlug` convention established in Phase C.

---

## 4. Performance

| | Before | After |
|---|---|---|
| Tier 1 queries | 1 | **2** (link table + books) |
| Per-category queries | — | **0** — constant regardless of how many shelves the book has |
| Rows fetched | up to `limit*4` = 24 | all links for those shelves, then the candidate books |
| Total per render | 1 (`categoryMaps`) + up to 3 | 1 (`categoryMaps`) + **up to 4** |

**Trade-off:** Tier 1 is one query more, and it fetches *all* candidates rather than 24 — because ranking by shared count requires seeing every overlap before trimming to 6. Both queries use indexed columns (`book_categories.category_id`, `books.id`), and the loop is bounded by the shelf population (295 books for D1422's three shelves), not the catalogue. Page-level ISR (`revalidate = 300`) absorbs the cost.

If a shelf ever grows very large, the next optimisation would be a `limit` on the link query ordered by count — but that needs a Postgres-side aggregate, which is out of scope here.

---

## 5. Test results

`get-related-books.test.ts` — **14 pass, 0 fail**

| # | Case | Result |
|---|---|---|
| 1 | Book with one category | ✅ |
| 2 | Book with two categories | ✅ |
| 3 | Book with three categories | ✅ |
| 4 | **3 shared shelves rank above 2, above 1** | ✅ order `three, two, one` |
| 5 | Book sharing only one category | ✅ included |
| 6 | Author fallback when category insufficient | ✅ `cat1, auth1, auth2` |
| 7 | Publisher fallback when category+author insufficient | ✅ |
| 8 | No duplicates across tiers | ✅ appears once |
| 9 | Current book never self-recommends | ✅ |
| 10 | Maximum six results | ✅ 6 unique from 12 candidates |
| 11 | Book with no categories | ✅ falls back to author |
| 11b | Legacy `category_id` used when no relationship rows | ✅ |
| 12 | DB error thrown, not swallowed | ✅ |
| 12b | Books-read error thrown | ✅ |

### Full frontend suite

| Suite | Result |
|---|---|
| `book-categories.test.ts` | ✅ 14 |
| `book-categories.integration.test.ts` | ✅ 8 |
| `get-book-by-slug.test.ts` | ✅ 5 |
| `boundaries.test.ts` | ✅ 6 |
| **`get-related-books.test.ts`** (new) | ✅ **14** |
| **Total** | **47 pass · 0 fail** |

`tsc --noEmit` → **exit 0**. `npm run build` → **compiled successfully, 16/16 pages** (ESLint clean).

### Defects found and fixed during testing (not suppressed)

1. **Two insert points split existing tests in half** — restored the missing assertions.
2. **`prefer-const` build failure** — a genuinely dead `filterError` variable; removed rather than disabling the rule.
3. **Two implicit `any` params in the fake** — typed explicitly.

---

## 6. Verified against production data

Read-only replay of the new Tier 1 against the live catalogue (**7,337 books · 10,001 relationships · 2,312 multi-category**):

### D1422 — the three-shelf encyclopedia

Shelves: Food & Nutrition · Veterinary Science · Reference

| | Books reachable |
|---|---|
| Old rule (legacy shelf only) | **77** |
| New rule (all shelves) | **294** |
| Newly reachable via the ignored shelves | **217** |

**New top 6** (by shared shelves):

| Shared | Title |
|---|---|
| **3** | **ENCYCLOPEDIA OF MEAT SCIENCES 3 VOLS SET 3RD ED** |
| 2 | ENCYCLOPEDIA OF PARASITOLOGY 3 VOLS SET 4TH ED |
| 2 | MASON'S WORLD ENCYCLOPEDIA OF LIVESTOCK BREEDS… |
| 2 | THE SCIENCE OF NUTRITION DEBUNK THE DIET MYTHS… |
| 1 | 100 THINGS TO KNOW ABOUT THE OCEANS |
| 1 | A DICTIONARY OF HUMAN RESOURCE MANAGEMENT 2ND ED |

The old rule showed six generic food-science titles. The new one leads with a **three-shelf match** — a multi-volume encyclopedia in the same family as the book itself, which the previous logic could never have surfaced.

### Catalogue-wide

**2,281 of 2,312 multi-category books (99%)** now have a larger Tier 1 pool than before.

---

## 7. Remaining limitations

| # | Limitation | Severity | Note |
|---|---|---|---|
| 1 | **`book_categories` contains data quirks** the new Tier 1 now exposes | Medium | 16 books hold **both a parent shelf and its own child**, and a few cross-parent assignments exist. A book assigned to `Engineering` *and* `Engineering · Broadcasting` can now share "2 shelves" with another book in the same pair. Rankings are still sensible, but the *count* can be inflated by overlapping shelves. |
| 2 | Shelf-tier results can still be filled by Tiers 2–3 | Low | Unchanged behaviour: if fewer than 6 shelf matches exist, author/publisher books appear. The section heading still says "More from this shelf". |
| 3 | Fetch-all-then-rank cost grows with shelf size | Low | Bounded by shelf population; fine at current scale (largest ~295). Revisit if a shelf exceeds a few thousand books. |
| 4 | No ranking by sub-subject or leaf specificity | Low | Only shared *count* matters; a match on a rare leaf ranks the same as a match on a broad shelf. |
| 5 | The two section names are still misleading | Low | Out of scope for this task — flagged in the earlier audit. |
| 6 | No integration test against the real client | Low | The fake models the builder faithfully, but a live smoke test would need a running server. |

**Recommendation for limitation 1:** before relying on the shared-count ranking at scale, consider de-duplicating parent/child shelf pairs per book (e.g. collapse `Engineering` + `Engineering · X` to the leaf), so one conceptual shelf doesn't count twice. That is a data decision, not a code change.

---

## 8. Confirmation

- ✅ No database schema change; **no migration applied**
- ✅ No production records modified; category assignments untouched — all access was read-only `GET`
- ✅ Multi-category **display** implementation untouched
- ✅ No new dependency (`package.json` unchanged)
- ✅ No worker, cover sync or cover-import job started
- ✅ **No Google Books API quota consumed**
- ✅ Nothing deployed, committed or pushed
- ✅ Temporary verification script removed; no local servers left running

4. **Test 7 initially failed** — but the *test fixture* was wrong, not the code: `asBook()` drops `metadata`, so `book.publisher` was undefined and Tier 3 never ran. Fixed by setting the mapped field, which is what the app actually sees.
