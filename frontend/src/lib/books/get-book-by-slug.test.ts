/**
 * Tests for the 404-vs-error distinction (Phase C).
 *
 *   node --experimental-strip-types --test src/lib/books/get-book-by-slug.test.ts
 *
 * The bug this guards against: a Supabase failure used to be logged and turned
 * into `null`, which the route rendered as a 404 — telling customers a book had
 * vanished when the database was simply unreachable.
 *
 * Uses node:test (built in) and a fake Supabase client, so no dependency is
 * added and no production database is touched.
 */

import { test } from "node:test";
import assert from "node:assert/strict";

import { getBookBySlug } from "./supabase-books.ts";

type Unsubscribe = { data: unknown; error: { code?: string; message?: string } | null };

/**
 * A chainable fake of the supabase-js builder. Typed structurally (no `any`) so
 * `next lint` — which runs during `next build` — stays happy.
 */
interface FakeChain extends PromiseLike<Unsubscribe> {
  select: (columns?: string) => FakeChain;
  eq: (column: string, value: unknown) => FakeChain;
  in: (column: string, values: unknown[]) => FakeChain;
  in_: (column: string, values: unknown[]) => FakeChain;
  order: (column: string, opts?: unknown) => FakeChain;
  limit: (n: number) => FakeChain;
  maybeSingle: () => Promise<Unsubscribe>;
}

/** Minimal stand-in for the subset of the supabase-js builder we call. */
function makeClient(opts: {
  bookResult: Unsubscribe;
  rows?: Record<string, Array<Record<string, unknown>>>;
}) {
  const rows = opts.rows ?? {};

  const builder = (table: string): FakeChain => {
    const result: Unsubscribe = table === "books"
      ? opts.bookResult
      : { data: rows[table] ?? [], error: null };

    // Track the last filter so `.in("id", [...])` narrows like the real client.
    let filtered: unknown[] | null = null;

    const chain: FakeChain = {
      select: () => chain,
      eq: () => chain,
      in: (column, values) => {
        const source = rows[table] ?? [];
        filtered = source.filter((row) => values.includes(row[column]));
        return chain;
      },
      in_: (column, values) => chain.in(column, values),
      order: () => chain,
      limit: () => chain,
      maybeSingle: async () => result,
      then: (onFulfilled, onRejected) => {
        const value = filtered !== null ? { data: filtered, error: null } : result;
        return Promise.resolve(value).then(onFulfilled, onRejected);
      },
    };
    return chain;
  };

  // The application only calls `.from()` on the client.
  return { from: builder } as unknown as Parameters<typeof getBookBySlug>[1];
}

const TAXONOMY = [
  { id: "c-st", slug: "science-and-technology", name: "Science & Technology", is_active: true },
  { id: "c-food", slug: "science-and-technology--food-and-nutrition",
    name: "Science & Technology · Food & Nutrition", is_active: true },
];

const BOOK_ROW = {
  id: "b1", slug: "encyclopedia-of-dairy-sciences", title: "ENCYCLOPEDIA OF DAIRY SCIENCES",
  author: "AUTHOR", description: "", price_cents: 1000, cover_image_url: null,
  category_id: "c-food", stock: 3, is_featured: false, waypoint_order: null,
  isbn: "9780000000000", metadata: {},
};

test("genuine missing book returns null (so the route 404s)", async () => {
  const client = makeClient({
    bookResult: { data: null, error: null },
    rows: { categories: TAXONOMY },
  });
  assert.equal(await getBookBySlug("no-such-book", client), null);
});

test("PGRST116 ('no rows') is treated as missing, not as a failure", async () => {
  const client = makeClient({
    bookResult: {
      data: null,
      error: { code: "PGRST116", message: "The result contains 0 rows" },
    },
    rows: { categories: TAXONOMY },
  });
  assert.equal(await getBookBySlug("no-such-book", client), null);
});

test("a Supabase error is NOT converted into a 404 — it throws", async () => {
  const client = makeClient({
    bookResult: {
      data: null,
      error: { code: "42703", message: "column books.cover_url does not exist" },
    },
    rows: { categories: TAXONOMY },
  });
  await assert.rejects(
    () => getBookBySlug("encyclopedia-of-dairy-sciences", client),
    (err: Error) => {
      assert.ok(err.message.includes("Could not load book"));
      return true;
    }
  );
});

test("a network/connection failure throws and never yields null", async () => {
  const boom = new Error("fetch failed: ECONNREFUSED");
  const chain: FakeChain = {
    select: () => chain,
    eq: () => chain,
    in: () => chain,
    in_: () => chain,
    order: () => chain,
    limit: () => chain,
    maybeSingle: async () => { throw boom; },
    then: (_onOk, onErr) => Promise.reject(boom).then(_onOk, onErr),
  };
  const client = { from: () => chain } as unknown as Parameters<typeof getBookBySlug>[1];
  await assert.rejects(() => getBookBySlug("any-book", client));
});

test("an existing book still loads and keeps its categories", async () => {
  const client = makeClient({
    bookResult: { data: BOOK_ROW, error: null },
    rows: {
      categories: TAXONOMY,
      book_categories: [{ category_id: "c-food" }],
    },
  });
  const book = await getBookBySlug("encyclopedia-of-dairy-sciences", client);
  assert.ok(book, "book should be returned");
  assert.equal(book!.slug, "encyclopedia-of-dairy-sciences");
  assert.equal(book!.categories?.length, 1);
  assert.equal(book!.categories?.[0].parent, "Science & Technology");
  assert.equal(book!.categories?.[0].leaf, "Food & Nutrition");
});
