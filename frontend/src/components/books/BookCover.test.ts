/**
 * Structural tests for the cover badge anchoring.
 *
 *   node --experimental-strip-types --import ./tests/register-aliases.mjs \
 *        --test src/components/books/BookCover.test.ts
 *
 * There is no DOM runner in this project, so these assert the contract that
 * makes the badge start on the COVER rather than on the template frame:
 *   - badges are rendered as `overlay` children of the fitted canvas
 *   - the canvas is fitted onto the artwork the image paints
 *   - every card passes its labels through `overlay` (never a frame-level span)
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const read = (rel: string) => readFileSync(join(HERE, rel), "utf8");

test("BookCover hands the whole overlay to the fitted canvas", () => {
  const src = read("BookCover.tsx");
  // The overlay is laid out by `.book-cover__canvas`, which is moved onto the
  // artwork, so `top: 0; left: 0` is the cover's own corner.
  assert.match(src, /<div ref=\{ref\} className="book-cover__canvas">/);
  assert.match(src, /\{children\}/);
  assert.match(src, /<CoverCanvas[\s\S]*?\{overlay\}[\s\S]*?<\/CoverCanvas>/);
  // Both badge styles exist as real elements (the wrapper class is composed
  // with `cn`, so match the element instead of a literal attribute).
  assert.match(src, /return <span className=\{cn\("book-badge"/);
  assert.match(src, /<span className="book-badge-placeholder">/);
});

test("the frame never positions a badge (the reported bug)", () => {
  const src = read("BookCover.tsx");
  // The frame is the element whose class list starts with `book-cover relative`
  // and which wraps `CoverCanvas`; a badge positioned there is the bug.
  const frameReturn = src.split("return (")[1] ?? "";
  const frameMarkup = frameReturn
    .split("</div>")[0]
    .replace(/\/\*[\s\S]*?\*\//g, "") // doc comments mention the classes
    .replace(/\/\/.*$/gm, "");
  assert.match(frameMarkup, /book-cover relative/);
  assert.ok(!/book-badge"/.test(frameMarkup), "the frame must not render a badge");
});

test("the canvas is fitted onto the artwork, not left at the frame size", () => {
  const src = read("BookCover.tsx");
  const css = read("../../app/globals.css");
  // Same contain-fit `object-contain` performs, applied to the canvas box.
  assert.match(src, /Math\.min\(box\.width \/ nw, box\.height \/ nh\)/);
  assert.match(src, /canvas\.style\.width = width/);
  assert.match(src, /canvas\.style\.height = height/);
  assert.match(src, /canvas\.style\.left = left/);
  assert.match(src, /canvas\.style\.top = top/);
  assert.match(css, /\.book-cover__canvas\s*\{[^}]*position: absolute/);
});

test("the badge sits at the canvas origin, with a proportional inset", () => {
  const css = read("../../app/globals.css");
  const badge = css.match(/\.book-badge\s*\{[^}]*\}/)?.[0] ?? "";
  assert.match(badge, /top-0/);
  assert.match(badge, /left-0/);
});

test("every card anchors its discount badge to the cover", () => {
  for (const card of [
    "BookCard.tsx",
    "CatalogCard.tsx",
    "../shop/ShopResultRow.tsx",
  ]) {
    const src = read(card);
    assert.match(src, /overlay=\{/, `${card} must pass badges through overlay`);
    // A badge positioned next to the <BookCover> would be measured against the
    // frame again — that is exactly the reported bug.
    assert.ok(
      !/<BookCover[\s\S]*?\/>\s*\{[^}]*book-badge/.test(src),
      `${card} must not render a frame-level badge`
    );
  }
});
