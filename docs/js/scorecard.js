/* The Scorecard tab: every published forecast, graded against what happened.

   Reads `data/scorecard.json` (dgpt/scorecard.py, the same grading as
   `python -m dgpt.evaluate`). A reliability curve ("when we said 40%, it
   happened N% of the time") with its own controls — any market, the in-play
   event-win odds included, for either division or both pooled — and, per
   division and market, the Brier score by snapshot date against the naive forecast anyone could make by reading the
   standings table. Writes its own header, like the other tabs that are not a
   view of the live bundle: the stakes line and freshness flag are statements
   about a season in progress, and this page is about one that is graded.

   Honesty is the point of the page, so the copy states what is and isn't
   graded: which snapshots count, that a player sitting at one number for a
   month is thirty forecasts but one outcome, and markets too thin to say
   much (one Cup winner a year). */

import { $, fmtDShort, fmtPct, src, state, storeKey } from "./core.js";
import { probe, tipAttrs } from "./tooltip.js";

const cards = {};     // per season (storeKey): undefined = not fetched, null = unavailable
const picked = {};   // market per division
// The reliability panel's own controls. Both divisions by default: the page's
// main caveat is sample size, and pooling is the cheapest cure for it.
const curve = { key: null, divs: new Set(["mpo", "fpo"]) };

async function loadCard() {
  const key = storeKey();
  if (cards[key] === undefined) {
    try {
      const r = await fetch(src("data/scorecard.json"));
      cards[key] = r.ok ? await r.json() : null;
    } catch { cards[key] = null; }
  }
  return cards[key];
}

const b4 = (x) => x.toFixed(4);
const pctRange = (lo, hi) => `${Math.round(lo * 100)}–${Math.round(hi * 100)}%`;
const plural = (n, w) => `${n.toLocaleString()} ${n === 1 ? w : w === "entry" ? "entries" : `${w}s`}`;

function skillText(m) {
  if (m.skill == null) return m.brier_naive === 0 ? "naive was perfect" : "—";
  const s = Math.round(m.skill * 100);
  return s >= 0 ? `${s}% better` : `${-s}% worse`;
}
const skillClass = (m) => (m.skill == null ? (m.brier_naive === 0 ? "neg" : "dim") : m.skill > 0 ? "pos" : "neg");

/* The bin to quote in the headline: the busiest (by players) in the genuinely
   uncertain middle, so the sentence is about a call that could have gone
   either way rather than about the 0-10% bin the deep field fills. */
function quoteBin(m) {
  const mid = m.bins.filter((b) => b.lo >= 0.2 && b.hi <= 0.8 && b.players >= 3);
  if (!mid.length) return null;
  return mid.reduce((a, b) => (b.players > a.players || (b.players === a.players && b.n > a.n) ? b : a));
}

/* ---------- reliability curve ---------- */

/* Everything with a curve in one division: the graded markets, then the ones
   published for the curve alone (a card from before `curves` has none). */
const curvesOf = (c, div) => (c[div] ? [...c[div].markets, ...(c[div].curves || [])] : []);

/* The dropdown's list: every market either division has, in card order. */
function curveMarkets(c) {
  const out = new Map();
  for (const div of ["mpo", "fpo"]) for (const m of curvesOf(c, div)) if (!out.has(m.key)) out.set(m.key, m.label);
  return [...out].map(([key, label]) => ({ key, label }));
}

/* One market pooled over the ticked divisions. Forecasts, players and hits
   add; a band's average is weighted by its forecasts. */
function pool(c, key, divs) {
  const ms = divs.map((d) => curvesOf(c, d).find((m) => m.key === key)).filter(Boolean);
  if (!ms.length) return null;
  const sum = (f) => ms.reduce((a, m) => a + f(m), 0);
  const certain = (k) => Object.fromEntries(["n", "players", "yes", "yes_players"].map((f) => [f, sum((m) => m[k][f])]));
  const bins = new Map();
  for (const b of ms.flatMap((m) => m.bins)) {
    const a = bins.get(b.lo) || { lo: b.lo, hi: b.hi, n: 0, players: 0, yes: 0, sp: 0 };
    a.n += b.n; a.players += b.players; a.yes += b.yes; a.sp += b.p * b.n;
    bins.set(b.lo, a);
  }
  return {
    key, label: ms[0].label, bins: [...bins.values()].sort((a, b) => a.lo - b.lo)
      .map((b) => ({ ...b, p: b.sp / b.n, obs: b.yes / b.n })),
    zero: certain("zero"), one: certain("one"),
    outcome_players: sum((m) => m.outcome_players), n_players: sum((m) => m.n_players),
    n_snapshots: sum((m) => m.n_snapshots), first: ms.map((m) => m.first).sort()[0],
  };
}

/* G is the gutter at each end of the x axis. Exactly 0% and exactly 100% are
   different claims from "under 10%" and "over 90%", so each gets a column of
   its own, off the 0-100 scale and past a visible break in the axis. */
const RL = { W: 520, H: 396, L: 46, R: 10, T: 14, B: 60, G: 62, E: 20 };
// E is where a bucket sits inside its gutter, K the gutter's shaded width
const RLK = RL.E * 2;
const RLX = (v) => RL.L + RL.G + v * (RL.W - RL.L - RL.R - 2 * RL.G);
const RLY = (v) => RL.H - RL.B - v * (RL.H - RL.T - RL.B);

/* Every dot: the exact buckets that were used, and the ten-point bands. */
function curveDots(m) {
  const exact = (e, p, x) => (e.n ? [{ ...e, p, obs: e.yes / e.n, exact: true, x }] : []);
  return [
    ...exact(m.zero, 0, RL.L + RL.E),
    ...m.bins.map((b) => ({ ...b, x: RLX(b.p) })),
    ...exact(m.one, 1, RL.W - RL.R - RL.E),
  ].map((d) => ({ ...d, y: RLY(d.obs) }));
}

function reliabilityHtml(m) {
  const { W, H, L, R, T, B, G, E } = RL;
  const base = H - B, f = (v) => v.toFixed(1);
  let chrome = `<rect class="sc-gutter" x="${L}" y="${T}" width="${RLK}" height="${base - T}"/>` +
    `<rect class="sc-gutter" x="${W - R - RLK}" y="${T}" width="${RLK}" height="${base - T}"/>`;
  for (let t = 0; t <= 1.0001; t += 0.2) {
    chrome += `<line class="pv-grid" x1="${L}" y1="${f(RLY(t))}" x2="${W - R}" y2="${f(RLY(t))}"/>` +
      `<text x="${L - 6}" y="${f(RLY(t) + 3.5)}" text-anchor="end" class="pc-tick">${Math.round(t * 100)}%</text>`;
    // the ends of the scale are the breaks: the gutters carry those labels
    if (t > 0.01 && t < 0.99) {
      chrome += `<text x="${f(RLX(t))}" y="${base + 16}" text-anchor="middle" class="pc-tick">${Math.round(t * 100)}%</text>`;
    }
  }
  const gutter = (x, v) => `<text x="${f(x)}" y="${base + 22}" text-anchor="middle" class="pc-tick">` +
    `<tspan x="${f(x)}">exactly</tspan><tspan x="${f(x)}" dy="12" class="sc-exact">${v}</tspan></text>`;
  chrome += gutter(L + E, "0%") + gutter(W - R - E, "100%");
  // the break marks, where the scale jumps from a bucket to the 0-100 run
  const brk = (x) => `<path class="sc-break" d="M${f(x - 4)} ${base + 5}L${f(x)} ${base - 5}M${f(x)} ${base + 5}L${f(x + 4)} ${base - 5}"/>`;
  const dots = curveDots(m);
  const maxP = Math.max(1, ...dots.map((d) => d.players));
  const marks = dots.map((d) =>
    `<circle class="sc-dot" cx="${f(d.x)}" cy="${f(d.y)}" r="${f(3.5 + 7 * Math.sqrt(d.players / maxP))}"/>`).join("");
  const line = m.bins.map((b) => `${f(RLX(b.p))},${f(RLY(b.obs))}`).join(" ");
  const lx = f(RLX(0.62)), ly = f(RLY(0.62) - 8);
  const tilt = f(Math.atan2(RLY(0) - RLY(1), RLX(1) - RLX(0)) * 180 / Math.PI);
  return `<div class="sc-rel"><svg class="pv-svg sc-svg" id="sc-rel" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}"
      role="img" aria-label="Reliability curve: predicted probability against how often it happened, with separate columns for exactly 0% and exactly 100%">
    ${chrome}
    <line class="pv-axis" x1="${L}" y1="${base}" x2="${W - R}" y2="${base}"/>
    ${brk(L + RLK + 6)}${brk(W - R - RLK - 6)}
    <line class="sc-diag" x1="${f(RLX(0))}" y1="${f(RLY(0))}" x2="${f(RLX(1))}" y2="${f(RLY(1))}"/>
    <line class="sc-diag" x1="${W - R - RLK}" y1="${f(RLY(1))}" x2="${W - R}" y2="${f(RLY(1))}"/>
    <text x="${lx}" y="${ly}" class="sc-diaglabel" transform="rotate(-${tilt} ${lx} ${ly})">perfectly calibrated</text>
    ${m.bins.length > 1 ? `<polyline class="sc-line" points="${line}"/>` : ""}${marks}
    <text x="${f((L + W - R) / 2)}" y="${H - 6}" text-anchor="middle" class="pc-tick">what the site said</text>
    <text transform="translate(12,${f((T + base) / 2)}) rotate(-90)" text-anchor="middle" class="pc-tick">how often it happened</text>
  </svg></div>`;
}

function wireReliability(root, m) {
  const svg = root.querySelector("#sc-rel");
  if (!svg) return;
  const dots = curveDots(m), who = m.key === "event_win" ? "entry" : "player";
  probe(svg, (cx, cy, touch) => {
    const r = svg.getBoundingClientRect(), sc = svg.viewBox.baseVal.width / r.width;
    const x = (cx - r.left) * sc, y = (cy - r.top) * sc;
    let best = null, bd = 9e9;
    dots.forEach((b) => {
      const d = Math.hypot(b.x - x, b.y - y);
      if (d < bd) { bd = d; best = b; }
    });
    if (!best || bd > (touch ? 48 : 30)) return null;
    return `Said ${best.exact ? `exactly ${best.p * 100}%` : `${pctRange(best.lo, best.hi)} (average ${fmtPct(best.p)})`}\n` +
      `Happened ${fmtPct(best.obs)} of the time\n` +
      `${plural(best.n, "forecast")} about ${plural(best.players, who)}, ${best.yes.toLocaleString()} came true`;
  });
}

/* A market as the object of "the site gave a player 20-30% for ...". */
function inWords(m) {
  if (m.key === "event_win") return "winning the event they were playing";
  if (m.key === "p_mvp_qual") return `the ${m.label}`;
  if (m.key === "p_first") return "the No. 1 seed";
  if (m.key === "p_cut") return "an automatic Cup bid";
  return m.label.replace(/^Win/, "winning").replace(/^(.+) field$/, "a place in the $1 field")
    .replace(/^(.+) points cut$/, "a place inside the $1 points cut");
}

function curveBody(m) {
  if (!curve.divs.size) return `<p class="pv-lede">Tick MPO, FPO or both to draw the curve.</p>`;
  if (!m) return `<p class="pv-lede">Nothing graded in this market for the division picked.</p>`;
  const race = m.key === "event_win", who = race ? "entry" : "player";
  const q = quoteBin(m), z = m.zero, o = m.one;
  const certain = [
    z.n ? `It said <b>exactly 0%</b> ${plural(z.n, "time")} (${plural(z.players, who)}); ${
      z.yes ? `<b class="movers-down">${z.yes_players} of them made it anyway</b> (${plural(z.yes, "forecast")})` : "none of them happened"}.` : "",
    o.n ? `It said <b>exactly 100%</b> ${plural(o.n, "time")} (${plural(o.players, who)}); ${
      o.yes === o.n ? "every one happened" : `<b class="movers-down">${o.n - o.yes} did not</b>`}.` : "",
  ].filter(Boolean).join(" ");
  const sample = race
    ? `these are the in-play odds, one forecast per player every time the site refreshed during play
       (${m.n_snapshots.toLocaleString()} refreshes from ${fmtDShort(m.first)}, when recording began), so a player who sat at
       40% through a back nine is dozens of forecasts but one outcome. An entry is one player at one event.
       ${plural(m.outcome_players, "race")} means ${m.outcome_players} winners: a band with a handful of
       entries can miss the diagonal by a lot on luck alone.`
    : `the curve pools every graded day, so a player who sat at 40% for a month is thirty forecasts but one
       outcome — read the player counts, not the forecast counts. ${m.outcome_players <= curve.divs.size
        ? `<b>One a year per division</b> is very few outcomes, so this market's curve says little on its own.`
        : `${m.outcome_players} players made it out of ${m.n_players.toLocaleString()} graded; a band
           with a handful of players can miss the diagonal by a lot on luck alone.`}`;
  return `<p class="pv-lede">${q
    ? `When the site gave a player <b>${pctRange(q.lo, q.hi)}</b> for ${inWords(m)}, it happened
       <b>${fmtPct(q.obs)}</b> of the time — ${plural(q.n, "forecast")} about ${plural(q.players, who)}.`
    : `Too few forecasts in the uncertain middle to quote one.`}
    Each dot is a 10-point band of forecasts, with <b>exactly 0%</b> and <b>exactly 100%</b> in columns of
    their own at the ends; on the diagonal, things happened exactly as often as the site said. Dot size is
    the number of ${race ? "entries" : "players"} behind it.</p>
    ${reliabilityHtml(m)}
    <p class="pv-note">${certain} <b>Sample size:</b> ${sample} Tap or hover a dot.</p>`;
}

/* The panel redraws under its own controls, which stay put (and keep focus). */
function drawCurve(root, c) {
  const divs = ["mpo", "fpo"].filter((d) => curve.divs.has(d));
  const m = pool(c, curve.key, divs);
  root.querySelector("#sc-curve-form").textContent =
    [divs.map((d) => d.toUpperCase()).join(" + "), "reliability"].filter(Boolean).join(" · ");
  root.querySelector("#sc-curve").innerHTML = curveBody(m);
  if (m) wireReliability(root, m);
}

/* ---------- Brier by snapshot ---------- */

const BR = { W: 640, H: 250, L: 52, R: 16, T: 14, B: 34 };

function brierHtml(m) {
  const { W, H, L, R, T, B } = BR;
  const s = m.by_date, n = s.d.length;
  const pw = W - L - R, ph = H - T - B;
  const top = Math.max(...s.m, ...s.b) * 1.08 || 0.01;
  const t0 = Date.parse(s.d[0]), t1 = Date.parse(s.d[n - 1]);
  const X = (i) => L + (n < 2 ? pw / 2 : ((Date.parse(s.d[i]) - t0) / (t1 - t0)) * pw);
  const Y = (v) => T + ph - (v / top) * ph;
  let chrome = "";
  for (let k = 0; k <= 4; k++) {
    const v = (top / 4) * k;
    chrome += `<line class="pv-grid" x1="${L}" y1="${Y(v).toFixed(1)}" x2="${W - R}" y2="${Y(v).toFixed(1)}"/>` +
      `<text x="${L - 6}" y="${(Y(v) + 3.5).toFixed(1)}" text-anchor="end" class="pc-tick">${v.toFixed(3)}</text>`;
  }
  // a date tick at each month start inside the range
  const first = new Date(t0);
  for (let d = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 1)); d.getTime() <= t1;
       d = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1))) {
    const x = L + ((d.getTime() - t0) / (t1 - t0)) * pw;
    chrome += `<line class="pv-grid" x1="${x.toFixed(1)}" y1="${T}" x2="${x.toFixed(1)}" y2="${T + ph}"/>` +
      `<text x="${x.toFixed(1)}" y="${T + ph + 16}" text-anchor="middle" class="pc-tick">${fmtDShort(d.toISOString().slice(0, 10))}</text>`;
  }
  const path = (ys) => ys.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)} ${Y(v).toFixed(1)}`).join("");
  return `<div class="pv-scroll"><svg class="pv-svg sc-svg sc-brier" id="sc-brier" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}"
      role="img" aria-label="Brier score by snapshot date, the model against the if-the-season-ended-today forecast">
    ${chrome}
    <line class="pv-axis" x1="${L}" y1="${T + ph}" x2="${W - R}" y2="${T + ph}"/>
    <path class="sc-naive" d="${path(s.b)}"/>
    <path class="sc-model" d="${path(s.m)}"/>
    <line id="sc-guide" class="rc-guide" x1="0" y1="${T}" x2="0" y2="${T + ph}" visibility="hidden"/>
    <text transform="translate(12,${(T + ph / 2).toFixed(1)}) rotate(-90)" text-anchor="middle" class="pc-tick">Brier (lower is better)</text>
  </svg></div>`;
}

function wireBrier(root, m) {
  const svg = root.querySelector("#sc-brier");
  if (!svg) return;
  const s = m.by_date, n = s.d.length, { W, L, R } = BR, pw = W - L - R;
  const t0 = Date.parse(s.d[0]), t1 = Date.parse(s.d[n - 1]);
  const X = (i) => L + (n < 2 ? pw / 2 : ((Date.parse(s.d[i]) - t0) / (t1 - t0)) * pw);
  const guide = root.querySelector("#sc-guide");
  probe(svg, (cx) => {
    const r = svg.getBoundingClientRect(), sc = svg.viewBox.baseVal.width / r.width;
    const x = (cx - r.left) * sc;
    let best = 0;
    for (let i = 1; i < n; i++) if (Math.abs(X(i) - x) < Math.abs(X(best) - x)) best = i;
    guide.setAttribute("x1", X(best).toFixed(1));
    guide.setAttribute("x2", X(best).toFixed(1));
    guide.setAttribute("visibility", "visible");
    return `${fmtDShort(s.d[best])} · ${s.ev[best]} events played · ${s.n[best]} players\n` +
      `site ${b4(s.m[best])}\nif the season ended today ${b4(s.b[best])}\n` +
      `same odds for everyone ${b4(s.r[best])}`;
  }, () => guide.setAttribute("visibility", "hidden"));
}

/* ---------- the page ---------- */

function header(c, div) {
  $("#kicker").textContent = `${c ? c.season : ""} DGPT Season Forecast · Scorecard`.trim();
  $("#headline").textContent = "How good were the odds?";
  $("#sub-lede").textContent = "Every published forecast, graded against what happened";
  $("#how-link").href = "how-it-works.html";
  $("#live-note").hidden = true;
  $("#pdga-attribution").innerHTML =
    `Event and player data © ${c ? c.season : ""} <a href="https://www.pdga.com">PDGA</a> · PDGA Authorized Developer`;
  const mk = c && c[div] ? c[div].markets : [];
  if (!mk.length) {
    $("#stakes-line").innerHTML = `<b class="al">Nothing graded yet.</b>`;
    $("#meta-line").textContent = c ? "markets are graded once they are decided" : "no scorecard published";
    return;
  }
  const beat = mk.filter((m) => m.skill != null && m.skill > 0).length;
  $("#stakes-line").innerHTML =
    `${div.toUpperCase()}: beat the <i>if the season ended today</i> forecast in ` +
    `<b class="lk">${beat}</b> of ${mk.length} markets`;
  const snaps = Math.max(...mk.map((m) => m.n_snapshots));
  $("#meta-line").textContent = `${snaps} daily snapshots graded · from ${fmtDShort(mk[0].first)}`;
}

function summaryHtml(mk, active) {
  const rows = mk.map((m) => `<tr class="${m.key === active ? "sc-on" : ""}">
      <td><button class="sc-pick" data-mkt="${m.key}">${m.label}</button></td>
      <td class="num ${skillClass(m)}">${skillText(m)}</td>
      <td class="num">${b4(m.brier)}</td>
      <td class="num dim">${b4(m.brier_naive)}</td>
      <td class="num">${m.outcome_players}</td>
      <td class="num">${m.n_snapshots}</td>
      <td class="num">${m.n_players.toLocaleString()}</td></tr>`).join("");
  return `<div class="pv-scroll"><table class="table-ledger detail-tbl pv-tbl sc-tbl"><thead><tr>
      <th>Market</th>
      <th class="num" ${tipAttrs("Brier skill: how much lower the site's error was than the naive forecast's")}>Skill</th>
      <th class="num" ${tipAttrs("Brier score of the site's odds, averaged over every graded forecast. Lower is better; 0 is perfect")}>Site</th>
      <th class="num" ${tipAttrs("Brier score of the naive forecast: 100% for everyone inside the cut on the standings that day, 0% for everyone else")}>If ended today</th>
      <th class="num" ${tipAttrs("Players for whom it happened: the places in that market, or one winner")}>Happened</th>
      <th class="num" ${tipAttrs("Daily snapshots graded: only those taken while the outcome was still open")}>Snapshots</th>
      <th class="num" ${tipAttrs("Distinct players with a graded forecast in this market")}>Players</th>
    </tr></thead><tbody>${rows}</tbody></table></div>`;
}

async function renderScorecard(div) {
  const el = $("#view-scorecard");
  const c = await loadCard();
  if (state.view !== "scorecard") return;   // the reader moved on while it loaded
  header(c, div);
  const mk = c && c[div] ? c[div].markets : [];
  if (!mk.length) {
    el.innerHTML = `<p class="pv-intro"><b>Nothing graded yet.</b> Every forecast this site
      publishes is kept, and each market is graded here once it has actually been decided —
      the standings markets after the last playoff event, the Cup win after the Cup.${
      c && c[div] && c[div].pending.length ? ` Still open: ${c[div].pending.join(", ")}.` : ""}</p>`;
    return;
  }
  const key = mk.some((m) => m.key === picked[div]) ? picked[div] : mk[0].key;
  picked[div] = key;
  const m = mk.find((x) => x.key === key);
  const mkts = curveMarkets(c);
  if (!mkts.some((x) => x.key === curve.key)) curve.key = key;
  const pend = c[div].pending.length ? ` Not graded yet: ${c[div].pending.join(", ")}.` : "";
  // days the pipeline flagged as wrong after the fact (dgpt/scorecard.py _trusted);
  // absent from a card built before they were left out
  const ex = c[div].excluded || [];
  const days = ex.map((x) => `<span ${tipAttrs(x.reason)}>${fmtDShort(x.date)}</span>`);
  const left = ex.length
    ? ` Left out of every grade: ${days.length > 1 ? `${days.slice(0, -1).join(", ")} and ${days.at(-1)}` : days[0]},
        when the published odds are known to have been wrong.`
    : "";

  el.innerHTML = `
    <p class="pv-intro"><b>Every forecast this site published in ${c.season}, graded.</b>
      The pipeline kept a snapshot of every player's odds each day they changed — ${
      Math.max(...mk.map((x) => x.n_snapshots))} days from ${fmtDShort(mk[0].first)} — and each
      market is graded only on snapshots taken while it was still open: a forecast made after
      the answer was known is a record, not a forecast. The yardstick is the naive call anyone
      could make from the standings table — <i>if the season ended today</i> — so a positive
      skill means the simulation knew something the table didn't.${pend}${left}</p>

    <section class="pv-panel"><div class="pv-head"><h2>Every market</h2>
      <span class="pv-form">${div.toUpperCase()} · pick one</span></div>
      <div class="pv-body"><p class="pv-lede">Brier score is the average squared miss of a
        probability: 0 is perfect, and calling everyone a coin flip scores 0.25. Most of the
        field sits at an honest 0% and is trivially right, so the raw numbers are small — read
        them against the naive column beside them.</p>
        ${summaryHtml(mk, key)}
        <p class="pv-note">The textbook reference — the same odds for everyone, spots ÷ players —
        is far easier to beat: the site's error was ${Math.round((1 - m.brier / m.brier_rate) * 100)}%
        lower than that in this market (${b4(m.brier_rate)}).</p></div></section>

    <section class="pv-panel"><div class="pv-head"><h2>When the site said…</h2>
      <span class="pv-form" id="sc-curve-form"></span></div>
      <div class="pv-body"><div class="pv-tools sc-tools">
        <select class="h2h-sel" id="sc-market" aria-label="Forecast to grade">${mkts.map((x) =>
          `<option value="${x.key}"${x.key === curve.key ? " selected" : ""}>${x.label}</option>`).join("")}</select>
        ${["mpo", "fpo"].map((d) => `<label class="am-tier"><input type="checkbox" value="${d}"${
          curve.divs.has(d) ? " checked" : ""}> ${d.toUpperCase()}</label>`).join("")}</div>
        <div id="sc-curve"></div></div></section>

    <section class="pv-panel"><div class="pv-head"><h2>Did it sharpen?</h2>
      <span class="pv-form">${m.label} · Brier by day</span></div>
      <div class="pv-body"><p class="pv-lede">The same score for each daily snapshot, ${fmtDShort(m.first)}
        to ${fmtDShort(m.by_date.d[m.by_date.d.length - 1])}: the site's odds against the naive
        forecast as the standings stood that day. Both fall as the season decides itself; the gap
        between them is what the simulation added.</p>
        <div class="pv-tools"><span class="pv-legend"><span class="sw sc-sw-model"></span>the site
          <span class="sw sc-sw-naive"></span>if the season ended today</span></div>
        ${brierHtml(m)}
        <p class="pv-note">Graded through ${fmtDShort(m.through)}${m.set ? ` — the answer was settled
          on ${fmtDShort(m.set)}, and from then on the odds were a record, not a forecast` : ""}.
          Snapshots are the first refresh of their day, so one dated on an event's final day predates
          its final round. Days with no snapshot are days the odds did not change. Tap or drag across
          the chart for a day's numbers.</p></div></section>`;

  drawCurve(el, c);
  el.querySelector("#sc-market").addEventListener("change", (e) => { curve.key = e.target.value; drawCurve(el, c); });
  el.querySelectorAll(".sc-tools input").forEach((cb) => cb.addEventListener("change", () => {
    if (cb.checked) curve.divs.add(cb.value); else curve.divs.delete(cb.value);
    drawCurve(el, c);
  }));
  wireBrier(el, m);
  el.querySelectorAll("[data-mkt]").forEach((b) =>
    b.addEventListener("click", () => { picked[div] = curve.key = b.dataset.mkt; renderScorecard(div); }));
}

export { renderScorecard };
