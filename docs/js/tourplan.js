/* The Tour planner tab: where to base a 2027 driving trip, and which trip.

   Everything here is a shortest-path search over the published 2027 schedule
   and a town-to-town matrix of real road times, both shipped in
   data/tourplan.json by dgpt/tourplan.py. Nothing is simulated: every number
   on the tab is a sum of drive legs a reader could check on a map.

   The question has six knobs and one answer per home town:

     events     which slice of the calendar a player can enter — Elite Series
                plus Majors (a tour card), that plus every A-tier, or A-tiers
                only (no tour card)
     style      "home base": drive home after every event and out again to the
                next; "road trip": event to event, home only at the end
     played     how many events the trip plays: Elite Series and Majors, or
                A-tiers in the A-tiers-only slice
     a-tiers    with everything in play, how many A-tiers to add to those.
                The tour events come first when weekends run short, as they
                do for a touring pro; the A-tiers fill the gaps
     on road    how many weekends the trip spans, first event to last. The
                difference is the trip's weekends off, spent wherever the
                calendar makes the driving cheapest; equal is back-to-back
     home       optional: one place's trips instead of the best town's. Any
                ZIP, town or address (homefind.js); a home that is not a
                routed town gets estimated legs to the nearest few routed
                towns plus their real road times on (`homeGeom`)

   and one alternate mode: "+ Likely repeats" adds the bundle's `likely`
   events — A-tiers held the two previous years that aren't on the 2027
   schedule yet (dgpt/repeats.py) — marked as such wherever they appear.
   Their venues may have no real road times (`est`): legs to those are the
   Am planner's straight-line estimate, shown with "~", and those towns are
   home bases only in that mode.

   The search lives in tourplan-search.js, which has no imports so the ranking
   can run in tourplan-worker.js; this module is the controls, the worker
   plumbing and the rendering. */

import { $, bust, dateRange, esc, hm, hrs, plural } from "./core.js";
import { tipAttrs } from "./tooltip.js";
import { km } from "./geo.js";
import { finderHtml, pointLabel, wireFinder } from "./homefind.js";
import { drawMap, resetView } from "./planmap.js";
import { DRIVE_HOURS_PER_DAY, MIN_LEN, clampQuery, isHome, rank, tripsFrom } from "./tourplan-search.js";

const SETS = [
  ["tour", "Elite + Majors", "Tour-card schedule: DGPT Elite Series stops and the PDGA Majors"],
  ["all", "Elite + Majors + A-tiers", "Everything open to a touring pro with a card"],
  ["atier", "A-tiers only", "No tour card: A-tier events only (JomezPro stops are A-tiers)"],
];
const STYLES = [
  ["hub", "Home base", "Drive home after every event, and out again to the next"],
  ["road", "Road trip", "Drive event to event; home only at the start and the end"],
];
const CALS = [
  ["0", "Sanctioned", "Only events on the 2027 schedule"],
  ["1", "+ Likely repeats", "Also A-tiers held the last two years that aren't on the 2027 schedule yet"],
];
const ALT_TRIPS = 5;
/* Show "working" only if an answer takes longer than this; most settings
   come back well inside it and a flash of status text would be noise. */
const BUSY_MS = 150;

/* n: the events played, less the A-tiers added to them (`atiers`, in play
   only when the set is "all"). home: a venue index, or null for the best home base; custom: a home that
   is not a routed town ({ label, lat, lon }), which wins over `home`. */
const cfg = { set: "all", style: "hub", n: 4, atiers: 1, weeks: 6, home: null, custom: null, likely: false };
const HOME_KEY = "tourplan.home";
let bundle;  // undefined = not fetched yet, null = fetch failed

async function loadTour() {
  if (bundle === undefined) {
    try {
      const r = await fetch(bust("data/tourplan.json"));
      bundle = r.ok ? await r.json() : null;
    } catch { bundle = null; }
  }
  return bundle;
}

const mixed = () => cfg.set === "all";

/* The settings as the search wants them. */
const query = (div, over = {}) => {
  const c = { ...cfg, ...over };
  return { div, set: c.set, style: c.style, weeks: c.weeks, likely: c.likely,
    ...(mixed() ? { tour: c.n, atiers: c.atiers } : { n: c.n }) };
};

/* "4 Elite + Majors and 1 A-tier", or "5 events" when only one kind is in play. */
const played = (res) => (res.atiers == null ? `${res.n} events`
  : [res.tour && `${res.tour} Elite + Majors`, res.atiers && plural(res.atiers, "A-tier")].filter(Boolean).join(" and "));

const CAT = { elite: "Elite", major: "Major", a: "A" };
const pdgaUrl = (id) => `https://www.pdga.com/tour/event/${id}`;

/* An event's name, linked to its PDGA page when it has one (the calendar's
   events once the PDGA lists them; a likely repeat's last edition). */
function eventName(e) {
  if (!e.id) return esc(e.name);
  return `<a href="${pdgaUrl(e.id)}" target="_blank" rel="noopener"${e.likely
    ? ` ${tipAttrs(`Links to the ${e.held[e.held.length - 1]} edition`)}` : ""}>${esc(e.name)}</a>`;
}

function likelyTag(e) {
  return e.likely ? ` <span class="tp-likely" ${tipAttrs(`Likely repeat: held in ${e.held.join(" and ")}, ` +
    "not on the 2027 schedule yet. Dates are last year's, moved to the same weekend.")}>likely</span>` : "";
}

/* Drive minutes as text; "~" when either end has no real road times. */
const legText = (V, min, ...vs) => (min ? (vs.some((v) => V[v].est) ? "~" : "") + hm(min) : "—");

/* ---------- a home anywhere ---------- */

/* The matrix the itinerary reads, and the home's index in it. A routed town
   is its own row. A custom home becomes one more venue, its legs estimated:
   the cheaper of the straight-line fit all the way (meta.drive, the Am
   planner's) and a short estimated hop to one of the three nearest routed
   towns (meta.near, fitted on legs under 150 km) plus that town's real road
   time on. Cached per home, since every redraw asks. */
let geomMemo = null;
function homeGeom(b, res) {
  const nv = b.venues.length;
  if (!cfg.custom) return { M: b.minutes, nv, venues: b.venues, h: cfg.home ?? res.homes[0].h };
  const c = cfg.custom, key = `${c.lat},${c.lon}`;
  if (geomMemo && geomMemo.b === b && geomMemo.key === key) return geomMemo.g;
  const far = b.meta.drive || { a: 54.7, b: 0.789 }, near = b.meta.near || { a: 10, b: 0.89 };
  const est = (f, d) => (d < 1 ? 0 : Math.round(f.a + f.b * d));
  const d = b.venues.map((v) => km(c.lat, c.lon, v.lat, v.lon));
  const hops = b.venues.map((v, i) => i).filter((i) => !b.venues[i].est)
    .sort((x, y) => d[x] - d[y]).slice(0, 3);
  const N = nv + 1, M = new Float64Array(N * N);
  for (let i = 0; i < nv; i++) for (let j = 0; j < nv; j++) M[i * N + j] = b.minutes[i * nv + j];
  for (let v = 0; v < nv; v++) {
    let out = est(far, d[v]), back = out;
    for (const t of hops) {
      out = Math.min(out, est(near, d[t]) + b.minutes[t * nv + v]);
      back = Math.min(back, b.minutes[v * nv + t] + est(near, d[t]));
    }
    M[nv * N + v] = out;
    M[v * N + nv] = back;
  }
  const g = { M, nv: N, venues: [...b.venues, { name: c.label, lat: c.lat, lon: c.lon, est: 1, custom: 1 }], h: nv };
  geomMemo = { b, key, g };
  return g;
}

function saveHome() {
  const v = cfg.custom || (cfg.home != null ? lastBundle?.venues[cfg.home] : null);
  try {
    if (v) localStorage.setItem(HOME_KEY, JSON.stringify({ label: v.label || v.name, lat: v.lat, lon: v.lon }));
    else localStorage.removeItem(HOME_KEY);
  } catch { /* private mode etc. */ }
}

/* A picked point: a routed (or, in this mode, estimated) town within a km
   is that town, with its real road times; anything else is a custom home. */
function setHome(b, h) {
  geomMemo = null;
  if (!h) { cfg.home = null; cfg.custom = null; return; }
  let best = -1, bd = 1;
  b.venues.forEach((v, i) => {
    const dd = km(h.lat, h.lon, v.lat, v.lon);
    if (isHome(b, i, cfg.likely) && dd < bd) { bd = dd; best = i; }
  });
  if (best >= 0) { cfg.home = best; cfg.custom = null; } else { cfg.home = null; cfg.custom = { label: h.label, lat: h.lat, lon: h.lon }; }
}
let lastBundle = null;

/* ---------- the ranking, off the main thread ---------- */

/* One worker, fed the bundle once. A query that arrives while another is
   still running terminates the worker rather than queueing behind it: a
   stale answer is worthless, and a slider drag would otherwise stack up
   seconds of them. Where workers are unavailable the ranking runs inline. */
let worker = null, busy = false, gen = 0, onRanked = null;

function startWorker() {
  try {
    worker = new Worker(new URL("./tourplan-worker.js", import.meta.url), { type: "module" });
  } catch { worker = null; return; }
  worker.onmessage = ({ data }) => {
    busy = false;
    if (data.gen === gen && onRanked) onRanked(data.res);
  };
  worker.onerror = () => { worker?.terminate(); worker = null; busy = false; };
  worker.postMessage({ bundle });
}

function requestRank(q) {
  const my = ++gen;
  if (busy && worker) { worker.terminate(); worker = null; }
  if (!worker) startWorker();
  if (!worker) {
    setTimeout(() => { if (my === gen && onRanked) onRanked(rank(bundle, q)); }, 0);
    return;
  }
  busy = true;
  worker.postMessage({ gen: my, q });
}

/* ---------- itinerary helpers ---------- */

/* One row per event: the drive to it and, in Home base style, the drive back
   (a round trip from home); in Road trip style the drive back is the final
   leg home, which gets its own row. */
function stops(trip, h, ev, M, nv, style) {
  const d = (a, b) => M[a * nv + b];
  let at = h;
  return trip.path.map((i) => {
    const e = ev[i];
    const row = { e, there: d(style === "hub" ? h : at, e.v), back: style === "hub" ? d(e.v, h) : null };
    at = e.v;
    return row;
  });
}

/* Distinct alternatives for one home: no two share a starting weekend. */
function alternatives(trips, ev) {
  const seen = new Set(), out = [];
  for (const t of trips) {
    const wk = ev[t.path[0]].wk;
    if (seen.has(wk)) continue;
    seen.add(wk);
    out.push(t);
    if (out.length >= ALT_TRIPS) break;
  }
  return out;
}

/* ---------- rendering ---------- */

function segHtml(key, opts, cur) {
  return `<div class="seg pv-seg tp-seg" data-key="${key}">${opts.map(([v, label, tip]) =>
    `<button type="button" data-v="${v}" class="${String(v) === String(cur) ? "active" : ""}"
      ${tip ? tipAttrs(tip) : ""}>${label}</button>`).join("")}</div>`;
}

function rangeHtml(id, label, unit, tip) {
  return `<div class="tp-row" id="${id}-row"><label class="tp-label" for="${id}"><span id="${id}-name">${label}</span>
      <span class="wi-of" ${tipAttrs(tip)}>?</span></label>
    <input class="wi-range tp-range" type="range" id="${id}" min="${MIN_LEN}" max="${MIN_LEN}" step="1"
      value="${MIN_LEN}" aria-describedby="${id}-out">
    <output class="tp-n-out" id="${id}-out"></output><span class="tp-unit">${unit}</span></div>`;
}

function controlsHtml(b, div) {
  const homes = b.venues.map((v, i) => i).filter((i) => isHome(b, i, cfg.likely));
  const homeValue = cfg.custom ? cfg.custom.label : cfg.home != null ? b.venues[cfg.home].name : "";
  const nLikely = (b.likely || []).filter((e) => e[div]).length;
  const count = `${b.events.filter((e) => e[div]).length} drivable events` +
    (cfg.likely && nLikely ? ` + ${nLikely} likely` : "") + ` · ${homes.length} towns`;
  return `<div class="pv-panel">
    <div class="pv-head"><h2>Plan a trip</h2><span class="pv-form">${count}</span></div>
    <div class="pv-body tp-controls">
      ${nLikely ? `<div class="tp-row"><span class="tp-label">Calendar</span>${segHtml("likely", CALS, cfg.likely ? "1" : "0")}</div>` : ""}
      <div class="tp-row"><span class="tp-label">Schedule</span>${segHtml("set", SETS, cfg.set)}</div>
      <div class="tp-row"><span class="tp-label">Style</span>${segHtml("style", STYLES, cfg.style)}</div>
      ${rangeHtml("tp-w", "On the road", "weekends",
        "How many weekends the trip spans, from the first event to the last. Any weekend in that span without an event is a weekend off.")}
      ${rangeHtml("tp-n", "Events", "played",
        "How many events you play. It can't exceed the weekends on the road — one event a weekend — or the most this calendar fits in them.")}
      ${rangeHtml("tp-a", "A-tiers", "added",
        "How many A-tiers to play as well, in the weekends the Elite Series and Majors leave open.")}
      <div class="tp-row tp-fit"><span class="tp-label"></span>
        <span id="tp-fit-note" class="tp-unit"></span>
        <button type="button" class="tp-max" id="tp-b2b" ${tipAttrs("Shrink the weekends on the road to the events played: no weekends off")}>Back-to-back</button>
        <button type="button" class="tp-max" id="tp-any" ${tipAttrs("Open the weekends on the road to the whole season, so events can be spaced any distance apart")}>Any spacing</button>
        <button type="button" class="tp-max" id="tp-fill" ${tipAttrs("Play as many events as fit in these weekends, Elite Series and Majors first — with Any spacing, the whole season's worth")}>Fill</button></div>
      <div class="tp-row tp-home-row-ctl"><label class="tp-label" for="tp-home">Your home</label>
        ${finderHtml("tp-home", homeValue, "ZIP, town or address; empty = the best home base")}
        <button type="button" class="tp-max" id="tp-best" ${homeValue ? "" : "hidden"}
          ${tipAttrs("Clear your home and show the best home base's trip")}>Best home base</button></div>
    </div></div>`;
}

/* The trip as a chain of names; a long one keeps its ends and elides the
   middle, which the itinerary below spells out in full. */
function tripCell(path, ev) {
  const arrow = " <span class=\"tp-arrow\">→</span> ";
  const names = path.map((i) => (ev[i].likely ? `<span class="tp-lk-name">${esc(ev[i].name)}</span>` : esc(ev[i].name)));
  if (names.length <= 6) return names.join(arrow);
  return names.slice(0, 3).join(arrow) + arrow +
    `<span class="tp-arrow">${names.length - 5} more</span>` + arrow + names.slice(-2).join(arrow);
}

function homesHtml(b, ev, res) {
  const rows = res.homes.map(({ h, total, path }, r) => {
    const first = ev[path[0]], last = ev[path[path.length - 1]];
    const span = last.wk - first.wk + 1;
    return `<tr class="tp-home-row${cfg.home === h ? " tp-sel" : ""}" data-h="${h}" tabindex="0">
      <td class="num">${r + 1}</td>
      <td class="tp-town">${esc(b.venues[h].name)}${b.venues[h].est ? ` <span class="tp-unit" ${tipAttrs("No real road times to this town: its legs are estimated")}>est.</span>` : ""}</td>
      <td class="num"><b>${hrs(total)}</b></td>
      <td class="num t2">${hrs(total / res.n)}</td>
      <td class="tp-when">${dateRange(first.start, last.end)}<span class="tp-at">${plural(span, "weekend")}</span></td>
      <td class="tp-trip t1">${tripCell(path, ev)}</td></tr>`;
  }).join("");
  return `<div class="pv-panel">
    <div class="pv-head"><h2>Best home bases</h2><span class="pv-form">${played(res)} in ≤${res.weeks} weekends</span></div>
    <div class="pv-body">
      <p class="pv-lede">All ${res.count} towns that can make this trip, ranked by the total driving of each one's best
        trip; the top ${res.homes.length} are listed. Tap a town for its itinerary and runner-up trips${cfg.home == null ? "; the top town's is below" : ""}.${cfg.likely
        ? ` Likely repeats are in <span class="tp-lk-name">italics</span>.` : ""}</p>
      <div class="pv-scroll"><table class="table-ledger pv-tbl tp-tbl">
        <thead><tr><th class="num">#</th><th>Home base</th><th class="num">Driving</th>
          <th class="num t2">Per event</th><th>When</th><th class="t1">Trip</th></tr></thead>
        <tbody>${rows}</tbody></table></div>
    </div></div>`;
}

/* Where a custom home's best trip would sit in the ranking above. */
function customRank(res, alts) {
  if (!cfg.custom || !alts.length) return "";
  const total = alts[0].total, r = res.homes.filter((x) => x.total < total).length + 1;
  return `<p class="pv-lede">Legs from your home are estimated (~): a short hop to the nearest routed town, then real road
    times. Its best trip, <b>~${hrs(total)}</b> of driving, ${r <= res.homes.length
      ? `would rank <b>#${r}</b> among the home bases above.` : `is outside the top ${res.homes.length} home bases above.`}</p>`;
}

function itineraryHtml(b, G, ev, res, alts) {
  const { M, nv, venues: V, h } = G;
  const home = esc(V[h].name);
  const hub = cfg.style === "hub";
  if (!alts.length) {
    return `<div class="pv-panel" id="tp-itin"><div class="pv-head"><h2>From ${home}</h2></div>
      <div class="pv-body"><div class="pm-host" id="tp-map"></div>
        <p class="pv-lede">No trip with ${played(res)} within ${res.weeks} weekends fits from here.</p></div></div>`;
  }
  const blocks = alts.map((t, k) => {
    const S = stops(t, h, ev, M, nv, cfg.style);
    const lastE = S[S.length - 1].e;
    const homeLeg = hub ? null : M[lastE.v * nv + h];
    const legsMin = S.flatMap((r) => (hub ? [r.there, r.back] : [r.there])).concat(hub ? [] : [homeLeg]);
    const longest = Math.max(...legsMin);
    const first = S[0].e;
    const weeks = lastE.wk - first.wk + 1, off = weeks - S.length;
    const rows = S.map((r, x) => {
      const gap = x > 0 ? r.e.wk - S[x - 1].e.wk - 1 : 0;
      return (gap > 0 ? `<tr class="tp-offrow"><td></td><td>${plural(gap, "weekend")} off</td><td></td></tr>` : "") +
        `<tr${r.e.likely ? ` class="tp-lk-row"` : ""}><td class="tp-when">${r.e.likely ? "≈ " : ""}${dateRange(r.e.start, r.e.end)}</td>
        <td><span class="tp-cat tp-${r.e.cat}">${CAT[r.e.cat]}</span> ${eventName(r.e)}${likelyTag(r.e)}
          <span class="tp-at">${esc(V[r.e.v].name)}</span></td>
        <td class="num tp-drive">${hub ? legText(V, r.there + r.back, h, r.e.v)
          : legText(V, r.there, x > 0 ? S[x - 1].e.v : h, r.e.v)}</td></tr>`;
    }).join("") + (hub ? "" : `<tr class="tp-homeleg"><td></td><td>Home to ${home}</td>
        <td class="num tp-drive">${legText(V, homeLeg, lastE.v, h)}</td></tr>`);
    const est = V[h].est || S.some((r) => V[r.e.v].est) ? "~" : "";
    const nLk = S.filter((r) => r.e.likely).length;
    const head = `<b>${k === 0 ? "Best trip" : `Option ${k + 1}`}</b> ·
        ${dateRange(first.start, lastE.end)} · ${plural(S.length, "event")} over ${plural(weeks, "weekend")}${off ? ` (${off} off)` : ""} ·
        <b>${est}${hrs(t.total)}</b> driving · longest leg ${est}${hm(longest)}${nLk ? ` · <span class="tp-likely">${nLk} likely</span>` : ""}`;
    return `<details class="tp-trip-block"${k === 0 ? " open" : ""}>
      <summary class="tp-trip-head">${head}</summary>
      <div class="pv-scroll"><table class="table-ledger pv-tbl tp-legs">
        <thead><tr><th>Dates</th><th>Event</th><th class="num">${hub ? "Round trip" : "Drive there"}</th></tr></thead>
        <tbody>${rows}</tbody></table></div></details>`;
  }).join("");
  return `<div class="pv-panel" id="tp-itin">
    <div class="pv-head"><h2>From ${home}</h2><span class="pv-form">${hub ? "home between events" : "road trip"}</span></div>
    <div class="pv-body">${customRank(res, alts)}<div class="pm-host" id="tp-map"></div>${blocks}</div></div>`;
}

/* The map under the itinerary's head: trip `k` (the open one), the other
   events in play as dots, and the ranked home bases as numbered rings a tap
   plans from. */
function mapTrip(b, div, G, ev, res, alts, k) {
  const host = $("#tp-map");
  if (!host) return;
  const t = alts[k];
  const stopsAt = t ? t.path.map((i) => {
    const e = ev[i], v = G.venues[e.v];
    return { lat: v.lat, lon: v.lon, name: e.name, when: dateRange(e.start, e.end), at: v.name, likely: !!e.likely };
  }) : [];
  const home = G.venues[G.h];
  drawMap(host, {
    home: { lat: home.lat, lon: home.lon, label: home.name },
    stops: stopsAt,
    style: cfg.style,
    dots: ev.map((e) => ({ lat: G.venues[e.v].lat, lon: G.venues[e.v].lon, likely: !!e.likely })),
    bases: res.homes.map((x, r) => ({ lat: b.venues[x.h].lat, lon: b.venues[x.h].lon, label: b.venues[x.h].name, i: x.h, rank: r + 1 })),
    label: `Map of the trip from ${home.name}`,
    keyText: `numbered: this trip's events in order · ringed: the top ${res.homes.length} home bases (tap one) · dots: every other event in play`,
    onHome: (i) => { setHome(b, { lat: b.venues[i].lat, lon: b.venues[i].lon, label: b.venues[i].name }); afterHome(b, div); },
    onPick: async (lat, lon) => { setHome(b, { lat, lon, label: await pointLabel(lat, lon) }); afterHome(b, div); },
  });
}

/* A new home: put its name in the box, remember it, redraw from the last
   ranking (a home never changes the ranking, only which trip is shown). */
function afterHome(b, div) {
  const input = $("#tp-home");
  if (input) input.value = cfg.custom ? cfg.custom.label : cfg.home != null ? b.venues[cfg.home].name : "";
  const best = $("#tp-best");
  if (best) best.hidden = cfg.home == null && !cfg.custom;
  saveHome();
  const host = $("#tp-map");
  if (host) resetView(host);
  if (last) draw(b, div, last.ev, last.res);
}

function notesHtml(b) {
  const m = b.meta;
  const lk = m.likely && m.likely.n ? m.likely : null;
  return `<p class="pv-intro">The DGPT's 2027 calendar and the PDGA's 2027 A-tiers, with <b>real road times</b> between venue towns. Pick
    the events you can enter, how you travel, how many weekends you'll be on the road and how many events you'll
    play of each kind, and the planner finds the trip with the least driving from every town on the calendar.</p>
    <details class="tp-notes"><summary>What this assumes</summary><ul>
      <li>Drive times are OpenStreetMap road routing (OSRM), routed ${m.routed || "recently"}. They run
        long: interstate legs come out about 20% longer than Google Maps quotes, so use the totals for ranking,
        not for planning fuel stops.</li>
      <li>A leg must fit between one event's last day and the next event's first at ${DRIVE_HOURS_PER_DAY} hours of
        driving a day. In <i>Home base</i> style that includes the detour home.</li>
      <li>With A-tiers in play you choose how many of each kind to play. When weekends run short, Elite Series and
        Majors keep their places and A-tiers give way.</li>
      <li>Weekends off fall wherever they make the driving cheapest. In <i>Road trip</i> style you stay out
        through them; the planner doesn't send you home for an empty weekend.</li>
      <li>Home bases are the ${b.venues.filter((v) => !v.est).length} towns that host a drivable event, dense enough that the nearest
        stands in for wherever you live.</li>
      <li>Only events MPO / FPO pros can enter: amateur, junior, collegiate and masters (40+) events are left
        out, and US Women's and Throw Pink count for FPO only. The PDGA list doesn't always say when an event
        is restricted; corrections live in <code>data/tourplan/eligibility_overrides.csv</code>.</li>
      <li>Elite Series stops, majors, JomezPro stops, the playoffs and the Cup are the DGPT's own 2027 calendar
        (names, dates, who may play); the other A-tiers are the PDGA's 2027 A-tier list.</li>
      <li>Events in Europe, and ones with no announced venue, aren't drivable and aren't listed. Events not yet
        sanctioned can still move.</li>${lk ? `
      <li><i>+ Likely repeats</i> adds ${lk.n} A-tiers held in ${(lk.held || []).join(" and ")} that aren't on the 2027
        list yet, matched year to year by name, place and weekend. They're a guess: dates are last year's moved to the
        same weekend, and each links to its last edition. Towns marked <i>est.</i> have no real road times; legs to them
        are estimated from straight-line distance and shown with "~".</li>` : ""}
    </ul></details>`;
}

/* Put the sliders on the clamped settings: weekends up to the season's span,
   events up to the most that fit in those weekends, A-tiers up to the most
   that fit around those events. */
function syncSliders(c) {
  const w = $("#tp-w"), n = $("#tp-n");
  if (!w || !n) return;
  w.max = String(Math.max(MIN_LEN, c.span));
  w.value = String(c.weeks);
  $("#tp-w-out").textContent = String(c.weeks);
  const set = (el, min, max, v) => {
    el.min = String(min);
    el.max = String(Math.max(min, max));
    el.value = String(v);
    el.disabled = max <= min;
    $(`#${el.id}-out`).textContent = String(v);
  };
  const mix = mixed();
  $("#tp-n-name").textContent = { all: "Elite + Majors", tour: "Elite + Majors", atier: "A-tiers" }[cfg.set];
  $("#tp-a-row").hidden = !mix;
  if (mix) {
    set(n, 0, c.tourMax, c.tour);
    set($("#tp-a"), Math.max(0, MIN_LEN - c.tour), c.atierMax, c.atiers);
  } else set(n, MIN_LEN, c.fitMax, c.n);
  const off = c.weeks - c.n;
  $("#tp-fit-note").textContent = `${off > 0 ? `up to ${plural(off, "weekend")} off` : "back-to-back"} · ` + (mix
    ? `at most ${c.tourMax} Elite + Majors fit in ${c.weeks} weekends, and ${plural(c.atierMax, "A-tier")} beside your ${c.tour}`
    : `at most ${c.fitMax} events fit in ${c.weeks} weekends`);
}

/* A settings change: clamp on the page (cheap) so the sliders answer at
   once, then rank in the worker and draw when the answer comes back. */
function update(b, div, backToBack = false) {
  let c = clampQuery(b, query(div));
  // Back-to-back pins weekends to events; when the calendar can't fit that
  // many in a row, the event count clamps down and the weekends follow it.
  // Tour events that don't fit are replaced by A-tiers, where those are in play.
  while (backToBack && c.n < c.weeks && c.n >= MIN_LEN) {
    const filled = mixed() ? clampQuery(b, query(div, { n: c.tour, atiers: c.weeks - c.tour, weeks: c.weeks })) : c;
    if (filled.n > c.n) { c = filled; continue; }
    c = clampQuery(b, query(div, { n: mixed() ? c.tour : c.n, atiers: c.atiers, weeks: c.n }));
  }
  cfg.weeks = c.weeks;
  cfg.n = mixed() ? c.tour : c.n;
  if (mixed()) cfg.atiers = c.atiers;
  syncSliders(c);
  const el = $("#tp-results");
  if (c.n < MIN_LEN) {
    el.innerHTML = `<div class="pv-panel"><div class="pv-body"><p class="pv-lede"><b>No trip fits.</b>
      Fewer than two events in this set connect within ${c.weeks} weekends — add weekends or widen the event set.</p></div></div>`;
    return;
  }
  const busyTimer = setTimeout(() => el.classList.add("tp-busy"), BUSY_MS);
  onRanked = (res) => {
    clearTimeout(busyTimer);
    el.classList.remove("tp-busy");
    draw(b, div, c.ev, res);
  };
  requestRank(query(div));
}

let last = null;  // the last ranking drawn, so picking a home doesn't re-rank

function draw(b, div, ev, res) {
  last = { ev, res };
  const el = $("#tp-results");
  el.dataset.drawn = String(+(el.dataset.drawn || 0) + 1);  // lets a test wait for a fresh answer
  if (!res.homes.length) {
    el.innerHTML = `<div class="pv-panel"><div class="pv-body"><p class="pv-lede"><b>No trip fits.</b>
      ${cfg.style === "hub"
        ? `No home base can fit these events in these weekends with a drive home between each — try Road trip, more weekends or fewer ${cfg.atiers && mixed() ? "A-tiers" : "events"}.`
        : "Try more weekends or fewer events."}</p></div></div>`;
    return;
  }
  const G = homeGeom(b, res);
  const alts = alternatives(tripsFrom(G.h, ev, G.M, G.nv, res.n, res.weeks, cfg.style, true, null, res.atiers), ev);
  el.innerHTML = homesHtml(b, ev, res) + itineraryHtml(b, G, ev, res, alts);
  mapTrip(b, div, G, ev, res, alts, 0);
  el.querySelectorAll(".tp-trip-block").forEach((d, k) => d.addEventListener("toggle", () => {
    if (d.open) mapTrip(b, div, G, ev, res, alts, k);
  }));
  el.querySelectorAll(".tp-home-row").forEach((tr) => {
    const pick = () => {
      const i = +tr.dataset.h;
      setHome(b, { lat: b.venues[i].lat, lon: b.venues[i].lon, label: b.venues[i].name });
      afterHome(b, div);
      $("#tp-itin")?.scrollIntoView({ block: "start", behavior: "smooth" });
    };
    tr.addEventListener("click", pick);
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
  });
}

/* The tab body: notes, controls and results, wired. Re-run when the
   calendar mode flips, since that changes the home list. */
function mount(b, div) {
  const el = $("#view-tour");
  lastBundle = b;
  if (cfg.home != null && (cfg.home >= b.venues.length || !isHome(b, cfg.home, cfg.likely))) cfg.home = null;
  el.innerHTML = notesHtml(b) + controlsHtml(b, div) + `<div id="tp-results"></div>`;
  wireFinder(el, "tp-home", {
    places: () => b.venues.map((v, i) => ({ v, i })).filter(({ i }) => isHome(b, i, cfg.likely))
      .map(({ v }) => ({ label: v.name, lat: v.lat, lon: v.lon, kind: "venue",
        sub: v.est ? "venue town · estimated road times" : "venue town · real road times" })),
    onPick: (h) => { setHome(b, h); afterHome(b, div); },
  });
  el.querySelector("#tp-best").addEventListener("click", () => { setHome(b, null); afterHome(b, div); });
  el.querySelectorAll(".tp-seg").forEach((seg) => seg.querySelectorAll("button").forEach((btn) =>
    btn.addEventListener("click", () => {
      if (seg.dataset.key === "likely") {
        cfg.likely = btn.dataset.v === "1";
        last = null;
        mount(b, div);
        return;
      }
      cfg[seg.dataset.key] = btn.dataset.v;
      seg.querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === btn));
      update(b, div);
    })));
  // a drag fires input on every step; coalesce to one update per frame, and
  // the worker drops whatever a newer step superseded
  let frame = 0;
  for (const [id, key] of [["#tp-w", "weeks"], ["#tp-n", "n"], ["#tp-a", "atiers"]]) {
    el.querySelector(id).addEventListener("input", (e) => {
      cfg[key] = +e.target.value;
      $(`${id}-out`).textContent = e.target.value;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => update(b, div));
    });
  }
  el.querySelector("#tp-b2b").addEventListener("click", () => {
    cfg.weeks = cfg.n + (mixed() ? cfg.atiers : 0);
    update(b, div, true);
  });
  el.querySelector("#tp-any").addEventListener("click", () => { cfg.weeks = Infinity; update(b, div); });
  el.querySelector("#tp-fill").addEventListener("click", () => { cfg.n = Infinity; if (mixed()) cfg.atiers = Infinity; update(b, div); });
  update(b, div);
}

async function renderTourPlan(div) {
  const el = $("#view-tour");
  $("#kicker").textContent = "2027 Tour Planner";
  $("#headline").textContent = "Where should you base a 2027 road trip?";
  $("#how-link").href = "how-it-works.html";
  $("#live-note").hidden = true;
  $("#sub-lede").textContent = "Real road times between every 2027 venue";
  const b = await loadTour();
  if (!b) {
    $("#stakes-line").innerHTML = `<b class="al">Not published yet.</b>`;
    $("#meta-line").textContent = "no bundle available";
    el.innerHTML = `<p class="pv-intro">The tour planner's data hasn't been published yet; it goes up with the
      next daily refresh.</p>`;
    return;
  }
  const DIV = div.toUpperCase();
  const n = b.events.filter((e) => e[div]).length;
  $("#stakes-line").innerHTML = `<b class="lk">${n}</b> drivable 2027 events open to ${DIV}`;
  // a bundle from before the calendar merge has no meta.calendar
  $("#meta-line").innerHTML = (b.meta.calendar
    ? `schedule: <a href="${b.meta.calendar}">DGPT 2027 calendar</a> + <a href="${b.meta.source}">PDGA 2027 A-tiers</a> · `
    : `schedule: <a href="${b.meta.source}">PDGA 2027 announcement</a> · `) +
    `drive times: OSRM, © OpenStreetMap contributors`;
  $("#pdga-attribution").innerHTML = `2027 schedule © PDGA · road data © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors · places © <a href="https://www.geonames.org">GeoNames</a> (<a href="https://creativecommons.org/licenses/by/4.0/">CC-BY 4.0</a>), ZIP codes: US Census, map: <a href="https://www.naturalearthdata.com">Natural Earth</a>`;
  if (!(b.likely || []).length) cfg.likely = false;
  if (cfg.home == null && !cfg.custom) {
    try {
      const saved = JSON.parse(localStorage.getItem(HOME_KEY) || "null");
      if (saved && Number.isFinite(saved.lat)) setHome(b, saved);
    } catch { /* nothing saved */ }
  }
  mount(b, div);
}

export { renderTourPlan };
