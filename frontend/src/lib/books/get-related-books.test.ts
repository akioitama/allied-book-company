/**
 * Tests for multi-category recommendations (`getRelatedBooks`).
 *
 *   node --experimental-strip-types --import ./tests/register-aliases.mjs \
 *        --test src/lib/books/get-related-books.test.ts
 *
 * Tier 1 used to match only the legacy `books.category_id`. It now reads every
 * shelf from `book_categories` and ranks candidates by how many shelves they
 * share. Tiers 2 (author) and 3 (publisher) keep their original semantics.
 *
 * node:test + a fake Supabase client: no new dependency, no database writes.
 */

import { test } from "node:test";
import assert from "node:assert/strict";

import { getRelatedBooks } from "./supabase-books.ts";
import type { Book } from "@/types";

type Result = { data: unknown; error: { message?: string } | null };

function row(id: string, title: string, author: string, categoryId: string | null,
             extra: Record<string, unknown> = {}) {
  return {
    id, slug: id, title, author, description: "", price_cents: 1000,
    cover_image_url: null, category_id: categoryId, stock: 1,
    is_featured: false, waypoint_order: null, isbn: null, metadata: {},
    ...extra,
  };
}

/**
 * Fake client. `links` drives `book_categories`; any table whose name is in
 * `failing` returns an error instead of rows.
 */
function makeClient(opts: {
  links: Array<{ book_id: string; category_id: string }>;
  books: ReturnType<typeof row>[];
  categories?: Array<{ id: string; slug: string; name: string }>;
  failing?: Set<string>;
  /** Receives every `.in()` call so a test can assert chunk sizes. */
  onIn?: (table: string, column: string, values: unknown[]) => void;
}) {
  const failing = opts.failing ?? new Set<string>();
  const categories = opts.categories ?? [];

  const builder = (table: string) => {
    let rows: Record<string, unknown>[] =
      table === "book_categories" ? [...opts.links]
        : table === "books" ? [...opts.books]
          : table === "categories" ? [...categories]
            : [];

    const chain: Record<string, unknown> = {};

    const self = chain as {
      select: () => typeof chain;
      eq: (c: string, v: unknown) => typeof chain;
      in: (c: string, v: unknown[]) => typeof chain;
      in_: (c: string, v: unknown[]) => typeof chain;
      neq: (c: string, v: unknown) => typeof chain;
      ilike: (c: string, v: string) => typeof chain;
      or: (expr: string) => typeof chain;
      limit: () => typeof chain;
      order: () => typeof chain;
      maybeSingle: () => Promise<Result>;
      then: (ok: (v: Result) => unknown, err?: (e: unknown) => unknown) => Promise<unknown>;
    };

    chain.select = () => chain;
    chain.limit = () => chain;
    chain.order = () => chain;
    chain.eq = (c: string, v: unknown) => {
      rows = rows.filter((r) => String(r[c]) === String(v));
      return chain;
    };
    chain.in = (c: string, v: unknown[]) => {
      opts.onIn?.(table, c, v);
      rows = rows.filter((r) => v.map(String).includes(String(r[c])));
      return chain;
    };
    chain.in_ = chain.in;
    chain.neq = (c: string, v: unknown) => {
      rows = rows.filter((r) => String(r[c]) !== String(v));
      return chain;
    };
    chain.ilike = (c: string, pattern: string) => {
      const needle = pattern.replace(/%/g, "").toLowerCase();
      rows = rows.filter((r) =>
        String(r[c] ?? "").toLowerCase().includes(needle));
      return chain;
    };
    chain.or = (expr: string) => {
      // The publisher tier filters books by metadata publisher_name/publisher.
      // Emulate it so the fallback is genuinely exercised, not silently skipped.
      if (table === "books" && expr.includes("publisher")) {
        const needles = Array.from(expr.matchAll(/ilike\.%([^%]*)%/g))
          .map((m) => m[1].toLowerCase());
        rows = rows.filter((r) => {
          const meta = (r.metadata ?? {}) as Record<string, unknown>;
          const fields = [meta.publisher_name, meta.publisher]
            .map((v) => String(v ?? "").toLowerCase());
          return needles.some((n) => fields.some((f) => f.includes(n)));
        });
      }
      return chain;
    };
    chain.maybeSingle = async () => ({ data: rows[0] ?? null, error: null });

    const settle = async (): Promise<Result> => {
      if (failing.has(table)) {
        return { data: null, error: { message: `${table} is unavailable` } };
      }
      return { data: rows, error: null };
    };

    chain.then = (ok: (v: Result) => unknown, err?: (e: unknown) => unknown) =>
      settle().then(ok, err);
    return self;
  };

  return { from: builder } as unknown as Parameters<typeof getRelatedBooks>[2];
}

const CATEGORY_ROWS = [
  { id: "c-food", slug: "science--food", name: "Food & Nutrition" },
  { id: "c-vet", slug: "science--vet", name: "Veterinary Science" },
  { id: "c-ref", slug: "social--ref", name: "Reference" },
];

function asBook(r: ReturnType<typeof row>): Book {
  return {
    id: r.id, slug: r.id, title: r.title, author: r.author, description: "",
    price_cents: 1000, cover_image_url: null, category_id: r.category_id ?? "",
    stock: 1, is_featured: false, waypoint_order: null, isbn: null,
  };
}


// ---------------------------------------------------------------------------
// 1-5: category tiers and ranking
// ---------------------------------------------------------------------------
test("1. a book with one category finds books on that shelf", async () => {
  const client = makeClient({
    links: [
      { book_id: "self", category_id: "c-food" },
      { book_id: "b1", category_id: "c-food" },
    ],
    books: [row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food"),
            row("b1", "NUTRITION NOW", "AUTHOR B", "c-food")],
    categories: CATEGORY_ROWS,
  });
  const out = await getRelatedBooks(SELF, 6, client);
  assert.deepEqual(out.map((b) => b.id), ["b1"]);
});

test("2. a book with two categories searches both shelves", async () => {
  const client = makeClient({
    links: [
      { book_id: "self", category_id: "c-food" },
      { book_id: "self", category_id: "c-vet" },
      { book_id: "b1", category_id: "c-food" },
      { book_id: "b2", category_id: "c-vet" },
    ],
    books: [row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food"),
            row("b1", "NUTRITION NOW", "AUTHOR B", "c-food"),
            row("b2", "VETERINARY NOTES", "AUTHOR C", "c-vet")],
    categories: CATEGORY_ROWS,
  });
  const out = await getRelatedBooks(SELF, 6, client);
  assert.deepEqual(out.map((b) => b.id).sort(), ["b1", "b2"]);
});

test("3. a book with three categories searches all three", async () => {
  const client = makeClient({
    links: [
      { book_id: "self", category_id: "c-food" },
      { book_id: "self", category_id: "c-vet" },
      { book_id: "self", category_id: "c-ref" },
      { book_id: "b1", category_id: "c-food" },
      { book_id: "b2", category_id: "c-vet" },
      { book_id: "b3", category_id: "c-ref" },
    ],
    books: [row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food"),
            row("b1", "NUTRITION NOW", "AUTHOR B", "c-food"),
            row("b2", "VETERINARY NOTES", "AUTHOR C", "c-vet"),
            row("b3", "REFERENCE SET", "AUTHOR D", "c-ref")],
    categories: CATEGORY_ROWS,
  });
  const out = await getRelatedBooks(SELF, 6, client);
  assert.deepEqual(out.map((b) => b.id).sort(), ["b1", "b2", "b3"]);
});

test("4. books sharing MORE categories rank above books sharing fewer", async () => {
  const client = makeClient({
    links: [
      { book_id: "self", category_id: "c-food" },
      { book_id: "self", category_id: "c-vet" },
      { book_id: "self", category_id: "c-ref" },
      // one shared shelf
      { book_id: "one", category_id: "c-food" },
      // two shared shelves
      { book_id: "two", category_id: "c-food" },
      { book_id: "two", category_id: "c-vet" },
      // all three
      { book_id: "three", category_id: "c-food" },
      { book_id: "three", category_id: "c-vet" },
      { book_id: "three", category_id: "c-ref" },
    ],
    books: [row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food"),
            row("one", "ONE SHELF BOOK", "Z", "c-food"),
            row("two", "TWO SHELF BOOK", "Y", "c-food"),
            row("three", "THREE SHELF BOOK", "X", "c-food")],
    categories: CATEGORY_ROWS,
  });
  const out = await getRelatedBooks(SELF, 6, client);
  assert.deepEqual(out.map((b) => b.id), ["three", "two", "one"],
    "3 shared shelves, then 2, then 1");
});

test("5. a book sharing only one category is still included", async () => {
  const client = makeClient({
    links: [
      { book_id: "self", category_id: "c-food" },
      { book_id: "self", category_id: "c-vet" },
      { book_id: "only", category_id: "c-vet" },
    ],
    books: [row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food"),
            row("only", "LONE VET BOOK", "AUTHOR B", "c-vet")],
    categories: CATEGORY_ROWS,
  });
  const out = await getRelatedBooks(SELF, 6, client);
  assert.deepEqual(out.map((b) => b.id), ["only"]);
});

// ---------------------------------------------------------------------------
// 6-7: author and publisher fallbacks keep their original semantics
// ---------------------------------------------------------------------------
test("6. author fallback when category results are insufficient", async () => {
  const client = makeClient({
    links: [
      { book_id: "self", category_id: "c-food" },
      { book_id: "cat1", category_id: "c-food" },
    ],
    books: [row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food"),
            row("cat1", "NUTRITION NOW", "AUTHOR B", "c-food"),
            row("auth1", "AUTHOR A SECOND BOOK", "AUTHOR A", null),
            row("auth2", "AUTHOR A THIRD BOOK", "AUTHOR A", null)],
    categories: CATEGORY_ROWS,
  });
  const out = await getRelatedBooks(SELF, 6, client);
  assert.deepEqual(out.map((b) => b.id),
    ["cat1", "auth1", "auth2"],
    "category match first, then author matches");
});

test("7. publisher fallback when category and author results are insufficient", async () => {
  const selfRow = row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food",
    { metadata: { publisher_name: "ACME PRESS" } });
  // `asBook` does not copy metadata, but `mapBookRow` derives `publisher` from
  // it — so set the mapped field directly to model what the app actually sees.
  const self: Book = { ...asBook(selfRow), publisher: "ACME PRESS" };
  const client = makeClient({
    links: [
      { book_id: "self", category_id: "c-food" },
      { book_id: "cat1", category_id: "c-food" },
    ],
    books: [selfRow,
            row("cat1", "NUTRITION NOW", "AUTHOR B", "c-food"),
            row("auth1", "AUTHOR A SECOND BOOK", "AUTHOR A", null),
            row("pub1", "ACME TITLE", "AUTHOR Z", null,
                { metadata: { publisher_name: "ACME PRESS" } })],
    categories: CATEGORY_ROWS,
  });
  const out = await getRelatedBooks(self, 6, client);
  const ids = out.map((b) => b.id);
  assert.ok(ids.includes("pub1"), `publisher fallback should contribute, got ${ids}`);
});

// ---------------------------------------------------------------------------
// 8-11: invariants
// ---------------------------------------------------------------------------
test("8. no duplicate books across tiers", async () => {
  const client = makeClient({
    links: [
      { book_id: "self", category_id: "c-food" },
      { book_id: "dup", category_id: "c-food" },
    ],
    // `dup` also matches the author, so Tier 1 AND Tier 2 would both find it
    books: [row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food"),
            row("dup", "NUTRITION NOW", "AUTHOR A", "c-food")],
    categories: CATEGORY_ROWS,
  });
  const out = await getRelatedBooks(SELF, 6, client);
  assert.equal(out.filter((b) => b.id === "dup").length, 1, "appears exactly once");
});

test("9. the current book never appears in its own recommendations", async () => {
  const client = makeClient({
    links: [
      { book_id: "self", category_id: "c-food" },
      { book_id: "self", category_id: "c-vet" },
      { book_id: "b1", category_id: "c-food" },
    ],
    books: [row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food"),
            row("b1", "NUTRITION NOW", "AUTHOR A", "c-food")],
    categories: CATEGORY_ROWS,
  });
  const out = await getRelatedBooks(SELF, 6, client);
  assert.ok(!out.some((b) => b.id === "self"), "self must be excluded");
});

test("10. at most six recommendations", async () => {
  const links = [{ book_id: "self", category_id: "c-food" }];
  const books = [row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food")];
  for (let i = 0; i < 12; i += 1) {
    links.push({ book_id: `b${i}`, category_id: "c-food" });
    books.push(row(`b${i}`, `SHELF BOOK ${i}`, `AUTHOR ${i}`, "c-food"));
  }
  const client = makeClient({ links, books, categories: CATEGORY_ROWS });
  const out = await getRelatedBooks(SELF, 6, client);
  assert.equal(out.length, 6, `expected 6, got ${out.length}`);
  assert.equal(new Set(out.map((b) => b.id)).size, 6, "all unique");
});

test("11. a book with no categories still falls back cleanly", async () => {
  const orphan = asBook(row("orphan", "NO SHELF BOOK", "AUTHOR A", null));
  const client = makeClient({
    links: [],
    books: [row("orphan", "NO SHELF BOOK", "AUTHOR A", null),
            row("auth1", "ANOTHER AUTHOR A BOOK", "AUTHOR A", null)],
    categories: CATEGORY_ROWS,
  });
  const out = await getRelatedBooks(orphan, 6, client);
  assert.deepEqual(out.map((b) => b.id), ["auth1"],
    "no category tier, author fallback used");
});

test("11b. legacy books.category_id is used when no relationship rows exist", async () => {
  const legacy = asBook(row("legacy", "LEGACY BOOK", "AUTHOR A", "c-food"));
  const client = makeClient({
    links: [{ book_id: "b1", category_id: "c-food" }],
    books: [row("legacy", "LEGACY BOOK", "AUTHOR A", "c-food"),
            row("b1", "NUTRITION NOW", "AUTHOR B", "c-food")],
    categories: CATEGORY_ROWS,
  });
  const out = await getRelatedBooks(legacy, 6, client);
  assert.deepEqual(out.map((b) => b.id), ["b1"],
    "falls back to the legacy column rather than skipping the shelf tier");
});


// ---------------------------------------------------------------------------
// 12: errors must not become an empty result
// ---------------------------------------------------------------------------
test("12. a database error is thrown, not swallowed into an empty list", async () => {
  const client = makeClient({
    links: [{ book_id: "self", category_id: "c-food" }],
    books: [row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food")],
    categories: CATEGORY_ROWS,
    failing: new Set(["book_categories"]),
  });
  await assert.rejects(() => getRelatedBooks(SELF, 6, client),
    /Could not load book categories|Could not load books by category/);
});

test("12b. an error in the books read is thrown too", async () => {
  const client = makeClient({
    links: [{ book_id: "self", category_id: "c-food" },
            { book_id: "b1", category_id: "c-food" }],
    books: [row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food")],
    categories: CATEGORY_ROWS,
    failing: new Set(["books"]),
  });
  await assert.rejects(() => getRelatedBooks(SELF, 6, client),
    /Could not load books by category/);
});

const SELF = asBook(row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food"));

// ---------------------------------------------------------------------------
// 13: the `in.(...)` URL limit (the 500 on busy shelves)
//
// PostgREST answers 400 for an `in.(...)` filter whose encoded value is too
// long: 200 at 24,956 URL characters, 400 at 24,995. A book on a busy shelf
// yields hundreds of candidate ids, so one `.in("id", candidates)` broke a
// perfectly valid product page ("We couldn't load this page"). Every id list is
// now chunked, so no request can grow past the limit.
// ---------------------------------------------------------------------------
const IN_URL_LIMIT = 24995;

/** Characters the encoded value occupies in the URL, minus our base overhead. */
function inUrlChars(count: number): number {
  // A 36-char UUID is percent-encoded to 36 chars; commas are literal.
  return count * 37;
}

test("13. a busy shelf never builds an over-long in.() filter", async () => {
  // 762 candidates, exactly the robotics 4th ed shape that returned 400.
  const SELF_LINKS = [{ book_id: "self", category_id: "c-food" }];
  const siblings = Array.from({ length: 762 }, (_, i) => ({
    book_id: `b${String(i).padStart(3, "0")}`,
    category_id: "c-food",
  }));

  const seen: number[] = [];
  const client = makeClient({
    links: [...SELF_LINKS, ...siblings],
    books: [
      row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food"),
      ...siblings.map((s, i) =>
        row(s.book_id, `OTHER BOOK ${i}`, `AUTHOR ${i}`, "c-food")
      ),
    ],
    categories: CATEGORY_ROWS,
    onIn: (_table, _column, values) => seen.push(values.length),
  });

  const out = await getRelatedBooks(SELF, 6, client);

  assert.ok(seen.length > 0, "expected at least one in.(...) call");
  const largest = Math.max(...seen);
  assert.ok(
    inUrlChars(largest) < IN_URL_LIMIT,
    `largest in.() had ${largest} values (${inUrlChars(largest)} chars), ` +
      `which exceeds the ${IN_URL_LIMIT}-character limit`
  );
  assert.ok(out.length > 0, "related books should still be returned");
});

test("13b. chunking returns the same books as one big query would", async () => {
  // 250 books on one shelf: > 2 chunks, so merging is genuinely exercised.
  const siblings = Array.from({ length: 250 }, (_, i) => ({
    book_id: `b${String(i).padStart(3, "0")}`,
    category_id: "c-food",
  }));
  const seen: number[] = [];
  const client = makeClient({
    links: [{ book_id: "self", category_id: "c-food" }, ...siblings],
    books: [
      row("self", "DAIRY ENCYCLOPEDIA", "AUTHOR A", "c-food"),
      ...siblings.map((s, i) =>
        row(s.book_id, `OTHER BOOK ${i}`, `AUTHOR ${i}`, "c-food")
      ),
    ],
    categories: CATEGORY_ROWS,
    onIn: (_t, _c, values) => seen.push(values.length),
  });

  const out = await getRelatedBooks(SELF, 6, client);
  assert.equal(out.length, 6, "the limit is still honoured");
  assert.ok(new Set(out.map((b) => b.id)).size === 6, "no duplicates from merging");
  assert.ok(Math.max(...seen) <= 100, "no in.() list larger than the chunk size");
});

