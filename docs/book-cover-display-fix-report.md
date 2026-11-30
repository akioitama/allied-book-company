# Book Cover Display Fix — Report

**Status:** ✅ Implemented and verified in a real browser. **Not committed or deployed.**

---

## 1. Root cause

One CSS rule cropped every cover:

```css
.book-cover__img { @apply object-cover; }
```

`object-cover` scales an image to **fill** its box and clips the overflow. Any cover that wasn't exactly 3:4 lost its edges — worst for landscape covers, which were cropped hardest.

Production really does contain such covers. Measured from live image headers:

| Class | Real example | Natural size | Ratio |
|---|---|---|---|
| Portrait | `doctor-faustus-i6097` | 800×1228 | 0.65 |
| **Wide** | `stevens-lowe-s-human-histology-…-j4698` | 500×300 | **1.67** |
| **Tall-narrow** | `clinical-methods-interpretation-in-medicine-e5508` | 249×500 | **0.50** |

A 1.67 landscape cover forced into a 3:4 box lost roughly **half its width**.

---

## 2. Components inspected

| Component | Where it renders | Container |
|---|---|---|
| `components/books/BookCover.tsx` | the shared cover primitive | `h-full w-full` inside a parent |
| `components/books/CatalogCard.tsx` | shop grid, **Related titles**, homepage carousel | `h-[240px]`, width from `.book-card` |
| `components/books/BookCard.tsx` | catalogue cards | `aspect-[3/4]` |
| `components/shop/ShopResultRow.tsx` | search results | `aspect-[3/4]` in a fixed-width column |
| `app/shop/[slug]/page.tsx` | book detail main cover | `aspect-[3/4]` in `w-[180px]/200px` |

**Not affected** (checked, left alone): `about/page.tsx` (`object-cover` on decorative photos, not book covers), `CoverImportDashboard` (already `object-contain`), payment screenshots (already `object-contain`).

**Every book cover funnels through `BookCover`**, so one rule fixes all five contexts.

---

## 3. Files modified

| File | Change |
|---|---|
| `frontend/src/app/globals.css` | `.book-cover__img`: `object-cover` → **`object-contain`** + `object-position: center`, with a comment explaining why |

**One rule, one file.** No component, container, grid, card width, title, price, or image source changed.

---

## 4. Before / after rendering

| | Before | After |
|---|---|---|
| Fit | `object-cover` — fill and **crop** | `object-contain` — whole image, **never cropped** |
| Position | default (centre, but clipped) | `center` — explicit, both axes |
| Aspect | edges cut off | original aspect preserved |
| Wide cover (1.67) | ~½ the width cut off | fully visible, letterboxed |
| Tall cover (0.50) | top/bottom cut off | fully visible, pillarboxed |
| Container size | set by parent | **unchanged** — set by parent |
| Background | `#EFF6FF` | unchanged — now serves as letterbox space |

The container already carried `bg-[#EFF6FF]`, so the empty space around a non-3:4 cover reads as part of the design rather than a gap.

---

## 5. Sizing approach

**Identical dimensions come from the container, never the image:**

- `BookCover` renders `next/image` with `fill`, so the image is absolutely positioned inside its parent and **cannot** influence the parent's size.
- Each context sizes that parent explicitly:
  - grid / recommendation cards → `h-[240px]` (height fixed; width from `.book-card`)
  - detail main cover → `aspect-[3/4]` inside a fixed-width column
- With `object-contain`, a narrow cover leaves side padding and a wide cover leaves top/bottom padding — **the box itself never shrinks or grows**.


---

## 6. Test results (real browser, computed layout)

Verified in **headless Edge via the DevTools protocol** — actual `getBoundingClientRect()` and `getComputedStyle()`, not markup inspection. No browser-automation dependency was added (a ~60-line WebSocket client was used).

| Context | Covers | `object-fit` | Container sizes | Identical? |
|---|---|---|---|---|
| Shop grid — desktop 1440px | 12 | **contain** | `120×160` | ✅ YES |
| Shop grid — mobile 390px | 12 | **contain** | `100×133` | ✅ YES |
| Detail — **tall-narrow 0.50** desktop | 7 | **contain** | main `200×267`, cards `200×240` | ✅ both |
| Detail — tall-narrow 0.50 **mobile** | 7 | **contain** | main `180×240`, cards `186×240` | ✅ both |
| Detail — **wide 1.67** desktop | 7 | **contain** | main `200×267`, cards `200×240` | ✅ both |
| Detail — wide 1.67 **mobile** | 7 | **contain** | main `180×240`, cards `186×240` | ✅ both |
| Detail — **portrait 0.65** desktop | 7 | **contain** | main `200×267`, cards `200×240` | ✅ both |

**37 of 37 rendered covers use `object-contain`.**

### Requirement-by-requirement

| Requirement | Evidence |
|---|---|
| 1. Standard portrait | `doctor-faustus-i6097` (0.65) → 200×267, contain ✅ |
| 2. Wider-than-normal | `stevens-lowe…-j4698` (1.67) → **same** 200×267, contain ✅ |
| 3. Tall and narrow | `clinical-methods…-e5508` (0.50) → **same** 200×267, contain ✅ |
| 4. Different ratio in Related Titles | recommendation cards held `200×240` across all three pages ✅ |
| 5. Main detail cover | `200×267` desktop / `180×240` mobile, consistent ✅ |
| No crop | `contain` guarantees the whole image is rendered ✅ |
| No distortion | aspect ratio preserved by `contain` ✅ |
| Identical containers | uniform per context, at both breakpoints ✅ |
| Mobile + desktop correct | measured at 390px and 1440px ✅ |

The built stylesheet confirms it shipped:

```css
.book-cover__img{object-fit:contain;object-position:center}
```

`tsc --noEmit` → **exit 0**. `npm run build` → **compiled successfully, 16/16 pages**.

---

## 7. Observations worth knowing

- **Two "failures" during testing were my own test errors, not code defects.** (a) I first measured the detail page and its recommendation cards *together* and saw 200×240 vs 200×267 — those are different contexts, and each is internally uniform. (b) The wide-cover test URL was missing its `-j4698` suffix, so it hit a 404 page. Both corrected; the numbers above come from the corrected run.
- **Detail main cover at mobile is 180×240, desktop 200×267** — both are exactly 3:4. This is pre-existing, correct responsive behaviour, not an inconsistency.
- **The 3D treatment still applies.** The spine sheen and crease (`.book-3d::before/::after`) overlay the image box, so contain-fitted covers now show that effect across the full letterboxed area. Cosmetically fine, but slightly wider than a tightly-cropped cover — worth one visual check on a wide cover before release.

---

## 8. Confirmation

- ✅ **No image files, cover URLs, or database records changed** — all access was read-only: `books` 7,337 · `categories` 165 · `book_categories` 10,001, unchanged
- ✅ No backend code modified
- ✅ No dependency added (`package.json` untouched)
- ✅ Card widths, grid columns, titles, prices and category info untouched
- ✅ No cover-import job, worker or background process started
- ✅ Nothing deployed, committed or pushed
- ✅ Local server stopped; **port 3114 closed**; temporary scripts and logs removed

**Awaiting approval.**

That is why a 1.67 landscape cover and a 0.50 tall-narrow cover occupy exactly the same 200×267 box on the detail page.
