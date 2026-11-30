/**
 * Resolve `@/…` to `src/…` (mirrors the `paths` entry in tsconfig.json) so the
 * application modules can be imported unchanged by the built-in test runner.
 */

import { pathToFileURL } from "node:url";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const SRC = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
  "src"
);

// Add an extension when the specifier has none (TS projects omit it).
function withExtension(abs) {
  for (const ext of ["", ".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.tsx"]) {
    const candidate = abs + ext;
    if (existsSync(candidate) && !candidate.endsWith(path.sep)) return candidate;
  }
  return abs;
}

export async function resolve(specifier, context, nextResolve) {
  // Next.js ships its own module resolution; the boundary components only need
  // a plain anchor, so tests use a small stub.
  if (specifier === "next/link") {
    return nextResolve(new URL("./stubs/next-link.mjs", import.meta.url).href, context);
  }
  if (specifier.startsWith("@/")) {
    const target = path.join(SRC, specifier.slice(2));
    return nextResolve(pathToFileURL(withExtension(target)).href, context);
  }
  return nextResolve(specifier, context);
}
