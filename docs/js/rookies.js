/* The Rookie of the Year panel on the forecast tab: who is most likely to end
   the season as the top rookie in the standings.

   Reads `players[].roy` ({ p, rookie, card }) and `meta.roy`, the DGPT's rule
   (dgpt/rookies.py). A bundle without them, archived seasons included, draws
   no panel. */

import { fmtPct, fmtPts, ordinal, state } from "./core.js";
import { tipAttrs } from "./tooltip.js";
import { nameCell, probClass } from "./cells.js";

const SHOWN = 10;

function rookiesHtml(d) {
  const rule = d.meta.roy;
  const race = d.players.filter((p) => p.roy && p.roy.p > 0)
    .sort((a, b) => b.roy.p - a.roy.p || b.mean_pts - a.mean_pts);
  if (!rule || !race.length) return "";
  const top = race.slice(0, SHOWN);
  const rest = race.slice(SHOWN).reduce((sum, p) => sum + p.roy.p, 0);
  const rows = top.map((p) => {
    const why = p.roy.card ? "Starts the season with a first Tour Card, so this is their rookie year whatever happens"
      : `This becomes their rookie year in ${fmtPct(p.roy.rookie)} of simulated seasons: ${rule.season_starts} events, a ${ordinal(rule.career_starts)} career event or a Cup spot`;
    return `<tr>
      <td>${nameCell(p, d.meta)}</td>
      <td class="num"><b class="${probClass(p.roy.p)}">${fmtPct(p.roy.p)}</b></td>
      <td class="num"><span class="dim" ${tipAttrs(why)}>${p.roy.card ? "Tour Card" : fmtPct(p.roy.rookie)}</span></td>
      <td class="num dim">${fmtPts(p.points)}</td>
      <td class="num dim">${fmtPts(p.mean_pts)}</td>
      <td class="num dim">${p.rating || ""}</td></tr>`;
  }).join("");
  const lead = top[0];
  return `<details class="movers rookies" ${state.rookiesOpen ? "open" : ""}><summary>Rookie of the Year — ${lead.name} leads at ${fmtPct(lead.roy.p)}</summary>
    <table class="table-ledger detail-tbl"><thead><tr>
      <th>Player</th><th class="num" ${tipAttrs("Chance of finishing the season as the highest rookie in the standings. A race: the odds sum to 100%")}>Top rookie</th><th class="num" ${tipAttrs("Chance this season turns out to be their rookie year, by the DGPT's rule. Someone who plays too little stays eligible for next year instead")}>Rookie year</th><th class="num">Points</th><th class="num" ${tipAttrs("Average season-end points across all simulated seasons, rookie year or not")}>Proj. pts</th><th class="num">Rating</th>
    </tr></thead><tbody>${rows}</tbody></table>
    <p class="rookies-note">${rest > 0 ? `Everyone else: ${fmtPct(rest)} between them. ` : ""}A rookie year is the first in which a player starts with a Tour Card, plays ${rule.season_starts} points events, reaches ${rule.career_starts} in their career or makes the Cup (<a href="${rule.source}" target="_blank" rel="noopener">the DGPT's rule</a>). The real award is one-third standings and two-thirds votes; this is the standings part.</p></details>`;
}

export { rookiesHtml };
