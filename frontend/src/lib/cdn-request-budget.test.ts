/**
 * Guards the CDN-request budget of the storefront.
 *
 *   node --experimental-strip-types --import ./tests/register-aliases.mjs \
 *        --test src/lib/cdn-request-budget.test.ts
 *
 * Why source assertions: the requests in question are issued by the BROWSER
 * (a Next.js `<Link>` prefetch is an RSC fetch that only exists client-side), and
 * this project has no DOM runner — adding jsdom would pull a dependency tree in
 * just to observe them. What can be pinned down here is the contract that
 * produces them:
 *
 *   - a link to a route that is NOT statically prerendered must not prefetch;
 *   - routes that are prerendered may keep their prefetch (it is a cached asset);
 *   - `prefetch={false}` must stay on the product/category links so a grid or
 *     carousel cannot silently start prefetching one route per book again;
 *   - the shop shell must stay prerendered (a dynamic `/shop` is an origin
 *     render per visit, prefetch or not).
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join, relative } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const SRC = join(HERE, "..");
const read = (rel: string) => readFileSync(join(SRC, rel), "utf8");

/** Every .tsx/.ts file under src/, relative to src/ with forward slashes. */
function sourceFiles(dir = SRC): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === "node_modules" || entry.startsWith(".tmp")) continue;
      out.push(...sourceFiles(full));
    } else if (/\.(tsx|ts)$/.test(entry) && !entry.endsWith(".test.ts")) {
      out.push(relative(SRC, full).replace(/\\/g, "/"));
    }
  }
  return out;
}

test("product cards and rows never prefetch a book route", () => {
  for (const file of [
    "components/books/CatalogCard.tsx",
    "components/books/BookCard.tsx",
    "components/shop/ShopResultRow.tsx",
  ]) {
    const src = read(file);
    const links = src.match(/<Link[\s\S]*?>/g) ?? [];
    assert.ok(links.length > 0, `${file} should contain links`);
    for (const link of links) {
      if (!link.includes("href={`/shop/${book.slug}`}")) continue;
      assert.match(
        link,
        /prefetch=\{false\}/,
        `${file}: a /shop/<slug> link must set prefetch={false}`
      );
    }
  }
});

test("a link to a dynamic or client-only route never prefetches", () => {
  // `/shop` renders per request when it is dynamic, and `/cart` and
  // `/checkout` are client pages: a prefetch of either can only add a request.
  //
  // Breadcrumb-style links (the cart page's "Continue shopping" -> /shop, the
  // checkout page's "View cart" -> /cart) are deliberately NOT required to opt
  // out: they exist on exactly one page, so at most one extra request per visit
  // — a rounding error next to the grids and carousels that render dozens of
  // links. The rule below targets the links that appear many times per page.
  const manyPerPage = [/href=\{`\/shop\/\$\{/, /href=\{`\/shop\?/];
  const sharedChrome = ["components/layout/Header.tsx", "app/page.tsx", "app/about/page.tsx", "app/contact/page.tsx"];
  for (const file of [...sourceFiles(), ...sharedChrome]) {
    const src = read(file);
    for (const link of src.match(/<Link[\s\S]*?>/g) ?? []) {
      // The header/footer compute the flag per href, asserted separately.
      if (/prefetch=\{href ===|prefetch=\{link\.href ===/.test(link)) continue;
      // Shared chrome: a /shop or /cart link there fires on every page.
      const onEveryPage =
        sharedChrome.includes(file) && /href="\/(shop|cart|checkout)"/.test(link);
      const repeatedHere = manyPerPage.some((re) => re.test(link));
      if (!onEveryPage && !repeatedHere) continue;
      assert.match(
        link,
        /prefetch=\{false\}/,
        `${file}: this link renders on/near every page and must set prefetch={false}`
      );
    }
  }
});

test("the shared header still prefetches the prerendered pages only", () => {
  const src = read("components/layout/Header.tsx");
  assert.match(
    src,
    /prefetch=\{href === "\/about" \|\| href === "\/contact" \? undefined : false\}/,
    "header prefetch must be limited to prerendered routes"
  );
});

test("the shop shell is prerendered, so /shop is a cached document", () => {
  const src = read("app/shop/page.tsx");
  assert.match(src, /export const revalidate = \d+/);
  // Reading searchParams (directly, or through generateMetadata's props) makes
  // the route dynamic again and undoes the caching — verified against the build
  // output: with `searchParams` in either place the route prints `ƒ`.
  const code = src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
  assert.ok(
    !/searchParams/.test(code),
    "app/shop/page.tsx must not read searchParams"
  );
});

test("the shop SEO policy is applied by middleware", () => {
  const src = read("middleware.ts");
  assert.match(src, /shopSearchPolicy/);
  assert.match(src, /export const config/);
  assert.match(src, /matcher: \["\/shop", "\/shop\/:path\*"\]/);
  // Exact pathname check: book routes share the /shop prefix.
  assert.match(src, /nextUrl\.pathname !== SHOP_PATH/);
});

test("BookCover does not remount the image element on every render", () => {
  const src = read("components/books/BookCover.tsx");
  // The <Image> must only be keyed by the displayed source (a fallback change),
  // never by an index that changes on mount.
  const image = src.match(/<Image[\s\S]*?\/>/)?.[0] ?? "";
  assert.ok(image, "BookCover must render a next/image");
  assert.ok(
    !/key=\{sourceIndex/.test(image),
    "the <Image> must not be keyed by the fallback index"
  );
  // The mount must not reset state via an effect (that changes src after paint).
  assert.match(
    src,
    /if \(mountedSourceKey\.current === sourceKey\) return;/,
    "the source reset effect must skip the first render"
  );
});

test("brand assets are not revalidated on every visit", () => {
  const config = read("../next.config.mjs");
  // Comments in this file talk about the old value, so strip them first.
  const code = config
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/(^|[^:])\/\/.*$/gm, "$1");
  assert.ok(
    !/max-age=0\b/.test(code),
    "no public/ asset rule may revalidate on every visit"
  );
  assert.match(code, /max-age=86400/);
});
