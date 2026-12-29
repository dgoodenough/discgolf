/* The What-if tab: a player who does not exist, dropped into the 2027 field.

   Every other view on this site reports on people who are really there. This
   one puts a rating and a schedule into the projected 2027 season and reads
   back the same odds the forecast prints for everyone else — so the answer
   lands in a shape a reader has already learned.

   The arithmetic is `dropIn()` in `sim.js`, against the summary
   `dgpt/whatif.py` ships in `meta.whatif`. This module is the controls, the
   readout, and the caveats — which are not decoration here: the numbers below
   are a projection of a projection, and the page has to say so before it says
   anything else. */

import { $, agoText, fmtPct, fmtPctExact, fmtPts, fmtStroke, ordinal, state, updatedAt } from "./core.js";
import { tipAttrs } from "./tooltip.js";
import { playerLink, probClass, sparkCell, strokesCell, wireSparkTips } from "./cells.js";
import { DROP_CLASSES, drawRating, dropIn, dropInPrep } from "./sim.js";
import { loadProj } from "./projection.js";

/* Simulated seasons per slider move. 8,000 costs ~50ms on a laptop and lands
   the run-to-run spread near half a point, which is the same noise floor the
   2026 replay carries and the reason both round to the whole percent above
   10%. Ten times as many buys about a third of a point and a visible stutter,
   which is the wrong trade for a control you drag. */
const DRAWS = 8000;

/* One slider per class a reader can choose to enter, in calendar order of
   how much a start there is worth. Playoffs are deliberately absent: they are
   won, not entered, and watching them appear as you drag the others is the
   most interesting thing on the tab. */
const SLIDERS = [
  ["elite", "DGPT", "Elite Series stops"],
  ["elite_plus", "DGPT+", "bigger Elite Series stops, worth a third more"],
  ["major", "Majors", "worth twice an Elite Series stop; best two count"],
  ["jomez", "JomezPro", "bonus points only, all of them count"],
];

const BANNER = `Nobody here is real. The 2027 calendar is, but the player is one you
  invent, and the field is <b>last season's players at today's ratings</b>, under
  2026's points structure and playoff ladder. And the field doesn't play you back: your
  points come off nobody, so at the very top you are racing a player the model still has
  finishing where they were.`;

/* ---------- the state a reader is editing ---------- */

/* Somebody on the bubble, which is the one place on this table where every
   column has something to say: a rating that finishes near the automatic-bid
   cut, and the schedule the model projects for them. Anywhere higher and the
   odds are all 100%; anywhere lower and they are all zero. */
function bubbleCfg(d) {
  // by their odds, not their average rank: the seasons a top player misses
  // altogether put that average on the cut too
  const off = (p) => Math.abs(p.p_cut - 0.5);
  const who = d.players.reduce((a, p) => (off(p) < off(a) ? p : a));
  const clsOf = new Map(d.schedule.filter((e) => e.ei != null).map((e) => [e.ei, e.cls]));
  // the template is drawn where the forecast drew them: the model rating,
  // while the pipeline's record switch is on (sim.js drawRating)
  const cfg = { rating: Math.round(drawRating(who)), who: who.name };
  for (const cls of DROP_CLASSES) cfg[cls] = 0;
  who.att.forEach((a, ei) => {
    const cls = clsOf.get(ei);
    if (cls in cfg) cfg[cls] += a;
  });
  for (const cls of DROP_CLASSES) cfg[cls] = Math.round(cfg[cls]);
  return cfg;
}

const cfgFor = (d) => (state.whatif[state.div] ||= bubbleCfg(d));

/* Dollars, to the hundred: a season's prize money is no better known than that. */
const fmtMoney = (x) => {
  const to = x < 1000 ? 10 : 100;
  return `$${(Math.round(x / to) * to).toLocaleString("en-US")}`;
};

/* Projected points to a tenth. The bundle rounds every published mean_pts the
   same way, and 8,000 seasons cannot resolve a hundredth of a point anyway —
   left raw this reads "872.42" beside a column of "925.2"s. */
const pts1 = (x) => Math.round(x * 10) / 10;

/* ---------- the controls ---------- */

/* One slider. The explanation of what a class is worth rides on the "of N"
   mark rather than in a column of its own — it is a fact about the points
   table, not about the number you picked, and it buys back the row. */
function sliderHtml(key, label, note, value, max) {
  return `<div class="wi-row">
    <label class="wi-label" for="wi-${key}">${label}
      <span class="wi-of" ${tipAttrs(note)}>of ${max}</span></label>
    <input class="wi-range" type="range" id="wi-${key}" data-key="${key}"
      min="0" max="${max}" step="1" value="${value}"
      aria-describedby="wi-${key}-out">
    <output class="wi-out" id="wi-${key}-out">${value}</output>
  </div>`;
}

/* Where a rating would sit among the players the 2027 projection lists. Rebuilt on
   every drag, so it is a function rather than a string. */
function seatText(d, rating) {
  const above = d.players.filter((p) => p.rating > rating).length;
  return above === 0
    ? "the best rating in the field"
    : `${ordinal(above + 1)}-best rating of the ${d.players.length} players in the 2027 projection`;
}

function controlsHtml(d, prep, cfg) {
  const m = d.meta, [lo, hi] = prep.range;
  const rating = Math.min(hi, Math.max(lo, cfg.rating));
  const ratingTip = `PDGA rating. An invented player has no record, so nothing else about
    them moves the odds. About
    ${m.rating_pts_per_stroke} rating points = 1 stroke per round in ${m.division}, which is
    why this slider moves the numbers so hard.`;
  const rows = SLIDERS.map(([key, label, note]) =>
    sliderHtml(key, label, `${label} — ${note}`, cfg[key],
      prep.plan.find((s) => s.cls === key).list.length)).join("");
  return `<div class="pv-panel">
    <div class="pv-head"><h2>Your 2027</h2>
      <span class="pv-form">${m.division} · ${m.roster_size} rivals</span></div>
    <div class="pv-body">
      <div class="wi-controls">
        <div class="wi-row wi-rating">
          <label class="wi-label" for="wi-rating">Rating
            <span class="wi-of" ${tipAttrs(ratingTip)}>PDGA</span></label>
          <input class="wi-range" type="range" id="wi-rating" data-key="rating"
            min="${lo}" max="${hi}" step="1" value="${rating}" aria-describedby="wi-rating-out">
          <output class="wi-out" id="wi-rating-out">${rating}</output>
          <span class="wi-hint" id="wi-seat">${seatText(d, rating)}</span>
        </div>
      </div>
      <div class="wi-controls wi-2up">${rows}</div>
      <p class="pv-note">The model picks <b>which</b> events: a fresh random draw of that
        many from each class every simulated season. The playoffs aren't sliders: you
        qualify on points or you don't, and that is part of what's computed below, from
        ${DRAWS.toLocaleString()} simulated seasons per slider move.</p>
      <p class="pv-note"><button class="btn" id="wi-reset">reset to the bubble</button>
        <span class="wi-hint">starts from ${cfg.who}'s projected 2027, the one nearest the
          automatic-bid cut, where every column below has something to say</span></p>
    </div>
  </div>`;
}

/* ---------- the readout ---------- */

/* The projection's odds, under the names the forecast table uses: a reader who
   has learned that table should not have to learn a second set here. Odds first, because they are the question. */
function tiles(m, r) {
  const pct = (v) => `<b class="${probClass(v)}">${fmtPct(v)}</b>`;
  return [
    ["p_champ", "Cup", `P(in the ${m.championship} field) by any route: automatic bid, a ${m.playoff2} finish, or a winner's invite`, pct, true],
    ["p_cup_win", "Win Cup", `P(wins the ${m.championship}): ${m.cup_rounds} rounds played from your seed's starting strokes. A race: the field's odds sum to 100%`, pct, true],
    ["p_cut", "Auto Bid", `P(top ${m.cut} in the 2027 standings: automatic bid)`, pct, true],
    ["p_perf", "KCWO Bid", `P(Cup spot from a top-${m.perf_spots} ${m.playoff2} finish, from outside the cut)`, pct, false],
    ["p_play1", m.playoff1, `P(in the ${m.playoff1} field: top ${m.play1_cut} on points, ${m.play1_fill} if it doesn't fill)`, pct, false],
    ["p_play2", "KCWO", `P(in the ${m.playoff2} field: top ${m.play2_cut} on points, plus the top ${m.play2_perf} ${m.playoff1} finishers from outside that line)`, pct, false],
    ["p_first", "Wins it", "P(first in the 2027 standings)", pct, false],
    ["mean_pts", "Proj. pts", "Average season-end points across all simulated seasons", (v) => `<b>${fmtPts(pts1(v))}</b>`, false],
    ["mean_rank", "Proj. rank", "Average final position in the projected standings", (v) => `<b>${v.toFixed(1)}</b>`, false],
    ["exp_starts", "Proj. starts", "Events you play, including playoff events you qualify for", (v) => `<b>${v.toFixed(1)}</b>`, false],
    ...(r.winnings == null ? [] : [["winnings", "Winnings", `Average prize money for the season, at what each place paid in ${m.whatif.prize_season}; ${fmtMoney(r.cup_winnings)} of it is from the ${m.championship}. No sponsor, appearance or bonus money, and no expenses taken off`, (v) => `<b>${fmtMoney(v)}</b>`, false]]),
  ];
}

function tilesHtml(m, r) {
  return `<div class="wi-tiles">${tiles(m, r).map(([key, label, note, fmt, big]) =>
    `<div class="wi-tile${big ? " wi-big" : ""}" data-key="${key}">
      <span class="wi-tile-v">${fmt(r[key])}</span>
      <span class="wi-tile-k" ${tipAttrs(note)}>${label}</span>
    </div>`).join("")}</div>`;
}

/* The two distributions, drawn by the same code that draws them in every
   table row — a synthetic player with no PDGA number, which is the one thing
   about this reader that is definitely true. */
function distHtml(m, r) {
  const me = { pdga: 0, hist: r.hist, strokes: r.strokes };
  return `<div class="wi-dists">
    <div>
      <p class="band">Where you finish</p>
      ${sparkCell(me, m)}
      <p class="hint">One bar per position across all ${r.draws.toLocaleString()} seasons,
        green inside the top ${m.cut}, last bar ${m.max_hist_rank}th or worse. Tap or hover
        for exact odds.</p>
    </div>
    <div>
      <p class="band">What you'd start the Cup on</p>
      ${strokesCell(me, m)}
      <p class="hint">Your finish run through the seed ladder
        (${fmtStroke(m.start_strokes.values[0])} for the No. 1 seed, E for bottom seeds),
        plus a last bar for seasons you miss the field.</p>
    </div>
  </div>`;
}

/* Who you would have landed between. The table above is abstract until it has
   a name in it, and this is the cheapest way to put one there. */
function neighboursHtml(d, r) {
  const near = [...d.players].sort((a, b) => b.mean_pts - a.mean_pts);
  let at = near.findIndex((p) => p.mean_pts < r.mean_pts);
  if (at < 0) at = near.length;
  const rows = [];
  // three above, you, three below: `at` is the first player you outscore, so
  // the same index runs both halves and only the marker moves
  for (let i = at - 3; i < at + 3; i++) {
    if (i === at) {
      rows.push(`<tr class="wi-you"><td>you</td><td class="num"><b>${fmtPts(pts1(r.mean_pts))}</b></td>
        <td class="num"><b class="${probClass(r.p_champ)}">${fmtPct(r.p_champ)}</b></td></tr>`);
    }
    const p = near[i];
    if (!p) continue;
    rows.push(`<tr><td>${playerLink(p)} <span class="dim">${p.rating}</span></td>
      <td class="num">${fmtPts(p.mean_pts)}</td>
      <td class="num"><span class="${probClass(p.p_champ)}">${fmtPct(p.p_champ)}</span></td></tr>`);
  }
  return `<div>
    <p class="band">Who you'd have landed between</p>
    <table class="table-ledger detail-tbl"><thead><tr>
      <th>Player</th><th class="num">Proj. pts</th><th class="num">Cup</th>
    </tr></thead><tbody>${rows.join("")}</tbody></table>
    <p class="hint">By projected points — though your points came off nobody.</p>
  </div>`;
}

const NOTES = [
  `<b>The field is frozen.</b> You are added to the 2027 standings, not swapped in, so
   every point you win is one nobody else loses. That matters most at the very top: with
   the best rating in the field, Wins it reads a few points low, because your rivals keep
   the points you would have taken off them.`,
  `<b>You never miss an event.</b> You play the number you set. Real players can be out
   for months, or not come back at all, so their odds stop short of 100% where yours
   needn't.`,
  `<b>Which events is random, not a plan.</b> Each simulated season draws a fresh
   subset of the size you set. Picking events that suit you would do better; entering
   the toughest would do worse.`,
  `<b>No doubles.</b> 2027 partners are unknown, so the doubles championship is left
   out rather than guessed at.`,
  `<b>Winnings use last season's payouts.</b> 2027 purses aren't announced, so each place
   pays the average for that kind of event in 2026, as the PDGA lists it. It is an average
   over good and bad seasons: a few big paydays pull it above a typical one.`,
  `<b>No record.</b> A real player's odds also use their recent results, age and other
   small signals. You are your rating, plus how hard each course is where we know it.`,
  `<b>Nobody new, nobody better.</b> The field is last season's standings at today's
   ratings, with no 2027 rookies, and each player turns up at about last season's rate.`,
];

/* `d.meta.notes` is the projection's own list, emitted with its numbers. */
const notesHtml = (d) => `<details class="expl">
  <summary>What this what-if assumes</summary>
  <div class="expl-body">
    <p class="expl-lede">Dropping a player into the 2027 projection adds these
      approximations to its own.</p>
    <ol class="expl-list">${NOTES.map((n) => `<li>${n}</li>`).join("")}</ol>
    <p class="expl-band">What the projection behind it assumes</p>
    <ul class="expl-list">${(d.meta.notes || []).map((n) => `<li>${n}</li>`).join("")}</ul>
  </div>
</details>`;

/* ---------- the view ---------- */

let prep = null;      // per-bundle, rebuilt when the division changes
let prepKey = null;
let pending = 0;      // rAF handle: a drag coalesces into one run per frame

function recompute(d, cfg) {
  const m = d.meta;
  const r = dropIn(prep, cfg, DRAWS);
  $("#wi-results").innerHTML =
    tilesHtml(m, r) +
    `<div class="wi-split">${distHtml(m, r)}${neighboursHtml(d, r)}</div>
     <p class="exact-odds">Unrounded: ${[["Cup", r.p_champ], ["Win Cup", r.p_cup_win],
       ["Auto Bid", r.p_cut], ["KCWO Bid", r.p_perf]]
       .map(([k, v]) => `${k} <b>${fmtPctExact(v)}</b>`).join(" · ")}
       <span class="dim" ${tipAttrs(`Rounded above 10% because the model can't resolve a tenth of a percent: ${DRAWS.toLocaleString()} seasons per move carry about half a point of noise run to run.`)}>why these differ from the tiles</span></p>`;
  wireSparkTips($("#wi-results"), m);
}

function wire(el, d, cfg) {
  const queue = () => {
    if (pending) return;
    pending = requestAnimationFrame(() => { pending = 0; recompute(d, cfg); });
  };
  el.querySelectorAll(".wi-range").forEach((input) =>
    input.addEventListener("input", () => {
      cfg[input.dataset.key] = +input.value;
      el.querySelector(`#wi-${input.dataset.key}-out`).textContent = input.value;
      if (input.dataset.key === "rating") $("#wi-seat").textContent = seatText(d, cfg.rating);
      queue();
    }));
  el.querySelector("#wi-reset").addEventListener("click", () => {
    state.whatif[state.div] = bubbleCfg(d);
    renderWhatIf();
  });
}

async function renderWhatIf() {
  // A queued frame closes over the bundle and config it was queued with, and
  // this call is about to replace the element it would write into — which is
  // how a fast division switch used to land MPO's odds in the FPO panel.
  if (pending) { cancelAnimationFrame(pending); pending = 0; }
  const el = $("#view-whatif");
  const d = await loadProj("2027", state.div);
  $("#kicker").textContent = "2027 DGPT Season Projection";
  $("#headline").textContent = "What if you were in the 2027 field?";
  $("#how-link").href = "how-it-works.html#experimental";
  $("#live-note").hidden = true;
  $("#sub-lede").textContent = "Your odds, if you joined the projected 2027 season";

  if (d && (prepKey !== state.div || !prep)) {
    prep = dropInPrep(d);
    prepKey = state.div;
  }
  if (!d || !prep) {
    $("#stakes-line").innerHTML = `<b class="al">Not published yet.</b>`;
    $("#meta-line").textContent = "no bundle available";
    el.innerHTML = `<p class="pv-intro">This what-if hasn't been generated yet. It is
      built with the 2027 projection on the daily refresh.</p>`;
    return;
  }

  const m = d.meta;
  const cfg = cfgFor(d);
  {
    const f = updatedAt(m);
    const mins = Math.max(0, Math.round((Date.now() - f.getTime()) / 60000));
    $("#meta-line").innerHTML = `field projected ${agoText(mins)} · ` +
      `${DRAWS.toLocaleString()} seasons per move · top ${m.cut} of ${m.field_size} ` +
      `qualify on points`;
  }
  $("#stakes-line").innerHTML = `<span class="exp-chip">Highly experimental</span> ` +
    `one invented ${m.division} player against ${m.roster_size} real ones`;

  el.innerHTML = `
    <div class="exp-banner">
      <p class="exp-title">A player who doesn't exist · no results · no registrations · the field doesn't play you back</p>
      <p class="exp-text">${BANNER}</p>
    </div>
    ${notesHtml(d)}
    ${controlsHtml(d, prep, cfg)}
    <div id="wi-results"></div>`;

  wire(el, d, cfg);
  recompute(d, cfg);
}

export { renderWhatIf };
