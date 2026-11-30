/**
 * Node ESM resolver hooks so the existing `@/` TypeScript path alias resolves
 * when tests run under bare `node --experimental-strip-types`.
 *
 * Why a loader instead of a test framework: the project has no test runner and
 * adding one (vitest/jest + jsdom) would pull in a dependency tree just to
 * exercise plain functions. Node's built-in test runner plus this ~30-line
 * resolver keeps the dependency count at zero.
 *
 *   node --experimental-strip-types --import ./tests/register-aliases.mjs \
 *        --test src/lib/books/get-book-by-slug.test.ts
 */

import { register } from "node:module";
import { pathToFileURL } from "node:url";

register("./ts-alias-hooks.mjs", pathToFileURL(import.meta.filename));
register("./tsx-load-hooks.mjs", pathToFileURL(import.meta.filename));
