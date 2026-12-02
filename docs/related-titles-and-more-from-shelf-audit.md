# Audit — "Related Titles" and "More from This Shelf"

**Type:** Read-only investigation. No code, data or configuration was changed.

---

## Headline finding

**There are not two sections. There is one.**

`Related titles` and `More from this shelf` are an **eyebrow line and a heading on the same `<section>`**, rendered from a **single array** produced by a **single function**. There is no separate "shelf" query, no `book_categories` recommendation logic, and no way for the two labels to disagree — because they are one block of markup.

```tsx
{related.length > 0 && (
  <section className="mt-20">
    <p className="eyebrow mb-3">Related titles</p>          {/* eyebrow */}
    <h2 className="font-display text-3xl text-ink">More from this shelf</h2>  {/* heading */}
    <div className="mt-8 flex flex-wrap gap-5 sm:gap-6">
      {related.map((b) => <CatalogCard key={b.id} book={b} />)}
    </div>
  </section>
)}
```

The names suggest two recommendation systems. **The implementation uses one query.** That is the central distinction the brief asked me to report explicitly, and it is confirmed.

---

## 1. Files and components involved

| Role | File | Detail |
|---|---|---|
| Page (server component) | `frontend/src/app/shop/[slug]/page.tsx` | calls `getRelatedBooks(book, 6)` at line 189; renders the section at ~line 366 |
| Data fetcher | `frontend/src/lib/books/supabase-books.ts` | `getRelatedBooks()` at line 540 |
| Card | `frontend/src/components/books/CatalogCard.tsx` | client component, grid cell |
| Layout CSP | `frontend/src/app/globals.css` | `.book-card` width rules |
| Helpers | `supabase-books.ts` | `normalizeTitleKey()`, `bookDedupeScore()`, `dedupeBooksByTitle()`, `LIST_COLUMNS` |
| Backend | — | **not involved** — see below |

### Data source: Supabase direct, not the backend API

`getRelatedBooks` calls `supabase.from("books").select(...)` through the anon client. It never touches FastAPI. The storefront book page has no backend dependency for this at all.

---

## 2. Selection logic (single algorithm, three tiers)

`getRelatedBooks(book, limit = 6)` builds one list, stopping as soon as it has `limit` items:

### Tier 1 — same legacy category
```ts
supabase.from("books").select(LIST_COLUMNS)
  .eq("category_id", book.category_id)
  .neq("id", book.id)
  .limit(limit * 4)          // 24 rows fetched
```
Matches on `books.category_id` **only** — the single legacy column.

### Tier 2 — same author (only if Tier 1 was short)
```ts
.ilike("author", book.author)          // exact-ish match, no wildcards
```
Skipped when `author` is `"N/A"` or empty.

### Tier 3 — same publisher (only if still short)
```ts
.or(`metadata->>publisher_name.ilike.%${publisher}%,metadata->>publisher.ilike.%${publisher}%`)
```

### Per-tier filtering
`finalize()` applies, in order:
1. `dedupeBooksByTitle()` — one row per normalised title, keeping the highest `bookDedupeScore()` (stock, cover, isbn, publisher, author, discount)
2. reject rows whose normalised title equals the current book's title
3. reject `b.id === book.id`
4. reject ids already collected (`seen`)

### Direct answers

| Question | Answer |
|---|---|
| Same category? | **Yes** — Tier 1, via `books.category_id` |
| Same subject/parent category? | **No** — no parent-level or subject matching exists |
| ISBN used? | Only as a dedupe *tiebreaker* (`+200` score), never as a filter |
| Publisher used? | **Yes**, Tier 3 fallback only |
| Author used? | **Yes**, Tier 2 fallback only |
| Uses `book_categories`? | **No — never queried.** The table is not read anywhere in this function |
| Uses legacy `books.category_id`? | **Yes — this is the entire primary relevance signal** |
| Multiple categories handled? | **No.** Only the single primary shelf participates |
| Same book in both sections? | **Impossible** — there is only one list |
| Current book recommends itself? | **No** — excluded by id *and* by title key |
| Duplicate removal | `dedupeBooksByTitle` + `seen` id set + self-title filter |
| Maximum books | **6** (`getRelatedBooks(book, 6)`) |
| Sorting/ranking | **None explicit.** No `.order()`. Results arrive in whatever order PostgREST returns, then title-dedupe reorders by "best score wins, first-seen position" |

---

## 3. What actually differs between the two names

| | Related titles | More from this shelf |
|---|---|---|
| **Intended meaning** | Thematic similarity | Other books on the same shelf |
| **Actual input** | the same `related[]` array | the same `related[]` array |
| **Defining attribute** | category_id → author → publisher | category_id → author → publisher |
| **Is "shelf" a category, parent or subject?** | **None of these cleanly.** It is `books.category_id`, a single leaf slug like `science-and-technology--food-and-nutrition` |

**Explicit statement requested by the brief:** the names suggest two behaviours (thematic vs. shelf-based). **The implementation uses the same query and the same array for both.** The eyebrow and heading are purely cosmetic labelling of one section.


---

## 4. Database tables and columns

| Table | Columns read | Purpose |
|---|---|---|
| `books` | `id, slug, title, author, price_cents, cover_image_url, category_id, subject, sub_subject, stock, is_featured, waypoint_order, isbn, isbn13, discount_percent, is_new, is_bestseller, published_at, publish_year, created_at, format, metadata` | the recommendations themselves (`LIST_COLUMNS`) |
| `books` (filter) | `category_id`, `author`, `metadata->>publisher_name`, `metadata->>publisher` | the three matching tiers |
| `categories` | `id, slug, name` | **display only**, via `categoryMaps()` in `mapBookRow` |
| `book_categories` | — | **not queried by this feature** |

Each call issues **1 + up to 3** queries (one `categoryMaps`, then up to three `books` reads), each over-fetching `limit × 4 = 24` rows.

---

## 5. Frontend presentation

| Aspect | Behaviour |
|---|---|
| Position | After the book detail block and description; last section on the page (`mt-20`) |
| Eyebrow | `Related titles` (small caps) |
| Heading | `More from this shelf` (`font-display text-3xl`) |
| Description | **None** — no explanatory text under the heading |
| Layout | **Grid, not a carousel** — `flex flex-wrap gap-5 sm:gap-6` |
| Desktop | `.book-card` width `calc((100% - 88px) / 5)` → **5 per row** |
| Mobile (<768px) | `.book-card` fixed **186px**, wrapping |
| Max visible | **6** cards — on desktop: 5 in row one, 1 alone on row two |
| Empty state | Section not rendered at all (`related.length > 0` guard) |
| Loading state | **None** — server-rendered; the page renders at once |
| Error state | **None** — a failed tier yields `data: null`, treated as zero results and silently shrinking the list. Not logged here (unlike `getBookBySlug`) |
| Caching | Page-level ISR `revalidate = 300` |

**Layout quirk:** 6 cards against a 5-column grid leaves a single orphan card on row two.

---

## 6. Real production examples

Generated by replaying `getRelatedBooks()` exactly against live data.
Corpus: **7,337 books · 10,001 relationships · 2,312 multi-category books.**

### 1 — D1422 (3 categories)
**ENCYCLOPEDIA OF DAIRY SCIENCES 4 VOLS SET** — `encyclopedia-of-dairy-sciences-4-vols-set-d1422`
Food & Nutrition · Reference · Veterinary Science. Legacy `category_id` = **Food & Nutrition**.

| Recommended | Selected because |
|---|---|
| NUTRITION NOW 8TH ED | same `category_id` |
| EXPLORING NATURAL PRODUCT CHEMISTRY | same `category_id` |
| NUTRITION & DIET THERAPY 9TH ED | same `category_id` |
| PRINCIPLES OF VEGETABLE OIL EXTRACTION | same `category_id` |
| SPORTS NUTRITION: A HANDBOOK… | same `category_id` |
| MASS SPECTROMETRY IN FOOD ANALYSIS | same `category_id` |

**Zero** from Reference or Veterinary Science.

### 2 — INTRODUCTION TO POLITICAL PSYCHOLOGY 5TH ED (2)
`introduction-to-political-psychology-5th-ed-j8433` — Political Science & IR · Psychology.

All 6 are Political Science/IR titles (*Syria and Lebanon*, *India–Pakistan Military Standoff*, *Weak States Strong Societies*, *Military Strategy of Great Powers*, *Northern Ireland Conflict*, *Rethinking the Silk Road*). **None** from Psychology.

### 3 — COMPOSING RESEARCH… 2ND ED (3)
`composing-research-…-k0950` — Media Studies · Research Methodology · English Language.

All 6 are English-language titles (*English*, *Introducing Semantics*, *Choose the Right Word*, *Expository Writing*, *Colloquial Arabic of the Gulf*, *Understanding Language*). Two of its three shelves are ignored.

### 4 — APPLIED ENVIRONMENTAL GENOMICS (4)
`applied-environmental-genomics-j4104` — Microbiology & Genetics · Biotechnology · Zoology & Biology · Environment.

All 6 from Environment (*Air Pollution Control Engineering*, *Mercury Handbook*, *A Nonlinear Dynamic Theory of Economic Growth…*, *Aspects of African Biodiversity*, *Climate Change and Global Health*, *Understanding Atmospheric Dispersion*). The third is an **economics** title surfaced under an Environment shelf — a data-assignment artefact, not a ranking error.

### 5 — FIRST ENCYCLOPEDIA OF SCIENCE (5)
`first-encyclopedia-of-science-j9193` — Chemistry · Reference · Zoology & Biology · Physics · Books for Children.

All 6 from Zoology/Biology (*Zoo Studies*, *Chordate Origins*, *Before We Are Born*, *Life: The Essentials…*, *Asimov's New Guide to Science*, *Nolte's The Human Brain*). Four of its five shelves unused.

### 6 — MOSBY'S MEDICAL DICTIONARY 9TH ED (6)
`mosby-s-medical-dictionary-9th-ed-a5923` — Nursing · Medicine · Physiology · Reference · Anatomy · Biochemistry.

All 6 from Anatomy (*Gartner and Hiatt's Histology*, *Stevens & Lowe's Human Histology*, *Netter Collection*, *Moore's 9th*, *Junqueira's Basic Histology*, *Moore's 10th*).

### Quantified impact

Sampled **120 random multi-category books**:

| Measure | Result |
|---|---|
| Recommendations drawn **only** from the legacy shelf, ignoring every extra shelf | **57 / 120 (48%)** |
| Picks where ≥1 recommendation shared an extra shelf | 63 / 120 — but only coincidentally, via the recommended book's *own* legacy `category_id` |
| Relevant books passed over in those 57 picks | **11,048** |


---

## 7. Identified issues

### 7.1 `book_categories` is completely unused (highest impact)
The multi-category work added 10,001 relationships so a book could sit on several shelves. **This feature ignores them entirely.** For ~48% of sampled multi-category books every recommendation came from one shelf while thousands of relevant titles on the book's other shelves were skipped.

### 7.2 The two names are misleading
`Related titles` + `More from this shelf` imply distinct logic. They are one section. The heading is also frequently false, because Tiers 2–3 inject author/publisher matches that are not "from this shelf".

### 7.3 Wrong-shelf leakage via fallbacks
When Tier 1 yields fewer than 6, author and publisher matches fill the gap. A card can be presented as "from this shelf" while being an unrelated title by the same author. The UI gives no indication of which tier a card came from.

### 7.4 No additional-category recommender exists
Nothing suggests books sharing a *secondary* shelf. A D1422 visitor sees only Food & Nutrition; Veterinary Science and Reference — arguably more interesting — never appear.

### 7.5 Legacy `category_id` is a hard dependency
If `books.category_id` were nulled or re-pointed, Tier 1 collapses and the section degrades to an author/publisher list. The primary relevance signal is one denormalised column.

### 7.6 Duplicates
Duplicates *within* the section are prevented reliably (`neq id`, title-key comparison, `seen` set). The "same book in both sections" question is moot — only one list exists.

### 7.7 Silent failure
Tier queries ignore `error`. On a transient Supabase failure the section shows fewer items or vanishes — no log, no signal. `getBookBySlug` was fixed to throw; this function was not.

### 7.8 Performance — acceptable but wasteful
- Up to **4 round trips** per render (1 `categoryMaps` + 3 tiers), each fetching 24 rows to show 6.
- `.ilike("author", …)` is a substring match on a text column.
- `.or(… metadata->>publisher_name.ilike …)` runs against **JSONB metadata** and cannot use a normal index.
- Tiers 2–3 only run when earlier tiers are short, which bounds the cost in practice.
- Reuse comes only from page ISR (300s); there is no per-query cache like `listBooks`.

### 7.9 Layout orphan
6 cards against a 5-column desktop grid leaves one card alone on row two.

### 7.10 No ranking within a tier
No `.order()` — shelf order is whatever PostgREST returns (effectively arbitrary). No preference for in-stock, covered, or same-sub-subject titles, even though `bookDedupeScore` already computes exactly those signals.

---

## 8. Recommendations

Ordered by value per unit of change. **None implemented — investigation only.**

| # | Recommendation | Effort | Impact |
|---|---|---|---|
| 1 | **Query `book_categories` in Tier 1** — `in_("category_id", <all the book's category ids>)` instead of the single legacy column. This is the one change that realises the multi-category work on the storefront. | Low–Med | **High** |
| 2 | **Split the section honestly**: *Related titles* = shares any `book_categories` shelf; *More from this shelf* = strictly the primary `category_id`. Separate limits. | Medium | **High** |
| 3 | **Rename or relabel.** If the section stays merged, drop "More from this shelf" — it is factually wrong whenever a fallback tier contributes. | Trivial | Medium |
| 4 | **Log errors** in `getRelatedBooks`, mirroring the `getBookBySlug` fix, so a failing tier is visible. | Trivial | Medium |
| 5 | **Set `limit` to 5 or 10** to avoid the orphan card. | Trivial | Low |
| 6 | **Add `.order()`** on stock / cover-present / `is_featured` so shelf order is deterministic and useful. | Low | Medium |
| 7 | **Dedupe across both future sections** using the existing `seen` set when #2 lands. | Low | — |

**Caution for #1:** `book_categories` still contains a few cross-parent assignments and **16 books holding both a parent shelf and its own child**. Querying it naively may surface broader or overlapping results than expected — review `docs/book-categories-unresolved-pairs.csv` first.

---

## 9. Confirmation

- ✅ **Read-only.** No frontend or backend code changed; no database record modified; no migration applied.
- ✅ No worker, cover sync or cover-import job started.
- ✅ **No Google Books API quota consumed** — every query was a direct PostgREST `GET`.
- ✅ Nothing deployed, committed or pushed.
- ✅ Temporary replay scripts (`backend/scripts/_rel_*.py`) removed after use.
- Figures come from live production data: **7,337 books · 165 categories · 10,001 relationships · 2,312 multi-category books**.

Consequently the heading **"More from this shelf" is often inaccurate**: whenever Tier 1 comes up short, the list is filled with same-author and same-publisher books that are *not* on that shelf.
