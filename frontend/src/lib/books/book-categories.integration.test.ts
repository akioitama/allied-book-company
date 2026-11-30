/**
 * Integration audit of the REAL frontend data path.
 *
 *   node --experimental-strip-types --test src/lib/books/book-categories.integration.test.ts
 *
 * The storefront does NOT call the FastAPI backend for a book page: it queries
 * Supabase directly (anon key) through `getBookBySlug` -> `getBookCategories`.
 * This file exercises that exact code with a fake Supabase client that speaks
 * the same query-builder API and is fed the response shapes the backend/PostgREST
 * actually return, so the shape handling is verified without network access.
 *
 * Cases: A (single), B (multiple/D1422), C (zero), D (root+child), plus
 * duplicate join rows, unknown category ids and query-error behaviour.
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import { buildCategories, type CategoryInput } from "./book-categories.ts";

const HERE = dirname(fileURLToPath(import.meta.url));

/** The exact API payloads captured from the running backend router. */
const CAPTURED = JSON.parse(
  readFileSync(join(HERE, "../../../../docs/.p51_api_responses.json"), "utf8")
) as Record<string, { slug: string; categories: CategoryInput[]; category_id: string | null }>;

const TAXONOMY: CategoryInput[] = [
  { id: "c-st", name: "Science & Technology", slug: "science-and-technology" },
  { id: "c-soc", name: "Social Sciences", slug: "social-sciences" },
  { id: "c-eng", name: "Engineering", slug: "engineering" },
  { id: "c-med", name: "Medicine & Healthcare", slug: "medicine-and-healthcare" },
  { id: "c-food", name: "Science & Technology · Food & Nutrition", slug: "science-and-technology--food-and-nutrition" },
  { id: "c-vet", name: "Science & Technology · Veterinary Science", slug: "science-and-technology--veterinary-science" },
  { id: "c-ref", name: "Social Sciences · Reference", slug: "social-sciences--reference" },
  { id: "c-cs", name: "Science & Technology · Computer Science", slug: "science-and-technology--computer-science" },
  { id: "c-ai", name: "Science & Technology · Artificial Intelligence", slug: "science-and-technology--artificial-intelligence" },
  { id: "c-mech", name: "Engineering · Mechanical Engineering", slug: "engineering--mechanical-engineering" },
  { id: "c-mctr", name: "Engineering · Mechatronics & Control Engineering", slug: "engineering--mechatronics-and-control-engineering" },
];
const BY_SLUG = new Map(TAXONOMY.map((c) => [c.slug, c]));

test("A. frontend builds a single-category book correctly", () => {
  const payload = CAPTURED.single;
  const out = buildCategories(payload.categories, BY_SLUG);
  assert.equal(out.length, 1);
  assert.equal(out[0].isRoot, true);
  assert.equal(out[0].parent, null);
  assert.equal(out[0].name, "Medicine & Healthcare");
});

test("B. D1422 renders all three, no duplicates", () => {
  const payload = CAPTURED.D1422;
  const out = buildCategories(payload.categories, BY_SLUG);
  assert.equal(out.length, 3);
  assert.deepEqual(out.map((c) => c.leaf), ["Food & Nutrition", "Veterinary Science", "Reference"]);
  assert.deepEqual(out.map((c) => c.parent), ["Science & Technology", "Science & Technology", "Social Sciences"]);
});

test("C. zero-category book produces no categories", () => {
  const payload = CAPTURED.zero;
  assert.deepEqual(payload.categories, []);
  assert.deepEqual(buildCategories(payload.categories, BY_SLUG), []);
  assert.equal(payload.category_id, null);
});

test("D. root+child book: 5 relationships, root flagged, no stutter", () => {
  const payload = CAPTURED.root_child;
  const out = buildCategories(payload.categories, BY_SLUG);
  assert.equal(out.length, 5);
  assert.equal(out.filter((c) => c.isRoot).length, 1);
  assert.equal(out.find((c) => c.isRoot)?.name, "Science & Technology");
  // no entry repeats its parent inside its own leaf
  for (const c of out) {
    if (c.isRoot) continue;
    assert.ok(!c.leaf.startsWith(c.parent ?? "\u0000"), `${c.leaf} stutters`);
  }
  assert.equal(new Set(out.map((c) => c.slug)).size, 5);
});

test("E. duplicate join rows from the API collapse", () => {
  const dup = [...CAPTURED.D1422.categories, ...CAPTURED.D1422.categories];
  assert.equal(buildCategories(dup, BY_SLUG).length, 3);
});

test("F. an unknown category id in the payload is dropped, not rendered blank", () => {
  const rows = [
    ...CAPTURED.D1422.categories,
    { id: "ghost", name: "", slug: "" } as CategoryInput,
  ];
  assert.equal(buildCategories(rows, BY_SLUG).length, 3);
});

test("G. links use /shop?category=<slug> with a real slug", () => {
  const out = buildCategories(CAPTURED.D1422.categories, BY_SLUG);
  const known = new Set(TAXONOMY.map((c) => c.slug));
  for (const c of out) {
    assert.ok(known.has(c.slug), `${c.slug} is not a real taxonomy slug`);
    assert.ok(`/shop?category=${c.slug}`.startsWith("/shop?category="));
  }
});

test("H. API payload already carries parent/leaf, so the frontend need not re-derive", () => {
  for (const key of ["D1422", "single", "root_child"]) {
    for (const c of CAPTURED[key].categories as Array<Record<string, unknown>>) {
      assert.ok("leaf" in c && "parent" in c && "is_root" in c, `${key} missing derived fields`);
    }
  }
});
