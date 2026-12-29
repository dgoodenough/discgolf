/* The planners' arithmetic: the trip search against trying everything, and the
   home finder against the tables it ships with. */
import "./globals.mjs";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { DOCS, bundle, seed } from "./bundles.mjs";
import { DRIVE_HOURS_PER_DAY, clampQuery, maxFit, prepare, rank, tripsFrom } from "../../docs/js/tourplan-search.js";
import { albers, km, loadTowns, loadZips, search } from "../../docs/js/geo.js";

/* A small made-up season: towns on a line of drives, events on nearby weekends. */
function madeUp() {
  const towns = 6, events = 9, pick = (n) => Math.floor(Math.random() * n);
  const minutes = Array.from({ length: towns * towns }, () => 60 + pick(2400));
  for (let i = 0; i < towns; i++) minutes[i * towns + i] = 0;
  const day = (n) => new Date(Date.UTC(2027, 2, 5 + n)).toISOString().slice(0, 10);
  return { minutes, venues: Array.from({ length: towns }, () => ({})),
    events: Array.from({ length: events }, () => {
      const wk = pick(6), starts = pick(2);
      return { v: pick(towns), wk, start: day(7 * wk + starts), end: day(7 * wk + 2), cat: "elite", mpo: true };
    }) };
}

/* Every trip of `n` events in `weeks` weekends from home h, the slow way. */
function tryEverything(ev, M, nv, h, n, weeks, style) {
  let best = Infinity;
  const leg = (p, e) => (style === "hub" ? M[p.v * nv + h] + M[h * nv + e.v] : M[p.v * nv + e.v]);
  const go = (path, cost) => {
    const last = path.at(-1);
    if (path.length === n) { best = Math.min(best, cost + M[last.v * nv + h]); return; }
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
