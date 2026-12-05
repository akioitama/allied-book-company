/**
 * Unit tests for the sequential order number on order emails.
 *
 *   node --experimental-strip-types --import ./tests/register-aliases.mjs \
 *        --test src/lib/orders/order-number.test.ts
 *
 * Uses node:test (built into Node) so no test framework is added. Covers the
 * cases that decide whether the store inbox can identify an order: the number
 * is sequential, zero-padded, never reused, and appears in the subject.
 */

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  formatSequentialOrderNumber,
  parseSequentialOrderNumber,
} from "./payment.ts";
import { orderEmailSubject } from "./notify.ts";
import { allocateUniqueOrderNumber } from "./order-number.ts";

test("numbers start at 0001 and are zero-padded", () => {
  assert.equal(formatSequentialOrderNumber(1), "ABC-0001");
  assert.equal(formatSequentialOrderNumber(2), "ABC-0002");
  assert.equal(formatSequentialOrderNumber(42), "ABC-0042");
  assert.equal(formatSequentialOrderNumber(9999), "ABC-9999");
});

test("the counter grows past four digits instead of wrapping", () => {
  // Wrapping would reuse a number, so the store could not tell two orders apart.
  assert.equal(formatSequentialOrderNumber(10000), "ABC-10000");
  assert.equal(formatSequentialOrderNumber(123456), "ABC-123456");
});

test("a non-positive or invalid sequence still yields a usable number", () => {
  assert.equal(formatSequentialOrderNumber(0), "ABC-0001");
  assert.equal(formatSequentialOrderNumber(-5), "ABC-0001");
  assert.equal(formatSequentialOrderNumber(Number.NaN), "ABC-0001");
});

test("numbers round-trip through the parser", () => {
  assert.equal(parseSequentialOrderNumber("ABC-0001"), 1);
  assert.equal(parseSequentialOrderNumber("ABC-0042"), 42);
  assert.equal(parseSequentialOrderNumber("  ABC-10000  "), 10000);
});

test("non-sequential strings are rejected rather than guessed at", () => {
  // A random fallback number must NOT be read as a counter, or it could be
  // mistaken for the authoritative sequence value.
  assert.equal(parseSequentialOrderNumber("ABC-24ABCDEFGH"), null);
  assert.equal(parseSequentialOrderNumber("ABC-X7K2M9"), null);
  assert.equal(parseSequentialOrderNumber("ABC-0000"), null);
  assert.equal(parseSequentialOrderNumber(""), null);
  assert.equal(parseSequentialOrderNumber(null), null);
  assert.equal(parseSequentialOrderNumber(undefined), null);
});

test("the subject leads with the order number", () => {
  assert.equal(
    orderEmailSubject({
      order_number: "ABC-0042",
      shipping: { name: "Bahishta Khan" },
    }),
    "Order ABC-0042 — Bahishta Khan — Allied Book Co."
  );
});

test("the subject falls back to the old wording with no number", () => {
  assert.equal(
    orderEmailSubject({ order_number: null, shipping: { name: "Bahishta Khan" } }),
    "New order from Bahishta Khan — Allied Book Co."
  );
  // A blank/whitespace number must not produce "Order  —".
  assert.equal(
    orderEmailSubject({ order_number: "   ", shipping: { name: "Bahishta Khan" } }),
    "New order from Bahishta Khan — Allied Book Co."
  );
});

test("a missing customer name does not produce an empty subject slot", () => {
  assert.equal(
    orderEmailSubject({ order_number: "ABC-0001", shipping: { name: "" } }),
    "Order ABC-0001 — customer — Allied Book Co."
  );
});

// ---------------------------------------------------------------------------
// allocateUniqueOrderNumber — the database-backed allocator
//
// The authoritative path needs a live Postgres sequence
// (supabase/migrations/014_order_number_sequence.sql), which a unit test cannot
// provide. What IS tested here is the path that runs when the database is
// unreachable: the order must still go out, and the number must never collide
// with a real sequential one.
// ---------------------------------------------------------------------------

/** Runs `fn` with the Supabase env vars removed, then restores them. */
async function withoutSupabase<T>(fn: () => Promise<T>): Promise<T> {
  const savedUrl = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const savedAnon = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  const savedService = process.env.SUPABASE_SERVICE_ROLE_KEY;
  delete process.env.NEXT_PUBLIC_SUPABASE_URL;
  delete process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  delete process.env.SUPABASE_SERVICE_ROLE_KEY;
  try {
    return await fn();
  } finally {
    if (savedUrl !== undefined) process.env.NEXT_PUBLIC_SUPABASE_URL = savedUrl;
    if (savedAnon !== undefined) process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY = savedAnon;
    if (savedService !== undefined) {
      process.env.SUPABASE_SERVICE_ROLE_KEY = savedService;
    }
  }
}

test("without Supabase an order still gets a number, flagged as a fallback", async () => {
  const result = await withoutSupabase(() => allocateUniqueOrderNumber());

  // The order must never be blocked by the numbering service being down.
  assert.match(result.orderNumber, /^ABC-[A-Z0-9]+$/);
  assert.equal(result.authoritative, false);
  assert.ok(result.warning, "a fallback must explain itself");
  assert.match(result.warning!, /not configured/i);
});

test("a fallback number is never mistaken for a sequence number", async () => {
  const result = await withoutSupabase(() => allocateUniqueOrderNumber());

  // This is the guarantee that makes the fallback safe: the parser refuses it,
  // so a fallback can never be counted on as "the last issued number" and can
  // never collide with ABC-0042.
  assert.equal(parseSequentialOrderNumber(result.orderNumber), null);
});

test("fallback numbers do not repeat across calls", async () => {
  const issued = await withoutSupabase(async () => {
    const out: string[] = [];
    for (let i = 0; i < 20; i += 1) {
      out.push((await allocateUniqueOrderNumber()).orderNumber);
    }
    return out;
  });
  assert.equal(new Set(issued).size, issued.length);
});
