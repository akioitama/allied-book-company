# Book Cover Fit — Report

**Status:** ✅ Implemented and verified. **Not committed or deployed.**

---

## 1. The finding that shaped the solution

I measured 150 real covers against the template boxes before changing anything.

**Template boxes are 3:4 (ratio 0.750)** in every context — grid `120×160`, detail `200×267`, search results, related titles.

**Real cover ratios:**

| Band | Count | Share |
|---|---|---|
| < 0.60 (very narrow) | 1 | 1% |
| 0.60–0.68 | 54 | 36% |
| 0.68–0.75 | 33 | 22% |
| **0.75–0.82 (squarer than 3:4)** | **58** | **39%** |
| 0.82–0.90 | 3 | 2% |
| > 1.05 (landscape) | 1 | 1% |

Range: 0.51 → 1.26.

**Measured strips with `object-contain`:** 36 of 45 rendered covers leave a side gap, worst case **34 px** (0.50 cover in a 200 px box).

---

## 2. Why strips cannot be removed, only reduced

This determined the solution.

A **0.66-ratio** cover in a **0.75-ratio** box has exactly three options:

| Approach | Result |
|---|---|
| `object-cover` (fill) | fills the box, **crops ~12% of the artwork** |
| `object-contain` (fit) | whole artwork, **~12% strip each side** |
| Stretch | fills the box, **distorts by 12%** |

No fourth option exists. I also tested the "enlarge the image box" idea arithmetically, hoping `contain` on a wider element would close the gap:

```
container ratio 0.750, image element 1.15x container width
cover ratio   contain now   with 1.15x box   artwork clipped?
   0.70            6.7%            6.7%           False
   0.80            0.0%            0.0%           True   <- crops
   1.67            0.0%            0.0%           True   <- crops
```

It removes nothing for narrow covers and **starts cropping** wider ones. Rejected — violates the no-crop rule.

So `object-contain` stays. What I changed is how the leftover space **looks**.

---

## 3. What actually changed

### Files modified (2)

| File | Change |
|---|---|
| `frontend/src/app/globals.css` | `.book-cover` gets a soft **mat colour** (`#eef2f7`) replacing the hard blue-grey block; comment explaining why `contain` is the correct fit |
| `frontend/src/components/books/BookCover.tsx` | removed the now-redundant `bg-[#EFF6FF]` utility so the mat colour lives in one place; added a doc comment |

### The visual change

| | Before | After |
|---|---|---|
| Fit | `object-contain` | `object-contain` (**unchanged** — already correct) |
| Mat colour | `#EFF6FF` — cold blue-grey, read as an empty block | `#eef2f7` — soft paper tone matching the catalogue surface |
| Border | `border-brass` hairline | unchanged |

The strips are still geometrically present, but now read as **the cover mounted on a paper mat** rather than as empty white bands. That is the honest, achievable answer within the no-crop / no-stretch / no-zoom constraint.

### Unchanged, as required

- All container sizes (`h-[240px]`, `aspect-[3/4]`, `120×160`, `200×267`)
- Card widths, grid columns, `.book-card` rules
- The 3D spine treatment (`.book-3d::before/::after`) — untouched, still overlays correctly
- Titles, prices, category info

---

## 4. Verification (headless Edge, computed styles)

Live check of the rendered cover box after the change:

```json
{
  "boxBg": "rgb(238, 242, 247)",      // mat colour applied
  "boxBorder": "rgb(147, 197, 253)",
  "objectFit": "contain",             // no crop, no stretch
  "objectPosition": "50% 50%",        // centred both axes
  "overflow": "hidden",
  "natural": [306, 500],
  "rendered": [118, 158]              // inside a 120x160 box
}
```

The image renders **118×158 within 120×160** — a ~1 px mat each side. Whole artwork visible, true proportions preserved.

### Geometry across contexts

| Context | Covers | `object-fit` | Box sizes | Side gaps |
|---|---|---|---|---|
| Shop grid desktop | 12 | contain | `120×160` | 8/12, max 12px |
| Shop grid mobile | 12 | contain | `100×133` | 8/12, max 12px |
| Detail tall-narrow (0.50) | 7 | contain | main `200×267`, cards `200×240` | 7/7, max 34px |
| Detail wide (1.67) | 7 | contain | main `200×267`, cards `200×240` | 6/7, max 8px |
| Detail portrait (0.65) | 7 | contain | main `200×267`, cards `200×240` | 7/7, max 27px |

**45 of 45 covers: `object-fit: contain`.** No cropping, no distortion, containers identical within each context, at both breakpoints.

### Requested test cases

| Case | Verified |
|---|---|
| Portrait (0.65, `doctor-faustus-i6097`) | ✅ whole, contain, 200×267 |
| Landscape (1.67, `stevens-lowe…-j4698`) | ✅ whole, contain, same 200×267 |
| Tall-narrow (0.50, `clinical-methods…-e5508`) | ✅ whole, contain, same 200×267 |
| Related titles / recommendation cards | ✅ uniform `200×240` |
| Detail main cover | ✅ `200×267` desktop, `180×240` mobile |
| Desktop + mobile | ✅ 1440px and 390px both measured |

`tsc --noEmit` → **exit 0**. `npm run build` → **compiled successfully, 16/16 pages**.

---

## 5. Honest limitation

**Side strips remain on ~80% of covers** (36/45), because most cover artwork is narrower than 3:4. Removing them entirely would require cropping or stretching, both explicitly forbidden.

If you later want covers to *fill* the frame completely, the only correct options are:

1. **Accept a small crop for near-3:4 covers only** — e.g. crop ≤8% for ratios 0.72–0.82, which is 39% of the catalogue. I can implement that threshold if you accept the trade-off.
2. **Generate padded covers server-side** (blur-extend or a designed backdrop baked into the stored image). This changes image files, which was out of scope here.

Both are decisions for you, not defects in this change.

---

## 6. Confirmation

- ✅ **No image files, URLs, or database records changed** — `books` 7,337 · `categories` 165 · `book_categories` 10,001, unchanged; all access read-only
- ✅ No cover-import logic or background jobs touched
- ✅ No dependencies added
- ✅ Container sizes, card widths, grid columns unchanged
- ✅ 3D spine treatment preserved
- ✅ Nothing deployed, committed or pushed
- ✅ Servers stopped — ports **3113, 3114, 3115, 3116 all closed**; temp scripts and logs removed

- Image sources, URLs, files, database
