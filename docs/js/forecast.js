/* The forecast tab: the standings table, its column guide, the expanded row,
   and the inline what-if.

   The site's main view. `toggleDetail` is exported as well as `renderForecast`
   because a player permalink (#mpo-75412) has to open a row from the shell. */

import { $, DEFAULT_SORT, esc, flagEmoji, fmtPct, fmtPctExact, fmtPts, fmtStroke, loadDetail, ordinal, playoffNames, state, writeHash } from "./core.js";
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
  rank: "Current standings position; players level on points share a number.",
  country: "Nationality, from the player's PDGA profile. Blank when the PDGA has none on file, or the player keeps their location private.",
  name: "Links to the PDGA profile. 🥇 = won a points event this season.",
  points: "Points banked so far, after the counting caps. The standings are ordered by it, and it is a floor: points only go up.",
  mean_pts: "Average season-end points across all simulated seasons.",
  spark: "Final standings position across all simulated seasons: one bar per position, green inside the cut.",
  rating: "PDGA rating. The model starts from it and moves it a little for recent results, age and the course. About 6.2 rating points = 1 stroke per round in MPO, 7.3 in FPO.",
  age: "Age in years. A plain number is a published age, from Ultiworld's list of the 2026 Pro Worlds field. A range in italics (<i>21–25</i>) is an estimate from the player's PDGA record: junior and masters divisions are age-limited, so the divisions they have entered and the year they joined the PDGA bound how old they can be. Tap one for what it rests on. A dash means no age to show: most are long shots we haven't looked up, and a few are probably under 18, whose ages we don't estimate. Sorts by the middle of the range, dashes last.",
  sponsor: "The brand of discs they are paid to throw, from news reports. Dimmed is last season's, with nothing reported for this one yet. Open bag: they throw any brand. Free agent: no deal reported since the last one ended. Blank: none reported, which is most players. Not part of the forecast: we tested it, and found no sign that a brand, or a change of brand, moves scores.",
  starts: "Points events played this season.",
  mean_rank: "Average final standings position across all simulated seasons.",
};

/* The playoff entries name the season's own playoffs (core.js
   `playoffNames`): 2026's were GMC and the MVP Open, whose names the 2026
   columns carry; a bundle with `meta.playoffs` names its own. */
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
function acronyms(meta) {
  const pn = playoffNames(meta);
  const playoffs = pn.named
    ? [[pn.p1, `${cap(pn.p1Name)}, the first playoff event.`],
       [pn.p2, `${cap(pn.p2Name)}, the second playoff event. A \u201c${pn.bid}\u201d is a Cup spot won by finishing high there from outside the cut.`]]
    : [["GMC", "The Green Mountain Championship, the first playoff event."],
       ["MVP Open", "The MVP Open x OTB, the second playoff event. MVP is a disc maker, not an award: an \u201cMVP Bid\u201d is a Cup spot won by finishing high there."]];
  return [
    ["MPO / FPO", "The two divisions, Mixed Pro Open and Female Pro Open, each with its own standings, cut and Cup field."],
    ["DGPT", "Disc Golf Pro Tour, whose standings this site forecasts."],
    ...playoffs,
    ["The Cup", "The Powerball Cup, the season-ending championship. It awards no points."],
    ["PDGA", "Professional Disc Golf Association, the source of every result, rating and registration here."],
  ];
}

/* One definition list, from the columns actually on screen plus the acronyms
   they lean on. `<details>` rather than a scripted panel: it is keyboard- and
   screen-reader-operable with no JavaScript at all. */
function colGuideHtml(cols, meta) {
  const rows = cols.map((c) => {
    // Player's header carries a plain-text dot legend; the guide has the full one
    const def = c.key === "name" ? COL_GLOSS.name + cardGloss(meta) : c.title || COL_GLOSS[c.key];
    return def ? `<div><dt>${c.label}</dt><dd>${def}</dd></div>` : "";
  }).join("");
  const acr = acronyms(meta).map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("");
  return `<details class="colguide">
    <summary>What do these columns mean?</summary>
    <div class="cg-body">
      <p class="cg-lede">Every column on screen, and the names they use.
        Percentages above 10% are rounded to the whole percent; open a row for the
        unrounded figures.</p>
      <dl class="cg-dl">${rows}</dl>
      <p class="cg-band" id="cg-names">Names</p>
      <dl class="cg-dl">${acr}</dl>
      <p class="cg-note">The top ${meta.cut} in the standings get automatic bids to a
        field of ${meta.field_size}. <a href="how-it-works.html">How the points system works</a>.</p>
    </div>
  </details>`;
}

/* "#" is the standings position, except before the season's first points
   event, when everyone is level on 0 and it is last season's final rank. */
function rankGloss(meta) {
  return meta.preseason
    ? `Last season's final standings position. Nobody has a ${meta.season || ""} point yet, so until the first event is banked this is where they finished last year, not a ranking of this one.`
    : COL_GLOSS.rank;
}

/* The header's plain-text version of the dot legend (a sortable header keeps
   a bare title, so the column guide carries the full one). */
function cardTip(meta) {
  const t = meta.tour_card;
  return t ? ` The dot is their ${t.season} Tour Card: green guaranteed, yellow unknown, red unlikely; tap it for the reason.` : "";
}

/* The Tour Card dots, explained only when the bundle carries them. */
function cardGloss(meta) {
  const t = meta.tour_card;
  if (!t) return "";
  const dot = (c) => `<span class="card-dot ${c}" aria-hidden="true"></span>`;
  return ` The dot is their ${t.season} Tour Card: ${dot("pos")}green, guaranteed by a published route;
    ${dot("pend")}yellow, unknown; ${dot("neg")}red, unlikely. Tap it for the reason.
    Anyone on StatMando's official qualified list is green; everyone else is checked against the
    <a href="${t.source}">DGPT's published routes</a> (as of ${t.as_of}).`;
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

const asIsCup = (meta) => {
  const pn = playoffNames(meta);
  return {
    auto: ["", "automatic bid"],
    mvp: [pn.p2, pn.bid],
    invite: ["inv", "winner's invite, bottom seed"],
  };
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
    const entry = asIsCup(meta)[a.cup];
    if (entry) {
      cls = "pos";
      tag = entry[0] ? `<span class="pos asis-cup">${entry[0]}</span>` : "";
      why = ` — in the Cup (${entry[1]}), starting on ${fmtStroke(a.strokes ?? 0)}`;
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

/* Age, from `players[].age` ({ lo, hi, mid, known, basis }): a published age
   is a plain number, an estimate from PDGA records its range in italics. An
   estimate is neither good nor bad news, so it is marked in greyscale. */
function ageCell(p) {
  const a = p.age;
  if (!a) return `<span class="dim" ${tipAttrs("No age to show. Most players with a dash have so little chance this season that we haven't looked theirs up. A few are probably under 18, and we don't estimate those.")}>—</span>`;
  const text = a.known ? `${a.lo}` : a.lo === a.hi ? `~${a.lo}` : `${a.lo}–${a.hi}`;
  // a published age's basis is already a sentence: "published age 26 on 2026-08-25"
  const why = a.known ? "Published age" : "Estimated from PDGA records";
  const tip = !a.basis ? why : a.known ? a.basis[0].toUpperCase() + a.basis.slice(1) : `${why}: ${a.basis}`;
  return `<span class="dim${a.known ? "" : " age-est"}" ${tipAttrs(tip)}>${text}</span>`;
}

/* Disc sponsor, from `players[].sponsor` ({ name, mixed, season }; dgpt/sponsors.py).
   `season` is there only when the latest deal on file is last season's. */
function sponsorCell(p) {
  const s = p.sponsor;
  if (!s) return "";
  const why = [s.season ? `Their sponsor in ${s.season}; nothing reported since` : "",
    s.mixed ? "Can carry other brands too" : ""].filter(Boolean).join(". ");
  const text = `<span class="${s.season ? "dim" : ""}"${why ? ` ${tipAttrs(why)}` : ""}>${esc(s.name)}</span>`;
  return s.name === "Free agent" ? `<i class="dim">${esc(s.name)}</i>` : text;
}

// Columns in priority order (left = most important). None of them is ever
// hidden for width: below 940px the table scrolls sideways in its own box with
// Player pinned (UX_IDEAS rec 3), so a phone sees every column a desktop does.
// `adv` columns only exist in the Advanced view.
/* A playoff's per-player numbers. 2026 bundles carry them flat, named after
   2026's playoffs (`p_gmc`, `p_mvp_cut`, …); a bundle that names its playoffs
   by role may carry them as `players[].playoffs[role]` ({ p_field, p_cut,
   reg }) instead. The flat field wins where both exist. */
const PO_ROLE = { gmc: "playoff1", mvp: "playoff2" };
const poVal = (p, which, flat, nested) =>
  p[flat] ?? (p.playoffs && p.playoffs[PO_ROLE[which]] ? p.playoffs[PO_ROLE[which]][nested] : undefined) ?? 0;
// the playoff columns are kept for a bundle that has playoffs to show: a
// 2026 one (gmc_tid) or one that names them (meta.playoffs)
const hasPlayoffs = (meta) => meta.gmc_tid != null || Array.isArray(meta.playoffs);

// `has`: which of the optional per-player fields some player in the bundle
// carries. Bundles before a field existed have none, and get no column for it
// rather than an empty one.
const hasFields = (d) => ({ age: d.players.some((p) => p.age), sponsor: d.players.some((p) => p.sponsor) });
function forecastCols(meta, adv = false, has = {}) {
  const perf = meta.field_size - meta.cut; // second-playoff performance spots into the Cup
  const pn = playoffNames(meta);
  const po = hasPlayoffs(meta);
  const playoffCut = (which) => (pn.named && Array.isArray(meta.playoffs)
    ? (meta.playoffs.find((x) => x.role === PO_ROLE[which]) || {}).cut : undefined)
    ?? meta[`${which}_cut`];
  const advCols = !adv ? [] : [
    ...(po ? [
      { key: "p_gmc_cut", label: `${pn.p1} pts cut`, title: `P(top ${playoffCut("gmc")} on points before ${pn.p1Ref}, before the field expands to fill)`, num: true, get: (p) => poVal(p, "gmc", "p_gmc_cut", "p_cut"), cell: (p) => `<span class="dim">${fmtPct(poVal(p, "gmc", "p_gmc_cut", "p_cut"))}</span>`, dir0: "desc" },
      { key: "p_mvp_cut", label: `${pn.p2} pts cut`, title: `P(top ${playoffCut("mvp")} on points before ${pn.p2Ref}: in without needing ${/^[aeiou]/i.test(pn.p1Ref) ? "an" : "a"} ${pn.p1Ref} finish)`, num: true, get: (p) => poVal(p, "mvp", "p_mvp_cut", "p_cut"), cell: (p) => `<span class="dim">${fmtPct(poVal(p, "mvp", "p_mvp_cut", "p_cut"))}</span>`, dir0: "desc" },
    ] : []),
    { key: "exp_starts", label: "Proj. starts", title: "Projected events still to play (sum of attendance odds, playoff qualification included)", num: true, get: (p) => p.exp_starts ?? 0, cell: (p) => `<span class="dim">${(p.exp_starts ?? 0).toFixed(1)}</span>`, dir0: "desc" },
    { key: "proj_dropped", label: "Proj. dropped", title: "Expected points from banked finishes that the counting caps end up dropping", num: true, get: (p) => p.proj_dropped ?? 0, cell: (p) => `<span class="dim">${fmtPts(p.proj_dropped ?? 0)}</span>`, dir0: "desc" },
  ];
  // The starting-strokes distribution answers the question the finish
  // distribution only implies — where you actually tee off — so it takes the
  // slot outright, and Advanced keeps both. Bundles published before the seed
  // ladder existed have no `strokes`, and fall back to the old column alone.
  const finishCol = { key: "spark", label: "Finish distribution", num: false, sortable: false,
    title: `Final standings position across all ${meta.n_sims.toLocaleString()} simulated seasons: one bar per position, green inside the top ${meta.cut}, last bar ${meta.max_hist_rank}th or worse`,
    cell: (p) => sparkCell(p, meta) };
  const strokesCol = { key: "strokes", label: "Starting strokes", num: false, sortable: false,
    title: `The score they'd start the Cup on: projected standings position run through the seed ladder (${fmtStroke((meta.start_strokes || { values: [0] }).values[0])} for the No. 1 seed, E for bottom seeds), plus a last bar for seasons they miss the field`,
    cell: (p) => strokesCell(p, meta) };
  const distCols = !(meta.start_strokes && meta.start_strokes.values)
    ? [finishCol] : adv ? [strokesCol, finishCol] : [strokesCol];
  // Bundles published before the Cup was simulated carry no p_cup_win; the
  // column is dropped rather than shown as a table of zeroes.
  const hasCupWin = meta.cup_rounds > 0;
  const flagCol = { key: "country", label: "Nat.", num: false, title: COL_GLOSS.country, get: (p) => p.country || "zz",
    cell: (p) => p.country ? `<span class="flag" title="${p.country}">${flagEmoji(p.country)}</span>` : "", dir0: "asc" };
  return [
    { key: "rank", label: "#", num: true, title: rankGloss(meta), get: (p) => p.rank, cell: (p) => `<span class="dim">${p.pool ? "–" : p.rank}</span>`, dir0: "asc" },
    ...(adv ? [flagCol] : []),
    { key: "name", label: "Player", num: false, title: COL_GLOSS.name + cardTip(meta), get: (p) => p.name.toLowerCase(), cell: (p) => nameCell(p, meta), dir0: "asc" },
    { key: "points", label: "Points", num: true, get: (p) => p.points, cell: (p) => `<b>${fmtPts(p.points)}</b>`, dir0: "desc" },
    ...(meta.as_is ? [{ key: "as_is", label: "If over now", num: true,
      title: `Where they'd finish the standings if play stopped now and the event went final — not a forecast. ${asIsBasis(meta)}. ▲▼ = move from the current standings${meta.as_is.decides_cup ? ". Green = in the Cup field, red = out; MVP = MVP Bid, inv = winner's invite" : ""}`,
      get: (p) => p.as_is ? p.as_is.rank : 1e9, cell: (p) => asIsCell(p, meta), dir0: "asc" }] : []),
    { key: "p_champ", label: "Cup", title: `P(in the Powerball Cup field) by any route: automatic bid, ${pn.bid}, or a winner's invite for a DGPT Elite Series or Major win (100% once won)`, num: true, get: (p) => p.p_champ, cell: (p) => `<b class="${probClass(p.p_champ)}">${fmtPct(p.p_champ)}</b>`, dir0: "desc" },
    ...(hasCupWin ? [{ key: "p_cup_win", label: "Win Cup", title: `P(wins the Powerball Cup): four rounds played from each seed's starting strokes, in every season they qualify. Unlike Cup, a race: the field's odds sum to 100%`, num: true, get: (p) => p.p_cup_win ?? 0, cell: (p) => `<b class="${probClass(p.p_cup_win ?? 0)}">${fmtPct(p.p_cup_win ?? 0)}</b>`, dir0: "desc" }] : []),
    { key: "mean_pts", label: "Proj. pts", num: true, get: (p) => p.mean_pts, cell: (p) => `<span class="dim">${fmtPts(p.mean_pts)}</span>`, dir0: "desc" },
    ...distCols,
    { key: "p_cut", label: "Auto Bid", title: `P(top ${meta.cut} in the standings: automatic bid)`, num: true, get: (p) => p.p_cut, cell: (p) => `<span class="${probClass(p.p_cut)}">${fmtPct(p.p_cut)}</span>`, dir0: "desc" },
    ...(po ? [
      { key: "p_mvp_qual", label: pn.bid, title: `P(Cup spot from a top-${perf} ${pn.p2Ref.replace(/^the /, "")} finish, from outside the cut)`, num: true, get: (p) => p.p_mvp_qual ?? 0, cell: (p) => `<span class="${probClass(p.p_mvp_qual ?? 0)}">${fmtPct(p.p_mvp_qual ?? 0)}</span>`, dir0: "desc" },
      { key: "p_gmc", label: pn.p1, title: `P(in the ${pn.p1Name.replace(/^the /, "")} field: signed up, or reached ${pn.named ? "on points" : "by a later wave"} — top ${playoffCut("gmc")} on points, ${meta.gmc_fill || 120} if it doesn't fill)`, num: true, get: (p) => poVal(p, "gmc", "p_gmc", "p_field"), cell: (p) => fieldCell(poVal(p, "gmc", "p_gmc", "p_field"), p.reg_gmc ?? p.playoffs?.playoff1?.reg, pn.p1Name.replace(/^the /, "")), dir0: "desc" },
      { key: "p_mvp", label: pn.p2, title: `P(in the ${pn.p2Name.replace(/^the /, "")} field: signed up, or reached ${pn.named ? "on points" : "by a later wave"} — top ${playoffCut("mvp")} on points, plus the top ${meta.mvp_perf || 8} ${pn.p1Ref} finishers from outside that line)`, num: true, get: (p) => poVal(p, "mvp", "p_mvp", "p_field"), cell: (p) => fieldCell(poVal(p, "mvp", "p_mvp", "p_field"), p.reg_mvp ?? p.playoffs?.playoff2?.reg, pn.p2Name.replace(/^the /, "")), dir0: "desc" },
    ] : []),
    { key: "rating", label: "Rating", num: true, get: (p) => p.rating || 0, cell: (p) => `<span class="dim">${p.rating || ""}</span>`, dir0: "desc" },
    ...(adv && has.age ? [{ key: "age", label: "Age", num: true, get: (p) => p.age ? p.age.mid : null, cell: ageCell, dir0: "asc" }] : []),
    ...(adv && has.sponsor ? [{ key: "sponsor", label: "Sponsor", num: false, get: (p) => p.sponsor ? p.sponsor.name.toLowerCase() : null, cell: sponsorCell, dir0: "asc" }] : []),
    { key: "starts", label: "Starts", num: true, get: (p) => p.banked.length, cell: (p) => `<span class="dim">${p.banked.length}</span>`, dir0: "desc" },
    { key: "mean_rank", label: "Proj. rank", num: true, get: (p) => p.mean_rank, cell: (p) => `<span class="dim">${p.mean_rank.toFixed(1)}</span>`, dir0: "asc" },
    ...advCols,
  ];
}

// a column key that only the Advanced view has
const advOnly = (meta, has, key) => !forecastCols(meta, false, has).some((c) => c.key === key)
  && forecastCols(meta, true, has).some((c) => c.key === key);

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
  const pn = playoffNames(meta);
  // "all" was a third column mode, from before the table stopped hiding
  // columns for width; anything that still carries it reads as Standard
  if (state.colsMode === "all") state.colsMode = "auto";
  const has = hasFields(d);
  // The hash carries the sort but not the column set, so a reload or a link
  // sorted on a column only Advanced has opens Advanced
  if (advOnly(meta, has, state.sort.key)) state.colsMode = "adv";
  const adv = state.colsMode === "adv";
  const cols = forecastCols(meta, adv, has);
  const sort = state.sort;
  const col = cols.find((c) => c.key === sort.key) || cols[0];
  const pool = d.players.filter(
    (p) => p.points > 0 || p.p_field >= 0.0005 || p.p_champ >= 0.0005
      // preseason everyone is on 0 points: last season's table is the roster
      || (meta.preseason && p.prior)
      || p.pool                                    // could turn up (dgpt/pool.py): there to be looked up
      || (p.live && Object.keys(p.live).length)
      || (p.reg ? p.reg.length : p.att && p.att.some((a) => a >= 0.999))  // registered for a future event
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
    // nothing to sort on (an unknown age reads null) goes last either way
    if ((av == null) !== (bv == null)) return av == null ? 1 : -1;
    const cmp = av < bv ? -1 : av > bv ? 1 : 0;
    if (cmp) return sort.dir === "asc" ? cmp : -cmp;
    // A tie (most often a block of players certain of the Cup) breaks on the
    // forecast's own next-best measure, then projected points, so a column
    // never looks shuffled; standings rank is the last resort.
    const tie = ((a.p_cup_win ?? 0) - (b.p_cup_win ?? 0)) || (a.mean_pts - b.mean_pts);
    return (sort.dir === "asc" ? tie : -tie) || a.rank - b.rank;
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
      ? `All ${pool.length} players: on tour, or good enough to turn up. <button class="btn fc-more" id="fc-all" data-all="0">Contenders only (${nContend})</button>`
      : `${pool.length} players.`)
    : `${nContend} contenders: a 0.1% or better shot at the Cup, or in a live field${
        extra ? `, plus ${extra} you looked up` : ""}. <button class="btn fc-more" id="fc-all" data-all="1">Show all ${pool.length} players</button>`;

  const el = $("#view-forecast");
  el.innerHTML = `
    ${meta.preseason ? `<p class="fc-scope"><b>Preseason:</b> no ${meta.season || ""} points event has been played yet, so everyone is on 0 points and the order is the forecast's.</p>` : ""}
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
    <p class="dim" style="font-size:.75rem;margin-top:6px">Click a column to sort · click a row for events and the what-if · tap or hover a sparkline for exact odds · on a narrow screen the table swipes sideways and Player stays put.
    <b>Cup</b> = Auto Bid + ${pn.bid} + winner's invites, so it already counts the chance of winning a remaining event. 🥇 = won a points event this season (a Disc Golf Pro Tour (DGPT) Elite Series or Major win is a guaranteed Cup spot).
    ${pn.named ? `${cap(pn.p1Name)} and ${pn.p2Name}` : "GMC and the MVP Open"} are the two playoff events — every name the columns use is spelled out in the <button class="linkbtn" id="fc-names">column guide</button>.
    ${d.events && d.events.length ? `<br>${playoffNote(meta)}` : ""}</p>`;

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
    b.addEventListener("click", () => {
      state.colsMode = b.dataset.mode;
      // leaving Advanced drops a sort Standard has no column for, which would
      // otherwise reopen Advanced (above)
      if (state.colsMode !== "adv" && advOnly(meta, has, state.sort.key)) {
        state.sort = { ...DEFAULT_SORT };
        writeHash();
      }
      renderForecast(d);
    })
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
  const fill = () => {
    td.innerHTML = `<div class="detail-inner">${detailHtml(p, d)}</div>`;
    wireWhatif(detail, p, d);
  };
  detail.appendChild(td);
  tr.after(detail);
  if (p.att) { fill(); return; }
  // a player from the pool: their per-event numbers are in the detail half
  const say = (text) => { td.innerHTML = `<div class="detail-inner"><p class="dim">${text}</p></div>`; };
  say("Loading…");
  loadDetail(d).then(() => { if (detail.isConnected) fill(); },
    () => say("This row isn't saved on this device yet. It loads when you reconnect."));
}

/* inline what-if: toggling upcoming-event attendance re-runs the cutline
   replay and updates the scenario Auto Bid within this row only */
function wireWhatif(detail, p, d) {
  const cutEl = detail.querySelector("#wf-cut");
  const swingEl = detail.querySelector("#wf-swing");
  /* The replay plays every ticked event, where the forecast also has the player
     injured or staying home some of the time. So the toggles move the forecast's
     own number by what they change in the replay, and with nothing changed the
     row reads exactly what the table does. */
  let asForecast = null;
  const recompute = () => {
    if (!d.cutline) return;   // the replay's cutlines are still on their way
    const boxes = [...detail.querySelectorAll(".wf-box")];
    const set = new Set(boxes.filter((c) => c.checked).map((c) => +c.dataset.tid));
    asForecast ??= replay(d, p, new Set(boxes.filter((c) => c.defaultChecked).map((c) => +c.dataset.tid))).pCut;
    const untouched = boxes.every((c) => c.checked === c.defaultChecked);
    const pCut = untouched ? p.p_cut
      : Math.min(1, Math.max(0, p.p_cut + replay(d, p, set).pCut - asForecast));
    cutEl.textContent = fmtPct(pCut);
    cutEl.className = "stat " + probClass(pCut);
    const sw = pCut - p.p_cut;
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


const DOUBLES_NOTE = "No partner listed yet: projected with a field-average partner. Teams update from registration.";
const PLAYOFF_NOTE = "Not signed up yet, so this field is modelled from the qualification rules.";
const SIGNED_NOTE = "On the signup list: in this field whatever the standings do, unless a long absence keeps them out.";
const PLAYIN_NOTE = "Not directly qualified: reaches Worlds only through the one-round play-in.";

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
    // on the published list; bundles without `reg` said so with att = 1
    const listed = p.reg ? p.reg.includes(e.tid) : att >= 0.999;
    const attTxt = isLive ? "playing" : listed ? "yes" : att <= 0.001 ? "—" : Math.round(att * 100) + "%";
    let note = "";
    if (e.tid === meta.dbl_tid) {
      note += p.dbl && p.dbl.partner_name
        ? ` <span class="chip" ${tipAttrs(`Doubles team, projected at the average team rating (${p.dbl.team_rating})`)}>w/ ${p.dbl.partner_name}</span>`
        : ` <span class="note-flag" ${tipAttrs(`${DOUBLES_NOTE}`)}>⚑ ${p.dbl ? "partner TBD" : "teams TBD"}</span>`;
    }
    if (e.cls === "playoff") {
      // 2026 bundles name the playoffs by tid (gmc_tid / mvp_tid); a bundle
      // with meta.playoffs carries each one's tid, signups and field_set by role
      const role = Array.isArray(meta.playoffs) ? meta.playoffs.find((x) => x.tid === e.tid) : null;
      const isGmc = e.tid === meta.gmc_tid;
      const signed = role ? p.playoffs?.[role.role]?.reg || 0
        : isGmc ? p.reg_gmc : e.tid === meta.mvp_tid ? p.reg_mvp : 0;
      const done = role ? !!role.field_set : isGmc ? meta.gmc_field_set : meta.mvp_field_set;
      note += signed ? ` <span class="chip" ${tipAttrs(`${SIGNED_NOTE}`)}>signed up</span>`
        : done ? ""   // field is final and they are not in it: nothing to caveat
        : ` <span class="note-flag" ${tipAttrs(`${PLAYOFF_NOTE}`)}>⚑ not signed up</span>`;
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
      <td class="num ${listed || isLive ? "pos" : ""}">${attTxt}</td>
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
    [playoffNames(meta).bid, p.p_mvp_qual ?? 0],
    ...(p.roy ? [["Top rookie", p.roy.p]] : []),
  ].map(([lbl, v]) => `${lbl} <b>${fmtPctExact(v)}</b>`).join(" · ");

  return `${p.pool ? `<p class="exact-odds">Not on tour last season. Rated high enough to turn up, so the forecast gives them a small chance of each event: about ${fmtPts(p.exp_starts)} starts this season. Tick the ones they'd play to see what it would do for them.</p>` : ""}<p class="exact-odds">Unrounded: ${exact}
    <span class="dim" ${tipAttrs("The table rounds above 10% because the model can't resolve a tenth of a percent: its score spread is one pooled constant, and the cutline replay moves about half a point run to run. These are the simulation's own figures, to two decimals.")}>why these differ from the table</span></p>
  <div class="detail-grid">
    <div>
      <div class="band">Season so far — best ${meta.count_dgpt} DGPT/DGPT+, both playoffs, best ${meta.majors_counted} majors and all JomezPro bonus count; struck through = dropped</div>
      <table class="table-ledger detail-tbl"><thead><tr><th>Event</th><th class="num">Pts (place)</th><th class="num" ${tipAttrs(`Chance the caps drop this finish by season's end`)}>Drop odds</th></tr></thead>
        <tbody>${banked || '<tr><td colspan="3" class="dim">no results yet</td></tr>'}</tbody></table>
    </div>
    <div>
      <div class="band">What-if — tick the events they'll play; projected points if they do</div>
      <table class="table-ledger detail-tbl"><thead><tr>
        <th></th><th>Event</th><th class="num">Plays</th><th class="num" ${tipAttrs(`10th-percentile points: a bad week`)}>10th</th><th class="num">Med</th><th class="num">90th</th><th class="num" ${tipAttrs(`Chance of winning the event`)}>Win%</th>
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
