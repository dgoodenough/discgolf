/* DGPT Standings Forecast — the shell.

   Two sides: the pro tour forecast and the trip planners (`sideOf`), chosen in
   the bar across the top. Nine tabs over six rendering paths: four views of the season bundle, the
   scorecard, the EuroTour table off its projection bundle, the what-if, which
   reads the 2027 projection but renders one invented player rather than the
   field, and the tour planner and its amateur sibling, which read their own
   bundles. On a phone the forecast's last four tabs sit behind "More". Exactly one
   section is visible at a time. This module owns the page header, the
   freshness flag, the season dropdown and the tab wiring; the views
   themselves live in js/. The season on screen is the live one or an archived
   one (js/seasons.js); an archived season shows only the views of a finished
   season, read from its frozen bundles. 

   Loaded as `<script type="module">`, so the imports below are the whole
   dependency graph and nothing here is global. */

import { $, agoText, hasDetail, loadDetail, loadDiv, readHash, setSeason, state, updatedAt, writeHash } from "./js/core.js";
import { ARCHIVE, LIVE, archived } from "./js/seasons.js";
import { tipAttrs } from "./js/tooltip.js";
import { fillSparks, liveEvents, shortName } from "./js/cells.js";
import { renderForecast, toggleDetail } from "./js/forecast.js";
import { renderPossible } from "./js/possible.js";
import { renderRace } from "./js/race.js";
import { renderRookies } from "./js/rookies.js";
import { PROJ_VIEWS, renderProjection } from "./js/projection.js";
import { renderWhatIf } from "./js/whatif.js";
import { renderTourPlan } from "./js/tourplan.js";
import { renderAmPlan } from "./js/amplan.js";
import { renderScorecard } from "./js/scorecard.js";

/* ---------- shell ---------- */

/* Every top-level view and the section it owns, in one list; exactly one of
   them is visible at a time. */
const VIEW_SECTIONS = [
  ["forecast", "#view-forecast"], ["possible", "#view-possible"],
  ["race", "#view-race"], ["whatif", "#view-whatif"],
  ["euro", "#view-euro"], ["rookies", "#view-rookies"], ["tour", "#view-tour"], ["am", "#view-am"],
  ["scorecard", "#view-scorecard"],
];
/* The site's two halves. They share a header, but nothing a reader of one is
   there for is in the other: a tab shows only on its own side. */
const PLAN_VIEWS = ["tour", "am"];
const sideOf = (view) => (PLAN_VIEWS.includes(view) ? "plan" : "pro");
const VIEWS = new Set(VIEW_SECTIONS.map(([key]) => key));

/* ---------- the season ----------

   One live season and the archived ones js/seasons.js lists. An archived
   season is a finished one, read from its frozen bundles: only the tabs its
   entry names apply (the projections, the what-if and the planners are about
   seasons to come, and belong to the live site). A year the manifest does not
   archive — the live year itself included — means live. */
const howHref = (entry) => (entry ? `${entry.how}?v=${entry.rev}` : "how-it-works.html");
const viewsFor = (entry) => (entry ? new Set(entry.views) : VIEWS);

function applySeason(year) {
  const entry = archived(year);
  setSeason(entry);
  // a hash naming a view this release (or this season) does not have lands on the table
  if (!viewsFor(entry).has(state.view)) state.view = "forecast";
  return entry;
}
let season = applySeason(state.season);

/* The dropdown. A native <select>: it is the one control here with more
   options than fit a segmented row once a few seasons are archived, and the
   platform's picker is the right one on a phone. */
function buildSeasonSel() {
  const sel = $("#season-sel");
  sel.innerHTML = `<option value="live">${LIVE} · live</option>` +
    ARCHIVE.map((s) => `<option value="${s.season}">${s.label}</option>`).join("");
  sel.addEventListener("change", () => {
    season = applySeason(sel.value === "live" ? null : +sel.value);
    viewChosen = true;
    writeHash({ push: true });
    syncControls();
    render();
  });
}

/* The connection banner: shown while the page is painted from the cached copy
   of a bundle (core.js `swr`), and gone the moment the fresh one replaces it.
   It names the time of the numbers on screen, which is the thing a reader in
   a parking lot needs to know. */
function connNote(d) {
  const el = $("#conn-note");
  const st = state.stale[state.div];
  if (!st || !d || season) { el.hidden = true; return; }
  const at = updatedAt(d.meta);
  const today = at.toDateString() === new Date().toDateString();
  const when = at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    + (today ? "" : `, ${at.toLocaleDateString([], { month: "short", day: "numeric" })}`);
  el.textContent = st.offline
    ? `Offline — showing the forecast as of ${when}. It updates when you reconnect.`
    : `Showing ${when} — reconnecting…`;
  el.classList.toggle("offline", st.offline);
  el.hidden = false;
}

/* Sparkline columns painted from the core bundle are empty marks until the
   detail half lands. Fetch it only when they can be seen (offsetParent): the
   forecast table no longer hides them on a phone, so in practice this fires
   right after first paint everywhere — the saving is that first paint does
   not wait for them. */
function fillVisibleSparks() {
  const d = state.data[state.div];
  const cell = document.querySelector("#forecast-table td.sparkcell");
  if (!d || hasDetail(d) || !cell || cell.offsetParent === null) return;
  loadDetail(d).then(() => {
    if (state.data[state.div] === d) fillSparks($("#view-forecast"), d);
  }, () => { /* offline: the marks stay empty, nothing else depends on them */ });
}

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

/* render() awaits network, and a tap can start another before it finishes;
   only the latest one may touch the page afterwards. */
let renderSeq = 0;

/* While an event is live the race is the show (notes/UX_IDEAS.md rec 9), so
   the page opens on Event odds — but only as a default. A deep link, view
   state in the URL, or any tab the reader has clicked already decided, and
   only the first full render may make the call. */
// a view in the URL hash (#fpo/race) is an explicit choice; so is a permalink
// (an archived season is a finished one: nothing is live, nothing to jump to)
let viewChosen = !!state.permalink || !!season || /(?:^#|\/)(mpo|fpo)(-\d+)?\/[a-z]+/.test(location.hash);

const VIEW_BTNS = "#view-seg button[data-view]";

/* `More` only shows on a phone (style.css), where it opens the row of tabs
   behind it. While one of those is on screen it carries that tab's name, so
   the control still says where you are once it is closed. With a single tab
   behind it (an archived season), that tab is simply shown. */
function syncViewSeg(open = false) {
  document.querySelectorAll(VIEW_BTNS).forEach((x) =>
    x.classList.toggle("active", x.dataset.view === state.view));
  const seg = $("#view-seg"), more = $("#view-more");
  const on = seg.querySelector(".more.active");
  more.hidden = seg.querySelectorAll(".more:not([hidden])").length < 2;
  more.textContent = on ? on.textContent : "More";
  more.classList.toggle("active", !!on);
  more.setAttribute("aria-expanded", String(open));
  seg.classList.toggle("open", open || more.hidden);
}

/* What every view's header says about the season on screen: the archive
   banner, and the rules page link pointed at that season's frozen copy. Run
   after a view has written its own header, which may have reset the link. */
function seasonChrome() {
  const note = $("#archive-note");
  note.hidden = !season;
  if (season) {
    note.innerHTML = `<b>${season.season} archive.</b> The season is over and these are its
      final numbers, frozen when it ended. <a href="#">Back to the live ${LIVE} forecast</a>`;
    note.querySelector("a").addEventListener("click", (ev) => {
      ev.preventDefault();
      $("#season-sel").value = "live";
      $("#season-sel").dispatchEvent(new Event("change"));
    });
    document.querySelectorAll("#how-link, #how-link-foot").forEach((a) => { a.href = howHref(season); });
  } else {
    const foot = $("#how-link-foot");
    if (foot) foot.href = "how-it-works.html";
  }
}

async function render() {
  const seq = ++renderSeq;
  seasonChrome();
  // the amateur planner has no divisions; every other view is per division
  $("#division-seg").hidden = state.view === "am" && !state.permalink;
  $("#conn-note").hidden = true;   // the four season views put it back
  // The EuroTour projection reads its own bundle and writes its own header, so
  // it branches before loadDiv: the forecast's stakes line, live note and
  // freshness flag are statements about the DGPT season, not this one.
  const proj = PROJ_VIEWS[state.view];
  if (proj && !state.permalink) {
    for (const [key, sel] of VIEW_SECTIONS) $(sel).hidden = key !== proj.view;
    await renderProjection(proj);
    return;
  }
  // The what-if reads the 2027 projection and writes its own header for the
  // same reason, but it is not a table of the field — it is one invented
  // player against it — so it renders itself.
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
    if (seq === renderSeq) seasonChrome();
    return;
  }
  let d;
  try { d = await loadDiv(state.div); }
  catch {
    // no network and no cached copy: say so rather than a blank page
    if (seq !== renderSeq) return;
    $("#view-forecast").innerHTML = `<p class="dim">Couldn't load the forecast — no connection, and no saved copy on this device yet. It loads when you reconnect.</p>`;
    for (const [key, sel] of VIEW_SECTIONS) $(sel).hidden = key !== "forecast";
    addEventListener("online", render, { once: true });
    return;
  }
  if (seq !== renderSeq) return;
  connNote(d);
  if (!viewChosen) {
    viewChosen = true;
    const sideLive = !!(state.race && state.race[state.div] && state.race[state.div].live);
    if (state.view === "forecast" && (liveEvents(d).length || sideLive)) {
      state.view = "race";
      syncViewSeg();
      writeHash();
    }
  }
  if (season) {
    // a finished season: no freshness to judge, only when it was frozen
    const at = updatedAt(d.meta);
    $("#meta-line").innerHTML = `archived ${at.toLocaleDateString([], { year: "numeric", month: "short", day: "numeric" })} · ` +
      `top ${d.meta.cut} of ${d.meta.field_size} qualified on points`;
  } else {
    const f = freshness(d);
    const abs = f.at.toISOString().replace("T", " ").replace(":00.000Z", "Z");
    const local = f.at.toLocaleString();
    $("#meta-line").innerHTML =
      `updated <span id="updated-at" class="${f.stale ? "stale" : ""}" ` +
      `${tipAttrs(`Last successful standings update&#10;${abs} UTC&#10;${local} local`)}>` +
      `${agoText(f.mins)}</span>${
        f.stale
          ? ` <span class="stale-flag" ${tipAttrs(`${f.live
              ? "During a live event the site normally updates within minutes of a scoring change"
              : "Between events the site normally updates once a day"}`)}>— later than expected</span>`
          : ""
      } · ` +
      `top ${d.meta.cut} of ${d.meta.field_size} qualify on points`;
  }
  // live "state of the race" hook: how much is decided vs still being fought over
  {
    const spots = d.meta.field_size;
    const locked = d.players.filter((p) => p.p_champ >= 0.99).length;
    const alive = d.players.filter((p) => p.p_champ > 0.02 && p.p_champ < 0.99).length;
    const DIV = state.div.toUpperCase();
    $("#stakes-line").innerHTML = alive === 0
      ? `The ${DIV} field ${season ? "was" : "is"} set — all ${spots} spots decided.`
      : `<b class="lk">${locked}</b> of ${spots} ${DIV} spots effectively locked · ` +
        `<b class="al">${alive}</b> still in contention for the rest`;
  }
  $("#pdga-attribution").innerHTML =
    `Event and player data © ${d.meta.season} <a href="https://www.pdga.com">PDGA</a> · ` +
    `PDGA Authorized Developer`;
  // the other tabs overwrite these; put them back on the way out. The
  // year is the bundle's own (meta.season), never the page's: the live site
  // rolls to a new season by publishing a new bundle, with no copy change
  $("#how-link").href = howHref(season);
  const yr = d.meta.season || (season ? season.season : LIVE);
  $("#kicker").textContent = season ? `${yr} DGPT Season · Final` : `${yr} DGPT Season Forecast`;
  $("#headline").textContent = season ? `Who made the ${yr} Powerball Cup?` : "Who makes the Powerball Cup?";
  $("#sub-lede").textContent = season
    ? `Final standings, and the odds as they closed in ${d.meta.n_sims.toLocaleString()} simulated seasons`
    : `Cup odds from ${d.meta.n_sims.toLocaleString()} simulated seasons`;
  document.title = season ? `${yr} DGPT Standings (final) — DGPT Standings Forecast` : "DGPT Standings Forecast";
  const live = season ? [] : liveEvents(d);
  const note = $("#live-note");
  if (live.length) {
    note.innerHTML = `<span class="live-dot"></span> LIVE now: ${live.map((e) => shortName(e.name)).join(", ")} — results update as they come in`;
    note.hidden = false;
  } else {
    note.hidden = true;
  }
  // the four season-in-progress views read this one bundle; only the visible
  // one is built, and a deep link always lands on the table it points into
  const view = state.permalink ? "forecast" : state.view;
  for (const [key, sel] of VIEW_SECTIONS) $(sel).hidden = key !== view;
  if (view === "possible") {
    // every panel there reads the cutlines or the finish distributions
    if (!hasDetail(d)) {
      $("#view-possible").innerHTML = `<p class="dim">Loading the simulation detail…</p>`;
      try { await loadDetail(d); }
      catch {
        if (seq === renderSeq) $("#view-possible").innerHTML = `<p class="dim">This tab needs the simulation detail, which isn't saved on this device yet. It loads when you reconnect.</p>`;
        return;
      }
      // a newer bundle may have replaced this one meanwhile; its own render follows
      if (seq !== renderSeq || state.data[state.div] !== d) return;
    }
    renderPossible(d);
    return;
  }
  if (view === "race") { renderRace(d); return; }
  if (view === "rookies") { renderRookies(d); return; }   // its own headline, over the one above

  renderForecast(d);
  fillVisibleSparks();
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

/* The segmented controls mirror `state`, which the URL can set (a deep link,
   or Back), so they are synced from it rather than from the last click. */
function syncControls() {
  $("#season-sel").value = season ? String(season.season) : "live";
  const allowed = viewsFor(season), side = sideOf(state.view);
  document.querySelectorAll(VIEW_BTNS)
    .forEach((x) => { x.hidden = !allowed.has(x.dataset.view) || sideOf(x.dataset.view) !== side; });
  document.querySelectorAll("#side-nav button").forEach((x) => {
    const on = x.dataset.side === side;
    x.classList.toggle("active", on);
    if (on) x.setAttribute("aria-current", "true"); else x.removeAttribute("aria-current");
  });
  // the planners are about the season to come, and have no seasons to pick
  $(".season-pick").hidden = side === "plan";
  $("#how-link").textContent = side === "plan" ? "how this works" : "how the points system works";
  $("#names-line").hidden = state.view === "am";
  document.querySelectorAll(".pro-only").forEach((x) => { x.hidden = side === "plan"; });
  document.querySelectorAll("#division-seg button")
    .forEach((x) => x.classList.toggle("active", x.dataset.div === state.div));
  syncViewSeg();
}

document.querySelectorAll("#division-seg button").forEach((b) => {
  b.addEventListener("click", () => {
    if (state.div === b.dataset.div) return;
    state.div = b.dataset.div;
    writeHash({ push: true });
    syncControls();
    render();
  });
});

/* Crossing over goes back to the tab last open on that side. From an archived
   season the planners are the live site's. */
const lastOn = { pro: "forecast", plan: "tour" };
document.querySelectorAll("#side-nav button").forEach((b) => {
  b.addEventListener("click", () => {
    const was = sideOf(state.view);
    if (b.dataset.side === was) return;
    lastOn[was] = state.view;
    state.view = lastOn[b.dataset.side];
    if (season && b.dataset.side === "plan") season = applySeason(null);
    state.permalink = null;
    viewChosen = true;
    writeHash({ push: true });
    syncControls();
    render();
  });
});

$("#view-more").addEventListener("click", () => syncViewSeg(!$("#view-seg").classList.contains("open")));

document.querySelectorAll(VIEW_BTNS).forEach((b) => {
  b.addEventListener("click", () => {
    if (state.view === b.dataset.view) { syncViewSeg(); return; }
    state.view = b.dataset.view;
    viewChosen = true;
    writeHash({ push: true });
    syncControls();
    render();
  });
});

// Back / Forward, or a hash edited by hand: the URL is the state
addEventListener("popstate", () => {
  const h = readHash() || { season: null, div: "mpo", view: "forecast", sort: { key: "p_champ", dir: "desc" }, pdga: null };
  state.div = h.div;
  state.view = h.view;
  season = applySeason(h.season);   // drops a view this season does not have
  state.sort = h.sort;
  state.permalink = h.pdga;
  state.raceEvent = h.event || null;
  state.raceWin = null;
  syncControls();
  render();
});

/* A fresh bundle replaced the one on screen — the network answered after the
   page painted from the cached copy, or a detail fetch found a newer refresh.
   Re-render, keeping the reader's place: the open row stays open and the page
   does not jump. Offline, only the banner changes. */
addEventListener("dgpt:bundle", (ev) => {
  if (ev.detail.div !== state.div) return;
  if (ev.detail.offline) { connNote(state.data[state.div]); return; }
  const open = document.querySelector('#forecast-table tr.expandable[aria-expanded="true"]');
  const y = scrollY;
  render().then(() => {
    if (open && state.view === "forecast") {
      const tr = document.querySelector(`#forecast-table tr[data-pdga="${open.dataset.pdga}"]`);
      if (tr) toggleDetail(tr, state.data[state.div]);
    }
    scrollTo(0, y);
  });
});

// the sparkline columns can come into view without a render: a wider window,
// or "All columns" on a phone (forecast.js re-renders the table for that one)
addEventListener("resize", () => { if (state.view === "forecast") fillVisibleSparks(); });
document.addEventListener("click", (ev) => {
  if (ev.target.closest("#cols-seg button")) fillVisibleSparks();
});

/* The service worker keeps the last good copy of every file so a reload with
   no signal still paints (see sw.js for why code is network-first). Registered
   after load so it never competes with first paint. */
if ("serviceWorker" in navigator) {
  addEventListener("load", () => {
    navigator.serviceWorker.register("sw.js", { updateViaCache: "none" }).catch(() => {});
  });
}

buildSeasonSel();
// a live-year hash (#2027/fpo) or an unknown year reads as live, and a view
// the season lacks reads as the table: say so in the URL
{
  const h0 = readHash();
  if (h0 && (h0.season !== state.season || (!h0.pdga && h0.view !== state.view))) writeHash({ pdga: state.permalink });
}
syncControls();
render();
