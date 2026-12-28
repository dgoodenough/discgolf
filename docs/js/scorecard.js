/* The Scorecard tab: every published forecast, graded against what happened.

   Reads `data/scorecard.json` (dgpt/scorecard.py, the same grading as
   `python -m dgpt.evaluate`). Per division, per market: a reliability curve
   ("when we said 40%, it happened N% of the time") and the Brier score by
   snapshot date against the naive forecast anyone could make by reading the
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
const plural = (n, w) => `${n.toLocaleString()} ${w}${n === 1 ? "" : "s"}`;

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

const RL = { W: 420, H: 380, L: 46, R: 14, T: 14, B: 44 };

function reliabilityHtml(m) {
  const { W, H, L, R, T, B } = RL;
  const pw = W - L - R, ph = H - T - B;
  const X = (v) => L + v * pw, Y = (v) => T + ph - v * ph;
  let chrome = "";
  for (let t = 0; t <= 1.0001; t += 0.2) {
    chrome += `<line class="pv-grid" x1="${L}" y1="${Y(t).toFixed(1)}" x2="${W - R}" y2="${Y(t).toFixed(1)}"/>` +
      `<text x="${L - 6}" y="${(Y(t) + 3.5).toFixed(1)}" text-anchor="end" class="pc-tick">${Math.round(t * 100)}%</text>` +
      `<text x="${X(t).toFixed(1)}" y="${T + ph + 16}" text-anchor="middle" class="pc-tick">${Math.round(t * 100)}%</text>`;
  }
  const maxP = Math.max(1, ...m.bins.map((b) => b.players));
  const pts = m.bins.map((b) => `${X(b.p).toFixed(1)},${Y(b.obs).toFixed(1)}`).join(" ");
  const dots = m.bins.map((b, i) => {
    const r = 3 + 6 * Math.sqrt(b.players / maxP);
    // green where it happened about as often as said, structure grey otherwise:
    // the diagonal is the claim, and the dot's distance from it is the verdict
    return `<circle class="sc-dot" data-i="${i}" cx="${X(b.p).toFixed(1)}" cy="${Y(b.obs).toFixed(1)}" r="${r.toFixed(1)}"/>`;
  }).join("");
  return `<div class="sc-rel"><svg class="pv-svg sc-svg" id="sc-rel" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}"
      role="img" aria-label="Reliability curve: predicted probability against how often it happened">
    ${chrome}
    <line class="pv-axis" x1="${L}" y1="${T + ph}" x2="${W - R}" y2="${T + ph}"/>
    <line class="sc-diag" x1="${X(0)}" y1="${Y(0)}" x2="${X(1)}" y2="${Y(1)}"/>
    <text x="${(X(0.62)).toFixed(1)}" y="${(Y(0.62) - 8).toFixed(1)}" class="sc-diaglabel" transform="rotate(-${(Math.atan2(ph, pw) * 180 / Math.PI).toFixed(1)} ${X(0.62).toFixed(1)} ${(Y(0.62) - 8).toFixed(1)})">perfectly calibrated</text>
    ${m.bins.length > 1 ? `<polyline class="sc-line" points="${pts}"/>` : ""}${dots}
    <text x="${(L + pw / 2).toFixed(1)}" y="${H - 6}" text-anchor="middle" class="pc-tick">what the site said</text>
    <text transform="translate(12,${(T + ph / 2).toFixed(1)}) rotate(-90)" text-anchor="middle" class="pc-tick">how often it happened</text>
  </svg></div>`;
}

function wireReliability(root, m) {
  const svg = root.querySelector("#sc-rel");
  if (!svg) return;
  const { W, H, L, R, T, B } = RL;
  const pw = W - L - R, ph = H - T - B;
  probe(svg, (cx, cy, touch) => {
    const r = svg.getBoundingClientRect(), sc = svg.viewBox.baseVal.width / r.width;
    const x = (cx - r.left) * sc, y = (cy - r.top) * sc;
    let best = null, bd = 9e9;
    m.bins.forEach((b) => {
      const dx = L + b.p * pw - x, dy = T + ph - b.obs * ph - y, d = Math.hypot(dx, dy);
      if (d < bd) { bd = d; best = b; }
    });
    if (!best || bd > (touch ? 48 : 30)) return null;
    return `Said ${pctRange(best.lo, best.hi)} (average ${fmtPct(best.p)})\n` +
      `Happened ${fmtPct(best.obs)} of the time\n` +
      `${plural(best.n, "forecast")} about ${plural(best.players, "player")}, ${best.yes.toLocaleString()} came true`;
  });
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
  const q = quoteBin(m);
  const thin = m.outcome_players <= 1;
  const z = m.zero, o = m.one;
  const certain = [
    z.n ? `It said <b>0%</b> ${plural(z.n, "time")} (${plural(z.players, "player")}); ${
      z.yes ? `<b class="movers-down">${z.yes_players} of them made it anyway</b> (${plural(z.yes, "forecast")})` : "none of them happened"}.` : "",
    o.n ? `It said <b>100%</b> ${plural(o.n, "time")} (${plural(o.players, "player")}); ${
      o.yes === o.n ? "every one happened" : `<b class="movers-down">${o.n - o.yes} did not</b>`}.` : "",
  ].filter(Boolean).join(" ");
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
      <span class="pv-form">${m.label} · reliability</span></div>
      <div class="pv-body"><p class="pv-lede">${q
        ? `When the site gave a player <b>${pctRange(q.lo, q.hi)}</b> for ${m.label.replace(/^Win/, "winning")
            .replace(/^(Powerball Cup) field$/, "a place in the $1 field")
            .replace(/^(.+) points cut$/, "a place inside the $1 points cut")
            .replace(/^Automatic Cup bid$/, "an automatic Cup bid")}, it happened
           <b>${fmtPct(q.obs)}</b> of the time — ${plural(q.n, "forecast")} about ${plural(q.players, "player")}.`
        : `Too few forecasts in the uncertain middle to quote one.`}
        Each dot is a 10-point band of forecasts; on the diagonal, things happened exactly as
        often as the site said. Dot size is the number of players behind it.</p>
        ${reliabilityHtml(m)}
        <p class="pv-note">${certain} Exact 0% and 100% calls are off the curve, because there is
        nothing to calibrate. <b>Sample size:</b> the curve pools every graded day, so a player who
        sat at 40% for a month is thirty forecasts but one outcome — read the player counts, not
        the forecast counts. ${thin
          ? `<b>One winner a year</b> is one outcome, so this market's curve says very little on its own.`
          : `${m.outcome_players} players made it out of ${m.n_players.toLocaleString()} graded; a band
             with a handful of players can miss the diagonal by a lot on luck alone.`} Tap or hover a dot.</p>
      </div></section>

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

  wireReliability(el, m);
  wireBrier(el, m);
  el.querySelectorAll("[data-mkt]").forEach((b) =>
    b.addEventListener("click", () => { picked[div] = b.dataset.mkt; renderScorecard(div); }));
}

export { renderScorecard };
