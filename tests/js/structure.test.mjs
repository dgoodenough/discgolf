/* The shape docs/CLAUDE.md describes: layered imports, everything preloaded,
   and every name imported really exported. */
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { parse } from "acorn";
import { analyze } from "eslint-scope";
import { DOCS } from "./bundles.mjs";

const read = (f) => readFileSync(path.join(DOCS, f), "utf8");
const seen = new Map();                      // file -> [{ from, names }]
(function walk(file) {
  if (seen.has(file)) return;
  const found = [...read(file).matchAll(/^import\s+(?:\{([^}]*)\}\s+from\s+)?"([^"]+)";/gm)]
    .map((m) => ({ names: (m[1] || "").split(",").map((s) => s.trim().split(/\s+as\s+/)[0]).filter(Boolean),
      from: path.posix.join(path.posix.dirname(file), m[2]) }));
  seen.set(file, found);
  found.forEach((i) => walk(i.from));
})("app.js");

test("every import exists and is exported", () => {
  for (const [file, imports] of seen) for (const { from, names } of imports) {
    const src = read(from);
    const out = new Set([...src.matchAll(/^export\s*\{([^}]*)\}/gm)].flatMap((m) => m[1].split(",").map((s) => s.trim())));
    for (const m of src.matchAll(/^export\s+(?:async\s+)?(?:const|function|let|class)\s+(\w+)/gm)) out.add(m[1]);
    for (const n of names) assert.ok(out.has(n), `${file} imports ${n}, which ${from} does not export`);
  }
});

/* A name nothing defines is only an error when its line runs, which may be a
   setting no test tries: a home in the Tour planner once was. */
const BROWSER = new Set(`AbortController Blob Event Response Error Headers Request URL Worker addEventListener caches
  cancelAnimationFrame clearInterval clearTimeout console customElements devicePixelRatio dispatchEvent document fetch
  getComputedStyle history innerWidth innerHeight localStorage location matchMedia navigator performance
  requestAnimationFrame scrollTo scrollX scrollY self sessionStorage setInterval setTimeout window CustomEvent
  IntersectionObserver ResizeObserver MutationObserver DOMParser TextDecoder TextEncoder structuredClone
  queueMicrotask`.split(/\s+/));
test("no module uses a name nothing defines", () => {
  for (const file of [...seen.keys(), "js/theme.js", "js/tourplan-worker.js", "sw.js"]) {
    const tree = parse(read(file), { ecmaVersion: 2024, sourceType: "module", locations: true, ranges: true });
    const { globalScope } = analyze(tree, { ecmaVersion: 2024, sourceType: "module" });
    const loose = globalScope.through.map((r) => r.identifier).filter((x) => !BROWSER.has(x.name) && !(x.name in globalThis));
    assert.deepEqual(loose.map((x) => `${file}:${x.loc.start.line} ${x.name}`), []);
  }
});

test("imports only reach downward", () => {
  const done = new Set();
  const visit = (file, trail) => {
    assert.ok(!trail.includes(file), `a cycle: ${[...trail, file].join(" -> ")}`);
    if (done.has(file)) return;
    seen.get(file).forEach((i) => visit(i.from, [...trail, file]));
    done.add(file);
  };
  visit("app.js", []);
  for (const f of ["js/core.js", "js/seasons.js", "js/geo.js", "js/tourplan-search.js"]) {
    assert.deepEqual(seen.get(f), [], `${f} must import nothing`);
  }
});

test("index.html preloads every module app.js reaches, and nothing else", () => {
  const preloaded = [...read("index.html").matchAll(/rel="modulepreload" href="([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(preloaded.sort(), [...seen.keys()].filter((f) => f !== "app.js").sort());
});

test("the pages' own files are all there", () => {
  for (const page of ["index.html", "how-it-works.html"]) {
    for (const [, url] of read(page).matchAll(/(?:href|src)="([^"#?]+)[^"]*"/g)) {
      if (!/^(https?:|\/\/|mailto:|data:|data\/)/.test(url)) assert.ok(existsSync(path.join(DOCS, url)), `${page}: ${url}`);
    }
  }
});
