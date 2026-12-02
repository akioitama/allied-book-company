# Phase C — Next.js Error Boundary: Report

**Status:** ✅ Complete and verified. **Not deployed.**

---

## 1. Initial findings and the confirmed error path

The claim "a database failure becomes a 404" was **verified, not assumed**. Two layers were masking failures, and both fed the same `notFound()`.

### Layer 1 — `getBookBySlug` (`src/lib/books/supabase-books.ts`)

```ts
if (error) {
  console.error("getBookBySlug", error.message);
  return null;            // ← any Supabase error became "no such book"
}
```

### Layer 2 — `getBook` (`src/app/shop/[slug]/page.tsx`)

```ts
try { return await getBookBySlug(slug); }
catch (e) { console.error(e); return null; }   // ← even throws became "no such book"
```

### The consuming route

```ts
const book = await getBook(params.slug);
if (!book) notFound();      // ← renders 404
```

So an unreachable database, a timeout, or a missing column all rendered **404 "We couldn't find that book"** — telling a customer their book had been removed when the site was simply broken.

### Proof the two cases are actually distinguishable

Queried the real project with PostgREST's single-object media type:

| Case | Status | Body |
|---|---|---|
| Genuine miss | **406** | `{"code":"PGRST116","details":"The result contains 0 rows"}` |
| Real failure | **400** | `{"code":"42703","message":"column books.no_such_column does not exist"}` |

`maybeSingle()` already converts the 406 into `data: null, error: null` (a clean "missing"). Everything else returns a **non-null `error`** — which is exactly what Layer 1 was discarding.

---

## 2. Next.js version and router type

| | |
|---|---|
| Next.js | **14.2.35** |
| Router | **App Router** (`src/app/**`) |
| Pre-existing boundaries | **none** — no `error.tsx`, `global-error.tsx`, `not-found.tsx`, `loading.tsx` |
| Routes calling `notFound()` | **only** `src/app/shop/[slug]/page.tsx` |
| Category route | **none exists** — `?category=` is a filter handled client-side by `ShopCatalog`, returning empty results (correct, not a 404) |

---

## 3. Files created or modified

| File | Change |
|---|---|
| `frontend/src/lib/books/supabase-books.ts` | **modified** — `getBookBySlug` throws on real errors; `isMissingRowError()` distinguishes `PGRST116` |
| `frontend/src/app/shop/[slug]/page.tsx` | **modified** — `getBook` no longer swallows exceptions |
| `frontend/src/app/shop/error.tsx` | **new** — route error boundary (client component) |
| `frontend/src/app/shop/[slug]/not-found.tsx` | **new** — book-specific 404 |
| `frontend/src/app/not-found.tsx` | **new** — site-wide 404 |
| `frontend/src/lib/books/get-book-by-slug.test.ts` | **new** — 5 tests |
| `frontend/src/app/boundaries.test.ts` | **new** — 6 tests |
| `frontend/tests/register-aliases.mjs` | **new** — registers the resolver hooks |
| `frontend/tests/ts-alias-hooks.mjs` | **new** — resolves `@/…` and `next/link` |
| `frontend/tests/tsx-load-hooks.mjs` | **new** — compiles `.tsx` via the existing TypeScript |
| `frontend/tests/stubs/next-link.mjs` | **new** — plain-anchor stub for `next/link` |

**No dependency was added.** `typescript` and `react-dom` were already installed.

---

## 4. Error-boundary implementation

`app/shop/error.tsx`:

- **`"use client"`** — required by Next.js for `error.tsx`
- Receives the standard `{ error, reset }` props
- **Retry** via `reset()`, which re-renders the route (Next.js re-fetches it)
- **Back to the shop** link, plus a contact link
- **No technical detail is rendered.** `error.message` can contain database text (e.g. *"column books.cover_url does not exist"*) and `error.digest` is a server handle — both are logged to the console only, never printed. A test asserts a secret string and the digest are absent from the markup.
- Styled with the existing tokens (`font-display`, `ink`, `ink-soft`, `oxblood`, `brass`, `parchment`, `label-caps`, `eyebrow`), responsive via the same `mx-auto max-w-2xl px-5 md:px-8` pattern used elsewhere

`global-error.tsx` was **not** added — it only matters when the root layout itself throws, which is outside this phase's scope and would add a second, largely decorative UI.

---

## 5. How genuine 404s are preserved

| Situation | Mechanism | Result |
|---|---|---|
| Slug matches no book | `maybeSingle()` → `data: null, error: null` → `return null` | `notFound()` → **404** + `[slug]/not-found.tsx` |
| Supabase returns `PGRST116` | explicitly treated as missing | **404** (same as above) |
| Unmatched URL entirely | Next.js | **404** + `app/not-found.tsx` |
| Unknown `?category=` | existing filter behaviour | **200** with no results (unchanged) |

---

## 6. How unexpected failures are handled

| Situation | Now |
|---|---|
| Supabase returns an error (400/401/42703/…) | `throw` → boundary → **error page** |
| Network/connection failure | `throw` → boundary → **error page** |
| Unexpected exception during render | boundary → **error page** |


---

## 7. Tests added and results

Run with the project's existing convention (Node's built-in runner, no framework):

```bash
node --experimental-strip-types --import ./tests/register-aliases.mjs --test <file>
```

### `src/lib/books/get-book-by-slug.test.ts` — **5 pass, 0 fail**

| Case | Asserts |
|---|---|
| Genuine missing book | returns `null` (route 404s) |
| `PGRST116` ("no rows") | treated as missing, not as a failure |
| **Supabase error** | **throws**, never returns `null` |
| **Network failure** | throws, never returns `null` |
| Existing book | loads, keeps its categories (`parent = "Science & Technology"`, `leaf = "Food & Nutrition"`) |

The fake client is typed structurally (no `any`) and **narrows `.in()` like the real builder**, so the category assertion is genuine rather than trivially passing.

### `src/app/boundaries.test.ts` — **6 pass, 0 fail**

| Case | Asserts |
|---|---|
| `error.tsx` is a client component | `"use client"` present (Next.js requirement) |
| Retry + escape route | renders *Try again* and *Back to the shop* (`href="/shop"`) |
| **No leakage** | `error.message`, `error.digest` and any stack trace absent from markup |
| Retry wiring | `onClick={() => reset()}` in source + enabled `<button type="button">` rendered |
| 404 ≠ error | the two pages' copy never appear on each other |
| Root not-found | renders for unmatched routes |

### Frontend suite totals

| Suite | Result |
|---|---|
| `book-categories.test.ts` (pre-existing) | ✅ 14 |
| `book-categories.integration.test.ts` (pre-existing) | ✅ 8 |
| `get-book-by-slug.test.ts` (new) | ✅ 5 |
| `boundaries.test.ts` (new) | ✅ 6 |
| **Total** | **33 pass · 0 fail** |

### Runtime verification (local server, port 3112 — since stopped)

```
1. genuine missing book -> 404 + not-found page        ✅ (no error copy present)
2. unmatched route      -> 404 + root not-found        ✅
3. real book (D1422)    -> 200, no boundary shown      ✅
   Food & Nutrition / Veterinary Science / Reference   ✅ all present
   "Science & Technology" has "&"; no "Science And Technology"  ✅
4. /shop listing        -> 200                          ✅
RUNTIME VERDICT: PASS
```

---

## 8. Existing frontend test results

Both pre-existing suites still pass unchanged (14 and 8 checks). They now run through the alias loader, which is an additive test-infrastructure change — **no existing assertion was modified, weakened or removed**.

---

## 9. TypeScript check

```
node ./node_modules/typescript/bin/tsc --noEmit   →  exit 0
```

---

## 10. Production build

```
✓ Compiled successfully
✓ Generating static pages (16/16)
Route (app)
├ ✓ /_not-found        138 B      ← new: 404 boundary now a real route
├ ƒ /shop/[slug]       196 B
└ ƒ /shop              6.12 kB
```

**Build failure found and fixed, not bypassed.** The first `next build` **failed**:

```
./src/lib/books/get-book-by-slug.test.ts
  32:18  Error: Unexpected any  @typescript-eslint/no-explicit-any   (×4)
```

`next build` runs ESLint over the project, and my new test used `any` in its fake client. I replaced those with structural types (`FakeChain`, `Unsubscribe`, `Parameters<typeof getBookBySlug>[1]`) rather than disabling the rule or excluding test files — the build now passes with linting on.

Three other test-authoring errors were also found and corrected during this phase (reported rather than hidden):
1. `next/link` unresolvable outside the bundler → added a minimal anchor stub
2. A `.mjs` stub contained TypeScript syntax → corrected to plain JS
3. Calling components directly executed `useEffect` outside a renderer → switched to `renderToStaticMarkup` / `React.createElement`

---

## 11. Limitations and outstanding issues

| # | Limitation | Severity | Note |
|---|---|---|---|
| 1 | **No DOM-level interaction test** — retry is asserted structurally (source + rendered button), not by a simulated click | Low | Would need jsdom + Testing Library, i.e. new dependencies, which the brief forbids. Next.js supplies `reset()` itself, so the wiring is the only app-owned part |
| 2 | No `global-error.tsx` | Low | Only relevant if the root layout throws |
| 3 | No `loading.tsx` | Low | Out of scope; the shop page already has a `Suspense` fallback |
| 4 | Error boundary cannot catch errors in the root layout | Info | Next.js limitation, not a defect here |
| 5 | ISR cache (`revalidate = 300`) may serve a stale 404 briefly after a book is added | Info | Pre-existing behaviour |
| 6 | `next lint` cannot be disabled per-directory, so future test files must avoid `any` | Low | Now demonstrated working with structural types |
| 7 | `MODULE_TYPELESS_PACKAGE_JSON` warning when running tests | Info | Harmless; adding `"type": "module"` would affect the Next.js app |

---

## 12. Confirmation

- ✅ **No backend Python file modified** — `backend/**` timestamps all predate this phase; `requirements.txt` untouched (`supabase==2.32.0`, `pydantic==2.14.4`, `PyJWT==2.15.1`), venv unchanged
- ✅ **No database migration applied** — migration 013 and 008 remain unapplied; `worker_lease` still absent
- ✅ **No database schema, record or RLS change** — all database access was read-only `GET`
- ✅ **No background worker, watchdog, recovery, cover sync or cover-import job started**
- ✅ **No new dependency** — `package.json` unchanged
- ✅ **No production environment variable changed** — the local `.env.local` was used as-is
- ✅ **Nothing deployed, pushed or committed**
- ✅ Local server on port 3112 stopped; ports **3000, 3111, 3112, 8000 all confirmed closed**
- ✅ Temporary scripts and log files removed

**Phase C complete. Awaiting approval.**

`getBookBySlug` keeps its `null` return type for the missing case, so no caller signature changed.
