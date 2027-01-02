/* The Tour planner's search: pure arithmetic over the tourplan bundle.

   No imports and no DOM, so the same code runs on the page (one home's
   itinerary) and in tourplan-worker.js (the ranking of every home, which at
   generous settings is a second or two of work and must not freeze the tab).

   The question, per home town: the cheapest trip that plays `n` events within
   `weeks` weekends on the road, in one of two styles — "hub" drives home
   after every event, "road" drives event to event and home at the end. The
   difference weeks - n is the trip's budget of weekends off, spent wherever
   the calendar makes it cheapest; weeks = n is back-to-back.

   Events the reader has starred are fixed stops: every trip goes to all of
   them, and the rest are chosen around them (`pin`).

   With A-tiers and tour events (Elite Series, Majors) both in play, a trip
   has a count of each. One count for the two would fill a trip with A-tiers,
   which are ten times as many and so always closer together. */

/* A leg has to fit in the days between one event's last round and the next
   one's first, at this many hours behind the wheel a day. Ten is a long day
   but a normal one for touring pros, and it is the constraint that stops a
   Sunday finish in Florida "connecting" to a Friday start in Washington. */
const DRIVE_HOURS_PER_DAY = 10;
const MIN_LEN = 2;
const TOP_HOMES = 15;

const SET_FILTER = {
  tour: (c) => c !== "a",
  all: () => true,
  atier: (c) => c === "a",
};

const dayNum = (iso) => Date.UTC(...iso.split("-").map((x, i) => (i === 1 ? x - 1 : +x))) / 86400000;

/* The events a reader can enter under the current settings, in weekend
   order, each with its predecessors: earlier events up to `maxDw` weekends
   before it that end before it starts, with the weekend gap `dw` alongside.
   With `likely`, the bundle's likely repeats (events held the two previous
   years and not on the calendar yet) are in the pool too. `stars` are the
   names of the starred events, in play whatever the set; `skip` those never
   in play; `off` the weekends the reader can't travel, stars or not. */
function prepare(b, div, set, maxDw, likely = false, stars = [], skip = [], off = []) {
  const keep = SET_FILTER[set], starred = new Set(stars), skipped = new Set(skip), away = new Set(off);
  const ev = b.events.concat(b.likely || [])
    .filter((e) => e[div] && !skipped.has(e.name) && !away.has(e.wk) && (starred.has(e.name) || (keep(e.cat) && (likely || !e.likely))))
    .map((e) => ({ ...e, s: dayNum(e.start), f: dayNum(e.end), star: starred.has(e.name) }))
    .sort((x, y) => x.wk - y.wk || x.s - y.s);
  return link(pin(ev), maxDw);
}

/* Make the starred events unavoidable. A trip is a chain of events in weekend
   order, so it plays every star exactly when it starts no later than the
   first (`head`), ends no earlier than the last (`tail`), and never steps
   over one (`after`: the last starred weekend before an event, which its
   predecessor can't be before). Nothing else can be played on a star's
   weekend. Without stars every event can start and end a trip. */
function pin(ev) {
  const wks = [...new Set(ev.filter((e) => e.star).map((e) => e.wk))].sort((x, y) => x - y);
  const out = wks.length ? ev.filter((e) => e.star || !wks.includes(e.wk)) : ev;
  for (const e of out) {
    e.head = !wks.length || e.wk <= wks[0];
    e.tail = !wks.length || e.wk >= wks[wks.length - 1];
    e.after = wks.filter((wk) => wk < e.wk).pop() ?? -Infinity;
  }
  return out;
}

/* Each event's predecessors: see prepare. */
function link(ev, maxDw) {
  for (const e of ev) {
    e.pred = [];
    e.dw = [];
    for (let j = 0; j < ev.length; j++) {
      const p = ev[j], dw = e.wk - p.wk;
      if (dw >= 1 && dw <= maxDw && e.s > p.f && p.wk >= e.after) { e.pred.push(j); e.dw.push(dw); }
    }
  }
  return ev;
}

/* What the stars ask of a trip: how many there are, the weekends from the
   first to the last, and the first two that can't both be played, being on
   the same weekend or running into each other. */
function starsOf(ev) {
  const s = ev.filter((e) => e.star);
  const i = s.findIndex((e, k) => k > 0 && (e.wk === s[k - 1].wk || e.s <= s[k - 1].f));
  return { list: s, n: s.length, weeks: s.length ? s[s.length - 1].wk - s[0].wk + 1 : 0,
    clash: i > 0 ? [s[i - 1], s[i]] : null };
}

/* Whether a Home base trip goes straight from event p to event e without going
   home between: both an ocean away from home (`away`, for this home; only a
   trip that flies has one), and no more than two weekends apart. */
const STAY_WEEKENDS = 2;
const staysOut = (away, p, e) => !!away && away[p.v] === 1 && away[e.v] === 1 && e.wk - p.wk <= STAY_WEEKENDS;

/* Whether a leg from event p to event e fits in the days between them. */
const fits = (min, p, e) => min <= (e.s - p.f) * DRIVE_HOURS_PER_DAY * 60;

/* The most events that fit in `weeks` weekends on the road: a longest path
   through the events, no longer from first to last than that. Feasibility is a road
   trip's, which a home-base trip can only match or miss — so for Home base
   style this is a ceiling, and the search says so when it can't reach it. */
function maxFit(ev, M, nv, weeks) {
  let best = 0;
  // L[i * W + w]: most events in a chain ending at i, w weekends from first to last
  const W = weeks + 1, L = new Int32Array(ev.length * W);
  for (let i = 0; i < ev.length; i++) {
    const e = ev[i], at = i * W;
    if (e.head) L[at + 1] = 1;
    for (let t = 0; t < e.pred.length; t++) {
      const j = e.pred[t], dw = e.dw[t];
      if (dw >= weeks || !fits(M[ev[j].v * nv + e.v], ev[j], e)) continue;
      for (let w = 1; w + dw <= weeks; w++) {
        const l = L[j * W + w];
        if (l && l + 1 > L[at + w + dw]) L[at + w + dw] = l + 1;
      }
    }
    for (let w = 1; e.tail && w <= weeks; w++) best = Math.max(best, L[at + w]);
  }
  return best;
}

/* The most A-tiers that fit around exactly `tour` tour events in `weeks`
   weekends: maxFit's longest path, counting the two apart. -1 when that many
   tour events don't fit at all. */
function maxFill(ev, M, nv, weeks, tour) {
  const T = tour + 1, W = weeks + 1, left = toursAfter(ev);
  // L[(i * T + t) * W + w]: most A-tiers in a chain ending at i with t tour
  // events, w weekends from first to last
  const L = new Int16Array(ev.length * T * W).fill(-1);
  let best = -1;
  for (let i = 0; i < ev.length; i++) {
    const e = ev[i], a = isA(e), at = i * T * W;
    if (e.head && 1 - a <= tour) L[at + (1 - a) * W + 1] = a;
    for (let k = 0; k < e.pred.length; k++) {
      const j = e.pred[k], dw = e.dw[k];
      if (dw >= weeks || !fits(M[ev[j].v * nv + e.v], ev[j], e)) continue;
      for (let t = Math.max(1 - a, tour - left[i]); t <= tour; t++) {
        const from = (j * T + t - (1 - a)) * W, to = at + t * W;
        for (let w = 1; w + dw <= weeks; w++) {
          const l = L[from + w];
          if (l >= 0 && l + a > L[to + w + dw]) L[to + w + dw] = l + a;
        }
      }
    }
    for (let w = 1; e.tail && w <= weeks; w++) best = Math.max(best, L[at + tour * W + w]);
  }
  return best;
}

const isA = (e) => (e.cat === "a" ? 1 : 0);

/* For each event, how many weekends after it have a tour event: the most a
   trip there could still add. */
function toursAfter(ev) {
  const wks = [...new Set(ev.filter((e) => !isA(e)).map((e) => e.wk))];
  return ev.map((e) => wks.filter((wk) => wk > e.wk).length);
}

/* The cheapest trip from home `h` that plays `n` events within `weeks`
   weekends. A dynamic program over (events played, last event, weekends
   skipped so far): the skipped count is what turns "n events" into "n events
   in at most `weeks` weekends", since a trip's span is events + skips.

   A state is dropped when one with fewer skips reaches the same event as
   cheaply — it can do nothing the cheaper one can't — which is what keeps a
   generous weekend budget from multiplying the work by it. For the same
   reason a skipped count too low to matter (the weekends left in the season
   can't use up the budget from there) is rounded up to the highest such one.

   `away` (one entry per venue, for this home) is what lets a Home base trip
   that flies stay overseas between two events there (`staysOut`).

   With `atiers`, exactly that many of the n are A-tiers: the A-tiers so far
   join the state, and a state with too few tour events left ahead of it to
   finish is never opened.

   With `all`, one trip per end event, cheapest first (the itinerary's
   alternatives); without, only the cheapest (the ranking, which asks every
   home). `scratch` is reused across homes so the ranking allocates once. */
function tripsFrom(h, ev, M, nv, n, weeks, style, { all = true, scratch = null, atiers = null, away = null } = {}) {
  const E = ev.length, B = weeks - n, S = B + 1, INF = Infinity;
  // C: how many A-tier counts a state can have. A state is (event, A-tiers,
  // skips), at (i * C + a) * S + skips; a row is its (event, A-tiers).
  const C = (atiers ?? 0) + 1, tour = n - C + 1, R = E * C, RS = C * S;
  if (B < 0 || !E) return [];
  const d = (a, b) => M[a * nv + b];
  const sc = scratch || newScratch(ev, n, S, C);
  // This home's cost for every predecessor edge, INF where the leg doesn't
  // fit (or skips more weekends than the budget has) — fixed across layers,
  // so computed once rather than n times.
  const { off, pj, skip, isa, left } = sc.edges;
  const lc = sc.leg;
  for (let i = 0; i < E; i++) {
    const e = ev[i];
    for (let t = off[i]; t < off[i + 1]; t++) {
      const p = ev[pj[t]];
      const c = style === "hub" && !staysOut(away, p, e) ? d(p.v, h) + d(h, e.v) : d(p.v, e.v);
      lc[t] = skip[t] <= B && fits(c, p, e) ? c : INF;
    }
  }
  // The live states of the current layer as a compact frontier per row:
  // (skips, cost, slot) for row j at fs[j]..fs[j+1]. Dominance pruning
  // keeps these to one or two entries each, so a transition walks those
  // rather than every possible skip count.
  let cost = sc.a, next = sc.b;
  const { fo, fc, fat, fs } = sc;
  const compact = (arr) => {
    let w = 0;
    for (let j = 0; j < R; j++) {
      fs[j] = w;
      for (let o = 0; o <= B; o++) {
        const c = arr[j * S + o];
        if (c !== INF) { fo[w] = o; fc[w] = c; fat[w] = j * S + o; w++; }
      }
    }
    fs[R] = w;
  };
  const lastWk = ev[E - 1].wk;
  // after event i, the k-th from the end: skips below this are all the same
  const slack = (i, k) => Math.min(B, Math.max(0, B - Math.max(0, lastWk - ev[i].wk - k)));
  cost.fill(INF);
  for (let i = 0; i < E; i++) {
    if (ev[i].head && (atiers == null || (isa[i] <= atiers && 1 - isa[i] + left[i] >= tour))) {
      cost[(i * C + (atiers == null ? 0 : isa[i])) * S + slack(i, n - 1)] = d(h, ev[i].v);
    }
  }
  compact(cost);
  for (let k = 1; k < n; k++) {
    next.fill(INF);
    const par = sc.par[k - 1];
    for (let i = 0; i < E; i++) {
      // the A-tiers this trip can have played by now, k + 1 events in: at
      // most `tour` of them were tour events, and enough of those are ahead
      const me = atiers == null ? 0 : isa[i];
      const a0 = atiers == null ? 0 : Math.max(me, k + 1 - tour);
      const a1 = atiers == null ? 0 : Math.min(atiers, k + me, k + 1 - tour + left[i]);
      if (a0 > a1) continue;
      const lo = slack(i, n - 1 - k);
      for (let t = off[i]; t < off[i + 1]; t++) {
        const c = lc[t];
        if (c === INF) continue;
        const sk = skip[t];
        for (let a = a0; a <= a1; a++) {
          const j = pj[t] * C + a - me, base = (i * C + a) * S;
          for (let q = fs[j]; q < fs[j + 1]; q++) {
            const o = Math.max(lo, fo[q] + sk);
            if (o > B) break;                               // skips only rise from here
            const v = fc[q] + c, at = base + o;
            if (v < next[at]) { next[at] = v; par[at] = fat[q]; }
          }
        }
      }
      // dominance: more skips at no lower cost is never worth keeping
      for (let a = a0; a <= a1; a++) {
        const base = (i * C + a) * S;
        let low = next[base];
        for (let o = 1; o <= B; o++) {
          if (next[base + o] >= low) next[base + o] = INF;
          else low = next[base + o];
        }
      }
    }
    [cost, next] = [next, cost];
    compact(cost);
  }
  const trace = (at) => {
    const path = [Math.floor(at / RS)];
    for (let k = n - 2; k >= 0; k--) { at = sc.par[k][at]; path.unshift(Math.floor(at / RS)); }
    return path;
  };
  const out = [];
  let bAt = -1, bt = INF;
  for (let i = 0; i < E; i++) {
    if (!ev[i].tail) continue;
    let iAt = -1, it = INF;
    for (let o = 0; o <= B; o++) {
      const at = i * RS + (C - 1) * S + o, c = cost[at];
      if (c === INF) continue;
      const total = c + d(ev[i].v, h);
      if (total < it) { it = total; iAt = at; }
    }
    if (iAt < 0) continue;
    if (all) out.push({ total: it, path: trace(iAt) });
    else if (it < bt) { bt = it; bAt = iAt; }
  }
  if (!all) return bAt < 0 ? [] : [{ total: bt, path: trace(bAt) }];
  out.sort((x, y) => x.total - y.total);
  return out;
}

/* Buffers for tripsFrom, sized once per settings change and shared by every
   home: the DP layers, the parent pointers, the predecessor edges flattened
   into typed arrays, and the frontier. */
function newScratch(ev, n, S, C = 1) {
  const E = ev.length;
  const off = new Int32Array(E + 1);
  for (let i = 0; i < E; i++) off[i + 1] = off[i] + ev[i].pred.length;
  const pj = new Int32Array(off[E]), skip = new Int32Array(off[E]);
  for (let i = 0; i < E; i++) {
    ev[i].pred.forEach((j, t) => { pj[off[i] + t] = j; skip[off[i] + t] = ev[i].dw[t] - 1; });
  }
  const N = E * C * S;
  return { a: new Float64Array(N), b: new Float64Array(N),
           par: Array.from({ length: Math.max(0, n - 1) }, () => new Int32Array(N)),
           edges: { off, pj, skip, isa: ev.map(isA), left: toursAfter(ev) }, leg: new Float64Array(off[E]),
           fo: new Int32Array(N), fc: new Float64Array(N), fat: new Int32Array(N), fs: new Int32Array(E * C + 1) };
}

/* The season's span in weekends for this event set: the most a trip could
   ever be on the road. */
function seasonWeeks(ev) {
  return ev.length ? ev[ev.length - 1].wk - ev[0].wk + 1 : MIN_LEN;
}

/* Clamp a request to what the calendar allows: weeks to the season's span,
   n to the most events that fit in those weeks. Cheap (tens of ms at most), so
   the page runs it before asking the worker and can set its sliders straight
   away.

   With both kinds of event in play (set "all") the request is `tour` and
   `atiers`, and the tour events come first: as many as asked for and fit,
   then A-tiers in the weekends they leave.

   Stars (`q.stars`) come before all of it: the trip spans at least from the
   first to the last, and the counts never go below them. */
function clampQuery(b, q) {
  const ev = prepare(b, q.div, q.set, 52, q.likely, q.stars, q.skip, q.off), stars = starsOf(ev);
  const M = b.minutes, nv = b.venues.length;
  const span = seasonWeeks(ev);
  const weeks = Math.max(MIN_LEN, stars.weeks, Math.min(q.weeks, span));
  if (q.set === "all") {
    // starred A-tiers are in every trip, so they come off the longest one
    const starA = stars.list.filter(isA).length;
    const tourMax = Math.max(0, maxFit(prepare(b, q.div, "tour", 52, false, q.stars, q.skip, q.off), M, nv, weeks) - starA);
    const tour = Math.max(Math.min(stars.n - starA, tourMax), Math.min(q.tour, tourMax));
    const atierMax = Math.max(0, maxFill(ev, M, nv, weeks, tour));
    const atiers = Math.min(atierMax, Math.max(q.atiers, MIN_LEN - tour, starA));
    return { ...q, weeks, tour, atiers, n: tour + atiers, span, tourMax, atierMax, ev, pinned: { ...stars, a: starA } };
  }
  const fitMax = maxFit(ev, M, nv, weeks);
  const n = Math.max(Math.min(q.n, fitMax, weeks), Math.min(Math.max(MIN_LEN, stars.n), fitMax));
  return { ...q, weeks, n, atiers: null, span, fitMax, ev, pinned: { ...stars, a: 0 } };
}

/* Whether venue `h` is a home base for this query. A venue only likely
   repeats reach (`est`: no real road times) is one only when they are in
   play, so the sanctioned ranking is exactly what it was without them. A
   venue overseas (`sea`) is one only when the trip flies there (`europe`). */
const isHome = (b, h, likely) => (b.venues[h].sea ? !!b.withEurope : likely || !b.venues[h].est);

/* Every home's cheapest trip, best first; the top TOP_HOMES come back. */
function rank(b, q) {
  const c = clampQuery(b, q);
  const { ev, n, weeks, atiers } = c;
  const M = b.minutes, nv = b.venues.length;
  const homes = [];
  if (n >= 1 && ev.length && !c.pinned.clash) {
    const sc = newScratch(ev, n, weeks - n + 1, (atiers ?? 0) + 1);
    for (let h = 0; h < nv; h++) {
      // an overseas home would win Home base by never going home between US
      // events (staysOut), so it is only ever the reader's own pick
      if (!isHome(b, h, q.likely) || b.venues[h].sea) continue;
      const [best] = tripsFrom(h, ev, M, nv, n, weeks, q.style,
        { all: false, scratch: sc, atiers, away: b.away ? b.away.subarray(h * nv, (h + 1) * nv) : null });
      if (best) homes.push({ h, total: best.total, path: best.path });
    }
  }
  homes.sort((x, y) => x.total - y.total);
  return { n, tour: c.tour, atiers, weeks, count: homes.length, homes: homes.slice(0, TOP_HOMES) };
}

export { DRIVE_HOURS_PER_DAY, MIN_LEN, clampQuery, dayNum, fits, isHome, maxFill, maxFit, newScratch, link, pin, prepare, rank, starsOf, staysOut, tripsFrom };
