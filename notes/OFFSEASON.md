# Offseason checklist — 2026/27

Every open item from the four design notes, in one place. Compiled 2026-12-08
from `notes/HARDENING.md`, `notes/MODEL_IDEAS.md`, `notes/MOVERS_DESIGN.md`
and `notes/UX_IDEAS.md`. The notes stay the record of *why*; this file is the
list of *what's left*. Last updated 2026-12-19, after the 2027 rollover went live. Tick items here as they land, and mark them shipped in
the source note too.

**Owner tags**

| tag | meaning |
|---|---|
| `agent: pipeline` | pipeline hardening, snapshot correctness, CI hygiene, data capture |
| `agent: model-research` | grading 2026, round-SD and rating-drift research (prototypes behind off-by-default flags) |
| `agent: site-data` | bundle split, offline cache, URL state |
| `agent: site-table` | the main table: search, contenders default, phone layout, light mode, acronyms |
| `agent: site-features` | scorecard page, live-tab default + hole swings, movers driver tag |
| `needs you` | needs a decision, an input, or a secret from the owner |
| `unassigned` | open, but nobody has picked it up |

---

## Model

- [x] **Grade the 2026 season** — run `python -m dgpt.evaluate` over the frozen 2026 predictions (Brier, calibration) as the baseline every model change is judged against. (source: notes/MODEL_IDEAS.md §intro) — Owner: agent: model-research — **Done 2026-12:** graded in MODEL_IDEAS §0; every market beat the base rate.
- [x] **Rating-dependent round SD: fit** — fit linear slope (MPO) and two-tier step (FPO) for `ROUND_SD(rating)`, cross-validated across events; check WD rates by rating first (999 truncation confound). (source: notes/MODEL_IDEAS.md §1) — Owner: agent: model-research — **Done 2026-12:** linear beats step in both divisions; gate met (MODEL_IDEAS §1).
- [x] **Rating-dependent round SD: per-tier PIT** — add a per-tier PIT table to `calibrate.py` and compare flat vs rating-dependent SD out-of-sample. (source: notes/MODEL_IDEAS.md §1) — Owner: agent: model-research — **Done 2026-12:** flat SD 14.8% top-tier tails → 19.5–20.5% with sd(rating).
- [x] **Rating-dependent round SD: prototype** — swap the scalar for `sd(rating)` at `simulate.draw_event`'s two draw sites, behind an off-by-default flag. (source: notes/MODEL_IDEAS.md §1) — Owner: agent: model-research — **Done 2026-12:** `simulate.SD_BY_RATING`, off by default.
- [x] **Rating drift (OU) fit** — fit `Δrating = -k(rating-mu)Δt + sigma(rating)·sqrt(Δt)·eps` per division on the full ratings snapshot; check age/career-stage and ceiling-vs-shelf confounds; fit alongside §1, not blind to it. (source: notes/MODEL_IDEAS.md §2) — Owner: agent: model-research — **Done 2026-12:** MPO reverts (k .09–.16/yr), FPO spread only (MODEL_IDEAS §2).
- [x] **Rating drift prototype** — apply drift to future events behind a flag; re-run the 2027 tab with and without it (favourite off 43%? bigger contending pack?). (source: notes/MODEL_IDEAS.md §2) — Owner: agent: model-research — **Done 2026-12:** `season2027.RATING_DRIFT`, off by default; Buhr 47.8% → 34.5% on the 2027 tab.
- [ ] **Ship rating-dependent SD as default** — decide against the §1 worth-it gate (≥~0.4–0.5 strokes across range AND per-tier PIT improves). (source: notes/MODEL_IDEAS.md §1) — Owner: needs you
- [ ] **Ship rating drift as default** — decide against the §2 gate (widens 2027 tab without degrading 2026 calibration); if immaterial, say so on the tab instead. (source: notes/MODEL_IDEAS.md §2) — Owner: needs you
- [ ] **Course-type variance multiplier** — test whether round SD tracks wooded vs open courses (or weather) more than rating; a lever or a confound for §1. (source: notes/MODEL_IDEAS.md §1 spin-offs; see also UX_IDEAS.md §7 "Course fit") — Owner: unassigned
- [x] **USDGC qualification model** — replace rate-based attendance for the 2027 USDGC with its invitation rules: past champions, the 2026 top 10, then top non-exempt finishers at the listed qualifiers (4 per major, 2 per other event) and 5 Monday qualifiers. Throw Pink has the same shape for FPO. Unblocked 2026-12-19: rules in notes/SEASON_ROLLOVER.md §5a. — Owner: rollover — **Done 2026-12:** invitational USDGC and Throw Pink fields shipped with the 2027 rollover.
- [ ] **2027 doubles registration URL** — ask the owner once the PDGA creates the 2027 Doubles event (it always appears before the registration). (source: notes/SEASON_ROLLOVER.md §5b item 17) — Owner: needs you, later
- [ ] **Play-in seats from signup placeholders** — check signup lists weekly for placeholder entries naming a qualification spot, and feed them to the participation model as seats not yet assigned. (source: notes/SEASON_ROLLOVER.md §5b item 18) — Owner: rollover
- [ ] **Backfill 2027 PDGA ids** — 3 of 29 points events known (Cherry Blossom 109873, Blue Ridge 109368, Tulsa 109619; the rest aren't on the PDGA yet, 2026-12-19); re-search as the PDGA creates events. (source: notes/SEASON_ROLLOVER.md §5b item 16) — Owner: rollover
- [ ] **EuroTour Tour Card displacement** — resolve the ET card race jointly with 2028 Full Tour Card qualification. Parked: high coupling for a one-or-two-spot payoff. (source: notes/MODEL_IDEAS.md §Backlog) — Owner: needs you

## Pipeline & hardening

- [x] **Per-event structural points check** — recompute each banked event's points from its cached final sheet and diff against the standings delta right after banking; run validate's cross-check per event as well as weekly (downgrades StatMando regex-parse failures to "lost redundancy"). (source: notes/HARDENING.md §7, §9) — Owner: agent: pipeline — **Done 2026-12:** `dgpt/banked.py`, every refresh and in validate.
- [x] **`--resnapshot`** — `python -m dgpt.refresh --resnapshot` replaces the current day's snapshot block instead of skipping. (source: notes/HARDENING.md §8) — Owner: agent: pipeline — **Done 2026-12:** plus a dispatch input on *Refresh forecast*.
- [x] **Invariant-gated snapshot recording** — skip (and say so) when item-3 ingest checks fail, rather than freezing a known-bad day. (source: notes/HARDENING.md §8) — Owner: agent: pipeline — **Done 2026-12:** snapshots carry a `checks` column.
- [x] **Flag broken-window snapshots in `evaluate`** — let grading discount snapshots taken while the pipeline was known broken (e.g. the 2026-07-24..26 contaminated-roster days). (source: notes/HARDENING.md §8, incident 8) — Owner: agent: pipeline — **Done 2026-12:** `predictions/flagged_snapshots.csv` + `--exclude-flagged`.
- [x] **Pin `requirements.txt`** — currently bare `numpy`. (source: notes/HARDENING.md §9) — Owner: agent: pipeline — **Done 2026-12:** numpy==2.5.3.
- [x] **Pin action SHAs** — replace action major tags with commit SHAs. (source: notes/HARDENING.md §9) — Owner: agent: pipeline — **Done 2026-12:** all `uses:` pinned, verified against the action repos.
- [x] **Weekly results-cache key** — stop saving `pdga-cache-2026-${{ github.run_id }}` every run (`refresh.yml`, `live-refresh.yml`); use a stable weekly key. (source: notes/HARDENING.md §9) — Owner: agent: pipeline — **Done 2026-12:** one entry per ISO week, replaced in place; keyed by season.
- [x] **Clock-shifted test job** — scheduled run of the suite at +7d/+30d/+120d to catch wall-clock time bombs. (source: notes/HARDENING.md §9) — Owner: agent: pipeline — **Done 2026-12:** `.github/workflows/clock-shift.yml`.
- [x] **Gate MVP last phase on GMC `completed`** — `REG_PHASES["mvp"]` "GMC performance qualifiers" opens on a date (`2026-09-21`), not on GMC being played. (source: notes/HARDENING.md §9) — Owner: agent: pipeline — **Done 2026-12:** 2026 rule; 2027 playoffs are found by role.
- [x] **Dated ratings archive** — keep a dated history of ratings during refresh (`data/current_ratings.json` holds only the latest) so the drift fit has more than ~2 updates. (source: notes/MODEL_IDEAS.md §2 confounds) — Owner: agent: pipeline — **Done 2026-12:** `data/ratings_archive.csv`.
- [x] **Per-round WD-rate summary** — capture a per-round data-quality / WD-rate summary during refresh for the variance fit. (source: notes/MODEL_IDEAS.md §1 spin-offs; HARDENING.md §2) — Owner: agent: pipeline — **Done 2026-12:** `data/round_quality.csv`.
- [ ] **Promote invariant violations to hold + banner** — hard violations hold that event's live projection and show a banner instead of publishing suspect odds. (source: notes/HARDENING.md §3) — Owner: needs you
- [ ] **Last-write-wins daily snapshots** — let a day converge on its final state; sequence after item 6 (done). (source: notes/HARDENING.md §8) — Owner: needs you
- [ ] **Live loop dispatches its own successor** — needs a PAT; today a missing successor is a loud stall, not a recovery. (source: notes/HARDENING.md incident 11) — Owner: needs you
- [ ] **Watch `data/current_ratings.json` size** — 200 KB on one line, rewritten on any rating change; left alone deliberately, revisit if it gets chattier (interacts with the dated archive above). (source: notes/HARDENING.md §6 "Remaining") — Owner: unassigned

## Movers panel

- [x] **"Driver" tag per mover row** — one-word precedence tag (result → ratings → registration → field drift), labelled as inference; read-side only. (source: notes/MOVERS_DESIGN.md §9b) — Owner: agent: site-features — **Done 2026-12:** "Likely driver" column + RSS.
- [ ] **Full "why" decomposition** — replay sim inputs one change at a time (ratings, results, field) per mover; decide if 3 extra sim passes per division is worth it. (source: notes/MOVERS_DESIGN.md §9b) — Owner: needs you
- [ ] **Cup strokes-in-hand story** — "X starts the Cup N strokes ahead of Y"; head-start median/p10–p90 column, a header stakes line, and "this week was worth +1 stroke" in movers. The seed→strokes table already exists as `config.CUP_START_STROKES` (2026 ladder, MPO −7..E / FPO −6..E) and the bundle already exports a per-player starting-strokes distribution (`export.py` `strokes`, `meta.start_strokes`); nothing is in `data/pointslogic/` (only `base_curves_2025.csv`). So the blocker is gone; what remains is confirming the 2027 ladder and deciding placement. (source: notes/MOVERS_DESIGN.md §9c) — Owner: needs you
- [ ] **Round-to-round (intra-day) movers** — needs a new append-only intra-event capture during live refresh. (source: notes/MOVERS_DESIGN.md §8 D2) — Owner: needs you
- [ ] **Per-player odds timeseries + sparklines on expanded rows** — optional stage 5: a downsampled `history.json` so any row can show its odds arc. (source: notes/MOVERS_DESIGN.md §4, §7 stage 5) — Owner: unassigned

## Website

- [x] **Search + contenders default** — jump-to-player search; default to contenders (`p_champ ≥ 0.1%` or in a live field) with "show all" beneath. (source: notes/UX_IDEAS.md rec 2, §6) — Owner: agent: site-table — **Done 2026-12.**
- [x] **Sticky Player column on phones** — horizontal scroll on data columns instead of tier-hiding, so sparklines survive on mobile. (source: notes/UX_IDEAS.md rec 3, §6) — Owner: agent: site-table — **Done 2026-12.**
- [x] **Light mode** — honour `prefers-color-scheme`, add a toggle, persist it; `.ledger-light` already exists in `tokens.css`. (source: notes/UX_IDEAS.md rec 10) — Owner: agent: site-table — **Done 2026-12.**
- [x] **Inline first-use acronym expansion** — across the site and "how it works", beyond the column guide. (source: notes/UX_IDEAS.md Q5) — Owner: agent: site-table — **Done 2026-12.**
- [x] **Split the bundle** — light first-paint payload; cutline array and per-player distributions fetched on demand. (source: notes/UX_IDEAS.md rec 4) — Owner: agent: site-data — **Done 2026-12:** 368 KB first paint in season (was 959 KB).
- [x] **Service-worker stale-while-revalidate** — render last good bundle instantly with a "showing 08:41, reconnecting" state. (source: notes/UX_IDEAS.md rec 5) — Owner: agent: site-data — **Done 2026-12.**
- [x] **App state in the URL** — view, division, sort addressable and shareable. (source: notes/UX_IDEAS.md rec 6) — Owner: agent: site-data — **Done 2026-12:** season included (`#2026/fpo/race`).
- [x] **Public scorecard page** — reliability curve, running Brier vs naive baseline, "when we said 40%…". (source: notes/UX_IDEAS.md rec 7) — Owner: agent: site-features — **Done 2026-12:** Scorecard tab.
- [x] **Live tab default + biggest hole swings** — event-odds tab is default during play; biggest single-hole win-probability swings per event and a season leaderboard. (source: notes/UX_IDEAS.md rec 9) — Owner: agent: site-features — **Done 2026-12.**
- [ ] **Per-player social cards** — generated card (name, rank, Cup odds, sparkline) per permalink; needs a build step. (source: notes/UX_IDEAS.md rec 6, §2) — Owner: needs you
- [ ] **Leverage in the player row** — "Idlewild is worth ±19 pts of auto-bid odds to you"; depends on Q4. (source: notes/UX_IDEAS.md rec 8, §5) — Owner: needs you
- [ ] **Q3: is FPO first-class?** — incl. whether the default division follows whichever has an event live. (source: notes/UX_IDEAS.md Q3, §4) — Owner: needs you
- [ ] **Q4: on a phone, fan or pro?** — holds up rec 2's defaults and rec 8. (source: notes/UX_IDEAS.md Q4) — Owner: needs you
- [ ] **Uncertainty disclosure as house style** — say on the page that round SD is a provisional single constant and the rating→strokes map is linear; carry the "about a point of Monte Carlo noise" note beyond the leverage panel. (source: notes/UX_IDEAS.md §3) — Owner: unassigned
- [ ] **"Cheapest path to 90%"** — inverse what-if: the minimum set of finishes that reaches a target probability. (source: notes/UX_IDEAS.md §5) — Owner: unassigned
- [ ] **Push notifications** — real push on big odds moves; the RSS feed shipped as the cheap intermediate. (source: notes/UX_IDEAS.md §4) — Owner: unassigned

- [x] **Flags on Windows** — Windows ships no flag-emoji glyphs, so every flag in the Nat. column renders as two letters ("US"). Fix: vendor a flags-only webfont (the Twemoji "Country Flag Emojis" polyfill font, woff2, `unicode-range` limited to the regional-indicator block so nothing else changes) or inline SVG flags; either must work offline through the service worker and in both themes. (source: owner, 2026-12-19) — Owner: unassigned — **Done 2026-12-20:** vendored Twemoji flags font (`docs/fonts/`), flag code points only, credited in the footer.
- [x] **Nationality missing for a third of players** — 465 of 689 MPO and 154 of 209 FPO players carry a country; `data/player_countries.csv` is a static 626-row table, so the deep field and anyone new are blank (Cup contenders are mostly covered: 145 of the top 150). Fix: backfill from the PDGA player record (the authenticated API in CI has it) and add new players as they appear, never fatal. (source: owner, 2026-12-19) — Owner: unassigned — **Done 2026-12-20:** `dgpt/countries.py` backfills from the PDGA player search each refresh (fills on the first CI run with credentials).
- [x] **Cup sort reads as scrambled** — near-certain players tie, and the display rounds 99.8% up to "100%" while 99.99% shows ">99.9%", so a ">99.9%" row can sit above a "100%" one; in preseason the "#" beside them is last season's rank, which makes it look worse. Fix: never print "100%" for a value under 1 (">99%"), and break Cup ties by Win Cup then projected points. (source: owner, 2026-12-19) — Owner: unassigned — **Done 2026-12-20:** nothing under 1 prints "100%" (">99%"), and ties break on Win Cup then projected points.
- [x] **Explain the leftmost columns** — "#", "Nat.", the tour-card dot and the 🥇 have no entry in the column guide; "#" means standings rank, which in preseason is last season's final rank. Add them to the guide and the header tips. (source: owner, 2026-12-19) — Owner: unassigned — **Done 2026-12-20:** #, Nat. and Player headers carry tips; "#" says it is last season's rank in preseason.

- [x] **Planner map with pins** — both planners need a real map: event pins (sanctioned solid, likely repeats in the dashed-yellow `.tp-likely` style), the home, and the chosen trip drawn as a numbered route; tap a pin for the event (PDGA link) and, in the Tour planner, a town to make it home. It has to keep the site's rules: no build step or dependency, works offline through the service worker, both themes, touch first (no title-only tips), no sideways scroll on a phone. Two ways: (a) a self-drawn SVG over vendored, simplified US + Canada state/province outlines (Natural Earth, public domain), with no tiles and no third party, styled by tokens, but no street-level zoom; (b) vendored Leaflet over OpenStreetMap raster tiles: zoomable, but tiles are a third-party request on every pan, the OSM tile policy limits use and needs attribution, and dark mode needs its own tiles or a filter. Lean (a) first and add tiles only if zoom turns out to matter. (source: owner, 2026-12-27) — Owner: agent — **Done 2026-12-27, option (a):** `docs/js/planmap.js` over `docs/geo/outline.json` (Natural Earth 1:50m, built by `dgpt/geodata.py`), trip / region / all views, numbered route, ringed home bases, "Set home on map".
- [x] **Home finder: any address, not a list of towns** — today the Tour planner's home is a pick from the 173 routed venue towns and the Am planner's a type-ahead over its ~2,500 event towns (plus "Use my location"). Needed: type a ZIP / postal code, a town or an address and get a home. Two ways: (1) an offline gazetteer shipped as its own lazily fetched file: US Census ZCTA + place centroids (public domain) and Canadian postal-code / place centroids, so the lookup is instant and the reader's address never leaves the browser; (2) a live geocoder (Nominatim, Photon): street-level, but it sends what the reader types to a third party, and Nominatim's usage policy forbids type-ahead and caps requests at one a second. Lean (1): street precision is noise next to hours-long drives. A Tour planner home that isn't a routed town has no OSRM row, so its home legs are estimated: snap to the nearest routed town and add the straight-line remainder, marked "~" like the `est` venues. The "best home bases" ranking stays over routed towns, and a custom home shows its own trips beside them. (source: owner, 2026-12-27) — Owner: agent — **Done 2026-12-27, option (1):** `docs/js/homefind.js` + `geo.js` over `docs/geo/towns.json` (22,047 GeoNames towns) and `zips.json` (33,642 Census ZIPs); addresses are read for their ZIP or "Town, ST". Gap: no Canadian postal codes (no openly licensed source was reachable), so Canadians type a town.

## Blue-sky (unprioritised)

- [ ] **Seed ladder tee-off graphic** — players on rungs −7..E, sliding as the season moves. (source: notes/UX_IDEAS.md §7) — Owner: needs you
- [ ] **Read it to me** — spoken top-10 mode. (source: notes/UX_IDEAS.md §7) — Owner: needs you
- [ ] **Pick'em against the model** — readers lock a Cup field, graded by Brier. (source: notes/UX_IDEAS.md §7) — Owner: needs you
- [ ] **Rivalry pages** — `#mpo-A-vs-B`, overlaid distributions, head-to-head; also covers side-by-side compare. (source: notes/UX_IDEAS.md §7, §2) — Owner: needs you
- [ ] **Time machine** — date slider over prediction history. (source: notes/UX_IDEAS.md §7) — Owner: needs you
- [ ] **Public API** — document `data/*.json` with a stable schema. (source: notes/UX_IDEAS.md §7) — Owner: needs you
- [ ] **Course fit** — per-course variance multiplier as a story. (source: notes/UX_IDEAS.md §7) — Owner: needs you
- [ ] **Broadcast overlay mode** — single giant win-probability chart URL for streams. (source: notes/UX_IDEAS.md §7) — Owner: needs you
- [ ] **"Why did this move?" per player** — one generated sentence in every expanded row. (source: notes/UX_IDEAS.md §7) — Owner: needs you

## Also done this offseason (not on the original list)

- [x] **Live forecast rolled to 2027** — season specs (`data/seasons/<year>.json`), events found by role, Ivy Hill / KC Wide Open playoffs, USDGC as an MPO major, per-season history; merged in #89 and live since 2026-12-19 (notes/SEASON_ROLLOVER.md).
- [x] **2026 archived, season dropdown** — `docs/archive/2026/`, `#2026/...` links.
- [x] **Season-specific audit** — notes/SEASON_ROLLOVER.md, with the owner's answers to the 2027 rule questions (§5a/§5b).
- [x] **2027 Tour Card dots** — green / yellow / red per player; StatMando's official qualified lists outrank the derived routes and refresh every run.
- [x] **PDGA API audit** — notes/PDGA_API_REVIEW.md; safe refactors landed, fetch changes deferred.
- [x] **Site copy review** — how-it-works ~31% shorter, one name per concept.
- [x] **2027 schedule from dgpt.com** — Cherry Blossom, Krokhol, Maple Hill renames; Latvian Open added; DGPT+ and playoffs default to 4 rounds.
- [x] **Preseason fixes** — leverage grid crash on JomezPro events, preseason contender pool, no dead links for placeholder events.

---

<details>
<summary>Already shipped (for reference)</summary>

- HARDENING §1 regression corpus + test suite (2026-07)
- HARDENING §2 flight recorder (2026-07)
- HARDENING §3 invariant checks, flag-only (2026-07)
- HARDENING §4 live loop fails loudly + staleness watchdog (2026-07)
- HARDENING §5 CI gate on PRs (2026-07)
- HARDENING §6 data commits moved to the `site` branch (2026-08)
- HARDENING §9 wall-clock MVP roster test pinned (2026-09-21)
- HARDENING incident 9 `FinalRound` finals-id fix; incident 10 grace window + banking veto; incident 11 own concurrency groups + successor check
- MODEL_IDEAS real playoff rosters + `signed` registration tracking (2026-08)
- MOVERS D1 (season tab plots rank), D3 floors, stages 1–4 (day/week/month tabs + sparklines), §9a projected seed
- UX rec 1 touch-accessible tooltips + column guide (2026-09-04)
- UX keyboard row expansion; movers RSS feed (`dgpt/feed.py`)
- UX Q1 frozen-cutline weighting fix; Q2 mid-range rounding

</details>
