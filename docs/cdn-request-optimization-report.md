# CDN request investigation and optimisation

**Branch:** `perf/cdn-request-reduction` — `perf(cdn): stop speculative prefetches and cache the shop shell`
**Status:** investigation complete, fixes applied on the branch, verified with a local production build. **No production figures are claimed** — two of the three causes below can only be sized with Vercel Observability (§3).

## 0. The numbers that shape the answer

| Metric | Usage | Allowance | Reading |
|---|---:|---:|---|
| CDN requests | 1.1M | 1M | **the problem** |
| Fast data transfer | 6.45 GB | 100 GB | 1.1M requests × ~6 KB |
| Fast origin transfer | 981 MB | 10 GB | a request loop, not a render budget |
| Function invocations | 137K | 1M | **82% of requests did not render a page** |
| ISR reads | 54K | 1M | cache reads are not the problem |
| Fluid CPU / memory | 1h 6m / 16.1 GB-hr | 4h / 360 GB-hr | compute is fine |
| Visitors | ~30 / day | — | ~900 visits; 1.1M ÷ 900 ≈ **1,250 requests per visit** |

The decisive clue is **invocations vs requests**: if traffic were pages, they would be
close together. Fewer than one request in five produces a render, so ~950K requests were
**assets, optimised images, prefetches, RSC payloads or bots**. That is where I looked.

## 1. Confirmed root causes (proven from code + build output)

### 1.1 Book links prefetched one route each as they scrolled into view — *primary*

Verified in the installed Next.js 14.2.35 source:

- `dist/client/link.js` observes every `<Link>` with `useIntersection({ rootMargin: "200px" })`
  and prefetches as soon as the link is visible (production only);
- the prefetch is an HTTP fetch of that route with `Next-Router-Prefetch: 1`
  (`router-reducer/fetch-server-response.js`).

Every product card points at a distinct route, so:

| Page | Links that auto-prefetched | Extra requests per visit |
|---|---|---:|
| Home | two carousels (20 cards, 2 links each) + hero links | ~22 |
| Book detail | 6 related `CatalogCard`s | ~6 |
| Shop listing | 12 rows × 3 links to one route + breadcrumb | ~13 |
| Header (every page) | `/shop`, `/cart` | 2 |

`CatalogCard`, `BookCard` and `ShopResultRow` had **no** `prefetch={false}` while the cart,
search suggestions and subject menu already did — an inconsistency, not a decision.

### 1.2 `/shop` was a dynamic route (ƒ)

`app/shop/page.tsx` read `searchParams` in `generateMetadata`; in Next.js 14 that opts the
route out of static rendering. The build printed `ƒ /shop` and `/shop` was missing from
`.next/prerender-manifest.json`. Every shop visit and every `/shop` prefetch re-rendered on
the origin, and the prefetch could never be a cached asset. Re-verified: putting
`searchParams` back (directly or via `generateMetadata` props) makes the route `ƒ` again.

### 1.3 Cover images re-requested on navigation, and faults were amplified

- `BookCover` reset its fallback chain in an effect that also ran on mount, re-rendering
  `<Image>` right after hydration;
- `dist/client/image-component.js` keys the `<img>` by `"__nimg-" + src + srcSet + sizes`,
  so any `src` change is a **new element**: the browser re-requests, and a failed source
  costs a second request for the fallback;
- `unoptimized` for Open Library URLs fetched third-party bytes through the CDN with no
  resizing, and the Google→Open Library fallback doubled them when an upstream was slow.

### 1.4 Stable-path assets were revalidated on every visit

`next.config.mjs` sent `public, max-age=0, must-revalidate` for `/*.(png|jpg|svg|woff2|…)`.
`public/` holds `logo.png` (header, footer, hero, empty states), 8 storefront/team photos and
3 payment logos. Every returning visit re-validated all of them — and each 304 is a billable
CDN request.

### 1.5 Crawl surface larger than it needed to be

`robots.txt` did not disallow `/admin` or the trailing-slash `/shop/`, and `sitemap.xml`
stamped **every** URL with `lastModified: new Date()` on each rebuild, telling Google all
~960 book pages changed daily. Both invite crawls of unchanged URLs; each crawl is a request.

## 2. Ruled out as causes (checked, nothing to fix)

- **Polling / refetching:** the only poller is `admin/cover-import/CoverImportDashboard.tsx`
  (`setInterval` while a job is `running`) — admin-only and authenticated.
- **Duplicate API calls:** `client-cache.ts` deduplicates in-flight calls (lists 60 s,
  categories 10 min); the shop load is debounced 250 ms and guarded by a request counter.
- **Automatic refetching:** no React Query/SWR, no bulk `router.refresh()`.
- **Images rendered twice:** one `<Image>` per cover; `deviceSizes`/`imageSizes` already
  trimmed and `minimumCacheTTL` is 31 days.

- **Images rendered twice:** one `<Image>` per cover; `deviceSizes`/`imageSizes` already
  trimmed and `minimumCacheTTL` is 31 days.

## 3. Requires Vercel Observability (I cannot see production traffic)

The code cannot tell us what *actually* dominated 1.1M requests. These screenshots/exports
are needed for the same date range as the usage table:

1. **Requests grouped by Route** — is `/shop/*`, `/_next/image` or `/_next/static/*` on top?
2. **Requests by User-Agent** and **by Bot** (Googlebot / Bingbot / AI crawlers /
   `python-requests`, `curl`, headless Chrome).
3. **Requests by Region** and **by Deployment** (an old preview alias still being crawled is
   a classic six-figure source).
4. **Cache Hit/Miss** split and **Requests by Status** (304 volume shows whether
   revalidation was a driver).
5. **Image optimisation** usage (`/_next/image` count plus unique source URLs).
6. `?q=` search URLs in the crawl logs, to see whether they were crawled before `robots.txt`
   excluded them.

Do not implement bot blocking until #1–#3 have been read: blocking a legitimate crawler is
worse than the invoice.

## 4. Changes implemented

| # | File | Problem | Why this fixes it | Side effects |
|---|---|---|---|---|
| 1 | `components/books/CatalogCard.tsx`, `ShopResultRow.tsx`, `BookCard.tsx` | one prefetch per book card | `prefetch={false}` on all `/shop/<slug>` links; payload fetched on click | product links no longer "instant" (one RSC round trip) |
| 2 | `app/shop/[slug]/page.tsx` | category/author/publisher/breadcrumb links prefetched | `prefetch={false}` on `/shop?…` links (a dynamic variant is not cacheable) | one request moves from prefetch to click |
| 3 | `components/layout/Header.tsx`, `Footer.tsx`, `app/page.tsx`, `app/about`, `app/contact`, `app/checkout/success` | shared-chrome `/shop` and `/cart` prefetched on every page | prefetch limited to prerendered `/about` and `/contact` | `/about`, `/contact` stay instant |
| 4 | `app/shop/page.tsx` | dynamic route (`ƒ`) | `searchParams` removed, `revalidate = 300` → prerendered (`○`) | filter state still read from the URL on the client |
| 5 | `middleware.ts` + `lib/seo/shop-seo.ts` (new) | #4 would lose the per-shelf canonical and `noindex` on `?q=` | middleware adds an absolute `Link: rel=canonical` per shelf and appends `<meta name="robots" content="noindex, follow">` for `?q=` — the previous policy | **second-largest risk**, see §8 |
| 6 | `components/books/BookCover.tsx` | chain reset on mount; `<img>` remounted because Next keys it by `src` | reset only when the displayed book changes; the image is keyed by the active source so a failed source gets a fresh element (one request per source) | none observable |
| 7 | `next.config.mjs` | `max-age=0, must-revalidate` on `public/` | `max-age=86400, stale-while-revalidate=604800` | a replaced logo/photo can take up to a day to appear |
| 8 | `app/robots.ts` | `/admin`, `/shop/` crawlable | disallowed (exact-path analysis; the legacy pattern would have blocked every book page) | `/admin` no longer crawled (already `noindex`) |
| 9 | `app/sitemap.ts` | `lastModified: now` for every URL | stable `created_at` / publish-year stamps | crawlers no longer see "everything changed daily" |

New tests: `lib/seo/shop-seo.test.ts` (8) and `lib/cdn-request-budget.test.ts` (8), wired
into `npm test`.

## 5. Git diff summary

```
20 files changed, 513 insertions(+), 56 deletions(-)
 next.config.mjs                       | 13 +-   public/ cache TTL
 package.json                          |  2 +-   test paths
 app/about, contact, checkout/success  |  3 +-   prefetch on /shop CTAs
 app/page.tsx                          |  8 +-   hero CTA prefetch
 app/robots.ts                         | 16 +-   /admin, /shop/
 shop/[slug]/page.tsx                  | 25 +-   breadcrumb/category/author/brand prefetch
 shop/page.tsx                         | 46 +-   static shell (revalidate 300)
 sitemap.ts                            | 34 +-   stable lastModified
 components/books/*.tsx                | 50 +-   prefetch={false}, BookCover reset/source key
 components/layout/Header,Footer.tsx   | 15 +-   prefetch only prerendered routes
 lib/cdn-request-budget.test.ts (new)  | 156 ++
 lib/seo/shop-seo{,.test}.ts (new)     | 138 ++
 middleware.ts (new)                   |  63 ++
```

## 6. Build and test results

| Check | Result |
|---|---|
| `npm test` | **60 pass, 0 fail** (44 before + 16 new) |
| `npx tsc --noEmit` | clean |
| `npm run lint` | no warnings or errors |
| `npm run build` | success; `/shop` changed `ƒ` → `○`, Middleware 26.7 kB |

Verified locally against `next start` (production build):

| Request | Cache-Control | Link header |
|---|---|---|
| `/shop` | `s-maxage=300, stale-while-revalidate` | — (page's own canonical) |
| `/shop?category=art` | `s-maxage=300, …` | `<http://…/shop?category=art>; rel="canonical"` |
| `/shop?q=orwell` | `s-maxage=300, …` | canonical + `noindex` meta appended |
| `/shop?utm_source=x&category=art` | `s-maxage=300, …` | canonical drops the tracking key |
| `/logo.png`, `/storefront-main.jpg` | `public, max-age=86400, stale-while-revalidate=604800` | — |
| `/shop/<missing-slug>` | 404 (book route untouched) | — |
| `/robots.txt` | disallows `/admin`, `/admin/`, `/shop/` | — |

A Node-only test cannot observe browser-initiated prefetches (no DOM runner, and adding
jsdom would add a dependency), so the prefetch fixes are guarded by **source-contract
tests**: product/category links must carry `prefetch={false}`, shared chrome may only
prefetch `/about` and `/contact`, and `app/shop/page.tsx` must not read `searchParams`.

## 7. Expected impact on CDN requests

Nothing here is measured in production; these are bounds derived from the code and the
usage table.

| Fix | Mechanism | Confidence |
|---|---|---|
| Prefetch reduction (#1–3) | removes ~30–40 requests per visit *if* humans, not bots, drive the volume | high for the mechanism; unknown share of 1.1M |
| `/shop` prerendered (#4) | `/shop` and every `?category=` variant stops re-rendering per request | high |
| `public/` TTL (#7) | logo + 8 photos no longer revalidated per visit | high |
| Cover re-render (#6) | one image request per cover instead of mount→reset→refetch | medium (hydration path only) |
| robots/sitemap (#8–9) | fewer wasted crawls of `/admin` and unchanged book pages | medium, depends on crawl volume |

If bot traffic dominates, none of these will move the number much — that is exactly what §3
will show.

## 8. Remaining risks

1. **`?q=` noindex now relies on an in-body `<meta>` appended by middleware.** Google and
   Bing honour in-body robots meta (Next.js itself uses this for streamed 404s), but it is
   not identical to a head-level tag. Note that the *previous* implementation only ever
   **added** the tag on client-side navigation (the static `/shop` head is `index, follow`
   and Next does not remove stale meta on client navigation), so the old behaviour was
   already inconsistent. If Search Console shows `?q=` pages indexed, rewrite `?q=` to a
   `noindex` route in middleware.
2. **Removed prefetches slow a click by one RSC round trip** (~50–200 ms), never a full
   page load.
3. **`public/` assets are cached for a day.** Replacing `logo.png` still needs a filename
   change or a cache-busting query for instant propagation.
4. **New middleware** runs on `/shop` and `/shop/*` (an exact pathname check keeps book
   pages untouched but still incurs a middleware pass). It adds no network requests.
5. **The `/shop` canonical now comes from a header** for parameterized URLs; the
   prerendered HTML keeps `<link rel=canonical href="/shop">` for the plain URL.

## 9. Preview deployment

```bash
git push -u origin perf/cdn-request-reduction
# Vercel creates a Preview deployment for the branch — do not promote it.
```

In the preview, with DevTools → Network (Fetch/XHR) on the homepage, `/shop`,
`/shop?category=…` and a book page, check:

- no `?_rsc=` requests until a link is clicked;
- `curl -I https://<preview>/shop` shows `x-vercel-cache: HIT` after the first view;
- covers load and the placeholder never appears; add to cart → `/cart` → `/checkout` works.

## 10. Production monitoring (after promotion)

1. **Observability → Requests**, same range as before: total, then by route and user agent.
   The prefetch fix shows up as a drop in `?_rsc=` requests; the `/shop` fix as a drop in
   `/shop` origin renders (`x-vercel-cache: MISS` share).
2. **Google Search Console → Pages:** `?q=` URLs stay excluded; `/shop/*` coverage holds.
3. `GET /api/orders` (existing diagnostic) to confirm order configuration is untouched.
4. If bot traffic still dominates, revisit §3 — and never gate on `User-Agent` alone.

## 11. Rollback

The change is one commit on a branch:

```bash
git revert --no-edit <commit>
```

Per-fix rollback if only one causes trouble:

- **Middleware / SEO:** delete `src/middleware.ts` and restore `generateMetadata` in
  `app/shop/page.tsx` (that makes `/shop` dynamic again, `ƒ`).
- **Images:** revert `components/books/BookCover.tsx`.
- **Cache headers:** restore `max-age=0, must-revalidate` in `next.config.mjs`.
- **Prefetch:** remove the added `prefetch={false}` props; no data changes.

