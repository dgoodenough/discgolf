/* The planners' arithmetic: the trip search against trying everything, and the
   home finder against the tables it ships with. */
import "./globals.mjs";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { DOCS, bundle, seed } from "./bundles.mjs";
import { NO_ROAD, landAt, planes, travel } from "../../docs/js/tourplan-fly.js";
import { DRIVE_HOURS_PER_DAY, clampQuery, dayNum, maxFill, maxFit, prepare, rank, starsOf, tripsFrom } from "../../docs/js/tourplan-search.js";
import { albers, around, km, loadTowns, loadZips, search } from "../../docs/js/geo.js";
import { Weekends, weekendOf, weekendsOf } from "../../docs/js/planweeks.js";

/* A small made-up season: towns on a line of drives, events on nearby weekends. */
function madeUp() {
  const towns = 6, events = 9, pick = (n) => Math.floor(Math.random() * n);
  const minutes = Array.from({ length: towns * towns }, () => 60 + pick(2400));
  for (let i = 0; i < towns; i++) minutes[i * towns + i] = 0;
  const day = (n) => new Date(Date.UTC(2027, 2, 5 + n)).toISOString().slice(0, 10);
  return { minutes, venues: Array.from({ length: towns }, () => ({})),
    events: Array.from({ length: events }, () => {
      const wk = pick(6), starts = pick(2);
      return { v: pick(towns), wk, start: day(7 * wk + starts), end: day(7 * wk + 2), cat: pick(2) ? "elite" : "a", mpo: true };
    }) };
}

/* Every trip of `n` events in `weeks` weekends from home h, the slow way;
   with `atiers`, only those with exactly that many A-tiers; with `away`, the
   towns it is too far to go home from between events two weekends apart. */
function tryEverything(ev, M, nv, h, n, weeks, style, atiers = null, away = null, stars = []) {
  let best = Infinity;
  const leg = (p, e) => (style === "hub" && !(away?.[p.v] && away[e.v] && e.wk - p.wk <= 2) ? M[p.v * nv + h] + M[h * nv + e.v] : M[p.v * nv + e.v]);
  const go = (path, cost) => {
    const last = path.at(-1);
    if (path.length === n) {
      if (!stars.every((s) => path.some((e) => e.name === s))) return;
      if (atiers == null || path.filter((e) => e.cat === "a").length === atiers) best = Math.min(best, cost + M[last.v * nv + h]);
      return;
    }
    for (const e of ev) {
      if (e.wk <= last.wk || e.s <= last.f || e.wk - path[0].wk + 1 > weeks) continue;
      const c = leg(last, e);
      if (c <= (e.s - last.f) * DRIVE_HOURS_PER_DAY * 60) go([...path, e], cost + c);
    }
  };
  for (const e of ev) go([e], M[h * nv + e.v]);
  return best;
}

test("the trip search finds what trying every trip finds", () => {
  seed(3);
  let found = 0;
  for (let k = 0; k < 40; k++) {
    const b = madeUp(), nv = b.venues.length;
    for (const weeks of [2, 4, 6]) {
      const ev = prepare(b, "mpo", "all", 52);
      let most = 0;
      for (let n = 1; n <= weeks; n++) {
        for (const style of ["road", "hub"]) for (const h of [0, 3]) {
          const want = tryEverything(ev, b.minutes, nv, h, n, weeks, style);
          const got = tripsFrom(h, ev, b.minutes, nv, n, weeks, style)[0]?.total ?? Infinity;
          assert.equal(got, want, `season ${k}: ${n} events in ${weeks} weekends, ${style}`);
          if (want < Infinity) { found++; if (style === "road") most = n; }
        }
      }
      assert.equal(maxFit(ev, b.minutes, nv, weeks), most, `season ${k}: most events in ${weeks} weekends`);
    }
  }
  assert.ok(found > 500, "too few trips to mean anything");
});

test("a trip with so many tour events and so many A-tiers is the cheapest such trip", () => {
  seed(4);
  let found = 0;
  for (let k = 0; k < 40; k++) {
    const b = madeUp(), nv = b.venues.length, ev = prepare(b, "mpo", "all", 52);
    for (const weeks of [3, 6]) for (let tour = 0; tour <= weeks; tour++) {
      let most = -1;
      for (let atiers = 0; tour + atiers <= weeks; atiers++) {
        if (tour + atiers === 0) continue;
        for (const style of ["road", "hub"]) for (const h of [0, 3]) {
          const want = tryEverything(ev, b.minutes, nv, h, tour + atiers, weeks, style, atiers);
          const [got] = tripsFrom(h, ev, b.minutes, nv, tour + atiers, weeks, style, { atiers });
          assert.equal(got?.total ?? Infinity, want, `season ${k}: ${tour} + ${atiers} in ${weeks} weekends, ${style}`);
          if (!got) continue;
          assert.equal(got.path.filter((i) => ev[i].cat === "a").length, atiers);
          found++;
          if (style === "road") most = atiers;
        }
      }
      if (tour) assert.equal(maxFill(ev, b.minutes, nv, weeks, tour), most, `season ${k}: most A-tiers beside ${tour} in ${weeks}`);
    }
  }
  assert.ok(found > 500, "too few trips to mean anything");
});

test("every trip goes to the starred events, and is the cheapest that does", () => {
  seed(6);
  let found = 0, clashes = 0, cost = 0;
  for (let k = 0; k < 80; k++) {
    const b = madeUp(), nv = b.venues.length;
    b.events.forEach((e, i) => { e.name = `E${i}`; });
    const stars = ["E1", "E4"].slice(0, 1 + (k % 2));
    // with the set at "tour", a starred A-tier is in play all the same
    const set = k % 3 ? "all" : "tour", ev = prepare(b, "mpo", set, 52, false, stars);
    const free = prepare(b, "mpo", "all", 52).filter((e) => set === "all" || e.cat !== "a" || stars.includes(e.name));
    const { clash, n: pinned, weeks: least } = starsOf(ev);
    assert.equal(pinned, stars.length);
    if (clash) { clashes++; continue; }
    // the whole season, and no more weekends than the stars themselves span
    for (const weeks of new Set([6, Math.max(2, least)])) { let most = 0;
    for (let n = 1; n <= weeks; n++) for (const style of ["road", "hub"]) for (const h of [0, 3]) {
      const want = tryEverything(free, b.minutes, nv, h, n, weeks, style, null, null, stars);
      const [got] = tripsFrom(h, ev, b.minutes, nv, n, weeks, style);
      assert.equal(got?.total ?? Infinity, want, `season ${k}: ${n} events, ${style}`);
      if (!got) continue;
      assert.ok(stars.every((s) => got.path.some((i) => ev[i].name === s)));
      found++;
      if (style === "road") most = n;
      if (want > tryEverything(free, b.minutes, nv, h, n, weeks, style)) cost++;
    }
    assert.equal(maxFit(ev, b.minutes, nv, weeks), most, `season ${k}: most events around the stars`); }
    if (set === "all") {
      const c = clampQuery(b, { div: "mpo", set, weeks: 2, tour: 0, atiers: 0, stars });
      assert.ok(c.weeks >= c.pinned.weeks);
      if (c.n) assert.ok(c.atiers >= c.pinned.a && c.tour >= c.pinned.n - c.pinned.a, `season ${k}: a count is below its stars`);
    }
  }
  assert.ok(found > 300 && clashes > 3 && cost > 50, `${found} trips, ${clashes} clashes, ${cost} dearer for a star`);
});

test("a Home base trip that flies stays out between events an ocean away, and only those", () => {
  seed(5);
  let stayed = 0;
  for (let k = 0; k < 40; k++) {
    const b = madeUp(), nv = b.venues.length, ev = prepare(b, "mpo", "all", 52);
    const away = Uint8Array.from({ length: nv }, (_, v) => (v >= 3 ? 1 : 0));
    for (const n of [2, 3, 4]) for (const h of [0, 1]) {
      const want = tryEverything(ev, b.minutes, nv, h, n, 6, "hub", null, away);
      assert.equal(tripsFrom(h, ev, b.minutes, nv, n, 6, "hub", { away })[0]?.total ?? Infinity, want, `season ${k}: ${n} events`);
      if (want !== tryEverything(ev, b.minutes, nv, h, n, 6, "hub")) stayed++;
    }
  }
  assert.ok(stayed > 20, "staying out hardly ever mattered");
});

const AIR = JSON.parse(readFileSync(path.join(DOCS, "geo/airports.json"), "utf8")).airports;

test("a flight takes about what one takes, and is only taken when it saves time", () => {
  const at = (lat, lon) => ({ lat, lon, land: landAt(lat, lon, AIR) });
  const P = [at(35.22, -80.84), at(28.0, -82.5), at(45.5, -122.6), at(33.95, -83.4), at(59.44, 24.76), at(59.9, 10.75), at(-37.8, 145)];
  assert.deepEqual(P.map((p) => p.land), ["NA", "NA", "NA", "NA", "BALTIC", "EU", "AU"]);
  const nv = P.length, road = new Float64Array(nv * nv);
  P.forEach((p, i) => P.forEach((q, j) => { road[i * nv + j] = i === j ? 0 : p.land === q.land ? 55 + 0.79 * km(p.lat, p.lon, q.lat, q.lon) : NO_ROAD; }));
  const T = travel(P, road, planes(AIR));
  const hours = (i, j) => T.M[i * nv + j] / 60;
  const between = (i, j, lo, hi) => assert.ok(hours(i, j) > lo && hours(i, j) < hi, `${i} to ${j} took ${hours(i, j)} hours`);
  between(0, 1, 4, 6);            // Charlotte to Tampa
  between(0, 2, 7, 11);           // to Portland
  between(0, 4, 12, 20);          // to Tallinn
  between(4, 5, 4, 8);            // Tallinn to Oslo
  between(0, 6, 22, 34);          // Charlotte to Melbourne
  assert.equal(T.flown[0 * nv + 3], 0, "Charlotte to Athens is a drive");
  assert.deepEqual([T.leg(0, 2).from, T.leg(0, 2).to], ["CLT", "PDX"]);
  for (let i = 0; i < nv; i++) for (let j = 0; j < nv; j++) {
    assert.equal(T.M[i * nv + j], T.M[j * nv + i]);
    assert.ok(T.M[i * nv + j] <= road[i * nv + j] && T.M[i * nv + j] < NO_ROAD);
    assert.equal(T.away[i * nv + j], (P[i].land === "NA") !== (P[j].land === "NA") || (i === 6) !== (j === 6) ? 1 : 0);
  }
});

test("tour events keep their places when weekends run short, and A-tiers give way", () => {
  const b = bundle("preseason/tourplan.json");
  const ask = (q) => clampQuery(b, { div: "mpo", set: "all", style: "road", likely: false, ...q });
  const season = ask({ weeks: Infinity, tour: Infinity, atiers: Infinity });
  assert.equal(season.tour, season.tourMax);
  assert.ok(season.atiers > 0 && season.atiers === season.atierMax);
  let before = 0;
  for (const weeks of [4, 8, 12, season.weeks]) {
    const c = ask({ weeks, tour: Infinity, atiers: 3 });
    assert.equal(c.tour, clampQuery(b, { div: "mpo", set: "tour", weeks, n: 99 }).fitMax);
    assert.ok(c.tour >= before && c.atiers <= 3 && c.n <= c.weeks);
    before = c.tour;
    const r = rank(b, c);
    assert.ok(r.homes.length > 0 && r.homes.every((h) => h.path.filter((i) => c.ev[i].cat === "a").length === c.atiers));
  }
  // adding A-tiers never costs a tour event
  for (const atiers of [0, 2, 20]) assert.equal(ask({ weeks: 12, tour: 6, atiers }).tour, 6);
  assert.equal(ask({ weeks: 6, tour: 0, atiers: 0 }).atiers, 2);
});

test("the real calendar: homes come back cheapest first, and a request is cut to what fits", () => {
  const b = bundle("preseason/tourplan.json");
  const q = { div: "mpo", set: "tour", weeks: 6, n: 5, style: "road", likely: false };
  const r = rank(b, q);
  assert.ok(r.homes.length > 5);
  r.homes.forEach((h, i) => {
    assert.equal(h.path.length, r.n);
    if (i) assert.ok(h.total >= r.homes[i - 1].total);
  });
  const c = clampQuery(b, { ...q, weeks: 500, n: 500 });
  assert.ok(c.weeks < 60 && c.n === c.fitMax);
});

test("the map's projection goes there and back", () => {
  const o = JSON.parse(readFileSync(path.join(DOCS, "geo/outline.json"), "utf8"));
  const p = albers(o.meta.projection);
  for (const [lat, lon] of [[38.4, -96.2], [25.8, -80.2], [47.6, -122.3], [44.6, -72.8]]) {
    const [a, b] = p.inv(...p.fwd(lat, lon));
    assert.ok(km(lat, lon, a, b) < 0.01, `${lat}, ${lon} came back as ${a}, ${b}`);
  }
});

test("the overseas map's projection goes there and back, true to scale at its middle", () => {
  for (const [lat, lon] of [[59.4, 24.8], [-37.8, 145], [35.7, 139.7], [-41, 174.8]]) {
    const p = around(lat, lon), [x, y] = p.fwd(lat + 3, lon + 4), [a, b] = p.inv(x, y);
    assert.ok(km(lat + 3, lon + 4, a, b) < 0.01, `${lat}, ${lon} came back as ${a}, ${b}`);
    assert.ok(y < 0 && x > 0, "north is up and east is right");
    assert.ok(Math.abs(Math.hypot(x, y) - km(lat, lon, lat + 3, lon + 4)) < 1);
  }
});

test("a home is found by town, ZIP or address, on the reader's own device", async () => {
  const asked = [];
  globalThis.fetch = async (url) => {
    asked.push(url);
    const text = readFileSync(path.join(DOCS, url), "utf8");
    return { ok: true, json: async () => JSON.parse(text) };
  };
  await loadTowns(); await loadZips();
  assert.equal(search("Emporia, KS")[0].label, "Emporia, KS");
  assert.equal(search("emporia ks")[0].label, "Emporia, KS");
  assert.equal(search("123 Main St, Emporia, KS")[0].label, "Emporia, KS");
  assert.equal(search("123 Main St, Emporia, KS 66801")[0].label, "ZIP 66801");
  assert.match(search("66801")[0].sub, /KS$/);
  assert.equal(search("00000")[0].kind, "hint");
  assert.match(search("V6B 1A1")[0].label, /Canadian/);
  assert.ok(asked.every((u) => u.startsWith("geo/")), `asked for ${asked}`);
});

test("weekends are counted as the pipeline counts them, and a trip keeps to the ones that are on", () => {
  const am = bundle("preseason/amplan.json"), F = am.meta.fields, tour = bundle("preseason/tourplan.json");
  for (const r of [...am.events, ...(am.more || [])]) assert.equal(weekendOf(r[F.indexOf("end")]), r[F.indexOf("wk")]);
  const zero = new Set(tour.events.map((e) => weekendOf(dayNum(e.end)) - e.wk));
  assert.equal(zero.size, 1);
  assert.equal(weekendsOf(2027)[0], [...zero][0]);                    // both start with New Year's weekend
  for (const y of [2026, 2027, 2028, 2032]) assert.ok([52, 53].includes(weekendsOf(y).length));

  const w = new Weekends("test"), all = weekendsOf(2027), y = 2027;
  assert.deepEqual(w.on(y), all);
  w.from(y, all[10]); w.to(y, all[20]);
  assert.deepEqual(w.on(y), all.slice(10, 21));
  w.set(y, w.on(y).filter((x) => x !== all[15]));
  w.from(y, all[8]);                                                  // opens up two, and leaves the gap
  assert.deepEqual(w.on(y), all.slice(8, 21).filter((x) => x !== all[15]));
  w.from(y, all[30]);                                                 // past the old end: to the season's
  assert.deepEqual(w.on(y), all.slice(30));
  w.to(y, all[5]);
  assert.deepEqual(w.on(y), all.slice(0, 6));
  w.set(y, []);
  w.from(y, all[40]);
  assert.deepEqual(w.on(y), all.slice(40));
  assert.deepEqual(w.on(2026), weekendsOf(2026));                     // another season is another list

  seed(9);
  for (let k = 0; k < 40; k++) {
    const b = madeUp(), off = [1, 4].map((i) => b.events[i].wk);
    b.events.forEach((e, i) => { e.name = `E${i}`; });
    const less = { ...b, events: b.events.filter((e) => !off.includes(e.wk)) };
    const stars = ["E1", "E2"], q = { div: "mpo", set: "all", weeks: 6, tour: 2, atiers: 1 };
    const on = stars.filter((n) => less.events.some((e) => e.name === n));
    const [got, want] = [clampQuery(b, { ...q, stars, off }), clampQuery(less, { ...q, stars: on })];
    for (const key of ["weeks", "tour", "atiers", "n", "span", "tourMax", "atierMax"]) assert.equal(got[key], want[key], key);
    assert.deepEqual(got.ev.map((e) => e.name), want.ev.map((e) => e.name));
  }
});
