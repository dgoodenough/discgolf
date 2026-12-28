/* The site in a real browser: docs/ as it stands, over one moment's bundles. */
import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import path from "node:path";
import { BUNDLES, DOCS } from "./bundles.mjs";

const require = createRequire(import.meta.url);
function playwright() {
  for (const name of ["playwright-core", "playwright"]) {
    try { return require(name); } catch (e) { if (e.code !== "MODULE_NOT_FOUND") throw e; }
  }
  throw new Error("Playwright is missing: npm ci --prefix tests/js");
}
/* BROWSER_CHANNEL=chrome drives an installed Chrome, as CI does. */
export const launch = () => playwright().chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined });

const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
  ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".xml": "text/xml" };

/* docs/ at /, with data/ coming from the moment's bundles, or from `swap`
   ({ "liveodds.json": "/another/file" }). */
export async function serve(moment, swap = {}) {
  const server = createServer((req, res) => {
    let url = decodeURIComponent(new URL(req.url, "http://x").pathname);
    if (url === "/") url = "/index.html";
    const data = url.startsWith("/data/") && url.slice(6);
    const file = !data ? path.join(DOCS, url) : swap[data] || path.join(BUNDLES, moment, data);
    if (!existsSync(file) || !statSync(file).isFile()) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { "content-type": TYPES[path.extname(file)] || "application/octet-stream" });
    createReadStream(file).pipe(res);
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${server.address().port}/`,
    close: () => { server.closeAllConnections(); return new Promise((ok) => server.close(ok)); } };
}

export const DESKTOP = { viewport: { width: 1280, height: 900 } };
export const PHONE = { viewport: { width: 390, height: 664 }, isMobile: true, hasTouch: true };
export const NARROW = { ...PHONE, viewport: { width: 360, height: 640 } };       // most Android phones

/* A page that keeps a list of everything that went wrong on it, including any
   request to somewhere other than this site (the page counter aside). */
export async function open(browser, site, options = DESKTOP) {
  const context = await browser.newContext({ serviceWorkers: "block", ...options });
  await context.route((u) => !u.href.startsWith(site.url), (route) => {
    if (new URL(route.request().url()).host === "gc.zgo.at") return route.fulfill({ contentType: "text/javascript", body: "" });
    page.wrong.push(`asked for ${route.request().url()}`);
    return route.abort();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(10_000);
  page.wrong = [];
  page.on("pageerror", (e) => page.wrong.push(`error: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error") page.wrong.push(`console: ${m.text()} ${m.location().url}`); });
  return page;
}
