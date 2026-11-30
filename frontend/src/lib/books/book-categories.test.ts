/**
 * Unit tests for the book-detail category list.
 *
 *   node --experimental-strip-types --test src/lib/books/book-categories.test.ts
 *
 * Uses node:test (built into Node) so no test framework is added. Covers the
 * single/multiple/none/D1422 cases plus the two display defects this module
 * exists to prevent: wrong parent labels and redundant parent+child rows.
 */

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  buildCategories,
  legacyFallbackCategories,
  parentSlugOf,
  splitLabel,
  type CategoryInput,
} from "./book-categories.ts";

// The real production taxonomy rows involved in these cases.
const FOOD: CategoryInput = {
  id: "c-food",
  name: "Science & Technology · Food & Nutrition",
  slug: "science-and-technology--food-and-nutrition",
};
const VET: CategoryInput = {
  id: "c-vet",
  name: "Science & Technology · Veterinary Science",
  slug: "science-and-technology--veterinary-science",
};
const REF: CategoryInput = {
  id: "c-ref",
  name: "Social Sciences · Reference",
  slug: "social-sciences--reference",
};
const ROOT_ST: CategoryInput = {
  id: "c-st",
  name: "Science & Technology",
  slug: "science-and-technology",
};
const ROOT_ENG: CategoryInput = { id: "c-eng", name: "Engineering", slug: "engineering" };
const ENG_BROADCAST: CategoryInput = {
  id: "c-broad",
  name: "Engineering · Broadcasting",
  slug: "engineering--broadcasting",
};
const BUS: CategoryInput = {
  id: "c-bus",
  name: "Business & Management Sciences",
  slug: "business-and-management-sciences",
};
const BUS_STUDIES: CategoryInput = {
  id: "c-bus-studies",
  name: "Business & Management Sciences · Business Studies",
  slug: "business-and-management-sciences--business-studies",
};

const TAXONOMY: CategoryInput[] = [FOOD, VET, REF, ROOT_ST, ROOT_ENG, ENG_BROADCAST, BUS, BUS_STUDIES];

test("A. single category renders exactly one", () => {
  const out = buildCategories([FOOD], BY_SLUG);
  assert.equal(out.length, 1);
  assert.equal(out[0].name, "Science & Technology · Food & Nutrition");
  assert.equal(out[0].parent, "Science & Technology");
  assert.equal(out[0].leaf, "Food & Nutrition");
  assert.equal(out[0].isRoot, false);
});

test("B. multiple categories: every one present, none duplicated", () => {
  const out = buildCategories([FOOD, VET, REF], BY_SLUG);
  assert.equal(out.length, 3);
  assert.deepEqual(out.map((c) => c.slug), [
    "science-and-technology--food-and-nutrition",
    "science-and-technology--veterinary-science",
    "social-sciences--reference",
  ]);
  const dupes = buildCategories([FOOD, FOOD, { ...FOOD }], BY_SLUG);
  assert.equal(dupes.length, 1, "same category must not render twice");
});

test("C. D1422 shows all three expected shelves", () => {
  const out = buildCategories([FOOD, REF, VET], BY_SLUG);
  assert.equal(out.length, 3);
  const byParent: Record<string, string[]> = {};
  for (const c of out) (byParent[c.parent ?? "(root)"] ??= []).push(c.leaf);
  assert.deepEqual(byParent, {
    "Science & Technology": ["Food & Nutrition", "Veterinary Science"],
    "Social Sciences": ["Reference"],
  });
  assert.deepEqual(out.map((c) => c.name), [
    "Science & Technology · Food & Nutrition",
    "Science & Technology · Veterinary Science",
    "Social Sciences · Reference",
  ]);
});

test("D. no relationships yields an empty list, not an error", () => {
  assert.deepEqual(buildCategories([], BY_SLUG), []);
  assert.deepEqual(buildCategories(null, BY_SLUG), []);
  assert.deepEqual(buildCategories(undefined, BY_SLUG), []);
  assert.deepEqual(buildCategories([], null), []);
});

test("E. legacy books.category_id still works as the ONLY fallback", () => {
  const out = legacyFallbackCategories("c-food", FOOD.name, FOOD.slug, BY_SLUG);
  assert.equal(out.length, 1);
  assert.equal(out[0].slug, "science-and-technology--food-and-nutrition");
  assert.deepEqual(legacyFallbackCategories(null, null, null, BY_SLUG), []);
  assert.deepEqual(legacyFallbackCategories("", "", "", BY_SLUG), []);
});

test("E2. relationships win; the legacy shelf is not merged in", () => {
  const rels = buildCategories([FOOD, VET], BY_SLUG);
  assert.equal(rels.length, 2);
  const merged = [...rels, ...legacyFallbackCategories("c-food", FOOD.name, FOOD.slug, BY_SLUG)];
  const deduped = buildCategories(merged.map((c) => ({ id: c.id, name: c.name, slug: c.slug })), BY_SLUG);
  assert.equal(deduped.length, 2, "fallback must not add a duplicate primary shelf");
});

test("F. parent label comes from the taxonomy, never title-cased from the slug", () => {
  const out = buildCategories([FOOD, VET, REF], BY_SLUG);
  const parents = out.map((c) => c.parent);
  assert.ok(parents.includes("Science & Technology"));
  assert.ok(parents.includes("Social Sciences"));
  assert.ok(!parents.includes("Science And Technology"));
  assert.ok(!parents.some((p) => p === null));
});

test("F2. ampersand in parent names is preserved", () => {
  const out = buildCategories([BUS_STUDIES], BY_SLUG);
  assert.equal(out[0].parent, "Business & Management Sciences");
  assert.equal(out[0].leaf, "Business Studies");
});

test("G. a root shelf assigned alongside its own child does not stutter", () => {
  const out = buildCategories([ROOT_ENG, ENG_BROADCAST], BY_SLUG);
  assert.equal(out.length, 2);
  assert.equal(out.find((c) => c.isRoot)?.name, "Engineering");
  assert.equal(out.find((c) => !c.isRoot)?.leaf, "Broadcasting");
  assert.equal(out.find((c) => !c.isRoot)?.parent, "Engineering");
});

test("G2. root + child of a different parent splits into link + group", () => {
  const out = buildCategories([ROOT_ST, REF], BY_SLUG);
  assert.equal(out.length, 2);
  assert.equal(out.filter((c) => c.isRoot).length, 1);
  assert.equal(out.find((c) => !c.isRoot)?.parent, "Social Sciences");
});

test("H. ordering is stable and grouped by parent", () => {
  const out = buildCategories([REF, VET, FOOD], BY_SLUG);
  assert.deepEqual(out.map((c) => c.parent), [
    "Science & Technology",
    "Science & Technology",
    "Social Sciences",
  ]);
});

test("helpers: parentSlugOf / splitLabel", () => {
  assert.equal(parentSlugOf("a--b"), "a");
  assert.equal(parentSlugOf("engineering"), "engineering");
  assert.deepEqual(splitLabel("Engineering · Broadcasting"), {
    parent: "Engineering",
    leaf: "Broadcasting",
  });
  assert.deepEqual(splitLabel("Engineering"), { parent: null, leaf: "Engineering" });
  assert.deepEqual(splitLabel("Business & Management Sciences · Business Studies"), {
    parent: "Business & Management Sciences",
    leaf: "Business Studies",
  });
});

test("I. malformed rows are skipped, not rendered", () => {
  const rows = [
    { id: "x", name: "ok", slug: "engineering" },
    { id: "y", name: "no slug", slug: "" },
    null as unknown as CategoryInput,
  ];
  const out = buildCategories(rows, BY_SLUG);
  assert.equal(out.length, 1);
  assert.equal(out[0].id, "x");
});

test("J. works without a taxonomy map (graceful degradation)", () => {
  const out = buildCategories([FOOD], null);
  assert.equal(out.length, 1);
  assert.equal(out[0].parent, "Science & Technology");
});

const BY_SLUG = new Map(TAXONOMY.map((c) => [c.slug, c]));
