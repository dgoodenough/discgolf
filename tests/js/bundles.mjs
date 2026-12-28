/* The bundles tests/js/make_bundles.py wrote, and a seeded Math.random. */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
export const DOCS = path.join(ROOT, "docs");
export const BUNDLES = process.env.SITE_BUNDLES && path.resolve(process.env.SITE_BUNDLES);
export const MOMENTS = ["preseason", "live", "playoffs"];
if (!BUNDLES) {
  throw new Error("set SITE_BUNDLES to a directory filled by: python -m pytest tests/js/make_bundles.py");
}

export const bundle = (file) => JSON.parse(readFileSync(path.join(BUNDLES, file), "utf8"));

/* The simulations draw from Math.random. Seeded, a test that passes always does. */
export function seed(n = 1) {
  let a = n >>> 0;
  Math.random = () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
