/* The Rookies tab: who is most likely to end the season as the top rookie in
   the standings.

   Reads `players[].roy` ({ p, rookie, before, card }) and `meta.roy`, the
   DGPT's rule (dgpt/rookies.py). Only the live season has them: archived
   seasons do not list the tab, and a live bundle from before the award was
   forecast gets a line saying so. */

import { $, fmtPct, fmtPts, ordinal, state } from "./core.js";
import { tipAttrs } from "./tooltip.js";
import { nameCell, probClass } from "./cells.js";

const SHOWN = 25;
const DEFAULT = { key: "p", dir: "desc" };
const dim = (x) => `<span class="dim">${x}</span>`;

function cols(meta) {
  const r = meta.roy;
  const why = (p) => (p.roy.card
    ? "Starts the season with a first Tour Card, so this is their rookie year whatever happens"
    : `This becomes their rookie year in ${fmtPct(p.roy.rookie)} of simulated seasons: ${r.season_starts} events, a ${ordinal(r.career_starts)} career event or a Cup spot`);
  return [
    { key: "name", label: "Player", get: (p) => p.name.toLowerCase(), cell: (p) => nameCell(p, meta), dir0: "asc" },
    { key: "p", label: "Top rookie", num: true, title: "Chance of finishing the season as the highest rookie in the standings. A race: the odds sum to 100%",
      get: (p) => p.roy.p, cell: (p) => `<b class="${probClass(p.roy.p)}">${fmtPct(p.roy.p)}</b>`, dir0: "desc" },
    { key: "rookie", label: "Rookie year", num: true, title: "Chance this season turns out to be their rookie year, by the DGPT's rule. Someone who plays too little stays eligible for next year instead",
      get: (p) => p.roy.rookie, cell: (p) => `<span class="dim" ${tipAttrs(why(p))}>${p.roy.card ? "Tour Card" : fmtPct(p.roy.rookie)}</span>`, dir0: "desc" },
    { key: "before", label: "Past starts", num: true, title: `Points events played before this season. The ${ordinal(r.career_starts)} of a career makes it a rookie year`,
      get: (p) => p.roy.before, cell: (p) => dim(p.roy.before), dir0: "desc" },
    { key: "starts", label: "Starts", num: true, title: "Points events played this season",
      get: (p) => p.banked.length, cell: (p) => dim(p.banked.length), dir0: "desc" },
    { key: "exp_starts", label: "Proj. starts", num: true, title: "Projected events still to play. A guess from last season until they sign up for events, so someone moving up to a full tour reads low",
      get: (p) => p.exp_starts ?? 0, cell: (p) => dim((p.exp_starts ?? 0).toFixed(1)), dir0: "desc" },
    { key: "points", label: "Points", num: true, get: (p) => p.points, cell: (p) => `<b>${fmtPts(p.points)}</b>`, dir0: "desc" },
    { key: "mean_pts", label: "Proj. pts", num: true, title: "Average season-end points across all simulated seasons, rookie year or not",
      get: (p) => p.mean_pts, cell: (p) => dim(fmtPts(p.mean_pts)), dir0: "desc" },
    { key: "rating", label: "Rating", num: true, get: (p) => p.rating || 0, cell: (p) => dim(p.rating || ""), dir0: "desc" },
  ];
}

function renderRookies(d) {
  const el = $("#view-rookies");
  const meta = d.meta, rule = meta.roy, DIV = state.div.toUpperCase();
  $("#kicker").textContent = `${meta.season} Rookie of the Year`;
  $("#headline").textContent = "Who will be the top rookie?";
  $("#sub-lede").textContent = `Odds from ${meta.n_sims.toLocaleString()} simulated seasons`;

  const race = d.players.filter((p) => p.roy && p.roy.p > 0)
    .sort((a, b) => b.roy.p - a.roy.p || b.mean_pts - a.mean_pts);
  if (!rule || !race.length) {
    $("#stakes-line").innerHTML = `<b class="al">Not published yet.</b>`;
    el.innerHTML = `<p class="pv-intro">There are no rookie odds in this forecast yet. They arrive with the next daily refresh.</p>`;
    return;
  }
  const cards = race.filter((p) => p.roy.card).length;
  $("#stakes-line").innerHTML = `<b class="al">${race[0].name}</b> leads the ${DIV} race at ${fmtPct(race[0].roy.p)} · ` +
    `${cards} ${cards === 1 ? "has" : "have"} a first Tour Card`;

  // the likeliest first, whatever they are then sorted by
  const all = !!state.rookiesAll || race.length <= SHOWN;
  const rows = all ? [...race] : race.slice(0, SHOWN);
  const cs = cols(meta);
  const sort = state.rookieSort || DEFAULT;
  const col = cs.find((c) => c.key === sort.key);
  rows.sort((a, b) => {
    const av = col.get(a), bv = col.get(b);
    const cmp = av < bv ? -1 : av > bv ? 1 : 0;
    return (sort.dir === "asc" ? cmp : -cmp) || b.roy.p - a.roy.p;
  });
  const head = cs.map((c) => {
    const on = c.key === sort.key;
    return `<th class="${c.num ? "num" : "c-name"} sortable${on ? " sorted" : ""}" data-key="${c.key}"${c.title ? ` title="${c.title}"` : ""}>${c.label}${on ? (sort.dir === "asc" ? " ▲" : " ▼") : ""}</th>`;
  }).join("");
  const body = rows.map((p) => `<tr data-pdga="${p.pdga}">${
    cs.map((c) => `<td class="${c.num ? "num" : "c-name"}">${c.cell(p)}</td>`).join("")}</tr>`).join("");
  const rest = race.slice(SHOWN).reduce((sum, p) => sum + p.roy.p, 0);
  const more = race.length <= SHOWN ? `${race.length} players.`
    : all ? `All ${race.length} players with a chance. <button class="btn" id="rk-all">Top ${SHOWN} only</button>`
    : `The ${SHOWN} likeliest. The other ${race.length - SHOWN} have ${fmtPct(rest)} between them. <button class="btn" id="rk-all">Show all ${race.length}</button>`;

  el.innerHTML = `
    <p class="pv-intro">A player's <b>rookie year</b> is the first in which they start with a Tour Card,
      play ${rule.season_starts} points events, reach ${rule.career_starts} in their career or make the Cup
      (<a href="${rule.source}" target="_blank" rel="noopener">the DGPT's rule</a>). So most players here are
      rookies only in the simulated seasons where they play enough. The real award is one-third standings
      and two-thirds votes; this is the standings part.</p>
    <div class="table-wrap fc-wrap">
      <table class="table-ledger fc-table" id="rookie-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>
    </div>
    <p class="fc-scope">${more}</p>
    <details class="colguide"><summary>What do these columns mean?</summary><div class="cg-body"><dl class="cg-dl">${
      cs.filter((c) => c.title).map((c) => `<div><dt>${c.label}</dt><dd>${c.title}</dd></div>`).join("")}</dl></div></details>`;

  el.querySelectorAll("th.sortable").forEach((th) => th.addEventListener("click", () => {
    const c = cs.find((x) => x.key === th.dataset.key);
    state.rookieSort = { key: c.key, dir: c.key === sort.key ? (sort.dir === "asc" ? "desc" : "asc") : c.dir0 };
    renderRookies(d);
  }));
  const btn = el.querySelector("#rk-all");
  if (btn) btn.addEventListener("click", () => { state.rookiesAll = !all; renderRookies(d); });
}

export { renderRookies };
