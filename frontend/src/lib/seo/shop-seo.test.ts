/**
 * Tests for the `/shop` query-string SEO policy that `middleware.ts` applies.
 *
 *   node --experimental-strip-types --import ./tests/register-aliases.mjs \
 *        --test src/lib/seo/shop-seo.test.ts
 *
 * `/shop` became a prerendered route, so these rules are no longer computed by
 * `generateMetadata` per request. They must produce EXACTLY what the dynamic
 * version produced, otherwise Google would start indexing `?q=` search URLs or
 * see a shifted canonical.
 */

import { test } from "node:test";
import assert from "node:assert/strict";

import { SHOP_NOINDEX_META, shopSearchPolicy } from "@/lib/seo/shop-seo";

test("a bare /shop changes nothing (the prerendered document is reused)", () => {
  assert.equal(shopSearchPolicy(""), null);
});

test("a free-text search is canonicalised and marked noindex", () => {
  const policy = shopSearchPolicy("?q=atomic%20habits");
  assert.ok(policy);
  // URLSearchParams renders a space as "+"; character-for-character identical
  // to the old string for single-word searches such as ?q=orwell.
  assert.equal(policy.canonicalQuery, "q=atomic+habits");
  assert.equal(policy.addNoindexMeta, true);
  assert.equal(policy.appendHtml, SHOP_NOINDEX_META);
  assert.match(policy.appendHtml, /name="robots" content="noindex, follow"/);
});

test("a category shelf keeps one canonical address and stays indexable", () => {
  const policy = shopSearchPolicy("?category=engineering");
  assert.ok(policy);
  assert.equal(policy.canonicalQuery, "category=engineering");
  assert.equal(policy.addNoindexMeta, false);
  assert.equal(policy.appendHtml, "");
});

test("key order does not create a second canonical", () => {
  const a = shopSearchPolicy("?brand=Pearson&category=school");
  const b = shopSearchPolicy("?category=school&brand=Pearson");
  assert.equal(a?.canonicalQuery, b?.canonicalQuery);
  assert.equal(a?.canonicalQuery, "category=school&brand=Pearson");
});

test("author and brand filters are canonicalised too", () => {
  assert.equal(
    shopSearchPolicy("?author=George%20Orwell")?.canonicalQuery,
    "author=George+Orwell"
  );
  assert.equal(
    shopSearchPolicy("?brand=Pearson")?.canonicalQuery,
    "brand=Pearson"
  );
});

test("unknown tracking parameters are dropped from the canonical", () => {
  assert.equal(
    shopSearchPolicy("?utm_source=fb&category=art")?.canonicalQuery,
    "category=art"
  );
});

test("a query with no known key needs no canonical (the page's own is used)", () => {
  assert.equal(shopSearchPolicy("?utm_source=fb")?.canonicalQuery, null);
});

test("blank values are ignored, never canonicalised as empty", () => {
  assert.equal(shopSearchPolicy("?category=&q=")?.canonicalQuery, null);
});

test("free text is detected alongside a filter", () => {
  assert.equal(shopSearchPolicy("?q=orwell&category=art")?.addNoindexMeta, true);
});
