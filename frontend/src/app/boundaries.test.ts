/**
 * Structural tests for the route boundaries (Phase C).
 *
 *   node --experimental-strip-types --import ./tests/register-aliases.mjs \
 *        --test src/app/boundaries.test.ts
 *
 * There is no DOM test runner in this project, so rather than add jsdom +
 * testing-library, these tests render the components to static markup with
 * `react-dom/server` and assert the important contracts:
 *   - the boundary is a client component (required by Next.js `error.tsx`)
 *   - it offers a working retry that calls `reset`
 *   - it never renders the exception message / digest
 *   - 404 and error pages are distinct
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import * as React from "react";

import ShopError from "./shop/error.tsx";
import BookNotFound from "./shop/[slug]/not-found.tsx";
import RootNotFound from "./not-found.tsx";

const HERE = dirname(fileURLToPath(import.meta.url));
const read = (rel: string) => readFileSync(join(HERE, rel), "utf8");

test("error.tsx is a client component (Next.js requirement)", () => {
  const src = read("shop/error.tsx");
  assert.match(src, /^\s*["']use client["'];?/m,
    "error.tsx must start with 'use client'");
});

test("the boundary renders a retry control and a way back", () => {
  const html = renderToStaticMarkup(
    React.createElement(ShopError, { error: new Error("boom"), reset: () => {} })
  );
  assert.match(html, /Try again/);
  assert.match(html, /Back to the shop/);
  assert.match(html, /href="\/shop"/);
});

test("the boundary never exposes the exception or its digest", () => {
  const secret = "column books.cover_url does not exist // db-password-hint";
  const html = renderToStaticMarkup(
    React.createElement(ShopError, {
      error: Object.assign(new Error(secret), { digest: "abc123" }),
      reset: () => {},
    })
  );
  assert.ok(!html.includes(secret), "error.message must not reach the page");
  assert.ok(!html.includes("abc123"), "error.digest must not reach the page");
  assert.ok(!/stack|at .*\.ts/i.test(html), "no stack trace in markup");
});

test("retry is wired to reset()", () => {
  // No DOM runner in this project, so this asserts the wiring two ways:
  //  1) the source binds the button's onClick to reset()
  //  2) the rendered markup contains an enabled retry button
  const src = read("shop/error.tsx");
  assert.match(src, /onClick=\{\(\)\s*=>\s*reset\(\)\}/,
    "button onClick must call reset()");
  assert.match(src, /reset: \(\) => void/, "reset prop must be a function");

  const html = renderToStaticMarkup(
    React.createElement(ShopError, { error: new Error("x"), reset: () => {} })
  );
  assert.match(html, /<button[^>]*type="button"[^>]*>Try again<\/button>/,
    "a visible, enabled retry button is rendered");
});

test("404 and error pages are distinct experiences", () => {
  const notFound = renderToStaticMarkup(React.createElement(BookNotFound));
  const error = renderToStaticMarkup(
    React.createElement(ShopError, { error: new Error("x"), reset: () => {} })
  );
  assert.match(notFound, /couldn&#x27;t find that book/);
  assert.ok(!notFound.includes("Something went wrong"));
  assert.match(error, /Something went wrong/);
  assert.ok(!error.includes("couldn&#x27;t find that book"));
});

test("root not-found renders for unmatched routes", () => {
  const html = renderToStaticMarkup(React.createElement(RootNotFound));
  assert.match(html, /This page doesn/);
  assert.match(html, /href="\/shop"/);
});
