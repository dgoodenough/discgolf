/* The planners' map: the home, the trip as a numbered route, the events in
   play, and in the Tour planner the best home bases.

   Drawn here as SVG over docs/geo/outline.json (states, provinces, Mexico and
   the large lakes, pre-projected by dgpt/geodata.py), with no tiles: no third
   party sees the reader's home, it works offline through the service worker,
   and every colour is a token, so both themes come for free. What it gives up
   is street-level zoom, which a trip measured in hours of driving does not
   need. Legs are drawn as straight lines between towns, and the key says so.

   Three views: the trip (fitted to the home and the stops), the region around
   it, and the whole map. A trip that flies overseas gets a second map under
   the first, of wherever it lands (docs/geo/world.json, projected here around
   its stops); one that never touches North America gets only that. "Set home on map" arms one tap that drops a home
   where it lands, a stop included; unarmed, a tap only opens a stop's
   details or plans from a home base, so a reader scrolling past can't move
   their home by accident. */

import { esc } from "./core.js";
import { tipAttrs } from "./tooltip.js";
import { albers, around, loadOutline, loadWorld } from "./geo.js";

const ASPECT = 0.62;         // height / width on a phone; a wide screen is capped below
const MAX_HEIGHT = 440;      // px: a desktop map should not push the itinerary off screen
const MIN_SPAN_KM = 320;     // the tightest a trip view zooms
const VIEWS = [
  ["trip", "Trip", "Fit the map to your home and this trip's events"],
  ["region", "Region", "Zoom out around this trip"],
  ["all", "All", "The whole map"],
];

const OVERSEAS_SPAN_KM = 900;  // the same for a map of another country, to show which
const GROW = { trip: 1, region: 3, all: 8 };

/* What docs/geo/outline.json draws. */
const isNA = (p) => p.lon < -50 && p.lat > 7;

/* Per map container: which view, and whether the next tap places home. */
const memo = new WeakMap();

/* A view box [x, y, w, h] around projected points, padded, at `aspect`. */
function fit(pts, aspect, grow = 1, least = MIN_SPAN_KM) {
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const w = Math.max(x1 - x0, (y1 - y0) / aspect, least) * 1.3 * grow;
  const h = w * aspect, cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  return [cx - w / 2, cy - h / 2, w, h];
}

function viewBox(o, P, spec, view, aspect) {
  const pts = [spec.home, ...spec.stops].filter(Boolean).map((p) => P.fwd(p.lat, p.lon));
  if (o.overseas) return fit(pts, aspect, GROW[view], OVERSEAS_SPAN_KM);
  if (view === "all" || !pts.length) {
    const [x, y, w, h] = o.view, ww = Math.max(w, h / aspect);
    return [x + w / 2 - ww / 2, y + h / 2 - (ww * aspect) / 2, ww, ww * aspect];
  }
  return fit(pts, aspect, view === "region" ? 3 : 1);
}

const n1 = (v) => Math.round(v * 10) / 10;

/* Stops whose markers would touch on screen (`near` km apart at this zoom)
   share one marker, labelled with every number there: two parks in one town
   are one marker, not two stacked ones. */
function groupStops(P, stops, near) {
  const groups = [];
  stops.forEach((s, i) => {
    const [x, y] = P.fwd(s.lat, s.lon);
    const g = groups.find((q) => Math.hypot(q.x - x, q.y - y) < near);
    if (g) g.items.push({ n: i + 1, ...s });
    else groups.push({ x, y, items: [{ n: i + 1, ...s }] });
  });
  return groups;
}

/* Stop numbers on one marker: "4", "1,3", three or more in a row as "5–9", and
   when even that won't fit, the first and how many more ("14 +5"): a tap
   lists them all. */
function runs(ns) {
  const out = [];
  for (let i = 0, j; i < ns.length; i = j) {
    for (j = i + 1; j < ns.length && ns[j] === ns[j - 1] + 1; j++);
    out.push(j - i > 2 ? `${ns[i]}–${ns[j - 1]}` : ns.slice(i, j).join(","));
  }
  const label = out.join(",");
  return label.length > 8 ? `${ns[0]} +${ns.length - 1}` : label;
}

function svgHtml(o, P, spec, vb, px) {
  const [vx, vy, vw, vh] = vb, u = vw / px;   // km per screen pixel
  const inView = ([x, y], pad = 0) => x >= vx - pad && x <= vx + vw + pad && y >= vy - pad && y <= vy + vh + pad;
  const dots = (spec.dots || []).map((d) => [P.fwd(d.lat, d.lon), d.likely])
    .filter(([p]) => inView(p)).map(([[x, y], lk]) =>
      `<circle class="pm-dot${lk ? " lk" : ""}" cx="${n1(x)}" cy="${n1(y)}" r="${n1(2.4 * u)}"/>`).join("");
  const bases = (spec.bases || []).map((b) => {
    const [x, y] = P.fwd(b.lat, b.lon);
    if (!inView([x, y], 10 * u)) return "";
    return `<g class="pm-base" data-i="${b.i}" tabindex="0" role="button" aria-label="Plan from ${esc(b.label)} (#${b.rank})">
      <circle cx="${n1(x)}" cy="${n1(y)}" r="${n1(8 * u)}"/>
      <text x="${n1(x)}" y="${n1(y + 3.5 * u)}" font-size="${n1(9.5 * u)}">${b.rank}</text></g>`;
  }).join("");
  const home = spec.home ? P.fwd(spec.home.lat, spec.home.lon) : null;
  const groups = groupStops(P, spec.stops, 16 * u);
  // a marker's radius grows with its label ("1,2,4,5")
  for (const g of groups) {
    g.label = runs(g.items.map((s) => s.n));
    g.r = Math.max(9, 2.9 * g.label.length + 4) * u;
  }
  // events in the home town would sit under the home mark: nudge them off it,
  // up and to the right, clear of the mark, and drop their zero-length spoke
  for (const g of groups) {
    if (home && Math.hypot(g.x - home[0], g.y - home[1]) < g.r + 8 * u) {
      const off = (g.r + 9 * u) / Math.SQRT2;
      g.atHome = true;
      g.x = home[0] + off;
      g.y = home[1] - off;
    }
  }
  let route = "";
  if (spec.partial) {
    // a map with only some of the trip on it: each leg with both ends here
    const at = (s) => (s && s.here ? P.fwd(s.lat, s.lon) : null);
    const legs = spec.style === "hub"
      ? spec.all.flatMap((s, i) => [[s.stay ? spec.all[i - 1] : spec.end, s]])
      : [spec.end, ...spec.all].map((s, i) => [s, spec.all[i] || spec.end]);
    route = legs.map(([a, b]) => [at(a), at(b)]).filter(([a, b]) => a && b)
      .map(([a, b]) => `<line x1="${n1(a[0])}" y1="${n1(a[1])}" x2="${n1(b[0])}" y2="${n1(b[1])}"/>`).join("");
  } else if (home && groups.length) {
    if (spec.style === "hub") {
      route = groups.filter((g) => !g.atHome)
        .map((g) => `<line x1="${n1(home[0])}" y1="${n1(home[1])}" x2="${n1(g.x)}" y2="${n1(g.y)}"/>`).join("");
    } else {
      const seq = [home, ...spec.stops.map((s) => P.fwd(s.lat, s.lon)), home];
      route = `<polyline points="${seq.map(([x, y]) => `${n1(x)},${n1(y)}`).join(" ")}"/>`;
    }
  }
  const stops = groups.map((g) => {
    const lk = g.items.every((s) => s.likely);
    const tip = g.items.map((s) => `${s.n}. ${s.name} · ${s.when}${s.likely ? " · likely repeat" : ""} · ${s.at}`).join(" / ");
    const { label, r } = g;
    return `<g class="pm-stop${lk ? " lk" : ""}" ${tipAttrs((g.atHome ? "In your home town: " : "") + tip)}>
      <circle cx="${n1(g.x)}" cy="${n1(g.y)}" r="${n1(r)}"/>
      <text x="${n1(g.x)}" y="${n1(g.y + 3.8 * u)}" font-size="${n1(10.5 * u)}">${label}</text></g>`;
  }).join("");
  const homeMark = home && inView(home, 20 * u) ? (() => {
    const [x, y] = home, s = 7 * u;
    return `<g class="pm-home" ${tipAttrs(`Home: ${spec.home.label}`)}><path d="M${n1(x)} ${n1(y - s)}l${n1(s)} ${n1(s)}l${n1(-s)} ${n1(s)}l${n1(-s)} ${n1(-s)}z"/></g>`;
  })() : "";
  // a state's or province's abbreviation where it is big enough on screen
  const labels = o.land.filter((f) => f.l && Math.sqrt(f.a || 0) / u > 34 && inView(f.l))
    .map((f) => `<text x="${f.l[0]}" y="${f.l[1]}" font-size="${n1(11 * u)}">${esc(f.id)}</text>`).join("");
  return `<svg class="pm-svg" viewBox="${vb.map(n1).join(" ")}" preserveAspectRatio="xMidYMid meet" role="img"
      aria-label="${esc(spec.label || "Map of the trip")}" style="height:${Math.round(vh / u)}px">
    <rect class="pm-sea" x="${n1(vx)}" y="${n1(vy)}" width="${n1(vw)}" height="${n1(vh)}"/>
    <g class="pm-other">${o.other.map((f) => `<path d="${f.d}"/>`).join("")}</g>
    <g class="pm-land">${o.land.map((f) => `<path d="${f.d}"/>`).join("")}</g>
    <g class="pm-lakes">${o.lakes.map((d) => `<path d="${d}"/>`).join("")}</g>
    <g class="pm-labels">${labels}</g>
    <g class="pm-dots">${dots}</g><g class="pm-bases">${bases}</g>
    <g class="pm-route${spec.style === "hub" ? " hub" : ""}">${route}</g>
    <g class="pm-stops">${stops}</g>${homeMark}
  </svg>`;
}

/* world.json's countries as an outline around one view: rings that come near
   it, their far points pulled in to a circle well outside, so half of Asia
   isn't drawn to show Estonia. */
function overseasOutline(w, P, view, u) {
  const [vx, vy, vw, vh] = view, cx = vx + vw / 2, cy = vy + vh / 2, near = Math.hypot(vw, vh) / 2, far = near * 3;
  const land = [];
  for (const c of w.countries) {
    let d = "", area = 0, label = null;
    for (const ring of c.r) {
      const v = ring.split(" ");
      const pts = [];
      let x = 0, y = 0, close = Infinity, sx = 0, sy = 0, k = 0;
      for (let i = 0; i < v.length; i += 2) {
        x += +v[i]; y += +v[i + 1];
        let [px, py] = P.fwd(y / 100, x / 100);
        const r = Math.hypot(px - cx, py - cy);
        close = Math.min(close, r);
        if (r > far) { px = cx + (px - cx) * far / r; py = cy + (py - cy) * far / r; }
        if (px >= vx && px <= vx + vw && py >= vy && py <= vy + vh) { sx += px; sy += py; k++; }
        pts.push(`${Math.round(px)} ${Math.round(py)}`);
      }
      if (close > near * 1.4 && v.length < 400) continue;
      d += `M${pts.join("L")}z`;
      if (k > area) { area = k; label = [Math.round(sx / k), Math.round(sy / k)]; }
    }
    if (d) land.push({ id: c.n || "", d, l: c.n && label, a: area > 6 ? 1e9 * u : 0 });
  }
  return { land, other: [], lakes: [] };
}

/* Draw (or redraw) the map into `el`. spec: { home: {lat, lon, label},
   stops: [{lat, lon, name, when, at, likely, star, stay}] in trip order (stay: come
   to straight from the stop before, on a "hub" trip), style: "hub" |
   "road", dots: [{lat, lon, likely}] (other events in play), bases: [{lat,
   lon, label, i, rank}] (tappable home bases), onHome(i), onPick(lat, lon),
   label (the accessible name), keyText (the line under the map). */
async function drawMap(el, spec) {
  const o = await loadOutline();
  if (!o || !el.isConnected) { if (!o) el.hidden = true; return; }
  el.hidden = false;
  // one map for North America and one for anywhere else the trip goes
  const maps = [];
  const abroad = [spec.home, ...spec.stops].filter((p) => p && !isNA(p));
  if (!abroad.length) maps.push({ o, P: albers(o.meta.projection), spec });
  else {
    const all = spec.stops.map((s, i) => ({ ...s, n: i + 1 }));
    const part = (na) => {
      const here = (p) => isNA(p) === na, tag = (p) => p && { ...p, here: here(p) };
      const shown = all.map(tag);
      return { ...spec, partial: true, all: shown, end: tag(spec.home), home: spec.home && here(spec.home) ? spec.home : null,
        stops: shown.filter((s) => s.here), dots: (spec.dots || []).filter(here), bases: (spec.bases || []).filter(here) };
    };
    maps.push({ o, P: albers(o.meta.projection), spec: part(true) });
    const w = await loadWorld();
    if (!el.isConnected) return;
    // centred on the middle of the stops, by way of the unit sphere
    const v = abroad.map((p) => [Math.cos(p.lat * Math.PI / 180) * Math.cos(p.lon * Math.PI / 180),
      Math.cos(p.lat * Math.PI / 180) * Math.sin(p.lon * Math.PI / 180), Math.sin(p.lat * Math.PI / 180)]);
    const [x, y, z] = [0, 1, 2].map((k) => v.reduce((s, q) => s + q[k], 0));
    const P = around(Math.atan2(z, Math.hypot(x, y)) * 180 / Math.PI, Math.atan2(y, x) * 180 / Math.PI);
    if (w) maps.push({ o: { overseas: true }, w, P, spec: part(false) });
  }
  const st = memo.get(el) || { view: "trip", picking: false };
  memo.set(el, st);
  const paint = () => {
    // the drawing's shape follows the box it sits in: ASPECT on a phone, a
    // wider strip on a desktop, never taller than MAX_HEIGHT
    const px = Math.max(240, el.clientWidth || 640);
    const aspect = Math.min(ASPECT, MAX_HEIGHT / px);
    // a side with no stop on it is only worth its space for putting a home on
    const show = maps.filter((m) => m.spec.stops.length || !spec.stops.length || st.picking);
    const drawn = show.map((m) => {
      const vb = viewBox(m.o, m.P, m.spec, st.view, aspect);
      const out = m.w ? overseasOutline(m.w, m.P, vb, vb[2] / px) : m.o;
      return svgHtml(out, m.P, m.spec, vb, px - 2);
    });
    el.innerHTML = `<div class="pm">
      <div class="pm-bar"><div class="seg pv-seg pm-views">${VIEWS.map(([v, label, tip]) =>
        `<button type="button" data-v="${v}" class="${v === st.view ? "active" : ""}" ${tipAttrs(tip)}>${label}</button>`).join("")}</div>
        ${spec.onPick ? `<button type="button" class="tp-max pm-pick" aria-pressed="${st.picking}">${st.picking
          ? "Tap the map where you live…" : "Set home on map"}</button>` : ""}</div>
      ${drawn.map((svg) => `<div class="pm-frame${st.picking ? " pm-picking" : ""}">${svg}</div>`).join("")}
      <p class="pm-key">${spec.keyText || ""} · lines are straight between towns, not routes · map: Natural Earth</p>
    </div>`;
    el.querySelectorAll(".pm-views button").forEach((b) => b.addEventListener("click", () => {
      st.view = b.dataset.v;
      paint();
    }));
    el.querySelector(".pm-pick")?.addEventListener("click", () => { st.picking = !st.picking; paint(); });
    el.querySelectorAll("svg").forEach((svg, i) => wire(svg, show[i].P));
  };
  const wire = (svg, P) => {
    const base = (t) => t.closest?.(".pm-base");
    svg.addEventListener("click", (e) => {
      const b = base(e.target);
      if (b && spec.onHome) { spec.onHome(+b.dataset.i); return; }
      if (!st.picking || !spec.onPick) return;
      // armed, a tap places home wherever it lands, even on a stop: and the
      // stop's own details (tooltip.js listens on the document) stay shut
      e.stopPropagation();
      const pt = svg.createSVGPoint();
      pt.x = e.clientX;
      pt.y = e.clientY;
      const p = pt.matrixTransform(svg.getScreenCTM().inverse());
      const [lat, lon] = P.inv(p.x, p.y);
      st.picking = false;
      st.view = "trip";
      spec.onPick(lat, lon);
    });
    svg.addEventListener("keydown", (e) => {
      const b = base(e.target);
      if (b && spec.onHome && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); spec.onHome(+b.dataset.i); }
    });
  };
  paint();
}

/* A new home means a new trip: fit the next draw to it again. */
function resetView(el) {
  const st = memo.get(el);
  if (st) st.view = "trip";
}

export { drawMap, resetView };
