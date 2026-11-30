/**
 * Load hook: compile `.tsx` to JS so the built-in test runner can import React
 * components. Uses the TypeScript compiler the project already depends on — no
 * new package and no test framework.
 *
 * Default: classic JSX transformed to `React.createElement`, which suits
 * `react-dom/server` rendering. Module specifiers are left untouched so the
 * `@/…` alias hook still sees them.
 */

import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";

let ts = null;
async function compiler() {
  if (!ts) {
    const mod = await import("typescript");
    ts = mod.default ?? mod;
  }
  return ts;
}

export async function load(url, context, nextLoad) {
  if (!url.endsWith(".tsx")) return nextLoad(url, context);

  const source = await readFile(fileURLToPath(url), "utf8");
  const typescript = await compiler();
  const out = typescript.transpileModule(source, {
    fileName: path.basename(fileURLToPath(url)),
    compilerOptions: {
      target: typescript.ScriptTarget.ES2022,
      module: typescript.ModuleKind.ESNext,
      jsx: typescript.JsxEmit.ReactJSX,
      esModuleInterop: true,
      verbatimModuleSyntax: false,
    },
  });
  return { format: "module", source: out.outputText, shortCircuit: true };
}
