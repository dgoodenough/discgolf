/* Biggest single-hole swings: the event-odds tab's "where did it turn" panel.

   Reads `data/swings.json` (dgpt/swings.py), which is cut from the same
   recorded win-probability series the race chart draws but per player, on
   their OWN holes played — the chart's x is the field's mean progress, so a
   per-hole delta cannot be read off it client-side. Two lists: the biggest
   swings of the event on screen, and the season's biggest across every event
   the recorder has kept (it started at Worlds 2026).

   Fetched on its own, after the race has drawn: the panel is extra, and a
   missing or stale file must never hold the chart up. Absent file = no panel. */

import { fmtPct, src, storeKey } from "./core.js";
import { tipAttrs } from "./tooltip.js";
import { eventLink, playerLink, shortName } from "./cells.js";

const cache = {};   // per season (storeKey): undefined = not fetched, null = unavailable
let scope = "event";

async function loadSwings() {
  const key = storeKey();
  if (cache[key] === undefined) {
    try {
      const r = await fetch(src("data/swings.json"));
      cache[key] = r.ok ? await r.json() : null;
    } catch { cache[key] = null; }
  }
  return cache[key];
}

/* From -> to on a fixed 0-100% track, so the size of a swing reads at a glance
   and two rows compare down the column. Green for a gain, red for a loss. */
function dumbbell(s) {
  const W = 120, H = 12, x = (v) => 4 + v * (W - 8);
  const cls = s.delta > 0 ? "sw-up" : "sw-down";
  return `<svg class="sw-bell" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" aria-hidden="true">
    <line class="sw-track" x1="4" y1="6" x2="${W - 4}" y2="6"/>
    <line class="sw-seg ${cls}" x1="${x(s.from).toFixed(1)}" y1="6" x2="${x(s.to).toFixed(1)}" y2="6"/>
    <circle class="sw-from" cx="${x(s.from).toFixed(1)}" cy="6" r="3"/>
    <circle class="sw-to ${cls}" cx="${x(s.to).toFixed(1)}" cy="6" r="3.4"/></svg>`;
}

function rowsHtml(list, withEvent) {
  return list.map((s) => {
    const up = s.delta > 0;
    const pp = Math.round(Math.abs(s.delta) * 100);
    const when = new Date(Date.parse(s.at))
      .toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });
    // on the season board the event rides under the name rather than taking
    // a column of its own, which a phone cannot spare
    const ev = withEvent
      ? `<div class="sw-ev">${eventLink(s.tid, shortName(s.event).replace(/^\d{4} /, ""))}${s.side
          ? ` <span class="dim" ${tipAttrs("Not a DGPT points event — odds only, the same score model run on the real scores")}>(no pts)</span>` : ""}</div>`
      : "";
    return `<tr>
      <td class="nowrap">${s.label}</td>
      <td>${playerLink(s)}${ev}</td>
      <td class="num nowrap" ${tipAttrs(`${s.name}, ${s.label}: ${fmtPct(s.from)} → ${fmtPct(s.to)}, recorded ${when}`)}>
        ${fmtPct(s.from)} → <b class="${up ? "movers-up" : "movers-down"}">${fmtPct(s.to)}</b></td>
      <td class="num ${up ? "movers-up" : "movers-down"}">${up ? "+" : "−"}${pp}</td>
      <td class="sw-cell">${dumbbell(s)}</td></tr>`;
  }).join("");
}

function panelHtml(data, div, tid, eventName) {
  const mine = data[div] || { events: [], leaders: [] };
  const ev = (mine.events || []).find((e) => e.tid === tid);
  const floor = Math.round((data.min_swing || 0.02) * 100);
  const since = data.since ? new Date(Date.parse(data.since))
    .toLocaleDateString(undefined, { month: "short", day: "numeric" }) : null;
  const seg = `<div class="seg pv-seg">
      <button data-swscope="event" class="${scope === "event" ? "active" : ""}">This event</button>
      <button data-swscope="season" class="${scope === "season" ? "active" : ""}">Season</button></div>`;
  const list = scope === "event" ? (ev ? ev.swings : []) : (mine.leaders || []);
  const head = `<thead><tr><th>Hole</th><th>Player${scope === "season" ? " · event" : ""}</th>
    <th class="num" ${tipAttrs("Win probability before the hole → after it")}>Win odds</th>
    <th class="num" ${tipAttrs("The swing, in percentage points")}>Δ</th><th></th></tr></thead>`;
  const table = list.length
    ? `<div class="pv-scroll"><table class="table-ledger detail-tbl pv-tbl sw-tbl">${head}
        <tbody>${rowsHtml(list, scope === "season")}</tbody></table></div>`
    : `<p class="hint">${scope === "event"
        ? `No single hole has moved anyone's odds by ${floor} points or more at ${eventName} yet.`
        : "No swings recorded this season yet."}</p>`;
  const lede = scope === "event"
    ? `The holes that moved the race most at ${eventName}: each player's chance to win just
       before a hole and just after it, on their own scorecard.`
    : `The biggest single holes of the ${data.season} season so far, across every event the
       odds were recorded for${since ? ` (recording started ${since})` : ""}, odds-only events included.`;
  return `<section class="pv-panel" id="swings-panel"><div class="pv-head"><h2>Biggest single-hole swings</h2>
      <span class="pv-form">${scope === "event" ? "this event" : `${data.season} season`}</span></div>
    <div class="pv-body"><p class="pv-lede">${lede}</p><div class="pv-tools">${seg}</div>${table}
    <p class="pv-note">A swing is everything that moved a player's odds while they played that
      one hole, so it includes what the rest of the field did over the same minutes — a
      birdie can coincide with a rival's bogey two holes away. Only one-hole steps count:
      where two updates straddle more of a player's holes there is no single hole to name,
      and the step is left out. Moves under ${floor} points are not listed.</p></div></section>`;
}

/* Fill `holder` with the panel for event `tid`. Safe to call on every render:
   it checks the holder is still on the page before writing into it. */
async function fillSwings(holder, div, tid, eventName) {
  if (!holder) return;
  const data = await loadSwings();
  if (!data || !holder.isConnected) return;
  const draw = () => {
    holder.innerHTML = panelHtml(data, div, tid, eventName);
    holder.querySelectorAll("[data-swscope]").forEach((b) =>
      b.addEventListener("click", () => { scope = b.dataset.swscope; draw(); }));
  };
  draw();
}

export { fillSwings };
