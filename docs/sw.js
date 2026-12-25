/* The service worker: a fallback, never a source of truth.

   Two caches, two rules.

   CODE (the pages, scripts and styles) is NETWORK-FIRST. Every request goes to
   the network exactly as it would with no worker here — the browser's HTTP
   cache and Pages' ten-minute max-age included — and the response is copied
   into the cache on the way through. The copy is served only when the
   network fails outright. Cache-first or stale-while-revalidate for code
   would be faster on a bad connection, but it would mean a deploy reaches a
   reader one visit late, and a page assembled from a mix of an old cached
   module and a new fetched one (the import graph is thirteen files) is
   a failure no test here would catch. Network-first cannot pin anyone to
   stale code: online, the worker is a pass-through. It costs nothing on a
   good connection and the whole site on no connection, which is the case
   the cache is for.

   DATA (data/*.json) is fetched exactly as the page asked, cache-buster and
   all — see `bust` in js/core.js: Pages caches JSON at the edge for ten
   minutes, and a busted URL is the only way past it. A good response is
   stored under its path with the query stripped, so the cache always holds
   the last good copy of each file. On a network failure that copy is served,
   marked `x-dgpt-offline`, so pages that know nothing of the cache (the
   planners, the 2027 tabs) still open offline, while js/core.js — which
   races the network against the cache itself, so it can paint the copy
   *before* a slow network gives up — can tell a copy from a fresh answer.

   A 4xx passes straight through: an older publish has no `<div>.core.json`,
   and the page must see that 404 to fall back to the whole bundle.

   ARCHIVE (archive/**: a finished season's frozen bundles and rules page,
   js/seasons.js) is the one CACHE-FIRST path, in a cache of its own. Those
   files never change once a season is archived, so the network adds nothing
   but latency, and a reader who opened 2026 once can reopen it with no signal.
   The page asks for them as `?v=<rev>` and they are stored under the whole
   URL, query included: correcting a frozen file means bumping that season's
   `rev` in js/seasons.js, which is a URL this cache has never seen. Keys are
   paths under `archive/<year>/`, so no season's file can answer for another's,
   and none can answer for the live `data/` files either.

   Updating: the worker is registered with updateViaCache "none", so a change
   to this file is picked up on the next navigation; skipWaiting + claim put
   it in charge at once, and activate drops every cache not named below. Bump
   VERSION when the caching rules change. To retire the worker entirely, ship
   a sw.js that unregisters itself — never delete the file, or the installed
   one keeps running until the browser gives up on it. */

const VERSION = "v1";
const CODE = `dgpt-code-${VERSION}`;
const DATA = `dgpt-data-${VERSION}`;
// its own version: adding it changed no rule for the other two, so their
// copies (a reader's offline bundle) survive this release
const ARCHIVE = "dgpt-archive-v1";
const SCOPE = new URL(self.registration.scope).pathname;   // "/discgolf/" on Pages

/* Pre-cache the shell on install, so a first visit already survives a reload
   with no signal. The file list is read off index.html's own stylesheet,
   modulepreload and script tags rather than kept here as a second copy that
   drifts — docs/CLAUDE.md already requires every module to be preloaded. */
self.addEventListener("install", (event) => {
  self.skipWaiting();
  event.waitUntil((async () => {
    const cache = await caches.open(CODE);
    const index = await fetch(SCOPE, { cache: "no-cache" });
    if (!index.ok) return;
    const html = await index.clone().text();
    await cache.put(SCOPE, index);
    // relative paths only: "//gc.zgo.at/count.js" is someone else's file
    const refs = [...html.matchAll(/(?:href|src)="(?!\/)([^"#?:]+\.(?:js|css))"/g)].map((m) => m[1]);
    await Promise.all([...new Set(refs)].map(async (ref) => {
      try {
        const r = await fetch(new URL(ref, self.registration.scope), { cache: "no-cache" });
        if (r.ok) await cache.put(new URL(ref, self.registration.scope).pathname, r);
      } catch { /* the runtime pass picks it up next visit */ }
    }));
  })().catch(() => {}));
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keep = new Set([CODE, DATA, ARCHIVE]);
    for (const name of await caches.keys()) {
      if (name.startsWith("dgpt-") && !keep.has(name)) await caches.delete(name);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  // the analytics script and every other origin are none of our business
  if (url.origin !== self.location.origin || !url.pathname.startsWith(SCOPE)) return;
  if (url.pathname.startsWith(`${SCOPE}archive/`)) { event.respondWith(archived(event, req)); return; }
  const isData = url.pathname.startsWith(`${SCOPE}data/`) && url.pathname.endsWith(".json");
  event.respondWith(isData ? data(event, req, url) : code(event, req, url));
});

// navigations to the site root and to index.html are one page
const keyOf = (url) => (url.pathname === `${SCOPE}index.html` ? SCOPE : url.pathname);

async function code(event, req, url) {
  try {
    const resp = await fetch(req);
    if (resp.ok && resp.type === "basic") {
      const copy = resp.clone();
      event.waitUntil(caches.open(CODE).then((c) => c.put(keyOf(url), copy)));
    }
    return resp;
  } catch (err) {
    const hit = await caches.match(keyOf(url), { cacheName: CODE });
    if (hit) return hit;
    throw err;
  }
}

async function archived(event, req) {
  // a navigation to the frozen rules page may carry a #fragment; the cache
  // key is the URL without it (the Request already drops it)
  const hit = await caches.match(req.url, { cacheName: ARCHIVE });
  if (hit) return hit;
  const resp = await fetch(req);
  if (resp.ok && resp.type === "basic") {
    const copy = resp.clone();
    event.waitUntil(caches.open(ARCHIVE).then((c) => c.put(req.url, copy)));
  }
  return resp;
}

async function data(event, req, url) {
  let resp = null;
  try {
    resp = await fetch(req);
    if (resp.ok) {
      const copy = resp.clone();
      event.waitUntil(caches.open(DATA).then((c) => c.put(url.pathname, copy)));
      return resp;
    }
    if (resp.status < 500) return resp;   // a 404 means "not published": say so
  } catch { /* offline: fall through to the copy */ }
  const hit = await caches.match(url.pathname, { cacheName: DATA });
  if (!hit) return resp || Response.error();
  const headers = new Headers(hit.headers);
  headers.set("x-dgpt-offline", "1");
  return new Response(hit.body, { status: 200, headers });
}
