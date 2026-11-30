# Invisible Cover Template — Report

**Status:** ✅ Implemented and verified. **Not committed or deployed.**

---

## 1. What was actually visible

Three surfaces made the template visible:

| Source | Rule | Effect |
|---|---|---|
| `.book-cover` background | `background-color: #eef2f7` | grey panel behind every cover |
| `.book-cover` border | `@apply border border-brass` | blue frame around every cover |
| `.book-3d` box-shadow | `-7px 9px 18px …`, `3px 1px 0 -1px #e2e8f0`, `4px 2px 0 -2px #cbd5e1` | drop shadow **plus two page-edge slivers outside the box** — read as a frame |

The card border (`.map-panel`) and `BookCard`'s `hover:border` are **card** styling, not cover styling, and were left alone per the brief.

---

## 2. Changes made — one file

**`frontend/src/app/globals.css`** — no component changes were needed; the old `bg-[#EFF6FF]` utility had already been removed from `BookCover.tsx` in an earlier task.

### `.book-cover` — frame appearance removed

```diff
- .book-cover {
-   @apply border border-brass;
-   background-color: #eef2f7;
- }
+ .book-cover {
+   border: 0;
+   background: transparent;
+   outline: none;
+   box-shadow: none;
+ }
```

`outline: none` is included so no browser focus ring can appear on the frame either.

### `.book-3d` — outer frame shadows removed, spine kept

```diff
  .book-3d {
    position: relative;
    isolation: isolate;
-   box-shadow:
-     -7px 9px 18px rgba(15, 23, 42, 0.26),
-     -2px 2px 5px rgba(15, 23, 42, 0.18),
-     3px 1px 0 -1px #e2e8f0,
-     4px 2px 0 -2px #cbd5e1;
  }
```

The **spine sheen and crease are untouched**: `.book-3d::before` (gradient along the binding edge) and `.book-3d::after` (2px crease) both live *inside* the image box, so they read as artwork rather than as a border. Only the shadows that projected **outside** the box were dropped — those were the visible frame.

---

## 3. Nothing else changed

| Requirement | Status |
|---|---|
| `7:10` aspect ratio kept | ✅ still `aspect-[7/10]` everywhere, measured ratio **0.700** |
| Container dimensions preserved | ✅ 200×286 desktop · 186×266 mobile · 120×171 grid |
| Responsive sizing preserved | ✅ identical at 1440px and 390px |
| `object-contain` + positioning | ✅ unchanged, `contain` on all 83 covers |
| No crop / zoom / stretch / distort | ✅ nothing cut, no scaling change |
| Cover images untouched | ✅ no URLs, files or records modified |
| 3D spine preserved | ✅ inside-box sheen + crease retained |
| Card layouts, columns, spacing, titles, prices | ✅ untouched |
| No new dependencies | ✅ |

The **placeholder** for books with no cover keeps its gradient on purpose — it only renders when there is no image, and without it those books would show nothing. It cannot affect real covers.

---

## 4. Verification (headless Edge, computed styles)

**83 covers across 7 contexts**, desktop and mobile:

| Context | Covers | Size | Ratio | background | border | box-shadow | outline | fit |
|---|---|---|---|---|---|---|---|---|
| Home desktop | 25 | 200×286 | 0.700 | `rgba(0,0,0,0)` | `0px` | `none` | `none` | contain |
| Home mobile | 25 | 186×266 | 0.700 | `rgba(0,0,0,0)` | `0px` | `none` | `none` | contain |
| Shop grid | 12 | 120×171 | 0.700 | `rgba(0,0,0,0)` | `0px` | `none` | `none` | contain |
| Detail — narrow 0.50 | 7 | 200×286 | 0.700 | `rgba(0,0,0,0)` | `0px` | `none` | `none` | contain |
| Detail — **wide 1.67** | 7 | 200×286 | 0.700 | `rgba(0,0,0,0)` | `0px` | `none` | `none` | contain |
| Detail — standard 0.65 | 7 | 200×286 | 0.700 | `rgba(0,0,0,0)` | `0px` | `none` | `none` | contain |
| Cart | 0 | — | — | *(cart was empty)* | | | | |

**VERDICT: PASS — frame fully invisible.**

### Markup check

Every rendered `book-cover` element's class list:

```
book-cover relative h-full w-full overflow-hidden book-3d book-3d-hover h-full w-full
```

Classes still carrying `bg-` / `border` / `shadow` / `ring-`: **0**.

### Build & tests

| Check | Result |
|---|---|
| `tsc --noEmit` | ✅ exit 0 |
| `npm run build` | ✅ compiled, 16/16 pages |
| Existing frontend tests | ✅ 47 pass, 0 fail |

---

## 5. Note

The cart context rendered **no covers** because the cart was empty in that session — not a rendering failure. Its cover frame uses the same `.book-cover` class, so the transparent treatment applies there automatically.

Because the frame no longer paints a background, the space around a non-7:10 cover now shows the **card/page colour behind it**. That is the requested behaviour ("make unused space fully transparent"), but it does mean covers on a light card and covers on a dark card will have different-looking margins. Nothing is drawn by the template in either case.

---

## 6. Confirmation

- ✅ **No image files, URLs or database records changed** — `books` 7,337 · `categories` 165 · `book_categories` 10,001, unchanged; all access read-only
- ✅ No cover-import logic or background jobs touched
- ✅ No dependencies added
- ✅ Only `frontend/src/app/globals.css` modified
- ✅ Nothing deployed, committed or pushed
- ✅ Test server stopped — **ports 3113–3121 all closed**; temporary scripts and logs removed
