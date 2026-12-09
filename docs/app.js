/* DGPT Standings Forecast — the shell.

   Eight tabs over five rendering paths: three views of the live 2026 bundle,
   two tables off the projection bundles, the what-if, which reads the 2027
   bundle but renders one invented player rather than the field, and the tour
   planner and its amateur sibling, which read their own bundles. Exactly one
   section is visible at a time. This module owns the page header, the
   freshness flag and the tab wiring; the views themselves live in js/.

   Loaded as `<script type="module">`, so the imports below are the whole
   dependency graph and nothing here is global. */

import { $, agoText, loadDiv, state, updatedAt } from "./js/core.js";
import { tipAttrs } from "./js/tooltip.js";
import { liveEvents, shortName } from "./js/cells.js";
import { renderForecast, toggleDetail } from "./js/forecast.js";
import { renderPossible } from "./js/possible.js";
import { renderRace } from "./js/race.js";
import { PROJ_VIEWS, renderProjection } from "./js/projection.js";
import { renderWhatIf } from "./js/whatif.js";
import { renderTourPlan } from "./js/tourplan.js";
import { renderAmPlan } from "./js/amplan.js";
import { renderScorecard } from "./js/scorecard.js";

/* ---------- shell ---------- */

/* Every top-level view and the section it owns, in one list: six tabs across
   three rendering paths, and exactly one of them visible at a time. */
const VIEW_SECTIONS = [
  ["forecast", "#view-forecast"], ["possible", "#view-possible"],
  ["race", "#view-race"], ["next", "#view-next"], ["whatif", "#view-whatif"],
  ["euro", "#view-euro"], ["tour", "#view-tour"], ["am", "#view-am"],
  ["scorecard", "#view-scorecard"],
];

/* What counts as late is set by the pipeline's own cadence, not a fixed
   number: during a live event the loop re-simulates within ~6 minutes of a
   scoring change, while between events the daily refresh legitimately leaves
   the numbers a day old. Flagging on one threshold would either cry wolf all
   week or stay silent through a stall mid-tournament. */
function freshness(d) {
  const at = updatedAt(d.meta);
  const mins = Math.max(0, Math.round((Date.now() - at.getTime()) / 60000));
  // liveEvents() now carries the backend's own answer, grace day included, so
  // this reads it directly. It used to sniff live player records instead,
  // because the old date-derived version called a Sunday-evening finish over
  // hours before the pipeline stopped tracking it — the window a stall hides in.
  const live = liveEvents(d).length > 0;
  return { at, mins, live, stale: mins > (live ? 25 : 26 * 60) };
}

/* While an event is live the race is the show (notes/UX_IDEAS.md rec 9), so
   the page opens on Event odds — but only as a default. A deep link, view
   state in the URL, or any tab the reader has clicked already decided, and
   only the first full render may make the call. */
let viewChosen = !!state.permalink || /(^|[?&#])view=/.test(location.search + location.hash);

function syncViewSeg() {
  document.querySelectorAll("#view-seg button").forEach((x) =>
    x.classList.toggle("active", x.dataset.view === state.view));
}

async function render() {
  // the amateur planner has no divisions; every other view is per division
  $("#division-seg").hidden = state.view === "am" && !state.permalink;
  // The projection tabs read their own bundle and write their own header, so
  // they branch before loadDiv: the 2026 forecast's stakes line, live note and
  // freshness flag are all statements about a season in progress, and none of
  // them mean anything on a page about 2027.
  const proj = PROJ_VIEWS[state.view];
  if (proj && !state.permalink) {
    for (const [key, sel] of VIEW_SECTIONS) $(sel).hidden = key !== proj.view;
    await renderProjection(proj);
    return;
  }
  // The what-if reads the same 2027 bundle and writes its own header for the
  // same reason, but it is not a table of the field — it is one invented
  // player against it — so it renders itself rather than going through
  // PROJ_VIEWS' shared table path.
  if (state.view === "whatif" && !state.permalink) {
    for (const [key, sel] of VIEW_SECTIONS) $(sel).hidden = key !== "whatif";
    await renderWhatIf();
    return;
  }
  // The tour planner is not a forecast at all — a shortest-path search over
  // the 2027 calendar and a road-time matrix — so it owns its header too.
  if (state.view === "tour" && !state.permalink) {
    for (const [key, sel] of VIEW_SECTIONS) $(sel).hidden = key !== "tour";
    await renderTourPlan(state.div);
    return;
  }
  // The amateur planner (alpha) is the same search over every sanctioned
  // amateur event, from one home — its own bundle and header again.
  if (state.view === "am" && !state.permalink) {
    for (const [key, sel] of VIEW_SECTIONS) $(sel).hidden = key !== "am";
    await renderAmPlan();
    return;
  }
  // The scorecard grades a finished season rather than showing one in
  // progress, so it writes its own header too.
  if (state.view === "scorecard" && !state.permalink) {
    for (const [key, sel] of VIEW_SECTIONS) $(sel).hidden = key !== "scorecard";
    await renderScorecard(state.div);
    return;
  }
  const d = await loadDiv(state.div);
  if (!viewChosen) {
    viewChosen = true;
    const sideLive = !!(state.race && state.race[state.div] && state.race[state.div].live);
    if (state.view === "forecast" && (liveEvents(d).length || sideLive)) {
      state.view = "race";
      syncViewSeg();
    }
  }
  {
    const f = freshness(d);
    const abs = f.at.toISOString().replace("T", " ").replace(":00.000Z", "Z");
    const local = f.at.toLocaleString();
    $("#meta-line").innerHTML =
      `updated <span id="updated-at" class="${f.stale ? "stale" : ""}" ` +
      `${tipAttrs(`Last successful standings update&#10;${abs} UTC&#10;${local} local`)}>` +
      `${agoText(f.mins)}</span>${
        f.stale
          ? ` <span class="stale-flag" ${tipAttrs(`${f.live
              ? "A live event normally republishes within a few minutes of any scoring change"
              : "The daily refresh normally republishes every 24 hours"}`)}>— later than expected</span>`
          : ""
      } · ${d.meta.n_sims.toLocaleString()} sims · ` +
      `top ${d.meta.cut} qualify directly, field of ${d.meta.field_size}`;
  }
  // live "state of the race" hook: how much is decided vs still being fought over
  {
    const spots = d.meta.field_size;
    const locked = d.players.filter((p) => p.p_champ >= 0.99).length;
    const alive = d.players.filter((p) => p.p_champ > 0.02 && p.p_champ < 0.99).length;
    const DIV = state.div.toUpperCase();
    $("#stakes-line").innerHTML = alive === 0
      ? `The ${DIV} field is set — all ${spots} spots decided.`
      : `<b class="lk">${locked}</b> of ${spots} ${DIV} spots effectively locked · ` +
        `<b class="al">${alive}</b> still in contention for the rest`;
  }
  $("#pdga-attribution").innerHTML =
    `Event and player data © ${d.meta.season} <a href="https://www.pdga.com">PDGA</a> · ` +
    `PDGA Authorized Developer`;
  // the projection tabs overwrite these; put them back on the way out
  $("#how-link").href = "how-it-works.html";
  $("#kicker").textContent = `${d.meta.season} DGPT Season Forecast`;
  $("#headline").textContent = "Who makes the Powerball Cup?";
  $("#sub-lede").textContent =
    `Qualification odds from a ${Math.round(d.meta.n_sims / 1000)}k-run Monte Carlo`;
  const live = liveEvents(d);
  const note = $("#live-note");
  if (live.length) {
    note.innerHTML = `<span class="live-dot"></span> LIVE now: ${live.map((e) => shortName(e.name)).join(", ")} — results feed in as they finalize`;
    note.hidden = false;
  } else {
    note.hidden = true;
  }
  // the three season-in-progress views read this one bundle; only the visible
  // one is built, and a deep link always lands on the table it points into
  const view = state.permalink ? "forecast" : state.view;
  for (const [key, sel] of VIEW_SECTIONS) $(sel).hidden = key !== view;
  if (view === "possible") { renderPossible(d); return; }
  if (view === "race") { renderRace(d); return; }

  renderForecast(d);
  if (state.permalink) {  // deep link: expand + scroll to the player once
    const pdga = state.permalink;
    state.permalink = null;
    const tr = document.querySelector(`#forecast-table tr[data-pdga="${pdga}"]`);
    if (tr) {
      toggleDetail(tr, d);
      tr.scrollIntoView({ block: "center" });
    }
  }
}

document.querySelectorAll("#division-seg button").forEach((b) => {
  b.classList.toggle("active", b.dataset.div === state.div);  // honor a deep link's division
  b.addEventListener("click", () => {
    state.div = b.dataset.div;
    history.replaceState(null, "", location.pathname + location.search);
    document.querySelectorAll("#division-seg button").forEach((x) => x.classList.toggle("active", x === b));
    render();
  });
});

document.querySelectorAll("#view-seg button").forEach((b) => {
  b.addEventListener("click", () => {
    state.view = b.dataset.view;
    viewChosen = true;
    document.querySelectorAll("#view-seg button").forEach((x) => x.classList.toggle("active", x === b));
    render();
  });
});

render();
