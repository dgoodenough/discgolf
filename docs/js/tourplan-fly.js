/* Flying, for both planners: door-to-door time between two places by plane and
   rental car, and which of flying and driving a leg should be.

   No fares and no timetables: neither has an open source. A flight is an
   estimate from the airports near each end (docs/geo/airports.json, every one
   with scheduled service): the drive there, the time airports take, the
   distance at a jet's speed, and a connection wherever the airports involved
   are unlikely to have a nonstop. It touches no DOM.

   Places are { lat, lon, land }. A land (dgpt/lands.py) is somewhere a car can
   reach all of; two lands have no road between them, and nobody drives to an
   airport in another one.

   Also here: what an itinerary says about each leg, for both planners. */

import { esc } from "./core.js";
import { km } from "./geo.js";
import { staysOut } from "./tourplan-search.js";

const FLY = {
  before: 90,          // minutes from the airport's door to pushing back
  after: 45,           // landing, bags, and the rental desk
  taxi: 35, kmh: 810,  // gate to gate: minutes on top of cruising at this speed
  connect: 100,        // each change of planes
  nonstopKm: [700, 3500],  // how far a hub flies direct to a small airport, and to a large one
  longKm: 5000,        // beyond this, two airports that aren't hubs are two changes
  saves: 60,           // minutes each way flying must save over driving
};
const ACCESS = { a: 10, b: 0.89 };   // minutes to drive a short hop, a + b * km, unless the bundle fitted its own
const NEAREST = 3;           // airports weighed at each end, plus the nearest hub
const HUB = 2, HUB_KM = 400;
const AWAY_KM = 5000;        // events this far from home: stay out there between them
const NO_ROAD = 99999;       // the bundle's matrix, between lands (dgpt/tourplan.py)

/* The flights there are: `air` is airports.json's table, `fit` the short-hop
   drive to an airport. near(p) is the airports a traveller at `p` would weigh,
   with the drive to each, worked out once per place. */
function planes(air, fit = ACCESS) {
  const known = new Map();
  const near = (p) => {
    const key = `${p.lat},${p.lon}`;
    if (known.has(key)) return known.get(key);
    // most of a big land's airports are nowhere near: look within a box first
    const lands = air[p.land] || air[landAt(p.lat, p.lon, air)];
    const box = lands.filter((a) => Math.abs(a[1] - p.lat) < 5 && Math.abs(a[2] - p.lon) < 8);
    const pool = (box.length >= 2 * NEAREST ? box : lands)
      .map(([code, lat, lon, size]) => ({ code, lat, lon, size, km: km(p.lat, p.lon, lat, lon) })).sort((x, y) => x.km - y.km);
    const out = pool.slice(0, NEAREST), hub = pool.find((a) => a.size === HUB);
    if (hub && hub.km <= HUB_KM && !out.includes(hub)) out.push(hub);
    const got = out.map((a) => ({ ...a, drive: a.km < 1 ? 0 : fit.a + fit.b * a.km }));
    known.set(key, got);
    return got;
  };
  return { near };
}

function changes(a, b, d) {
  const big = Math.max(a.size, b.size), small = Math.min(a.size, b.size);
  if (big < HUB) return d <= FLY.longKm ? 1 : 2;
  return small === HUB || d <= FLY.nonstopKm[small] ? 0 : 1;
}

/* The quickest flight between two places' airports: { min, from, to, changes },
   or null when either has none (or the best is from an airport to itself). */
function flight(as, bs) {
  let best = null;
  for (const a of as) for (const b of bs) {
    if (a.code === b.code) continue;
    const d = km(a.lat, a.lon, b.lat, b.lon), n = changes(a, b, d);
    const min = a.drive + FLY.before + FLY.taxi + (d / FLY.kmh) * 60 + n * FLY.connect + FLY.after + b.drive;
    if (!best || min < best.min) best = { min: Math.round(min), from: a.code, to: b.code, changes: n };
  }
  return best;
}

/* One pair by whichever is quicker, `road` being the drive both ways averaged:
   { min, fly }, fly null for a drive. Both directions go the same way, since a
   car driven out has to be driven back. */
function quicker(fleet, p, q, road) {
  const f = flight(fleet.near(p), fleet.near(q));
  return f && (road >= NO_ROAD || f.min + FLY.saves < road) ? { min: f.min, fly: f } : { min: road, fly: null };
}

const tooFar = (p, q) => km(p.lat, p.lon, q.lat, q.lon) > AWAY_KM;

/* The travel matrix over `points` (nv x nv, like the drive one, `road`).
     M       minutes
     flown   1 where the leg flies
     away    away[h * nv + v] is 1 when v is too far from home h to go back
             and forth to (tourplan-search.js `staysOut`)
     leg(i, j)  the flight's airports */
function travel(points, road, fleet) {
  const nv = points.length;
  const M = new Float64Array(nv * nv), flown = new Uint8Array(nv * nv), away = new Uint8Array(nv * nv);
  for (let i = 0; i < nv; i++) {
    for (let j = i + 1; j < nv; j++) {
      const a = i * nv + j, b = j * nv + i;
      const { min, fly } = quicker(fleet, points[i], points[j], Math.max(road[a], road[b]) >= NO_ROAD ? NO_ROAD : (road[a] + road[b]) / 2);
      M[a] = fly ? min : road[a];
      M[b] = fly ? min : road[b];
      flown[a] = flown[b] = fly ? 1 : 0;
      away[a] = away[b] = tooFar(points[i], points[j]) ? 1 : 0;
    }
  }
  return { M, nv, flown, away, leg: (i, j) => flight(fleet.near(points[i]), fleet.near(points[j])) };
}

/* The land a point is on: its nearest airport's. */
function landAt(lat, lon, air) {
  let best = "NA", bd = Infinity;
  for (const [land, list] of Object.entries(air)) {
    for (const [, la, lo] of list) {
      if (Math.abs(la - lat) > 12) continue;
      const d = km(lat, lon, la, lo);
      if (d < bd) { bd = d; best = land; }
    }
  }
  return best;
}

/* One row per event: the leg to it, from where, and in Home base style the leg
   back (a round trip from home, unless the trip stays overseas for the next
   event: `staysOut`); in Road trip style the way back is the final leg home,
   which gets its own row. */
const awayFrom = (G) => (G.away ? G.away.subarray(G.h * G.nv, (G.h + 1) * G.nv) : null);
function stops(trip, G, ev, style) {
  const { M, nv, h } = G, d = (a, b) => M[a * nv + b], away = awayFrom(G);
  const es = trip.path.map((i) => ev[i]);
  return es.map((e, x) => {
    const stay = style === "hub" && x > 0 && staysOut(away, es[x - 1], e);
    const on = style === "hub" && x + 1 < es.length && staysOut(away, e, es[x + 1]);
    const from = x > 0 && (style === "road" || stay) ? es[x - 1].v : h;
    return { e, from, stay, on, there: d(from, e.v), back: style === "hub" ? (on ? 0 : d(e.v, h)) : null };
  });
}

/* How a leg is travelled, beside its event's town: "fly CLT–PDX", or "drive" in a trip
   that flies elsewhere. Nothing when every leg is a drive. */
function legHow(G, a, b) {
  if (!G.flown || a === b || !G.M[a * G.nv + b]) return "";
  if (!G.flown[a * G.nv + b]) return "drive";
  const f = G.leg(a, b);
  return `fly ${f.from}–${f.to}`;
}
function rowHow(G, r) {
  const { venues: V, h } = G, out = legHow(G, r.from, r.e.v);
  if (!out) return "";
  const parts = [out + (r.stay ? ` from ${esc(V[r.from].name)}` : "")];
  if (r.on) parts.push("then straight on");
  else if (r.stay) parts.push(`then home, ${legHow(G, r.e.v, h)}`);
  return ` · ${parts.join(", ")}`;
}

export { ACCESS, AWAY_KM, FLY, NO_ROAD, awayFrom, landAt, legHow, planes, quicker, rowHow, stops, travel };
