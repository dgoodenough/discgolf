/* Shared foundation: the one `state` object, the DOM helper, every display
   formatter, and the bundle loader.

   Nothing here knows what a view is, and nothing here imports anything — that
   is the rule that keeps this module at the bottom of the graph. A formatter
   earns its place here once a second module needs it; one with a single caller
   stays next to that caller. */

const state = { season: null, div: "mpo", view: "forecast", data: {}, sort: { key: "p_champ", dir: "desc" },
                colsMode: "auto", permalink: null, moverWin: "week", moversOpen: false,
                cloudMode: "chart", lev: {}, raceAxis: "time", raceWin: null,
                // the event picked on the Event odds tab (a PDGA event id), or
                // null for the one on now, else the last one played
                raceEvent: null,
                // the head-to-head pair, per division: a PDGA number picked in
                // MPO means nothing in the FPO list, so the panel validates
                // what it restores against the division it is drawing
                h2h: {},
                // the experimental tabs load their own bundles and keep their
                // own sort, so switching tabs never disturbs the forecast table
                proj: {}, projSort: {},
                // the drop-in what-if's sliders, per division: the two have
                // different rating ranges, so one shared setting would land a
                // 1030 MPO reader at the top of the FPO field
                whatif: {},
                // per division, set while the page shows a cached bundle and
                // the fresh one is still on its way: { fresh, offline }
                stale: {} };
// `season` is null for the live season and the year of an archived one
// (js/seasons.js); `data`, `stale`, `movers` and `race` belong to whichever
// season is on screen and are swapped by `setSeason`.

/* ---------- app state in the URL ----------

   The hash addresses the page: season, division, view, the table's sort, and
   the open player row.

     #mpo-75412                 MPO table, that player's row open (the original
                                permalink, unchanged)
     #fpo                       FPO table
     #fpo/race                  FPO, Event odds tab
     #fpo/race?event=96417      the same, on an event picked there
     #mpo?sort=p_cut.asc        MPO table sorted by Auto Bid, ascending
     #mpo-75412?sort=p_cut.asc  both
     #2026                      the archived 2026 season, MPO table
     #2026/fpo/race             the same grammar after a four-digit year
     #2026/mpo-75412            a 2026 permalink

   No year means the live season, so every link made before the archive
   existed keeps meaning what it meant — the live forecast, whatever year that
   now is. A year is carried as a number; `app.js` checks it against
   js/seasons.js and treats an unknown one (or the live year itself) as live.

   The default state (live, MPO, forecast, Cup descending, no row) is no hash
   at all. A view name is carried as an opaque string here — this module does
   not know what views exist — and `app.js` drops one it does not recognise.
   Same for a sort key: the table falls back to its first column for one it
   lacks. */
const DEFAULT_SORT = { key: "p_champ", dir: "desc" };

function readHash(hash = location.hash) {
  const m = hash.match(/^#(?:(\d{4})(?=\/|\?|$)\/?)?(?:(mpo|fpo)(?:-(\d+))?(?:\/([a-z]+))?)?(?:\?(.*))?$/);
  if (!m || (!m[1] && !m[2])) return null;
  const q = new URLSearchParams(m[5] || "");
  const s = (q.get("sort") || "").match(/^(\w+)\.(asc|desc)$/);
  return { season: m[1] ? +m[1] : null, div: m[2] || "mpo", pdga: m[3] ? +m[3] : null,
           view: m[3] ? "forecast" : m[4] || "forecast",
           sort: s ? { key: s[1], dir: s[2] } : { ...DEFAULT_SORT },
           ...(/^\d+$/.test(q.get("event") || "") ? { event: +q.get("event") } : {}) };
}

function hashFor(pdga = null) {
  const view = pdga ? "forecast" : state.view;
  const sorted = view === "forecast"
    && (state.sort.key !== DEFAULT_SORT.key || state.sort.dir !== DEFAULT_SORT.dir);
  const yr = state.season ? `${state.season}` : "";
  const rest = state.div === "mpo" && view === "forecast" && !pdga ? ""
    : `${state.div}${pdga ? `-${pdga}` : ""}${view !== "forecast" ? `/${view}` : ""}`;
  const q = sorted ? `?sort=${state.sort.key}.${state.sort.dir}`
    : view === "race" && state.raceEvent ? `?event=${state.raceEvent}` : "";
  if (!yr && !rest && !q) return "";
  // live with a sort only still needs a division, or the hash would not parse
  return `#${yr}${yr && rest ? "/" : ""}${!yr && !rest ? state.div : rest}${q}`;
}

/* Mirror `state` into the URL. A tab, division or season change is a step a
   reader expects Back to undo, so it pushes; a sort or a row opening refines
   the page they are on, so it replaces rather than filling the history. */
function writeHash({ pdga = null, push = false } = {}) {
  const url = location.pathname + location.search + hashFor(pdga);
  if (url === location.pathname + location.search + location.hash) return;
  history[push ? "pushState" : "replaceState"](null, "", url);
}

{
  const h = readHash();
  if (h) {
    state.season = h.season; state.div = h.div; state.view = h.view;
    state.sort = h.sort; state.permalink = h.pdga; state.raceEvent = h.event || null;
  }
}

/* ---------- seasons ----------

   The live season reads `data/<file>`, cache-busted (below). An archived one
   reads `<base>data/<file>?v=<rev>` from the entry js/seasons.js gives it:
   the same file names, frozen, never busted — they never change, so the
   browser and the service worker may keep them as long as they like, and
   `rev` is the escape hatch if one is ever corrected.

   Each season keeps its own bundles in memory, so switching back and forth
   costs nothing after the first load and a bundle of one season can never be
   drawn under the other's header. `setSeason` swaps the store; this module
   is told the entry rather than importing the manifest, so it still imports
   nothing. */
let archive = null;               // the js/seasons.js entry on screen, or null
const stores = {};

function storeKey() { return archive ? String(archive.season) : "live"; }

function setSeason(entry) {
  const cur = stores[storeKey()];
  if (cur) { cur.movers = state.movers; cur.race = state.race; }
  archive = entry || null;
  state.season = archive ? archive.season : null;
  const key = storeKey();
  const next = stores[key] || (stores[key] = { data: {}, stale: {}, movers: undefined, race: undefined });
  state.data = next.data;
  state.stale = next.stale;
  state.movers = next.movers;
  state.race = next.race;
}
{
  // start on the live store; the year the hash asked for (read above) stays
  // in state.season until app.js checks it against the manifest
  const asked = state.season;
  setSeason(null);
  state.season = asked;
}

/* Where a site-relative data path ("data/mpo.json") is fetched from in the
   season on screen. Every bundle read goes through this. */
const src = (path) => (archive ? `${archive.base}${path}?v=${archive.rev}` : bust(path));
const $ = (sel) => document.querySelector(sel);
// ISO-3166 alpha-2 -> regional-indicator flag emoji (renders as boxed letters
// on Windows, which have no flag glyphs — an acceptable country-code fallback)
const flagEmoji = (cc) =>
  (cc && cc.length === 2)
    ? String.fromCodePoint(...[...cc.toUpperCase()].map((ch) => 0x1f1e6 + ch.charCodeAt(0) - 65))
    : "";
const fmtPts = (x) => (Math.round(x * 100) / 100).toLocaleString("en-US");
/* Displayed precision.

   The extremes are exact facts about the simulation and keep their old
   handling: exactly 1.0 / 0.0 (no failures, or none at all) reads as a hard
   lock, while a value that merely rounds to an extreme stays >99.9% / <0.1%.

   The middle of the range is deliberately coarser than it was. A tenth of a
   percent is inside what this model can actually resolve — the score model's
   variance term is a single pooled constant (notes/MODEL_IDEAS.md item 1), and
   the cutline replay carries about half a point of Monte Carlo noise run to
   run — so "41.3%" claimed a precision nothing behind it supports. Above 10%
   the display is a whole percent. Below it a tenth still earns its place,
   because there 2.1% and 2.9% differ by 40% of a longshot's season rather than
   by a rounding artifact.

   `fmtPctExact` keeps the unrounded number for the expanded row, which is
   where the exact value stays one tap away. */
const fmtPct = (x) =>
  x >= 0.999995 ? "100%"
  : x >= 0.9995 ? ">99.9%"
  // anything else under 1 would round to "100%" below and read as certain
  // (and sort above a ">99.9%" it is behind): say ">99%" instead
  : x >= 0.995 ? ">99%"
  : x <= 0.000005 ? "0%"
  : x < 0.0005 ? "<0.1%"
  : x < 0.0995 ? (x * 100).toFixed(1) + "%"
  : Math.round(x * 100) + "%";
const fmtPctExact = (x) => (x * 100).toFixed(2) + "%";

// GitHub Pages serves data/*.json with Cache-Control: max-age=600 and caches
// it at the CDN edge, so a fresh refresh could sit up to 10 min behind its own
// data — and a browser hard-refresh can't force past the edge. A per-load
// query string makes every page load a URL the edge has never cached, so the
// site always shows the newest published data. (These files re-fetch only on
// page load; within a session state.data/state.movers cache them in memory.)
const bust = (path) => `${path}?t=${Date.now()}`;

/* ---------- the division bundle: split, cached, revalidated ----------

   export.py writes each division three ways: `<div>.core.json`, what the
   table paints from (~40% of the bytes); `<div>.detail.json`, the
   per-simulation cutlines and per-player distributions, fetched by
   `loadDetail` only when a reader opens a row, the "What's left" tab, or a
   sparkline column; and `<div>.json`, the whole thing, which an older publish
   carries alone. Every path below falls back to it.

   The network fetch is always cache-busted (above). What `sw.js` adds is a
   copy of the last good response of each file in Cache Storage. If the
   network has not answered within GRACE_MS, the page paints from that copy,
   `state.stale[div]` says so (app.js shows "showing 8:41 PM, reconnecting"),
   and the fresh bundle replaces it the moment it lands — announced with a
   `dgpt:bundle` event, since only the shell knows how to re-render. A fast
   connection never sees the copy at all, so the banner does not flash on
   every load. */
const GRACE_MS = 600;
const OFFLINE = "dgpt-offline";

/* The service worker answers a failed data fetch from its cache and marks the
   answer, so pages that know nothing of the cache (the planners, the 2027
   tabs) still work offline. The loaders here want to know the difference, so
   for them a marked answer counts as no answer. */
async function fetchJson(path) {
  const r = await fetch(src(path));
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  if (r.headers.get("x-dgpt-offline")) throw new Error(OFFLINE);
  return r.json();
}

async function readCached(paths) {
  if (!("caches" in self)) return null;
  for (const p of paths) {
    try {
      const at = archive ? `${archive.base}${p}` : p;
      const hit = await caches.match(new URL(at, location.href).href, { ignoreSearch: true });
      if (hit) return await hit.json();
    } catch { /* an unreadable copy is no copy */ }
  }
  return null;
}

/* Network if it answers within the grace period; otherwise the cached copy
   now and the network's answer as `fresh` later. With no copy, it waits for
   the network however long it takes, which is what the page did before. */
async function swr(net, cachePaths) {
  const settled = net.then((v) => ({ v }), (e) => ({ e }));
  const first = await Promise.race([settled, new Promise((r) => setTimeout(r, GRACE_MS))]);
  if (first && !first.e) return { value: first.v, fresh: null };
  const cached = await readCached(cachePaths);
  if (cached) return { value: cached, fresh: net };
  return { value: await net, fresh: null };
}

/* A core bundle moves each banked result's event name and class into one
   `event_names` map; put them back, so nothing downstream knows the bundle
   was split. A whole bundle passes through untouched. */
function rehydrate(b) {
  const names = b.event_names;
  if (names) {
    for (const p of b.players) {
      for (const x of p.banked) {
        const n = names[x.tid];
        x.event = n ? n[0] : String(x.tid);
        x.cls = n ? n[1] : "";
      }
    }
  }
  return b;
}

const hasDetail = (d) => Array.isArray(d.cutline);

async function fetchBundle(div) {
  // an archive frozen as whole bundles has no core to try
  if (archive && archive.split === false) return rehydrate(await fetchJson(`data/${div}.json`));
  try { return rehydrate(await fetchJson(`data/${div}.core.json`)); }
  catch {
    // a publish from before the split has no core file; offline, neither
    // answers and the second error is the one worth reporting
    return rehydrate(await fetchJson(`data/${div}.json`));
  }
}

function revalidate(div, fresh) {
  // the season's own store, captured now: the reader may have switched
  // seasons by the time the network answers
  const { data, stale } = state;
  stale[div] = { fresh, offline: false };
  fresh.then((b) => {
    if (stale[div]?.fresh !== fresh) return;
    delete stale[div];
    data[div] = b;
    if (data === state.data) dispatchEvent(new CustomEvent("dgpt:bundle", { detail: { div } }));
  }, () => {
    if (stale[div]?.fresh !== fresh) return;
    stale[div].offline = true;
    if (data === state.data) dispatchEvent(new CustomEvent("dgpt:bundle", { detail: { div, offline: true } }));
  });
}

// back online: try again for every division still showing a cached copy
addEventListener("online", () => {
  for (const div of Object.keys(state.stale)) {
    state.movers = state.race = undefined;
    revalidate(div, fetchBundle(div));
  }
});

async function loadDiv(div) {
  const jobs = [];
  const data = state.data;   // this season's store, whatever is on screen later
  if (!data[div]) {
    jobs.push(swr(fetchBundle(div), [`data/${div}.core.json`, `data/${div}.json`]).then((r) => {
      data[div] = rehydrate(r.value);   // a cached copy is raw JSON
      if (r.fresh && data === state.data) revalidate(div, r.fresh);
    }));
  }
  // absent until the pipeline has recorded a live event; the tab has its own
  // empty state rather than the page failing to render without it
  const season = state.season;
  const put = (key, v) => {
    if (state.season === season) state[key] = v;
    else stores[season ? String(season) : "live"][key] = v;
  };
  for (const [key, path] of [["movers", "data/movers.json"], ["race", "data/liveodds.json"]]) {
    if (state[key] !== undefined) continue;
    jobs.push(swr(fetchJson(path), [path]).then((r) => {
      put(key, r.value);
      if (r.fresh) r.fresh.then((v) => put(key, v), () => {});
    }, () => put(key, null)));
  }
  await Promise.all(jobs);
  return data[div];
}

/* The detail half, merged into the bundle the caller already holds, once per
   bundle. Resolves with that same object, now carrying `cutline`,
   `cutline2` and every player's `hist` / `strokes`.

   The two halves are fetched minutes apart and a refresh can land in
   between, so the detail is checked against the core's `generated` stamp.
   On a mismatch (or a missing detail file) the whole `<div>.json` is the
   self-consistent source: its distributions are merged in so the caller can
   go on, and if it is newer than what is on screen it becomes the bundle and
   the page is told to re-render. */
const detailJobs = new WeakMap();

// what the core leaves out for the hundreds of players who could turn up
// but weren't on tour (export.DETAIL_POOL_FIELDS)
const POOL_DETAIL = ["att", "course_shift"];

function mergeDetail(d, det) {
  d.cutline = det.cutline;
  d.cutline2 = det.cutline2;
  for (const p of d.players) {
    p.hist = (det.hist && det.hist[p.pdga]) || p.hist || [];
    p.strokes = (det.strokes && det.strokes[p.pdga]) || p.strokes || [];
    if (p.pool) {
      for (const k of POOL_DETAIL) if (det[k] && det[k][p.pdga]) p[k] = det[k][p.pdga];
    }
  }
}

const detailOf = (full) => ({
  cutline: full.cutline, cutline2: full.cutline2,
  hist: Object.fromEntries(full.players.map((p) => [p.pdga, p.hist])),
  strokes: Object.fromEntries(full.players.map((p) => [p.pdga, p.strokes])),
  ...Object.fromEntries(POOL_DETAIL.map((k) =>
    [k, Object.fromEntries(full.players.filter((p) => p.pool && p[k]).map((p) => [p.pdga, p[k]]))])),
});

function loadDetail(d) {
  if (hasDetail(d)) return Promise.resolve(d);
  if (detailJobs.has(d)) return detailJobs.get(d);
  const div = d.meta.division.toLowerCase();
  const stamp = d.meta.generated;
  const job = (async () => {
    const detPath = `data/${d.detail || `${div}.detail.json`}`;
    let det = null;
    try { det = await fetchJson(detPath); }
    catch { det = await readCached([detPath]); }
    if (det && det.generated === stamp) { mergeDetail(d, det); return d; }
    let full = null;
    try { full = rehydrate(await fetchJson(`data/${div}.json`)); }
    catch { const c = await readCached([`data/${div}.json`]); full = c && rehydrate(c); }
    if (!full || !hasDetail(full)) {
      // nothing self-consistent to be had: a detail from another refresh is
      // still the right shape and minutes apart, so it beats nothing
      if (det) { mergeDetail(d, det); return d; }
      throw new Error(`no detail for ${div}`);
    }
    mergeDetail(d, detailOf(full));
    if (full.meta.generated !== stamp && state.data[div] === d) {
      state.data[div] = full;
      dispatchEvent(new CustomEvent("dgpt:bundle", { detail: { div } }));
    }
    return d;
  })();
  detailJobs.set(d, job);
  job.catch(() => detailJobs.delete(d));   // let a later tap retry
  return job;
}

/* What the two playoff events are called, for column labels and copy.

   2026's playoffs were the Green Mountain Championship and the MVP Open, and
   the bundle's `gmc_*` / `mvp_*` fields are named after them. From 2027 the
   playoffs are other events (Ivy Hill, then Kansas City), so a bundle that
   carries `meta.playoffs` — `[{ role: "playoff1" | "playoff2", short, name }]`,
   in order — names them itself; one without it is a 2026 bundle and keeps the
   2026 names. `p1`/`p2` are short labels (column headers), `p1Name`/`p2Name`
   read in a sentence, `bid` is the Cup route the second playoff opens. */
function playoffNames(meta) {
  const pl = Array.isArray(meta && meta.playoffs) ? meta.playoffs : [];
  const pick = (role, i) => pl.find((p) => p && p.role === role) || pl[i] || null;
  const a = pick("playoff1", 0), b = pick("playoff2", 1);
  const p1 = (a && a.short) || "GMC", p2 = (b && b.short) || "MVP";
  return {
    p1, p2,
    p1Name: a ? a.name || a.short : "the Green Mountain Championship",
    p2Name: b ? b.name || b.short : "the MVP Open",
    // the 2026 prose said "GMC" and "the MVP Open"; a new bundle says what it says
    p1Ref: a ? a.short || a.name : "GMC",
    p2Ref: b ? b.short || b.name : "the MVP Open",
    bid: `${p2} Bid`,
    named: !!(a || b),
  };
}

const fmtDShort = (iso) => `${+iso.slice(5, 7)}/${+iso.slice(8, 10)}`;

/* How a Cup starting score reads: negatives as strokes under, 0 as even. */
function fmtStroke(v) { return v < 0 ? `\u2212${-v}` : "E"; }

function ordinal(n) {
  const s = ["th", "st", "nd", "rd"], v = n % 100;
  return n + (s[(v - 20) % 10] || s[v] || s[0]);
}


/* Last successful standings update. meta.generated is written only after a
   refresh completes, so it dates the numbers rather than the page load.

   Bundles published before the UTC fix carry a naive timestamp stamped by a
   UTC runner; a bare one is therefore read as UTC, not as the viewer's local
   time, which would otherwise shift the age by their whole offset. */
function updatedAt(meta) {
  const s = meta.generated;
  return new Date(/([+-]\d\d:?\d\d|Z)$/.test(s) ? s : s + "Z");
}

const agoText = (mins) =>
  mins < 1 ? "just now"
  : mins < 60 ? `${mins} min ago`
  : mins < 48 * 60 ? `${Math.floor(mins / 60)}h ${mins % 60}m ago`
  : `${Math.floor(mins / 1440)} days ago`;

/* Trip formatters, shared by the two planner tabs. Dates are ISO strings,
   durations whole minutes. */
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dParts = (iso) => { const [, m, d] = iso.split("-").map(Number); return [m, d]; };
function dateRange(a, b) {
  const [m1, d1] = dParts(a), [m2, d2] = dParts(b);
  if (a === b) return `${MON[m1 - 1]} ${d1}`;
  return m1 === m2 ? `${MON[m1 - 1]} ${d1}–${d2}` : `${MON[m1 - 1]} ${d1}–${MON[m2 - 1]} ${d2}`;
}
const hm = (min) => (min < 60 ? `${min}m` : `${Math.floor(min / 60)}h ${String(min % 60).padStart(2, "0")}m`);
const hrs = (min) => (min / 60).toFixed(min < 600 ? 1 : 0) + " h";
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;

export { $, DEFAULT_SORT, agoText, bust, dateRange, esc, flagEmoji, fmtDShort, fmtPct, fmtPctExact, fmtPts, fmtStroke, hasDetail, hm, hrs, loadDetail, loadDiv, ordinal, playoffNames, plural, readHash, setSeason, src, state, storeKey, updatedAt, writeHash };
