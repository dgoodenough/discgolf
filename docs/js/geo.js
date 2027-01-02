/* Geography for the planners: the projection the map is drawn in, and the
   offline look-up the home finder searches.

   Everything here reads docs/geo/*.json, which dgpt/geodata.py builds once
   from Natural Earth, the US Census and GeoNames and which is tracked, not
   generated per run. No imports and no DOM.

   Why a look-up shipped with the page rather than a geocoder: a home is an
   address. Searching a table on the reader's own device means nothing they
   type leaves it, there is no third party to rate-limit or go down, and it
   answers on every keystroke. The cost is ~200 KB of towns, fetched the first
   time a home box is used, and ~100 KB of US ZIP codes, fetched only once
   someone types digits. */

const BASE = "geo/";
const files = {};

/* One fetch per file; a failure is forgotten so the next use tries again. */
function load(name) {
  files[name] ||= fetch(BASE + name).then((r) => (r.ok ? r.json() : null)).catch(() => null)
    .then((v) => { if (!v) delete files[name]; return v; });
  return files[name];
}

/* ---------- distance and projection ---------- */

function km(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180;
  const h = Math.sin((lat2 - lat1) * r / 2) ** 2 +
    Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin((lon2 - lon1) * r / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

/* Albers equal-area conic, the same formulas and numbers as
   dgpt/geodata.py `project` / `unproject` (the parameters come from the
   outline file itself, so the two cannot drift). x east, y south, in km. */
function albers(p) {
  const r = Math.PI / 180;
  const n = (Math.sin(p.lat1 * r) + Math.sin(p.lat2 * r)) / 2;
  const c = Math.cos(p.lat1 * r) ** 2 + 2 * n * Math.sin(p.lat1 * r);
  const rho0 = p.R * Math.sqrt(c - 2 * n * Math.sin(p.lat0 * r)) / n;
  return {
    fwd(lat, lon) {
      const rho = p.R * Math.sqrt(Math.max(0, c - 2 * n * Math.sin(lat * r))) / n;
      const t = n * (lon - p.lon0) * r;
      return [rho * Math.sin(t), -(rho0 - rho * Math.cos(t))];
    },
    inv(x, y) {
      const yy = -y, rho = Math.hypot(x, rho0 - yy), t = Math.atan2(x, rho0 - yy);
      const s = (c - (rho * n / p.R) ** 2) / (2 * n);
      return [Math.asin(Math.max(-1, Math.min(1, s))) / r, p.lon0 + t / n / r];
    },
  };
}

const loadOutline = () => load("outline.json");
const loadWorld = () => load("world.json");
const loadAirports = () => load("airports.json").then((j) => (j ? j.airports : null));

/* Azimuthal equidistant around a point: any one region of the world, true to
   scale near the middle. Used for the map of a trip outside North America. */
function around(lat0, lon0) {
  const r = Math.PI / 180, R = 6371, s0 = Math.sin(lat0 * r), c0 = Math.cos(lat0 * r);
  return {
    fwd(lat, lon) {
      const s = Math.sin(lat * r), c = Math.cos(lat * r), dl = (lon - lon0) * r;
      const a = Math.acos(Math.max(-1, Math.min(1, s0 * s + c0 * c * Math.cos(dl))));
      const k = a < 1e-9 ? 1 : a / Math.sin(a);
      return [R * k * c * Math.sin(dl), -R * k * (c0 * s - s0 * c * Math.cos(dl))];
    },
    inv(x, y) {
      const d = Math.hypot(x, y), a = d / R;
      if (d < 1e-9) return [lat0, lon0];
      const lat = Math.asin(Math.cos(a) * s0 + (-y * Math.sin(a) * c0) / d) / r;
      const lon = lon0 + Math.atan2(x * Math.sin(a), d * c0 * Math.cos(a) + y * s0 * Math.sin(a)) / r;
      return [lat, ((lon + 540) % 360) - 180];
    },
  };
}

/* ---------- the look-up ---------- */

let towns = null, zipMap = null;

/* GeoNames spells "St. Louis", readers type "saint louis" or "st louis". */
const ABBR = { saint: "st", sainte: "ste", mount: "mt", fort: "ft", "st.": "st", "ste.": "ste", "mt.": "mt", "ft.": "ft" };
function fold(s) {
  return String(s).normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .replace(/[^a-z0-9.' -]+/g, " ").split(/\s+/).filter(Boolean)
    .map((w) => ABBR[w] || w.replace(/\.$/, "")).join(" ");
}

/* towns.json: region -> "name|dlat|dlon|pop100;..." (dgpt/geodata.py pack_towns). */
async function loadTowns() {
  if (towns) return towns;
  const j = await load("towns.json");
  if (!j) return null;
  const rows = [];
  for (const [region, blob] of Object.entries(j.regions)) {
    let la = 0, lo = 0;
    for (const item of blob.split(";")) {
      const [name, dla, dlo, p] = item.split("|");
      la += +dla; lo += +dlo;
      rows.push({ name, region, lat: la / 100, lon: lo / 100, pop: +(p || 0) * 100, key: fold(name) });
    }
  }
  towns = rows;
  return towns;
}

/* zips.json: "dzip|dlat|dlon;..." in ZIP order (pack_zips). */
async function loadZips() {
  if (zipMap) return zipMap;
  const j = await load("zips.json");
  if (!j) return null;
  const m = new Map();
  let z = 0, la = 0, lo = 0;
  for (const item of j.rows.split(";")) {
    const [dz, dla, dlo] = item.split("|");
    z += +dz; la += +dla; lo += +dlo;
    m.set(String(z).padStart(5, "0"), [la / 100, lo / 100]);
  }
  zipMap = m;
  return zipMap;
}

/* The town a point is in or nearest: a dropped pin's and a ZIP's label.
   Prefers a town of 1,000+ within a few km of the nearest one, so a pin in a
   suburb reads "near Kansas City", not near a hamlet. Needs loadTowns(). */
function nearestTown(lat, lon) {
  if (!towns) return null;
  let best = null, bd = Infinity;
  for (const t of towns) {
    if (Math.abs(t.lat - lat) > 1.5) continue;
    const d = km(lat, lon, t.lat, t.lon);
    const score = d - (t.pop >= 1000 ? Math.min(8, Math.log10(t.pop) * 1.5) : 0);
    if (score < bd) { bd = score; best = { ...t, km: d }; }
  }
  return best && best.km < 200 ? best : null;     // a pin in Norway isn't near Labrador
}

const townLabel = (t) => `${t.name}, ${t.region}`;

/* The nearest town of 20,000+, to tell two same-named small towns apart. */
function nearestBig(lat, lon) {
  let best = null, bd = Infinity;
  for (const t of towns || []) {
    if (t.pop < 20000 || Math.abs(t.lat - lat) > 3) continue;
    const d = km(lat, lon, t.lat, t.lon);
    if (d < bd) { bd = d; best = t; }
  }
  return best;
}

/* What a query asks for. A street address is read for its ZIP, else for its
   last "Town, ST" pair; the street part is ignored (a home only needs to be
   right to a few km for drives measured in hours). */
const ZIP_RE = /\b(\d{5})(?:-\d{4})?\b/;
const CA_POSTAL_RE = /\b[abceghj-nprstvxy]\d[a-z] ?\d[a-z]\d\b/i;
const LATLON_RE = /^\s*(-?\d{1,2}(?:\.\d+)?)\s*[, ]\s*(-?\d{1,3}(?:\.\d+)?)\s*$/;

function parse(q, regions) {
  const s = q.trim();
  const ll = s.match(LATLON_RE);
  if (ll && Math.abs(+ll[1]) <= 90 && Math.abs(+ll[2]) <= 180 && s.includes(".")) {
    return { kind: "coords", lat: +ll[1], lon: +ll[2] };
  }
  const zip = s.match(ZIP_RE);
  if (zip) return { kind: "zip", zip: zip[1] };
  if (/^\d{1,4}$/.test(s)) return { kind: "zip-prefix", zip: s };
  if (CA_POSTAL_RE.test(s)) return { kind: "ca-postal" };
  // "123 Main St, Emporia, KS" / "Emporia, KS" / "Emporia KS" / "Emporia"
  const parts = s.split(",").map((x) => x.trim()).filter(Boolean);
  let region = "", name = parts[0] || "";
  const regionOf = (w) => { const u = w.toUpperCase(); return regions.has(u) ? u : ""; };
  if (parts.length >= 2) {
    const last = parts[parts.length - 1].split(/\s+/)[0];
    region = regionOf(last);
    name = region ? parts[parts.length - 2] : parts[parts.length - 1];
    if (/^\d/.test(name) && parts.length >= 3) name = parts[parts.length - 2];
  } else {
    const words = name.split(/\s+/);
    if (words.length > 1 && regionOf(words[words.length - 1])) {
      region = regionOf(words.pop());
      name = words.join(" ");
    }
  }
  return { kind: "text", name: fold(name), region };
}

/* Suggestions for a query, best first: [{ label, sub, lat, lon, kind }].
   `places` are the planner's own (event towns, routed venues), each
   { label, lat, lon, kind, sub }; they rank above a same-named gazetteer town
   and replace one within 3 km of them. Call loadTowns() (and, for digits,
   loadZips()) first; whatever is not loaded yet is simply not searched. */
function search(q, places = [], limit = 8) {
  const regions = new Set((towns || []).map((t) => t.region));
  for (const p of places) { const m = p.label.match(/, ([A-Z]{2,3})$/); if (m) regions.add(m[1]); }
  const want = parse(q, regions);
  if (want.kind === "coords") {
    const t = nearestTown(want.lat, want.lon);
    return [{ label: t ? `Near ${townLabel(t)}` : `${want.lat}, ${want.lon}`, sub: "coordinates",
      lat: want.lat, lon: want.lon, kind: "coords" }];
  }
  if (want.kind === "ca-postal") {
    return [{ label: "Canadian postal codes aren't in the look-up: type your town", kind: "hint" }];
  }
  if (want.kind === "zip" || want.kind === "zip-prefix") {
    if (!zipMap) return [{ label: "Loading ZIP codes…", kind: "hint" }];
    const keys = want.kind === "zip" ? (zipMap.has(want.zip) ? [want.zip] : [])
      : [...zipMap.keys()].filter((z) => z.startsWith(want.zip)).slice(0, limit);
    if (!keys.length) return [{ label: `No US ZIP code ${want.zip}`, kind: "hint" }];
    return keys.map((z) => {
      const [lat, lon] = zipMap.get(z), t = nearestTown(lat, lon);
      return { label: `ZIP ${z}`, sub: t ? townLabel(t) : "", lat, lon, kind: "zip" };
    });
  }
  const { name, region } = want;
  if (name.length < 2) return [];
  const quality = (key) => (key === name ? 3 : key.startsWith(name) ? 2
    : key.split(" ").some((w) => w.startsWith(name)) ? 1 : 0);
  const hits = [];
  for (const p of places) {
    const key = fold(p.label.replace(/, [A-Z]{2,3}$/, ""));
    const m = p.label.match(/, ([A-Z]{2,3})$/);
    if (region && (!m || m[1] !== region)) continue;
    const qy = quality(key);
    if (qy) hits.push({ ...p, score: qy + 0.5, pop: Infinity });
  }
  for (const t of towns || []) {
    if (region && t.region !== region) continue;
    const qy = quality(t.key);
    if (!qy) continue;
    hits.push({ label: townLabel(t), sub: "", lat: t.lat, lon: t.lon, kind: "town", score: qy, pop: t.pop, key: t.key });
  }
  hits.sort((x, y) => y.score - x.score || y.pop - x.pop || x.label.localeCompare(y.label));
  // Keep the first of anything that names one place twice: a planner place
  // and the gazetteer town it stands for, or a town GeoNames lists twice.
  const out = [];
  for (const h of hits) {
    if (out.some((o) => km(o.lat, o.lon, h.lat, h.lon) < 25 && (o.label === h.label
      || (h.kind === "town" && o.kind !== "town" && km(o.lat, o.lon, h.lat, h.lon) < 3 && fold(o.label).startsWith(h.key))))) continue;
    out.push(h);
    if (out.length >= limit) break;
  }
  // two different towns of one name in one state: say which is which
  for (const h of out) {
    if (h.kind === "town" && !h.sub && out.filter((o) => o.label === h.label).length > 1) {
      const big = nearestBig(h.lat, h.lon);
      if (big) h.sub = `near ${townLabel(big)}`;
    }
  }
  return out.map(({ score, pop, key, ...h }) => h);
}

export { albers, around, km, loadAirports, loadOutline, loadTowns, loadWorld, loadZips, nearestTown, parse, search, townLabel };
