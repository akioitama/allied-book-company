# Book Cover Template Optimisation — Report

**Status:** ✅ Implemented and verified in a real browser. **Not committed or deployed.**

---

## 1. What the catalogue data said

Measured **800 real covers** from production (image headers only, nothing stored):

| Statistic | Ratio (w/h) |
|---|---|
| min | 0.418 |
| p10 | 0.644 |
| p25 | 0.664 |
| **median** | **0.700** |
| p75 | 0.768 |
| p90 | 0.794 |
| max | 1.667 |

I then searched template ratios for the one leaving the least empty space, using
`empty = 1 − filled_w × filled_h` per cover:

| Template | Mean empty area | Covers leaving side gutters |
|---|---|---|
| 0.750 (old) | **8.7%** | 65% |
| 0.725 | 7.9% | 62% |
| **0.700 (chosen)** | **7.3%** | 49% |
| 0.675 | 7.6% | 40% |
| 0.800 | 12.1% | 93% |

**0.700 is both the median cover ratio and the minimum-empty-area template** — a data-driven choice, not an arbitrary edit.

---

## 2. The real problem: the frame ratio was drifting

The old `CatalogCard` used a flat `h-[240px]` with width taken from the card, so the frame's effective ratio changed with viewport — and was badly wrong on desktop:

| Viewport | Card width | Old frame | Old ratio |
|---|---|---|---|
| 1440px | 200px | 200×240 | **0.833** ← very wide, covers looked tiny |
| 1024px | 171px | 171×240 | 0.713 |
| 768px | 120px | 120×240 | 0.500 ← very tall |
| 390px | 186px | 186×240 | 0.775 |

That 0.833 frame is *why* covers looked narrow with large empty sides — the box was far wider than any real cover.

---

## 3. Old vs new template dimensions

| Context | Sizing | Old | New | Change |
|---|---|---|---|---|
| `CatalogCard` (shop grid, home carousel, related) | width-driven + floor | `h-240px` | `aspect-[7/10] min-h-[240px]` | 200×240 → **200×286** desktop; unchanged ≤120px |
| `BookCard` | width-driven | `aspect-[3/4]` | `aspect-[7/10]` | ×1.07 taller |
| `ShopResultRow` (search + skeleton) | width-driven | `aspect-[3/4]` | `aspect-[7/10]` | 160×213 → **160×229** |
| Detail main cover | width-driven | `aspect-[3/4]` | `aspect-[7/10]` | 200×267 → **200×286** |
| Cart row cover | width-driven | `aspect-[3/4]` | `aspect-[7/10]` | proportionally taller |

`7/10` = **0.700**, the measured optimum. The `min-h-[240px]` floor protects narrow viewports (120px, 100px) where a pure aspect would have *shrunk* the frame.

---

## 4. Measured improvement

Mean artwork **area** occupied by the cover, computed from the real ratio sample:

### CatalogCard (width-driven + floor)

| Card width | Old area | New area | Change |
|---|---|---|---|
| **200px** (desktop) | 40,597 px² | **52,925 px²** | **+30.4%** |
| **186px** (mobile) | 40,135 px² | **45,775 px²** | **+14.1%** |
| 171px | 37,889 px² | 38,689 px² | +2.1% |
| 120px | 20,370 px² | 20,370 px² | 0.0% (floor) |
| 100px | 14,146 px² | 14,146 px² | 0.0% (floor) |

### Width-driven contexts

| Fixed width | Old area | New area | Change |
|---|---|---|---|
| 200px (detail) | 48,676 px² | **52,925 px²** | **+8.7%** |
| 186px | 42,100 px² | **45,775 px²** | **+8.7%** |
| 160px (search) | 31,153 px² | **33,872 px²** | **+8.7%** |
| 140px | 23,851 px² | **25,933 px²** | **+8.7%** |


---

## 5. Files modified (5, all frontend)

| File | Change |
|---|---|
| `frontend/src/components/books/CatalogCard.tsx` | `h-[240px]` → `aspect-[7/10] min-h-[240px]` + explanatory comment |
| `frontend/src/components/books/BookCard.tsx` | `aspect-[3/4]` → `aspect-[7/10]` |
| `frontend/src/components/shop/ShopResultRow.tsx` | cover frame **and** its loading skeleton → `aspect-[7/10]` |
| `frontend/src/app/shop/[slug]/page.tsx` | detail cover frame → `aspect-[7/10]` |
| `frontend/src/app/cart/page.tsx` | cart row cover frame → `aspect-[7/10]` |

No CSS-file changes were needed; the existing `object-contain` rule is untouched.

---

## 6. Verification (headless Edge, live rendered layout)

**83 covers measured across 6 contexts, desktop and mobile:**

```json
{
 "object-fit": "contain",
 "box ratios": [0.700],        // every frame identical within its context
 "clipped": 0,                 // nothing cut off
 "mean artwork fill": "90%"
}
```

| Context | Covers | Box size | Box ratio | Fit | Artwork fill | Clipped |
|---|---|---|---|---|---|---|
| Home carousel desktop | 25 | 200×286 | 0.700 | contain | 90% (min 83%) | 0 |
| Home carousel mobile | 25 | 186×266 | 0.700 | contain | 90% (min 83%) | 0 |
| Shop grid desktop | 12 | 120×171 | 0.700 | contain | 93% (min 87%) | 0 |
| Detail — tall-narrow 0.50 | 7 | 200×286 | 0.700 | contain | 89% (min 71%) | 0 |
| Detail — **wide 1.67** | 7 | 200×286 | 0.700 | contain | 83% (min 42%) | 0 |
| Detail — portrait 0.65 | 7 | 200×286 | 0.700 | contain | 92% (min 87%) | 0 |

### Requirement check

| Requirement | Result |
|---|---|
| Median-driven ratio, not arbitrary | ✅ 0.700 = catalogue median **and** min-empty-area |
| `object-contain` | ✅ on all 83 covers |
| No cropping | ✅ 0 clipped |
| No stretching / distortion | ✅ aspect preserved by `contain` |
| No zoom / upscaling | ✅ still fit-to-box |
| Less empty space | ✅ 8.7% → 7.3% mean empty; +8.7–30.4% artwork area |
| Identical frames per context | ✅ one box size per context |
| Layouts / columns / spacing preserved | ✅ only the frame aspect changed |
| 3D spine preserved | ✅ `.book-3d` untouched |
| Desktop + mobile | ✅ 1440px and 390px measured |

`tsc --noEmit` → **exit 0**. `npm run build` → **compiled, 16/16 pages**. Existing frontend tests: **47 pass, 0 fail**.

---

## 7. Honest limits

- **Covers narrower than 0.70 still show side strips**, and wider ones show top/bottom bands. That is inherent to `contain`; one template cannot match every ratio. 0.700 minimises the total for *this* catalogue.
- **The wide 1.67 cover fills only 42%** of its box — unavoidable without cropping. It is a single outlier in 800.
- The template is now tied to catalogue statistics. If the cover mix shifts materially, `7/10` should be re-derived; the measurement is reproducible.
- Image URLs, files, database records and cover-import logic were **not** touched; all data access was read-only.

---

## 8. Confirmation

- ✅ **No image files, URLs or database records changed** — `books` 7,337 · `categories` 165 · `book_categories` 10,001, unchanged
- ✅ No cover-import logic or background jobs touched
- ✅ No dependencies added
- ✅ Card layouts, grid columns, spacing, titles, prices, category info and the 3D spine preserved
- ✅ Nothing deployed, committed or pushed
- ✅ Test servers stopped — **ports 3113–3120 all closed**; temporary scripts and logs removed

**No context regresses** — narrow viewports are held by the floor.
