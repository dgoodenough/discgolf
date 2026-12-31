/* The Am planner tab (alpha): plan a season of sanctioned events from your own
   home, as an amateur or a pro.

   The Tour planner ranks home bases over ~200 A-tier-and-up events with real
   road times. This is the same search over everything the PDGA sanctions, B
   and C tiers included and in every country (~9,000 a year), from one home at
   a time — yours. dgpt/amplan.py writes the bundle;
   dgpt/tourscan.py has the measurements behind the design.

   Two shortcuts make the scale work, both measured on the 2026 calendar:

     drive time   a straight-line estimate, a + b * km, fitted to the Tour
                  planner's real road times. Within 3-8% on long legs, rough
                  under 200 km; the page says so and marks times with "~".
     pruning      each weekend keeps only the K events nearest home. K = 10
                  found the exact best trip for every home tested.

   After pruning it is the Tour planner's own search (tourplan-search.js) on
   a few hundred events: a few milliseconds, so no worker.

   A drive stays on the land home is on (dgpt/lands.py): from Kansas that is
   North America, from Turku it is Finland. "Fly + rental" (tourplan-fly.js)
   reaches everywhere else. Since somewhere near home nearly always has an
   event, the least-travel trip would hardly ever be a flight: "Where to"
   names a country or a state to make the trip in instead.

   One alternate mode: "+ Likely repeats" adds the bundle's `likely` rows,
   events held the two previous years that aren't sanctioned for the year
   yet (dgpt/repeats.py). Next season's B and C-tiers are sanctioned through
   the winter, so in December most of what a reader will actually play next
   summer is only in this mode. A-tiers and up are left out once their
   schedule is final (December), and so are B-tiers under four weeks away and C-tiers under two. Each is marked, dated "≈", and linked to its
   last edition. */

import { $, bust, dateRange, esc, hm, hrs, plural } from "./core.js";
import { tipAttrs } from "./tooltip.js";
import { km, loadAirports } from "./geo.js";
import { finderHtml, pointLabel, wireFinder } from "./homefind.js";
import { drawMap, resetView } from "./planmap.js";
import { Stars, clashHtml, rowHtml, skipBtn, skipRowHtml, starBtn, wireSkips, wireStars, wireTaps } from "./planstars.js";
import { Weekends, weeksRowHtml, wireWeeks } from "./planweeks.js";
import { FLY, NO_ROAD, landAt, legHow, planes, quicker, rowHow, stops, travel } from "./tourplan-fly.js";
import { DRIVE_HOURS_PER_DAY, MIN_LEN, fits, link, maxFit, pin, starsOf, tripsFrom } from "./tourplan-search.js";

const K_NEAREST = 10;
const K_STAR = 5;          // and these nearest a starred event, on the weekends around it
const STAR_WEEKS = 3;
const K_THERE = 20;        // with a destination, whose events can all be equally far
const ALT_TRIPS = 5;
const TIERS = [
  ["A", "A-tier"], ["B", "B-tier"], ["C", "C-tier"],
  ["X", "X-tier", "Experimental-format events (XA / XB / XC)"],
  ["M", "Majors", "Am Worlds, the US Amateur Championships, the pro Majors and the like"],
  ["ES", "Elite Series", "The pro tour's own stops"],
];
const STYLES = [
  ["hub", "Home base", "Home after every event, and out again to the next"],
  ["road", "Road trip", "Event to event; home only at the start and the end"],
];
const WOMEN = [
  ["0", "Hide", "Leave out events that are for women only"],
  ["1", "Show", "Include events that are for women only"],
];
const PLAYING = [
  ["am", "Amateur", "Events open to amateurs: Am and Pro-Am"],
  ["pro", "Pro", "Events open to pros: Pro and Pro-Am"],
];
const TRAVEL = [
  ["car", "Drive", "Drive every leg"],
  ["fly", "Fly + rental", "Fly and rent a car wherever that is quicker than driving"],
];
const CALS = [
  ["0", "Sanctioned", "Only events sanctioned so far"],
  ["1", "+ Likely repeats", "Also events held the last two years that aren't sanctioned for this season yet"],
];
/* The states and provinces "Where to" offers by name. */
const STATES = Object.fromEntries(`AL Alabama,AK Alaska,AZ Arizona,AR Arkansas,CA California,CO Colorado,CT Connecticut,
  DE Delaware,DC Washington DC,FL Florida,GA Georgia,HI Hawaii,ID Idaho,IL Illinois,IN Indiana,IA Iowa,KS Kansas,KY Kentucky,
  LA Louisiana,ME Maine,MD Maryland,MA Massachusetts,MI Michigan,MN Minnesota,MS Mississippi,MO Missouri,MT Montana,
  NE Nebraska,NV Nevada,NH New Hampshire,NJ New Jersey,NM New Mexico,NY New York,NC North Carolina,ND North Dakota,OH Ohio,
  OK Oklahoma,OR Oregon,PA Pennsylvania,RI Rhode Island,SC South Carolina,SD South Dakota,TN Tennessee,TX Texas,UT Utah,
  VT Vermont,VA Virginia,WA Washington,WV West Virginia,WI Wisconsin,WY Wyoming`.split(",").map((s) => [s.trim().slice(0, 2), s.trim().slice(3)]));
const PROVINCES = Object.fromEntries(`AB Alberta,BC British Columbia,MB Manitoba,NB New Brunswick,NL Newfoundland and Labrador,
  NS Nova Scotia,ON Ontario,PE Prince Edward Island,QC Quebec,SK Saskatchewan,YT Yukon,NT Northwest Territories,NU Nunavut`
  .split(",").map((s) => [s.trim().slice(0, 2), s.trim().slice(3)]));
const HOME_KEY = "amplan.home";
const stars = new Stars("amplan.stars"), skips = new Stars("amplan.skips"), weekends = new Weekends("amplan.weekends");

const cfg = { year: null, tiers: new Set(["A", "B", "C"]), style: "hub", n: 5, weeks: 6, home: null, likely: false,
  women: false, playing: "am", travel: "car", to: "" };
let bundle;  // undefined = not fetched yet, null = fetch failed

async function loadAm() {
  if (bundle === undefined) {
    try {
      const r = await fetch(bust("data/amplan.json"));
      bundle = r.ok ? await r.json() : null;
    } catch { bundle = null; }
  }
  return bundle;
}

/* ---------- data ---------- */

const iso = (day) => new Date(day * 864e5).toISOString().slice(0, 10);
const tierGroups = (t) => [...new Set(String(t).toUpperCase().split("/").map((x) =>
  x.startsWith("X") ? "X" : x.trim()))];

/* A place's label, its land, and the country or state "Where to" files it
   under: whatever follows the last comma. */
function whereIs(b, i) {
  const place = b.places[i], land = (b.lands && b.lands[i]) || "NA", last = place.slice(place.lastIndexOf(",") + 1).trim();
  // the PDGA's codes for Mexico's states run into Canada's, so they stay together
  return { place, land, region: land !== "NA" || STATES[last] || PROVINCES[last] ? last : "Mexico" };
}

/* Whether someone playing as this can enter: a Pro-Am event takes both, and a
   women's event only women. */
const enters = (e) => e.cls !== (cfg.playing === "pro" ? 1 : -1) && (cfg.women || !e.women);
/* Whether it is on a weekend the reader can travel. */
const free = (e) => weekends.has(cfg.year, e.wk);
const womenOnly = (b) => { const ids = new Set(b.women); return (id) => ids.has(id); };

/* Estimated road minutes. Same town (under a km) is no drive at all, not the
   fit's intercept — two events at one park shouldn't cost an hour. */
function driveMin(b, lat1, lon1, lat2, lon2) {
  const d = km(lat1, lon1, lat2, lon2);
  return d < 1 ? 0 : Math.round(b.meta.drive.a + b.meta.drive.b * d);
}

function rows(b) {
  const F = Object.fromEntries(b.meta.fields.map((f, i) => [f, i]));
  const women = womenOnly(b);
  return b.events.concat(b.more || []).map((r) => ({
    women: women(r[F.id]),
    key: String(r[F.id]), id: r[F.id], name: r[F.name], tier: r[F.tier], cls: r[F.am_only], ...whereIs(b, r[F.place]),
    s: r[F.start], f: r[F.end], wk: r[F.wk], lat: r[F.lat], lon: r[F.lon],
    reg: r[F.reg],
    year: Number(iso(r[F.start]).slice(0, 4)),
  }));
}

/* The likely repeats, in the same shape; absent from bundles before them. */
function likelyRows(b) {
  if (!b.likely || !b.meta.likely_fields) return [];
  const F = Object.fromEntries(b.meta.likely_fields.map((f, i) => [f, i]));
  const women = womenOnly(b);
  return b.likely.concat(b.more_likely || []).map((r) => ({
    women: women(r[F.id]),
    key: `likely ${r[F.id]}`, id: r[F.id], name: r[F.name], tier: r[F.tier], cls: r[F.am_only], ...whereIs(b, r[F.place]),
    s: r[F.start], f: r[F.end], wk: r[F.wk], lat: r[F.lat], lon: r[F.lon],
    reg: "", held: r[F.held], likely: true,
    year: Number(iso(r[F.start]).slice(0, 4)),
  }));
}

/* Distinct places with a coordinate each, for the home picker. */
function placeList(all) {
  const m = new Map();
  for (const e of all) if (e.place && !m.has(e.place)) m.set(e.place, { label: e.place, lat: e.lat, lon: e.lon, land: e.land });
  return [...m.values()].sort((x, y) => x.label.localeCompare(y.label));
}

/* ---------- stars ---------- */

const asStar = (e) => ({ key: e.key, name: e.name, when: dateRange(iso(e.s), iso(e.f)), s: e.s, year: e.year, place: e.place });
const thisYear = () => stars.list.filter((s) => s.year === cfg.year).map((s) => s.key);

/* What keeps a starred event out of these trips. */
function whyOut(s) {
  if (s.year !== cfg.year) return `${s.year} season`;
  const e = byKey(s.key);
  if (!e) return "no longer on the calendar";
  if (e.women && !cfg.women) return "women's only";
  if (!enters(e)) return cfg.playing === "pro" ? "amateurs only" : "pros only";
  if (cfg.home && !flying() && e.land !== homeLand(cfg.home, all)) return "needs Fly + rental";
  return free(e) ? "" : "not on your weekends";
}
const byKey = (key) => all.find((e) => e.key === key) || likely.find((e) => e.key === key);

/* ---------- flying ---------- */

let air = null, fleet = null;   // the world's airports, and the flights between them
const flying = () => cfg.travel === "fly" && !!fleet;
const toll = () => (flying() ? "travel" : "driving");

async function loadAir() {
  air ||= await loadAirports();
  if (air) fleet ||= planes(air);
  return air;
}

/* The land a home is on: its nearest airport's, or, should that table not have
   loaded, the nearest event's (Helsinki may be nearer one in Tallinn). */
function homeLand(home, all) {
  if (air) return landAt(home.lat, home.lon, air);
  let best = "NA", bd = Infinity;
  for (const e of all) {
    const d = km(home.lat, home.lon, e.lat, e.lon);
    if (d < bd) { bd = d; best = e.land; }
  }
  return best;
}
const roadMin = (b, p, q) => (p.land === q.land ? driveMin(b, p.lat, p.lon, q.lat, q.lon) : NO_ROAD);

/* The search problem for one home: the year's events in the chosen tiers,
   pruned to the K nearest home each weekend, with a small distance matrix
   over them (home at index 0) in the shape tourplan-search expects. Without
   flying, only events a car can get to are in it. The matrix is kept from one
   slider step to the next: only the weekends on the road change it, and those
   only which events can follow which. A starred event is in it whatever its
   tier and wherever it is, as long as there is a way there. */
let kept = null;
function problem(b, all, home, likely = []) {
  const src = cfg.likely ? all.concat(likely) : all;
  const key = JSON.stringify([cfg.year, cfg.playing, cfg.women, cfg.to, cfg.likely, flying(), [...cfg.tiers], home.lat, home.lon, thisYear(), skips.list.map((s) => s.key), weekends.out(cfg.year)]);
  if (!kept || kept.key !== key || kept.src !== all) kept = { key, src: all, ...near(b, src, all, home) };
  const { pool, close, ev, M, nv, flown, away, leg } = kept;
  const span = ev.length ? ev[ev.length - 1].wk - ev[0].wk + 1 : MIN_LEN;
  const maxDw = Math.max(1, Math.min(cfg.weeks, span));
  link(ev, maxDw);
  return { pool, close, ev, pinned: starsOf(ev), M, nv, span, h: 0, flown, away, leg, venues: [{ name: home.label }, ...ev.map((e) => ({ name: e.place }))] };
}

function near(b, src, all, home) {
  const at = { ...home, land: homeLand(home, all) }, fly = flying(), skipped = new Set(skips.list.map((s) => s.key));
  const pool = src.filter((e) => e.year === cfg.year && enters(e) && free(e) && !skipped.has(e.key) && (!cfg.to || e.region === cfg.to) &&
    (fly || e.land === at.land) && tierGroups(e.tier).some((t) => cfg.tiers.has(t)));
  const fixed = thisYear().map(byKey).filter((e) => e && enters(e) && free(e) && (fly || e.land === at.land));
  const keys = new Set(fixed.map((e) => e.key));
  const byWk = new Map();
  const mins = (p, e) => { const road = roadMin(b, p, e); return fly ? quicker(fleet, p, e, road).min : road; };
  for (const e of pool) {
    if (keys.has(e.key)) continue;
    if (!byWk.has(e.wk)) byWk.set(e.wk, []);
    byWk.get(e.wk).push({ ...e, home: mins(at, e) });
  }
  const picked = fixed.map((e) => ({ ...e, home: mins(at, e), star: true }));
  for (const wk of [...byWk.keys()].sort((x, y) => x - y)) {
    const here = byWk.get(wk).sort((x, y) => x.home - y.home), K = cfg.to ? K_THERE : K_NEAREST;
    const some = new Set(here.slice(0, K));
    // on the way to a far star, what is near it matters more than what is near home
    for (const s of fixed) {
      if (Math.abs(s.wk - wk) > STAR_WEEKS) continue;
      here.slice(K).map((e) => [km(s.lat, s.lon, e.lat, e.lon), e]).sort((x, y) => x[0] - y[0]).slice(0, K_STAR).forEach(([, e]) => some.add(e));
    }
    picked.push(...some);
  }
  const ev = pin(picked);
  ev.sort((x, y) => x.wk - y.wk || x.s - y.s);
  const nv = ev.length + 1;
  const M = new Float64Array(nv * nv);
  const pt = [at, ...ev];
  for (let i = 0; i < nv; i++) {
    for (let j = i + 1; j < nv; j++) {
      M[i * nv + j] = M[j * nv + i] = roadMin(b, pt[i], pt[j]);
    }
  }
  ev.forEach((e, i) => { e.v = i + 1; });
  // how many of the pool a car reaches in an evening
  const close = pool.filter((e) => roadMin(b, at, e) <= 180);
  return { pool, close, ev, nv, ...(fly ? travel(pt, M, fleet) : { M }) };
}

/* ---------- home ---------- */

function saveHome(h) {
  cfg.home = h;
  try { localStorage.setItem(HOME_KEY, JSON.stringify(h)); } catch { /* private mode etc. */ }
}
function loadHome() {
  try { return JSON.parse(localStorage.getItem(HOME_KEY) || "null"); } catch { return null; }
}

/* Asked once: remembered like the home, on this device. */
const WOMEN_KEY = "amplan.women";
function saveWomen() {
  try { localStorage.setItem(WOMEN_KEY, cfg.women ? "1" : ""); } catch { /* private mode etc. */ }
}
try { cfg.women = !!localStorage.getItem(WOMEN_KEY); } catch { /* the same */ }

/* ---------- rendering ---------- */

function segHtml(key, opts, cur) {
  return `<div class="seg pv-seg tp-seg" data-key="${key}">${opts.map(([v, label, tip]) =>
    `<button type="button" data-v="${v}" class="${String(v) === String(cur) ? "active" : ""}"
      ${tip ? tipAttrs(tip) : ""}>${label}</button>`).join("")}</div>`;
}

function rangeHtml(id, label, unit, tip) {
  return `<div class="tp-row"><label class="tp-label" for="${id}">${label}
      <span class="wi-of" ${tipAttrs(tip)}>?</span></label>
    <input class="wi-range tp-range" type="range" id="${id}" min="${MIN_LEN}" max="${MIN_LEN}" step="1"
      value="${MIN_LEN}" aria-describedby="${id}-out">
    <output class="tp-n-out" id="${id}-out"></output><span class="tp-unit">${unit}</span></div>`;
}

/* Where to: anywhere, or one country, state or province, with what is there
   this year for this player. */
function whereHtml() {
  const n = new Map();
  for (const e of cfg.likely ? all.concat(likely) : all) if (e.year === cfg.year && enters(e) && free(e)) n.set(e.region, (n.get(e.region) || 0) + 1);
  if (cfg.to && !n.has(cfg.to)) n.set(cfg.to, 0);
  const name = (r) => STATES[r] || PROVINCES[r] || r;
  const group = (label, rs) => (rs.length ? `<optgroup label="${label}">${rs.sort((x, y) => name(x).localeCompare(name(y))).map((r) =>
    `<option value="${esc(r)}"${r === cfg.to ? " selected" : ""}>${esc(name(r))} (${n.get(r).toLocaleString()})</option>`).join("")}</optgroup>` : "");
  const rs = [...n.keys()];
  return `<option value="">Anywhere</option>` + group("Countries", rs.filter((r) => !STATES[r] && !PROVINCES[r])) +
    group("United States", rs.filter((r) => STATES[r])) + group("Canada", rs.filter((r) => PROVINCES[r]));
}

function controlsHtml(b, all, likely) {
  const years = b.meta.years.map((y) => {
    const n = all.filter((e) => e.year === y).length, m = likely.filter((e) => e.year === y).length;
    return [y, `${y}`, `${n.toLocaleString()} events sanctioned${m ? `, ${m.toLocaleString()} likely repeats` : ""}`];
  });
  return `<div class="pv-panel">
    <div class="pv-head"><h2>Plan a season</h2><span class="pv-form">${all.length.toLocaleString()} events · alpha</span></div>
    <div class="pv-body tp-controls">
      <div class="tp-row tp-home-row-ctl"><label class="tp-label" for="am-home">Home</label>
        ${finderHtml("am-home", cfg.home ? cfg.home.label : "", "ZIP code, town or address: 66801, Emporia KS")}</div>
      ${b.more ? `<div class="tp-row"><span class="tp-label">Playing</span>${segHtml("playing", PLAYING, cfg.playing)}</div>` : ""}
      ${(b.women || []).length ? `<div class="tp-row"><span class="tp-label">Women's only</span>${segHtml("women", WOMEN, cfg.women ? "1" : "0")}</div>` : ""}
      <div class="tp-row"><span class="tp-label">Season</span>${segHtml("year", years, cfg.year)}</div>
      ${likely.length ? `<div class="tp-row"><span class="tp-label">Calendar</span>${segHtml("likely", CALS, cfg.likely ? "1" : "0")}
        <span id="am-cal-note" class="tp-unit"></span></div>` : ""}
      <div class="tp-row"><span class="tp-label">Tiers</span><div class="am-tiers">${TIERS.map(([t, label, tip]) =>
        `<label class="am-tier" data-t="${t}" ${tip ? tipAttrs(tip) : ""}><input type="checkbox" value="${t}" ${cfg.tiers.has(t) ? "checked" : ""}> ${label}</label>`).join("")}</div></div>
      <div class="tp-row"><span class="tp-label">Travel</span>${segHtml("travel", TRAVEL, cfg.travel)}</div>
      <div class="tp-row"><label class="tp-label" for="am-to">Where to</label>
        <select id="am-to" class="am-to">${whereHtml()}</select></div>
      <div class="tp-row"><span class="tp-label">Style</span>${segHtml("style", STYLES, cfg.style)}</div>
      ${weeksRowHtml("am-when")}
      ${rangeHtml("am-w", "On the road", "weekends",
        "How many weekends the trip spans, first event to last. Weekends in that span without an event are weekends off.")}
      ${rangeHtml("am-n", "Events", "played",
        "How many events you play: at most one a weekend, and no more than this calendar fits near you.")}
      <div class="tp-row tp-fit"><span class="tp-label"></span>
        <span id="am-fit-note" class="tp-unit"></span>
        <button type="button" class="tp-max" id="am-b2b">Back-to-back</button>
        <button type="button" class="tp-max" id="am-any">Any spacing</button>
        <button type="button" class="tp-max" id="am-fill">Fill</button></div>
      ${rowHtml("am-star")}${skipRowHtml("am-skip")}
    </div></div>`;
}

const eventLink = (e) => `<a href="https://www.pdga.com/tour/event/${e.id}" target="_blank" rel="noopener"${e.likely
  ? ` ${tipAttrs(`Links to the ${e.held[e.held.length - 1]} edition`)}` : ""}>${esc(e.name)}</a>`;
const likelyTag = (e) => (e.likely ? ` <span class="tp-likely" ${tipAttrs(`Likely repeat: held in ${e.held.join(" and ")}, ` +
  "not sanctioned for this season yet. Dates are last year's, moved to the same weekend.")}>likely</span>` : "");

function itineraryHtml(b, P, trips) {
  const hub = cfg.style === "hub";
  const home = esc(cfg.home.label);
  const d = (x, y) => P.M[x * P.nv + y];
  return trips.map((t, k) => {
    const S = t.path.map((i) => P.ev[i]);
    const legs = stops(t, P, P.ev, cfg.style), last = S[S.length - 1].v;
    const homeLeg = hub ? 0 : d(last, 0);
    const longest = Math.max(...legs.map((l) => Math.max(l.there, l.back || 0)), homeLeg);
    const weeks = S[S.length - 1].wk - S[0].wk + 1, off = weeks - S.length;
    const rowsHtml = legs.map((l, x) => {
      const gap = x > 0 ? l.e.wk - legs[x - 1].e.wk - 1 : 0;
      const drive = l.there + (l.back || 0);
      return (gap > 0 ? `<tr class="tp-offrow"><td></td><td>${plural(gap, "weekend")} off</td><td></td></tr>` : "") +
        `<tr${l.e.likely ? ` class="tp-lk-row"` : ""}><td class="tp-when">${l.e.likely ? "≈ " : ""}${dateRange(iso(l.e.s), iso(l.e.f))}</td>
          <td><span class="tp-cat">${esc(l.e.tier)}</span> ${starBtn(l.e.key, l.e.name, l.e.star)}${eventLink(l.e)}${likelyTag(l.e)}
            <span class="tp-at">${esc(l.e.place)}${rowHow(P, l)}${l.e.reg ? ` · <a href="${esc(l.e.reg)}" target="_blank" rel="noopener">register</a>` : ""}${skipBtn(l.e.key, l.e.name)}</span></td>
          <td class="num tp-drive">${drive ? "~" + hm(drive) : "—"}</td></tr>`;
    }).join("") + (hub ? "" : `<tr class="tp-homeleg"><td></td><td>Home to ${home}${P.flown ? `<span class="tp-at">${legHow(P, last, 0)}</span>` : ""}</td>
        <td class="num tp-drive">${homeLeg ? "~" + hm(homeLeg) : "—"}</td></tr>`);
    const nLk = S.filter((e) => e.likely).length;
    return `<details class="tp-trip-block"${k === 0 ? " open" : ""}>
      <summary class="tp-trip-head"><b>${k === 0 ? "Best trip" : `Option ${k + 1}`}</b> ·
        ${dateRange(iso(S[0].s), iso(S[S.length - 1].f))} · ${plural(S.length, "event")} over ${plural(weeks, "weekend")}${off ? ` (${off} off)` : ""} ·
        <b>~${hrs(t.total)}</b> ${toll()} · longest leg ~${hm(longest)}${nLk ? ` · <span class="tp-likely">${nLk} likely</span>` : ""}</summary>
      <div class="pv-scroll"><table class="table-ledger pv-tbl tp-legs">
        <thead><tr><th>Dates</th><th>Event</th><th class="num">${hub ? "Round trip" : flying() ? "Getting there" : "Drive there"}</th></tr></thead>
        <tbody>${rowsHtml}</tbody></table></div></details>`;
  }).join("");
}

function notesHtml(b) {
  const err = b.meta.drive.error || {};
  const band = (k) => (err[k] ? `${Math.round(err[k][0] * 100)}%` : "?");
  return `<div class="exp-banner">
      <p class="exp-title">Alpha · estimated travel times · every sanctioned event${b.more ? ", worldwide" : ""}</p>
      <p class="exp-text">Pick a home, the tiers you play and how long you'll travel, and this finds the trip with the least
        time on the way across every event the PDGA sanctions${b.more ? ", in any country, as an amateur or a pro" : ""}.</p>
    </div>
    <details class="tp-notes"><summary>What this assumes</summary><ul>
      <li>Drive times are <b>estimates</b> from straight-line distance, fitted to real road times: typically within
        ${band("600-1500 km")} on long drives but ${band("0-200 km")} off on short ones, so nearby events can swap order.</li>
      <li>A drive never crosses water a car can't: from Kansas it covers North America, from Turku it covers Finland.
        <i>Fly + rental</i> reaches everywhere, taking each leg by plane when that saves at least an hour, door to door. There
        is no free source of fares or timetables, so a flight is an estimate too: the drive to an airport near you, ${FLY.before}
        minutes before departure, the flying time, ${FLY.after} minutes to get the rental car, and ${FLY.connect} minutes for a
        connection unless a nonstop is likely. Trips are ranked by time, not cost.</li>
      <li><i>Where to</i> keeps the trip to one country, state or province. On <i>Home base</i>, events an ocean from home and no
        more than two weekends apart are one trip: you stay over there between them.</li>
      <li>Each weekend only the ${K_NEAREST} events nearest your home are considered (${K_THERE} with a place picked). On the 2026 calendar that found the
        same best trip as searching everything, for every home tested.</li>
      <li>A leg must fit between one event's last day and the next one's first at ${DRIVE_HOURS_PER_DAY} hours of driving a
        day.</li>
      <li>Events for women only are hidden unless you choose to show them. The PDGA's list doesn't mark them, so this goes by
        their names and can miss one.</li>
      <li>Under <i>When</i>, pick the first and last weekend you can travel, or tap single weekends on and off. No trip has
        an event on a weekend that is off. An event counts for the weekend nearest its last day, so a Tuesday one goes with the weekend
        before. Your weekends stay on this device.</li>
      <li>An event under <i>Going to</i> is in every trip, whatever its tier. <i>Skip</i> one, because it doesn't offer your division
        say, and no trip plays it. Both lists stay on this device.</li>
      <li>Events are PDGA-sanctioned, not cancelled, not leagues, and listed as open to you: Am or Pro-Am for amateurs, Pro or
        Pro-Am for pros. Divisions, invitations and qualifying aren't checked: an event listed Pro-Am may not offer
        yours. <i>Skip</i> it if so.</li>
      <li>Next season fills in as events are sanctioned — B and C-tier dates are approved through the winter.${b.meta.likely && b.meta.likely.n
        ? ` <i>+ Likely repeats</i> fills the gap with events held each of the last two years that aren't sanctioned yet,
        matched year to year by name, place and weekend. They're a guess, not a schedule: dates are last year's moved
        to the same weekend, and each links to its last edition, not a registration page. A B-tier that still isn't sanctioned
        four weeks out is dropped, and a C-tier two weeks out: last year nearly all repeating B-tiers and about 80% of C-tiers
        were listed by then. Once the PDGA's A-tier schedule for a season is out, in December, A-tiers, Elite stops and
        majors are never guessed.` : ""}</li>
    </ul></details>`;
}

/* ---------- the run ---------- */

let all = null, places = null, likely = null;

function syncSliders(span, weeks, n, fitMax, pinned) {
  const w = $("#am-w"), nn = $("#am-n");
  w.min = String(Math.min(weeks, Math.max(MIN_LEN, pinned.weeks))); w.max = String(Math.max(MIN_LEN, span)); w.value = String(weeks);
  $("#am-w-out").textContent = String(weeks);
  nn.min = String(Math.min(n, Math.max(MIN_LEN, pinned.n))); nn.max = String(Math.max(MIN_LEN, fitMax)); nn.value = String(n);
  nn.disabled = fitMax <= MIN_LEN;
  $("#am-n-out").textContent = String(n);
  const off = weeks - n;
  $("#am-fit-note").textContent =
    `${off ? `up to ${plural(off, "weekend")} off` : "back-to-back"} · at most ${fitMax} events fit in ${weeks} weekends`;
}

/* The sliders and a new choice of weekends: see tourplan.js `refit`. */
let wanted = { weeks: cfg.weeks, n: cfg.n };
function refit(b) {
  wanted ||= { weeks: cfg.weeks, n: cfg.n };
  Object.assign(cfg, wanted);
  if (!cfg.home || !cfg.tiers.size || !weekends.out(cfg.year).length) return;
  const P = problem(b, all, cfg.home, likely);
  if (P.ev.length && !P.pinned.clash && maxFit(P.ev, P.M, P.nv, Math.max(P.pinned.weeks, Math.min(cfg.weeks, P.span))) < cfg.n) cfg.weeks = Infinity;
}

function update(b, backToBack = false) {
  const el = $("#am-results");
  if (!cfg.home) {
    el.innerHTML = `<p class="pv-intro">Choose a home above (a ZIP code, a town, an address or your location) to see your trips.</p>`;
    return;
  }
  if (!cfg.tiers.size) {
    el.innerHTML = `<p class="pv-intro">Tick at least one tier.</p>`;
    return;
  }
  const calNote = $("#am-cal-note");
  if (calNote) {
    const mine = (list) => list.filter((e) => e.year === cfg.year && enters(e)).length, n = mine(all), m = mine(likely);
    calNote.textContent = m ? `${n.toLocaleString()} sanctioned + ${m.toLocaleString()} likely in ${cfg.year}`
      : `no likely repeats for ${cfg.year}`;
  }
  const picked = weekends.out(cfg.year).length > 0, days = weekends.on(cfg.year).length;
  let P, fitMax;
  for (let guard = 0; guard < 60; guard++) {
    P = problem(b, all, cfg.home, likely);
    if (!P.ev.length || P.pinned.clash) break;
    const weeks = Math.max(MIN_LEN, P.pinned.weeks, Math.min(cfg.weeks, P.span));
    fitMax = maxFit(P.ev, P.M, P.nv, weeks);
    if ((P.pinned.n || picked) && fitMax < MIN_LEN) break;
    cfg.weeks = weeks;
    cfg.n = Math.max(Math.min(cfg.n, fitMax, cfg.weeks), Math.min(Math.max(MIN_LEN, P.pinned.n), fitMax));
    if (!(backToBack && cfg.n < cfg.weeks && cfg.n >= MIN_LEN)) break;
    cfg.weeks = cfg.n;
  }
  const there = cfg.to ? ` in ${STATES[cfg.to] || PROVINCES[cfg.to] || cfg.to}` : "";
  const two = picked && days < MIN_LEN;             // the weekends are too few whatever else is set
  if (!P.ev.length && !two) {
    // nothing to size the sliders by, so they keep what the reader set
    el.innerHTML = `<p class="pv-intro"><b>No matching ${cfg.year} events${esc(there)}${flying() ? "" : ` that you can drive to from ${esc(cfg.home.label)}`}.</b>
      Try ${picked ? "more weekends, " : ""}${flying() ? "" : "Fly + rental, "}more tiers or another ${cfg.to ? "place" : "season"}.</p>`;
    el.dataset.drawn = String(+(el.dataset.drawn || 0) + 1);
    return;
  }
  if (P.pinned.clash || (P.pinned.n && fitMax < MIN_LEN)) {
    const L = P.pinned.list, i = L.findIndex((e, k) => k > 0 && !fits(P.M[L[k - 1].v * P.nv + e.v], L[k - 1], e));
    el.innerHTML = `<p class="pv-intro"><b>No trip fits.</b> ${P.pinned.clash
      ? clashHtml(P.pinned.clash, (e) => dateRange(iso(e.s), iso(e.f)))
      : i > 0 ? `There isn't time to get from <b>${esc(L[i - 1].name)}</b> to <b>${esc(L[i].name)}</b>${flying() ? "" : " by car: try Fly + rental"}.`
        : "Nothing else connects with the event you're going to: try more tiers."}</p>`;
    el.dataset.drawn = String(+(el.dataset.drawn || 0) + 1);
    return;
  }
  if (two || (picked && fitMax < MIN_LEN)) {
    el.innerHTML = `<p class="pv-intro"><b>No trip fits.</b> ${two ? "Pick at least two weekends under <b>When</b>."
      : `Fewer than two of these events connect on the ${days} weekends you can travel. Add weekends or tiers, or try Any spacing.`}</p>`;
    el.dataset.drawn = String(+(el.dataset.drawn || 0) + 1);
    return;
  }
  syncSliders(P.span, cfg.weeks, cfg.n, fitMax, P.pinned);
  const nearby = P.close, nearLk = nearby.filter((e) => e.likely).length;
  let head = cfg.to && !nearby.length
    ? `<p class="pv-lede">${P.pool.length.toLocaleString()} matching ${cfg.year} events${esc(there)}.</p>` : `<p class="pv-lede">${nearby.length.toLocaleString()} of ${P.pool.length.toLocaleString()} matching ${cfg.year}
    events${esc(there)}${nearLk ? ` (${nearLk.toLocaleString()} of them likely repeats)` : ""} are within about 3 hours of ${esc(cfg.home.label)}.</p>`;
  const trips = cfg.n >= MIN_LEN ? tripsFrom(0, P.ev, P.M, P.nv, cfg.n, cfg.weeks, cfg.style,
    { away: P.away ? P.away.subarray(0, P.nv) : null }) : [];
  const seen = new Set(), alts = [];
  for (const t of trips) {
    const wk = P.ev[t.path[0]].wk;
    if (seen.has(wk)) continue;
    seen.add(wk); alts.push(t);
    if (alts.length >= ALT_TRIPS) break;
  }
  if (flying() && !cfg.to && alts.length && !stops(alts[0], P, P.ev, cfg.style).some((s) => P.flown[s.from * P.nv + s.e.v])) {
    head += `<p class="pv-lede">With this much near home, flying never saves time. Pick a country or a state under
      <b>Where to</b> to plan a trip there.</p>`;
  }
  const tryThis = cfg.to && !flying() ? "Fly + rental, " : "";
  el.dataset.drawn = String(+(el.dataset.drawn || 0) + 1);
  el.innerHTML = `<div class="pv-panel" id="am-itin">
    <div class="pv-head"><h2>From ${esc(cfg.home.label)}${esc(there && there.replace(" in ", " to "))}</h2>
      <span class="pv-form">${cfg.n} events in ≤${cfg.weeks} weekends · ${cfg.style === "hub" ? "home between events" : "road trip"}</span></div>
    <div class="pv-body">${head}<div class="pm-host" id="am-map"></div>${alts.length ? itineraryHtml(b, P, alts)
      : `<p class="pv-lede"><b>No trip fits.</b> Try ${tryThis}more weekends, fewer events, more tiers${cfg.style === "hub" ? " or Road trip" : ""}.</p>`}</div></div>`;
  mapTrip(b, P, alts, 0);
  el.querySelectorAll(".tp-trip-block").forEach((d, k) => d.addEventListener("toggle", () => {
    if (d.open) mapTrip(b, P, alts, k);
  }));
}

/* The map above the itinerary: trip `k` (the open one) and every event the
   search considered (the nearest few each weekend) as dots. "Set home on
   map" drops the home where the next tap lands. */
function mapTrip(b, P, alts, k) {
  const host = $("#am-map");
  if (!host) return;
  const t = alts[k];
  drawMap(host, {
    home: cfg.home,
    stops: t ? stops(t, P, P.ev, cfg.style).map(({ e, stay }) => {
      return { stay, lat: e.lat, lon: e.lon, name: e.name, when: dateRange(iso(e.s), iso(e.f)), at: e.place, likely: !!e.likely };
    }) : [],
    style: cfg.style,
    dots: P.ev.map((e) => ({ lat: e.lat, lon: e.lon, likely: !!e.likely })),
    label: `Map of the trip from ${cfg.home.label}`,
    keyText: "numbered: this trip's events in order · dots: the events the search weighed (the nearest each weekend)",
    onPick: async (lat, lon) => {
      saveHome({ label: await pointLabel(lat, lon), lat, lon });
      const input = $("#am-home");
      if (input) input.value = cfg.home.label;
      resetView(host);
      update(b);
    },
  });
}

async function renderAmPlan() {
  const el = $("#view-am");
  $("#kicker").textContent = "Am Planner · alpha";
  $("#headline").textContent = "Plan your season of sanctioned events";
  $("#how-link").href = "how-it-works.html";
  $("#live-note").hidden = true;
  $("#sub-lede").textContent = "Every PDGA-sanctioned event, from your home";
  const [b] = await Promise.all([loadAm(), loadAir()]);
  if (!b) {
    $("#stakes-line").innerHTML = `<b class="al">Not published yet.</b>`;
    $("#meta-line").textContent = "no bundle available";
    el.innerHTML = `<p class="pv-intro">The amateur planner's data hasn't been published yet; it goes up with the next
      daily refresh.</p>`;
    return;
  }
  all ||= rows(b);
  likely ||= likelyRows(b);
  places ||= placeList(all.concat(likely));
  if (cfg.year == null) {
    // next season once it has enough of a calendar to plan around
    const [y0, y1] = b.meta.years;
    cfg.year = b.events.filter((r) => iso(r[b.meta.fields.indexOf("start")]).startsWith(`${y1}`)).length >= 1000 ? y1 : y0;
  }
  cfg.home ||= loadHome();
  $("#stakes-line").innerHTML = `<b class="lk">${all.length.toLocaleString()}</b> sanctioned events in ` +
    `${b.meta.years.join(" and ")} · ${b.more ? "worldwide" : "US and Canada"}`;
  $("#meta-line").innerHTML = `events: PDGA · travel times: estimated`;
  $("#pdga-attribution").innerHTML = `Event data © PDGA · PDGA Authorized Developer · places © <a href="https://www.geonames.org">GeoNames</a> (<a href="https://creativecommons.org/licenses/by/4.0/">CC-BY 4.0</a>), ZIP codes: US Census, airports: <a href="https://ourairports.com">OurAirports</a>, map: <a href="https://www.naturalearthdata.com">Natural Earth</a>`;

  el.innerHTML = notesHtml(b) + controlsHtml(b, all, likely) + `<div id="am-results"></div>`;
  const go = (b2b = false) => update(b, b2b);
  // what "Where to" counts and which tiers there are depend on the rest
  const refill = () => {
    $("#am-to").innerHTML = whereHtml();
    el.querySelector(`.am-tier[data-t="ES"]`).hidden = cfg.playing !== "pro";
    drawStars();
    drawSkips();
    drawWeeks();
  };
  const every = [...all, ...likely].map(asStar);
  stars.follow(every);
  skips.follow(every);
  const starred = () => { drawStars(); drawSkips(); go(); };
  const drawStars = wireStars(el, "am-star", stars, {
    all: () => [...all, ...likely].filter((e) => e.year === cfg.year && enters(e)).map(asStar), why: whyOut, changed: () => starred(), skips,
  });
  const drawSkips = wireSkips(el, "am-skip", skips, { shown: (s) => s.year === cfg.year, changed: () => starred() });
  const drawWeeks = wireWeeks(el, "am-when", weekends, { year: () => cfg.year, changed: () => { refit(b); refill(); go(); } });
  wireTaps($("#am-results"), stars, skips, (key) => asStar(byKey(key)), starred);
  refill();

  el.querySelectorAll(".tp-seg").forEach((seg) => seg.querySelectorAll("button").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const k = seg.dataset.key;
      if (k === "travel" && btn.dataset.v === "fly" && !(await loadAir())) {
        $("#am-fit-note").textContent = "The airport list didn't load: try Fly + rental again.";
        return;
      }
      cfg[k] = k === "year" ? +btn.dataset.v : k === "likely" || k === "women" ? btn.dataset.v === "1" : btn.dataset.v;
      if (k === "women") saveWomen();
      seg.querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === btn));
      if (k === "year" && wanted) refit(b);         // each season has its own weekends
      refill();
      go();
    })));
  el.querySelectorAll(".am-tier input").forEach((cb) => cb.addEventListener("change", () => {
    if (cb.checked) cfg.tiers.add(cb.value); else cfg.tiers.delete(cb.value);
    go();
  }));
  $("#am-to").addEventListener("change", (e) => { cfg.to = e.target.value; go(); });
  let frame = 0;
  for (const [id, key] of [["#am-w", "weeks"], ["#am-n", "n"]]) {
    el.querySelector(id).addEventListener("input", (e) => {
      wanted = null;
      cfg[key] = +e.target.value;
      $(`${id}-out`).textContent = e.target.value;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => go());
    });
  }
  el.querySelectorAll(".tp-fit button").forEach((x) => x.addEventListener("click", () => { wanted = null; }));
  el.querySelector("#am-b2b").addEventListener("click", () => { cfg.weeks = cfg.n; go(true); });
  el.querySelector("#am-any").addEventListener("click", () => { cfg.weeks = Infinity; go(); });
  el.querySelector("#am-fill").addEventListener("click", () => { cfg.n = Infinity; go(); });
  wireFinder(el, "am-home", {
    places: () => places.map((p) => ({ ...p, kind: "place", sub: "event town" })),
    onPick: (h) => {
      if (!h) return;   // a cleared box keeps the last home until another is picked
      saveHome({ label: h.label, lat: h.lat, lon: h.lon });
      const host = $("#am-map");
      if (host) resetView(host);
      go();
    },
  });
  if (wanted && weekends.out(cfg.year).length) refit(b);
  go();
}

export { renderAmPlan, tierGroups, problem, rows, likelyRows };
