/* The forecast tab: the standings table, its column guide, the expanded row,
   and the inline what-if.

   The site's main view. `toggleDetail` is exported as well as `renderForecast`
   because a player permalink (#mpo-75412) has to open a row from the shell. */

import { $, esc, flagEmoji, fmtPct, fmtPctExact, fmtPts, fmtStroke, loadDetail, ordinal, state, writeHash } from "./core.js";
import { tipAttrs } from "./tooltip.js";
import { CLS_LABEL, countedTids, eventLink, fieldCell, liveThru, liveTidSet, nameCell, placeTag, playoffNote, probClass, shortName, sparkCell, strokesCell, wireSparkTips } from "./cells.js";
import { eventProj, replay } from "./sim.js";
import { moversHtml } from "./movers.js";

/* ==========================================================================
   THE COLUMN GUIDE

   The definitions were always written — they sat in each header's `title`, and
   they are good — but a `title` never fires on touch, and a header cannot be
   made tappable because tapping it has to sort. So the same strings are also
   rendered as a panel, built from `forecastCols` itself rather than a second
   copy of the copy: add a column with a title and it appears here.

   Columns whose meaning is obvious to the author and opaque to everyone else
   carry no `title` at all, so they get a gloss below; and the acronym block at
   the end exists because two of four readers in the review could not decode
   MPO, FPO, GMC or MVP, which are load-bearing in almost every definition on
   the page.
   ========================================================================== */
const COL_GLOSS = {
  rank: "Current position in the World Standings, on points.",
  country: "The player's country, from their PDGA profile.",
  name: "Links to the player's PDGA profile. 🥇 marks a points-event win this season.",
  points: "DGPT points banked so far, after the per-class counting caps — the number the standings are ordered by, and a hard floor, since points only ever go up.",
  mean_pts: "The points total the model expects them to finish the season on, averaged over every simulated season.",
  spark: "Where they finish in the final World Standings across every simulated season, as a distribution: one bar per position, green inside the automatic-bid cut.",
  rating: "PDGA player rating — the model's only input for how well someone plays. About 6 rating points equal one stroke per round in MPO, 7.3 in FPO.",
  starts: "Points events played so far this season.",
  mean_rank: "Their average finishing position in the standings across the simulated seasons.",
};

const ACRONYMS = [
  ["MPO / FPO", "The two divisions: Mixed Pro Open and Female Pro Open. Each has its own standings, its own cut and its own Cup field."],
  ["DGPT", "Disc Golf Pro Tour — the tour whose standings this forecast simulates."],
  ["GMC", "The Green Mountain Championship, the first of the two playoff events."],
  ["MVP Open", "The MVP Open x OTB, the second playoff event. MVP is a disc manufacturer, not an award — an \u201cMVP Bid\u201d is a Cup place earned by finishing high there."],
  ["The Cup", "The Powerball Cup, the season-ending championship this whole forecast points at. It awards no points of its own."],
  ["PDGA", "Professional Disc Golf Association — the source of every result, rating and registration here."],
];

/* One definition list, from the columns actually on screen plus the acronyms
   they lean on. `<details>` rather than a scripted panel: it is keyboard- and
   screen-reader-operable with no JavaScript at all. */
function colGuideHtml(cols, meta) {
  const rows = cols.map((c) => {
    const def = c.title || COL_GLOSS[c.key];
    return def ? `<div><dt>${c.label}</dt><dd>${def}</dd></div>` : "";
  }).join("");
  const acr = ACRONYMS.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("");
  return `<details class="colguide">
    <summary>What do these columns mean?</summary>
    <div class="cg-body">
      <p class="cg-lede">Every column on screen, and the names the definitions use.
        Percentages above 10% are shown to the whole percent — open any row for the
        unrounded figures.</p>
      <dl class="cg-dl">${rows}</dl>
      <p class="cg-band" id="cg-names">Names</p>
      <dl class="cg-dl">${acr}</dl>
      <p class="cg-note">Top ${meta.cut} in the standings qualify directly for a field of
        ${meta.field_size}. <a href="how-it-works.html">How the points system works</a>.</p>
    </div>
  </details>`;
}

/* "If it ended now": the standings with the live event called off where it
   stands (dgpt/asis.py). Only in a bundle that carries meta.as_is — i.e. while
   an event is live and has counted holes; older bundles simply lack it.

   The basis is spelled out because it is not the live leaderboard: a round in
   progress counts only on the holes every player has completed. */
function asIsBasis(meta) {
  const a = meta.as_is;
  return (a.events || []).map((e) => {
    const done = e.rounds_complete ? `R1${e.rounds_complete > 1 ? `–R${e.rounds_complete}` : ""}` : "";
    const h = e.partial_holes || [];
    // contiguous from hole 1 (tee times) reads as "holes 1–9"; anything else
    // (a shotgun overlap) is counted rather than listed
    const run = h.length && h[0] === 1 && h[h.length - 1] === h.length;
    const part = !h.length ? ""
      : `${run ? `holes 1–${h.length}` : `${h.length} holes`} of the round in progress`;
    const counted = [done, part].filter(Boolean).join(" plus ") || "nothing yet";
    const lost = (e.unreadable || []).length ? " (the round in progress has no hole-by-hole scores yet, so none of it counts)" : "";
    return `${shortName(e.name)} scored on ${counted}${lost}`;
  }).join("; ");
}

const AS_IS_CUP = {
  auto: ["", "Automatic bid"],
  mvp: ["MVP", "Cup spot from an MVP Open finish outside the cut"],
  invite: ["inv", "Special invite for a DGPT/Major win — bottom seed"],
};

/* Rank, coloured by what it means for the Cup when the table is final (green
   in the field, red out of it for anyone who still had a chance), a ▲▼ move
   against the current standings, and a tag only for the two side doors. The
   plain "in"/"out" is the colour: a word on every row was noise. */
function asIsCell(p, meta) {
  const a = p.as_is;
  if (!a) return `<span class="dim">—</span>`;
  const mv = p.rank - a.rank;
  const arrow = !mv ? "" : `<span class="${mv > 0 ? "pos" : "neg"} asis-mv">${mv > 0 ? "▲" : "▼"}${Math.abs(mv)}</span>`;
  let cls = "", tag = "", why = "";
  if (meta.as_is.decides_cup) {
    const entry = AS_IS_CUP[a.cup];
    if (entry) {
      cls = "pos";
      tag = entry[0] ? `<span class="pos asis-cup">${entry[0]}</span>` : "";
      why = ` — in the Cup (${entry[1].toLowerCase()}), starting on ${fmtStroke(a.strokes ?? 0)}`;
    } else if (p.p_champ > 0.004) {
      cls = "neg";
      why = " — misses the Cup";
    }
  }
  const ev = Object.values(a.event || {})[0];
  const tip = `${ordinal(a.rank)} on ${fmtPts(a.points)} pts`
    + (ev ? ` (${ordinal(ev.place)} at the event, ${fmtPts(ev.pts)} pts)` : "") + why;
  return `<span class="asis" ${tipAttrs(tip)}><b class="${cls}">${a.rank}</b>${arrow}${tag}</span>`;
}

// Columns in priority order (left = most important). None of them is ever
// hidden for width: below 940px the table scrolls sideways in its own box with
// Player pinned (UX_IDEAS rec 3), so a phone sees every column a desktop does.
// `adv` columns only exist in the Advanced view.
function forecastCols(meta, adv = false) {
  const perf = meta.field_size - meta.cut; // MVP-performance championship spots
  const advCols = !adv ? [] : [
    { key: "p_gmc_cut", label: "GMC pts cut", title: `P(top ${meta.gmc_cut} on points before GMC — inside the primary window, before the field expands to fill)`, num: true, get: (p) => p.p_gmc_cut ?? 0, cell: (p) => `<span class="dim">${fmtPct(p.p_gmc_cut ?? 0)}</span>`, dir0: "desc" },
    { key: "p_mvp_cut", label: "MVP pts cut", title: `P(top ${meta.mvp_cut} on points before the MVP Open — qualifying without needing the GMC-performance path)`, num: true, get: (p) => p.p_mvp_cut ?? 0, cell: (p) => `<span class="dim">${fmtPct(p.p_mvp_cut ?? 0)}</span>`, dir0: "desc" },
    { key: "exp_starts", label: "Proj. starts", title: "Projected remaining events played (sum of attendance odds, playoff gating included)", num: true, get: (p) => p.exp_starts ?? 0, cell: (p) => `<span class="dim">${(p.exp_starts ?? 0).toFixed(1)}</span>`, dir0: "desc" },
    { key: "proj_dropped", label: "Proj. dropped", title: "Expected points from already-banked finishes that end up not counting under the per-class caps", num: true, get: (p) => p.proj_dropped ?? 0, cell: (p) => `<span class="dim">${fmtPts(p.proj_dropped ?? 0)}</span>`, dir0: "desc" },
  ];
  // The starting-strokes distribution answers the question the finish
  // distribution only implies — where you actually tee off — so it takes the
  // slot outright, and Advanced keeps both. Bundles published before the seed
  // ladder existed have no `strokes`, and fall back to the old column alone.
  const finishCol = { key: "spark", label: "Finish distribution", num: false, sortable: false,
    title: `Where they finish in the final World Standings across all ${meta.n_sims.toLocaleString()} simulated seasons, as a distribution — one bar per position, green inside the top ${meta.cut}, and a last bar for ${meta.max_hist_rank}th or worse`,
    cell: (p) => sparkCell(p, meta) };
  const strokesCol = { key: "strokes", label: "Starting strokes", num: false, sortable: false,
    title: `Distribution of the score they'd start the Cup on: their projected finishing position run through the seed ladder (${fmtStroke((meta.start_strokes || { values: [0] }).values[0])} for the No. 1 seed, E for the bottom seeds), with a final bar for the seasons they miss the field`,
    cell: (p) => strokesCell(p, meta) };
  const distCols = !(meta.start_strokes && meta.start_strokes.values)
    ? [finishCol] : adv ? [strokesCol, finishCol] : [strokesCol];
  // Bundles published before the Cup was simulated carry no p_cup_win; the
  // column is dropped rather than shown as a table of zeroes.
  const hasCupWin = meta.cup_rounds > 0;
  const flagCol = { key: "country", label: "Nat.", num: false, get: (p) => p.country || "zz",
    cell: (p) => p.country ? `<span class="flag" title="${p.country}">${flagEmoji(p.country)}</span>` : "", dir0: "asc" };
  return [
    { key: "rank", label: "#", num: true, get: (p) => p.rank, cell: (p) => `<span class="dim">${p.rank}</span>`, dir0: "asc" },
    ...(adv ? [flagCol] : []),
    { key: "name", label: "Player", num: false, get: (p) => p.name.toLowerCase(), cell: nameCell, dir0: "asc" },
    { key: "points", label: "Points", num: true, get: (p) => p.points, cell: (p) => `<b>${fmtPts(p.points)}</b>`, dir0: "desc" },
    ...(meta.as_is ? [{ key: "as_is", label: "If over now", num: true,
      title: `Where they would finish the standings if play stopped now and the event were final — not a forecast. ${asIsBasis(meta)}. ▲▼ is the move from the current standings${meta.as_is.decides_cup ? ". Green is in the Cup field, red is out; MVP and inv mark a Cup spot from an MVP Open finish or an event-win invite" : ""}`,
      get: (p) => p.as_is ? p.as_is.rank : 1e9, cell: (p) => asIsCell(p, meta), dir0: "asc" }] : []),
    { key: "p_champ", label: "Cup", title: "P(in the Powerball Cup field): automatic bid, MVP-performance qualifier, or a DGPT/Major event win (special invite — 100% if already won)", num: true, get: (p) => p.p_champ, cell: (p) => `<b class="${probClass(p.p_champ)}">${fmtPct(p.p_champ)}</b>`, dir0: "desc" },
    ...(hasCupWin ? [{ key: "p_cup_win", label: "Win Cup", title: `P(wins the Powerball Cup): the four-round championship played out from each seed's starting strokes, over every season where they reach it. Unlike Cup, this one is a race — the whole field's odds add to 100%`, num: true, get: (p) => p.p_cup_win ?? 0, cell: (p) => `<b class="${probClass(p.p_cup_win ?? 0)}">${fmtPct(p.p_cup_win ?? 0)}</b>`, dir0: "desc" }] : []),
    { key: "mean_pts", label: "Proj. pts", num: true, get: (p) => p.mean_pts, cell: (p) => `<span class="dim">${fmtPts(p.mean_pts)}</span>`, dir0: "desc" },
    ...distCols,
    { key: "p_cut", label: "Auto Bid", title: `P(finish top ${meta.cut} in World Standings — automatic Powerball Cup berth)`, num: true, get: (p) => p.p_cut, cell: (p) => `<span class="${probClass(p.p_cut)}">${fmtPct(p.p_cut)}</span>`, dir0: "desc" },
    { key: "p_mvp_qual", label: "MVP Bid", title: `P(earns a Cup spot via a top-${perf} MVP Open finish, outside the standings cut)`, num: true, get: (p) => p.p_mvp_qual, cell: (p) => `<span class="${probClass(p.p_mvp_qual)}">${fmtPct(p.p_mvp_qual)}</span>`, dir0: "desc" },
    { key: "p_gmc", label: "GMC", title: `P(makes the Green Mountain Championship field — signed up already, or reached by a later registration wave: top ${meta.gmc_cut} on points, expanding to ${meta.gmc_fill || 120} if it doesn't fill)`, num: true, get: (p) => p.p_gmc, cell: (p) => fieldCell(p.p_gmc, p.reg_gmc, "Green Mountain Championship"), dir0: "desc" },
    { key: "p_mvp", label: "MVP", title: `P(makes the MVP Open field — signed up already, or reached by a later invite tier: top ${meta.mvp_cut} on points, plus the top ${meta.mvp_perf || 8} GMC finishers from outside the field)`, num: true, get: (p) => p.p_mvp, cell: (p) => fieldCell(p.p_mvp, p.reg_mvp, "MVP Open"), dir0: "desc" },
    { key: "rating", label: "Rating", num: true, get: (p) => p.rating || 0, cell: (p) => `<span class="dim">${p.rating || ""}</span>`, dir0: "desc" },
    { key: "starts", label: "Starts", num: true, get: (p) => p.banked.length, cell: (p) => `<span class="dim">${p.banked.length}</span>`, dir0: "desc" },
    { key: "mean_rank", label: "Proj. rank", num: true, get: (p) => p.mean_rank, cell: (p) => `<span class="dim">${p.mean_rank.toFixed(1)}</span>`, dir0: "asc" },
    ...advCols,
  ];
}

/* ==========================================================================
   WHICH ROWS, AND FINDING ONE (UX_IDEAS rec 2)

   The table used to open on every player with a standings row — 560 of them,
   for a race 45 people are in — and the pro's one use of it was "find my row".
   It now opens on the contenders, with the rest one control away, and a search
   box reaches anyone in either set.

   A contender is anyone at 0.1% or better for the Cup (the smallest figure the
   table prints as a number rather than "<0.1%"), or anyone in a field that is
   live right now: a live event is where a longshot's odds can move, and the
   reader watching it should not have to go looking for them.
   ========================================================================== */
const isContender = (p) => p.p_champ >= 0.001 || !!(p.live && Object.keys(p.live).length);

/* Players a search or a permalink pulled into the contenders view, per
   division — a PDGA number found in MPO means nothing in the FPO list. They
   stay in the table, at their sorted place, until the reader asks for the
   contenders-only view again. */
function revealed(div) {
  state.fcReveal = state.fcReveal || {};
  return (state.fcReveal[div] = state.fcReveal[div] || new Set());
}

// accents off and lower-case, so "jarvi" finds Järvi
const fold = (s) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

/* Best matches first: a PDGA number by prefix (exact first); a name by every
   word typed appearing in it, those that start a word ahead of those buried
   inside one, then standings order. */
function searchPlayers(pool, q, limit = 8) {
  q = fold(q.trim());
  if (!q) return [];
  if (/^\d+$/.test(q)) {
    return pool.filter((p) => String(p.pdga).startsWith(q))
      .sort((a, b) => (String(b.pdga) === q) - (String(a.pdga) === q) || a.rank - b.rank)
      .slice(0, limit);
  }
  const toks = q.split(/\s+/);
  const scored = [];
  for (const p of pool) {
    const name = fold(p.name);
    if (!toks.every((t) => name.includes(t))) continue;
    const words = name.split(/[\s-]+/);
    const lead = toks.filter((t) => words.some((w) => w.startsWith(t))).length;
    scored.push([p, (name.startsWith(toks[0]) ? 2 : 0) + lead]);
  }
  return scored.sort((a, b) => b[1] - a[1] || a[0].rank - b[0].rank).slice(0, limit).map((x) => x[0]);
}

function searchHtml(div) {
  return `<div class="fc-search" role="search">
    <label class="vh" for="fc-q">Find a player</label>
    <input type="search" id="fc-q" class="fc-q" placeholder="Find an ${div.toUpperCase()} player — name or PDGA #"
      autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="go"
      role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="fc-results">
    <ul id="fc-results" class="fc-results" role="listbox" aria-label="Matching players" hidden></ul>
  </div>`;
}

/* Combobox wiring: type to list, arrows to move, Enter to jump, Escape to
   close. Picking a player does what the permalink does — expand the row and
   bring it to the middle of the screen — without needing to know the number. */
function wireSearch(el, pool, jump) {
  const input = el.querySelector("#fc-q");
  const list = el.querySelector("#fc-results");
  let hits = [], active = -1;
  const close = () => {
    list.hidden = true; input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant"); active = -1;
  };
  const mark = (i) => {
    active = i;
    list.querySelectorAll("[role=option]").forEach((o, k) => o.setAttribute("aria-selected", k === i ? "true" : "false"));
    if (i >= 0) {
      input.setAttribute("aria-activedescendant", `fc-opt-${i}`);
      list.children[i].scrollIntoView({ block: "nearest" });
    } else input.removeAttribute("aria-activedescendant");
  };
  const show = () => {
    const q = input.value.trim();
    if (!q) { close(); return; }
    hits = searchPlayers(pool, q);
    const other = state.div === "mpo" ? "FPO" : "MPO";
    list.innerHTML = hits.length
      ? hits.map((p, i) => `<li role="option" id="fc-opt-${i}" data-pdga="${p.pdga}" aria-selected="false">
          <span class="fc-r-name">${esc(p.name)}</span>
          <span class="fc-r-meta">#${p.rank} · PDGA ${p.pdga} · Cup <b class="${probClass(p.p_champ)}">${fmtPct(p.p_champ)}</b></span></li>`).join("")
      : `<li class="fc-r-none" role="presentation">No ${state.div.toUpperCase()} player matches “${esc(q)}”. Looking for an ${other} player? Switch division above.</li>`;
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    mark(hits.length ? 0 : -1);
  };
  input.addEventListener("input", show);
  input.addEventListener("focus", () => { if (input.value.trim()) show(); });
  input.addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      if (list.hidden) show();
      if (!hits.length) return;
      ev.preventDefault();
      mark((active + (ev.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length);
    } else if (ev.key === "Enter") {
      ev.preventDefault();
      if (list.hidden) show();
      const p = hits[active >= 0 ? active : 0];
      if (p) jump(p.pdga);
    } else if (ev.key === "Escape") {
      if (!list.hidden) { ev.preventDefault(); close(); }
      else if (input.value) { ev.preventDefault(); input.value = ""; }
    }
  });
  // pointerdown, not click: a click lands after the input's blur has already
  // closed the list, and on a phone the tap would fall through to the table
  list.addEventListener("pointerdown", (ev) => {
    const li = ev.target.closest("[role=option]");
    if (!li) return;
    ev.preventDefault();
    jump(+li.dataset.pdga);
  });
  input.addEventListener("blur", () => setTimeout(close, 150));
}

/* The names block of the column guide, opened and brought into view — the
   acronyms are spelled out there once, and linked to rather than repeated. */
function openNames(el) {
  const guide = el.querySelector("details.colguide");
  if (!guide) return;
  guide.open = true;
  (guide.querySelector("#cg-names") || guide).scrollIntoView({ block: "start", behavior: "smooth" });
}

function renderForecast(d) {
  const meta = d.meta;
  // "all" was a third column mode, from before the table stopped hiding
  // columns for width; anything that still carries it reads as Standard
  if (state.colsMode === "all") state.colsMode = "auto";
  const adv = state.colsMode === "adv";
  const cols = forecastCols(meta, adv);
  const sort = state.sort;
  const col = cols.find((c) => c.key === sort.key) || cols[0];
  const pool = d.players.filter(
    (p) => p.points > 0 || p.p_field >= 0.0005
      || (p.live && Object.keys(p.live).length)
      || (p.att && p.att.some((a) => a >= 0.999))  // registered for a future event
  );
  const div = state.div;
  const shown = revealed(div);
  // a permalink to a deep-field player has to find its row: app.js opens it
  // straight after this render
  if (state.permalink) shown.add(state.permalink);
  const nContend = pool.filter(isContender).length;
  // a bundle with no contenders (or nothing but) has nothing to fold away
  const all = !!(state.fcAll && state.fcAll[div]) || nContend === 0 || nContend === pool.length;
  const rows = all ? [...pool] : pool.filter((p) => isContender(p) || shown.has(p.pdga));
  rows.sort((a, b) => {
    const av = col.get(a), bv = col.get(b);
    const cmp = av < bv ? -1 : av > bv ? 1 : 0;
    return (sort.dir === "asc" ? cmp : -cmp) || a.rank - b.rank;
  });

  const cellCls = (c) => [c.num ? "num" : "", c.key === "spark" || c.key === "strokes" ? "sparkcell" : "",
    c.key === "country" ? "flagcell" : "", c.key === "name" ? "c-name" : ""].join(" ").trim();
  const head = cols.map((c) => {
    const active = c.key === sort.key;
    const arrow = active ? (sort.dir === "asc" ? " ▲" : " ▼") : "";
    const cls = [cellCls(c), c.sortable === false ? "" : "sortable", active ? "sorted" : ""].join(" ").trim();
    return `<th class="${cls}" data-key="${c.key}"${c.title ? ` title="${c.title}"` : ""}>${c.label}${arrow}</th>`;
  }).join("");

  const body = rows.map((p) =>
    `<tr class="expandable" data-pdga="${p.pdga}" tabindex="0" aria-expanded="false">` +
    cols.map((c) => `<td class="${cellCls(c)}">${c.cell(p)}</td>`).join("") +
    "</tr>"
  ).join("");

  const extra = all ? 0 : rows.length - nContend;
  const scope = all
    ? (nContend && nContend < pool.length
      ? `All ${pool.length} players with points or a field to play. <button class="btn fc-more" id="fc-all" data-all="0">Contenders only (${nContend})</button>`
      : `${pool.length} players.`)
    : `${nContend} contenders: a 0.1% or better shot at the Cup, or in a live field${
        extra ? `, plus ${extra} you looked up` : ""}. <button class="btn fc-more" id="fc-all" data-all="1">Show all ${pool.length} players</button>`;

  const el = $("#view-forecast");
  el.innerHTML = `
    ${moversHtml(d, state.div)}
    <div class="table-tools">
      ${searchHtml(div)}
      ${colGuideHtml(cols, meta)}
      <div class="seg" id="cols-seg" role="group" aria-label="Columns">
        ${[["auto", "Standard"], ["adv", "Advanced"]].map(([k, lbl]) =>
          `<button data-mode="${k}" class="${state.colsMode === k ? "active" : ""}" aria-pressed="${state.colsMode === k}">${lbl}</button>`).join("")}
      </div>
    </div>
    <div class="table-wrap fc-wrap${adv ? " cols-all" : ""}">
      <table class="table-ledger fc-table${meta.as_is ? " has-asis" : ""}" id="forecast-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>
    </div>
    <p class="fc-scope">${scope}</p>
    <p class="dim" style="font-size:.75rem;margin-top:6px">Click a column to sort · click a row for the event breakdown and inline what-if · tap or hover a sparkline for exact odds · on a narrow screen the table swipes sideways and Player stays put. <b>Cup</b> = Auto Bid + MVP Bid + event-winner invites.
    🥇 = won a points event this year; a Disc Golf Pro Tour (DGPT) Elite or Major win earns a guaranteed Cup spot via special invite (Cup = 100%), so these odds already include winning a remaining event.
    GMC and the MVP Open are the two playoff events — every name the columns use is spelled out in the <button class="linkbtn" id="fc-names">column guide</button>.
    <br>${playoffNote(meta)}</p>`;

  // switching the movers window re-renders, so remember the panel was open
  el.querySelectorAll(".movers-seg button").forEach((b) =>
    b.addEventListener("click", () => {
      state.moverWin = b.dataset.mwin;
      state.moversOpen = true;
      renderForecast(d);
    })
  );
  const det = el.querySelector("details.movers");
  if (det) det.addEventListener("toggle", () => { state.moversOpen = det.open; });
  el.querySelectorAll("#cols-seg button").forEach((b) =>
    b.addEventListener("click", () => { state.colsMode = b.dataset.mode; renderForecast(d); })
  );
  const allBtn = el.querySelector("#fc-all");
  if (allBtn) allBtn.addEventListener("click", () => {
    state.fcAll = state.fcAll || {};
    state.fcAll[div] = allBtn.dataset.all === "1";
    if (!state.fcAll[div]) shown.clear();
    renderForecast(d);
  });
  el.querySelector("#fc-names").addEventListener("click", () => openNames(el));
  el.querySelectorAll("th.sortable").forEach((th) =>
    th.addEventListener("click", () => {
      const key = th.dataset.key;
      const c = cols.find((x) => x.key === key);
      state.sort = { key, dir: state.sort.key === key ? (state.sort.dir === "asc" ? "desc" : "asc") : c.dir0 };
      writeHash();
      renderForecast(d);
    })
  );
  el.querySelectorAll("tr.expandable").forEach((tr) => {
    tr.addEventListener("click", (ev) => {
      // a link, or an explanation mark, owns its own tap
      if (ev.target.closest("a") || ev.target.closest("[data-tip]")) return;
      toggleDetail(tr, d);
    });
    // the row is the site's main control and was mouse-only; Enter and Space
    // are what a keyboard reader expects of anything that expands
    tr.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter" && ev.key !== " ") return;
      if (ev.target.closest("a") || ev.target.closest("[data-tip]")) return;
      ev.preventDefault();          // Space would otherwise scroll the page
      toggleDetail(tr, d);
    });
  });
  wireSparkTips(el, meta);
  wireSearch(el, pool, (pdga) => {
    // not among the rows on screen: pull them in at their sorted place first
    if (!el.querySelector(`#forecast-table tr[data-pdga="${pdga}"]`)) {
      shown.add(pdga);
      renderForecast(d);
    }
    const tr = el.querySelector(`#forecast-table tr[data-pdga="${pdga}"]`);
    if (!tr) return;
    if (tr.getAttribute("aria-expanded") !== "true") toggleDetail(tr, d);
    // the row takes focus so Enter/Space act on it at once — and, on a phone,
    // so the keyboard gets out of the way of the row it just found
    tr.focus({ preventScroll: true });
    tr.scrollIntoView({ block: "center" });
  });
}

function toggleDetail(tr, d) {
  const next = tr.nextElementSibling;
  const mark = (row, open) => row.setAttribute("aria-expanded", open ? "true" : "false");
  if (next && next.classList.contains("detail")) {
    next.remove();
    mark(tr, false);
    writeHash();
    return;
  }
  // only one row is ever open, so every other row's state is reset with it
  tr.parentElement.querySelectorAll("tr.detail").forEach((x) => x.remove());
  tr.parentElement.querySelectorAll('tr.expandable[aria-expanded="true"]')
    .forEach((x) => mark(x, false));
  mark(tr, true);
  writeHash({ pdga: +tr.dataset.pdga });
  const p = d.players.find((x) => x.pdga === +tr.dataset.pdga);
  const detail = document.createElement("tr");
  detail.className = "detail";
  const td = document.createElement("td");
  td.colSpan = tr.children.length;
  // pinned to the left of the scroll box, so a row opened while the table is
  // swiped sideways still shows its breakdown rather than the far end of it
  td.innerHTML = `<div class="detail-inner">${detailHtml(p, d)}</div>`;
  detail.appendChild(td);
  tr.after(detail);
  wireWhatif(detail, p, d);
}

/* inline what-if: toggling upcoming-event attendance re-runs the cutline
   replay and updates the scenario Auto Bid within this row only */
function wireWhatif(detail, p, d) {
  const cutEl = detail.querySelector("#wf-cut");
  const swingEl = detail.querySelector("#wf-swing");
  const recompute = () => {
    if (!d.cutline) return;   // the replay's cutlines are still on their way
    const set = new Set([...detail.querySelectorAll(".wf-box:checked")].map((c) => +c.dataset.tid));
    const r = replay(d, p, set);
    cutEl.textContent = fmtPct(r.pCut);
    cutEl.className = "stat " + probClass(r.pCut);
    const sw = r.pCut - p.p_cut;
    // The replay carries about half a point of Monte Carlo noise run to run,
    // so a swing is reported to the whole percent and anything inside the noise
    // is reported as no move at all rather than as a spurious tenth.
    if (Math.abs(sw) < 0.01) { swingEl.textContent = ""; swingEl.className = "wf-swing"; }
    else {
      swingEl.textContent = (sw > 0 ? "▲ +" : "▼ −") + Math.round(Math.abs(sw) * 100) + "%";
      swingEl.className = "wf-swing " + (sw > 0 ? "pos" : "neg");
    }
  };
  const attOf = new Map(d.events.map((e, i) => [e.tid, p.att[i]]));
  detail.querySelectorAll(".wf-box").forEach((c) => c.addEventListener("change", recompute));
  detail.querySelector("#wf-reset").addEventListener("click", () => {
    detail.querySelectorAll(".wf-box").forEach((c) => {
      c.checked = (attOf.get(+c.dataset.tid) ?? 0) >= 0.5;
    });
    recompute();
  });
  if (d.cutline) { recompute(); return; }
  // painted from the core bundle: the cutlines arrive with the detail half,
  // and until then the scenario reads as the model's own number
  cutEl.classList.add("dim");
  loadDetail(d).then(recompute, () => {
    swingEl.textContent = "what-if unavailable offline";
    swingEl.className = "wf-swing dim";
  }).finally(() => cutEl.classList.remove("dim"));
}


const DOUBLES_NOTE = "No partner listed yet — projected with a field-average partner. Teams refresh automatically from registration.";
const PLAYOFF_NOTE = "Not signed up yet. Registration opens in waves off the standings, and the later ones haven't — so this field is still modelled from the qualification gate.";
const SIGNED_NOTE = "On the published signup list — in this field in every simulation, whatever the standings do.";
const PLAYIN_NOTE = "Not directly qualified for Worlds: in the field only by winning through the one-round play-in.";

function detailHtml(p, d) {
  const meta = d.meta;
  const counted = countedTids(p, meta);
  const attOf = new Map(d.events.map((e, i) => [e.tid, p.att[i]]));
  const dateOf = new Map((d.schedule || []).map((s) => [s.tid, [s.start, s.end]]));
  const dtag = (tid) => {
    const se = dateOf.get(tid);
    if (!se) return "";
    const [ms, ds] = se[0].slice(5).split("-").map(Number);
    const [me, de] = se[1].slice(5).split("-").map(Number);
    const range = ms === me ? (ds === de ? `${ms}/${ds}` : `${ms}/${ds}-${de}`) : `${ms}/${ds}-${me}/${de}`;
    return ` <span class="ev-date">${range}</span>`;
  };

  const banked = [...p.banked].sort((a, b) => b.pts - a.pts).map((b) => {
    const drop = !counted.has(b.tid);
    const win = b.place === 1 ? ` <span class="win-medal" ${tipAttrs("Event win")}>🥇</span>` : "";
    const pd = b.p_drop ?? 0;
    return `<tr class="${drop ? "dropped" : ""}">
      <td>${eventLink(b.tid, shortName(b.event))} <span class="chip">${CLS_LABEL[b.cls] || b.cls || "?"}</span>${dtag(b.tid)}${win}</td>
      <td class="num">${fmtPts(b.pts)}${placeTag(b.place)}</td>
      <td class="num ${pd >= 0.5 ? "drop-hi" : "dim"}">${pd > 0.001 ? Math.round(pd * 100) + "%" : ""}</td></tr>`;
  }).join("");

  // every remaining event — attended or not — so any can be toggled on
  const live = liveTidSet(d);
  const upcoming = d.events.map((e) => {
    const att = attOf.get(e.tid) ?? 0;
    const isLive = live.has(e.tid) && p.live && p.live[e.tid];
    const s = eventProj(d, p, e);
    const dflt = (isLive || att >= 0.5) ? "checked" : "";
    const attTxt = isLive ? "playing" : att >= 0.999 ? "yes" : att <= 0.001 ? "—" : Math.round(att * 100) + "%";
    let note = "";
    if (e.tid === meta.dbl_tid) {
      note += p.dbl && p.dbl.partner_name
        ? ` <span class="chip" ${tipAttrs(`Doubles team — projected with the averaged team rating (${p.dbl.team_rating})`)}>w/ ${p.dbl.partner_name}</span>`
        : ` <span class="note-flag" ${tipAttrs(`${DOUBLES_NOTE}`)}>⚑ ${p.dbl ? "partner TBD" : "teams TBD"}</span>`;
    }
    if (e.cls === "playoff") {
      const isGmc = e.tid === meta.gmc_tid;
      const signed = isGmc ? p.reg_gmc : e.tid === meta.mvp_tid ? p.reg_mvp : 0;
      const done = isGmc ? meta.gmc_field_set : meta.mvp_field_set;
      note += signed ? ` <span class="chip" ${tipAttrs(`${SIGNED_NOTE}`)}>signed up</span>`
        : done ? ""   // field is final and they are not in it: nothing to caveat
        : ` <span class="note-flag" ${tipAttrs(`${PLAYOFF_NOTE}`)}>⚑ qualification only</span>`;
    }
    // Worlds via the play-in: no schedule row of its own (it awards no
    // points), so it shows up as a qualifier on the event it feeds
    if (e.tid === meta.worlds_tid && p.p_playin > 0) {
      note += ` <span class="note-flag" ${tipAttrs(`${PLAYIN_NOTE}`)}>⚑ play-in ${fmtPct(p.p_playin)}</span>`;
    }
    if (isLive) {
      // A player with no holes played is still on their pre-tournament even
      // par — show that instead of a misleading "now +0".
      const thru = liveThru(e, s.live);
      const pos = thru <= 0
        ? "yet to tee off"
        : `now ${s.live.cur >= 0 ? "+" : ""}${s.live.cur} thru ${thru}`;
      note += ` <span class="live-badge"><span class="live-dot"></span>live · ${pos}, proj ${ordinal(Math.round(s.live.mean_place))}</span>`;
    }
    // live events are locked in (player is in the field) → checkbox disabled
    return `<tr class="${att <= 0.001 && !isLive ? "not-att" : ""}">
      <td><input type="checkbox" class="wf-box" data-tid="${e.tid}" ${dflt} ${isLive ? "disabled" : ""}></td>
      <td>${eventLink(e.tid, shortName(e.name))} <span class="chip">${CLS_LABEL[e.cls] || e.cls}</span>${dtag(e.tid)}${note}</td>
      <td class="num ${att >= 0.999 || isLive ? "pos" : ""}">${attTxt}</td>
      <td class="num dim">${fmtPts(s.p10)}${placeTag(s.pl90)}</td>
      <td class="num">${fmtPts(s.p50)}${placeTag(s.pl50)}</td>
      <td class="num">${fmtPts(s.p90)}${placeTag(s.pl10)}</td>
      <td class="num ${s.win >= 0.1 ? "pos" : "dim"}">${fmtPct(s.win)}</td></tr>`;
  }).join("");

  // Q2, the significant-figures decision: the table rounds, and this is where
  // the unrounded number lives — the row expander is already one tap away, and
  // it costs no per-cell markup across 560 rows to put it here.
  const exact = [
    ["Cup", p.p_champ],
    ...(meta.cup_rounds > 0 ? [["Win Cup", p.p_cup_win ?? 0]] : []),
    ["Auto Bid", p.p_cut],
    ["MVP Bid", p.p_mvp_qual],
  ].map(([lbl, v]) => `${lbl} <b>${fmtPctExact(v)}</b>`).join(" · ");

  return `<p class="exact-odds">Unrounded: ${exact}
    <span class="dim" ${tipAttrs("The table rounds above 10% because the model cannot resolve a tenth of a percent: the score model's spread is one pooled constant, and the cutline replay moves about half a point run to run. These are the simulation's own figures, carried to two decimals.")}>why these differ from the table</span></p>
  <div class="detail-grid">
    <div>
      <div class="band">Season so far — counts best ${meta.count_dgpt} DGPT/DGPT+, both playoffs, best ${meta.majors_counted} majors, all Jomez bonus (struck through = doesn't count)</div>
      <table class="table-ledger detail-tbl"><thead><tr><th>Event</th><th class="num">Pts (place)</th><th class="num" ${tipAttrs(`chance this finish ends up not counting by season's end`)}>Drop odds</th></tr></thead>
        <tbody>${banked || '<tr><td colspan="3" class="dim">no results yet</td></tr>'}</tbody></table>
    </div>
    <div>
      <div class="band">What-if — check the events they'll play; projected points if they do</div>
      <table class="table-ledger detail-tbl"><thead><tr>
        <th></th><th>Event</th><th class="num">Plays</th><th class="num" ${tipAttrs(`10th-percentile points — a low/floor outcome`)}>10th</th><th class="num">Med</th><th class="num">90th</th><th class="num" ${tipAttrs(`probability of winning the event`)}>Win%</th>
      </tr></thead><tbody>${upcoming || '<tr><td colspan="7" class="dim">no remaining events</td></tr>'}</tbody></table>
      <div class="wf-scenario" data-pdga="${p.pdga}">
        <span class="stat" id="wf-cut">${fmtPct(p.p_cut)}</span>
        <span class="stat-label">scenario Auto Bid <span class="dim">(model ${fmtPct(p.p_cut)})</span></span>
        <span id="wf-swing" class="wf-swing"></span>
        <button class="btn" id="wf-reset">reset to model</button>
      </div>
    </div>
  </div>`;
}

export { renderForecast, toggleDetail };
