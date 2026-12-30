# Offseason checklist — 2026/27

Every open item from the four design notes, in one place. Compiled 2026-12-08
from `notes/HARDENING.md`, `notes/MODEL_IDEAS.md`, `notes/MOVERS_DESIGN.md`
and `notes/UX_IDEAS.md`. The notes stay the record of *why*; this file is the
list of *what's left*. Last updated 2026-12-27: adds the lineage backlog (`notes/LINEAGE.md`). Tick items here as they land, and mark them shipped in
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
- [x] **Ship rating-dependent SD as default** — decide against the §1 worth-it gate (≥~0.4–0.5 strokes across range AND per-tier PIT improves). (source: notes/MODEL_IDEAS.md §1) — Owner: needs you — **Lab, 2026-12-27:** out of sample it beats the refitted baseline in both divisions (+0.0057 MPO, +0.0072 FPO log score per player-event, 13 and 12 of 21 events), intervals still include zero on one season (MODEL_IDEAS §3). **Lab, on at-event ratings (2026-12-27):** +0.0117 MPO / +0.0146 FPO log score, beating a refitted baseline in 33 and 35 of 45 events: the steadiest finding the lab has. **Shipped 2026-12-27**, on the lab's evidence (MODEL_IDEAS §3, item 1).
- [x] **Archive 2025 for the lab** — live scoring still serves finished events; a 2025 schedule file of tournament ids (REST listing, needs credentials) is all `python -m dgpt.archive` needs. Doubles every sample the lab grades. (source: notes/MODEL_IDEAS.md §3) — Owner: agent — **Done 2026-12-27:** `python -m dgpt.archive --season 2025 --discover`, from PDGA's public search: 48 event-divisions, 13,150 player-rounds.
- [x] **Archive 2022-2024** — live scoring still serves them. (source: notes/MODEL_IDEAS.md §3) — Owner: agent — **Done 2026-12-28:** 132 event-divisions, 37,241 player-rounds, at-event ratings for every singles event.
- [x] **Refit on five seasons** — score model, small signals, season-long share and absences refitted on 2022-2026 and graded on the season left out; players who do not come back added; `LIVE_SINCE` dropped. First-timers in fields were tried and moved nothing. (source: notes/MODEL_IDEAS.md §8) — Owner: agent — **Done 2026-12-28.**
- [ ] **Rerun the other lab reports on five seasons** — `python -m dgpt.lab.horizon`, `.holeaudit` and `.throwtest` still describe 2025-2026. Nothing live rests on them. (source: notes/MODEL_IDEAS.md §8) — Owner: agent, later
- [x] **Hole-level candidates in the lab** — hole difficulty and players by hole type, from the archive's per-hole par, length and score. (source: notes/MODEL_IDEAS.md §3) — Owner: agent — **Done 2026-12-27:** hole slope, hole-type records and each player's record against their rating (the biggest gain); hole attributes pluggable via `data/hole_attributes.csv` (MODEL_IDEAS §3).
- [ ] **Fill in hole attributes** — elevation change, direction, woodedness, OB / water for the courses the tour returns to, in `data/hole_attributes.csv` (one fact per row, course-wide or per layout); the lab's hole candidates pick them up on the next run. **Audited 2026-12-28 before collecting at scale:** two seasons can only use an attribute whose skill SD is about 0.6 strokes a round; `wooded`, tagged hole by hole on 15 courses, measures about 0.6 in FPO and 0.3 in MPO and improves neither forecast (notes/LAB_HOLES.md). **2026-12-28, later:** OB squeeze, OB at the green, bend and carry were rated too, and OB / water / mando / island / hazard read for 173 of 182 layouts by the new scraper (`python -m dgpt.media`): no attribute improves a forecast. Recommendation: stop collecting for the forecast; rerun the audit when a third season is in. (source: notes/MODEL_IDEAS.md §3) — Owner: needs you
- [x] **Record against rating, into simulate** — the lab's biggest gain in both divisions (MPO +0.0240, FPO +0.0157 log score, on look-ahead ratings; see the correction below); needs the archive read at refresh time, behind a flag. (source: notes/MODEL_IDEAS.md §3) — Owner: agent — **Done 2026-12-27, switched off:** `simulate.RATING_RECORD` (`dgpt/record.py`); off, every number is unchanged and nothing reads the archive.
- [x] **At-event ratings in the archive** — both seasons were backfilled from live scoring, which shows today's rating, so every lab grade before 2026-12-27 used look-ahead ratings. `archive.rate` now reads each event's PDGA results page (the rating the event was rated with) into `data/archive/<season>/event_ratings.csv`, by hand for 2025-2026 and a few events per refresh from now on; the lab uses it. The pooled record's MPO gain fell from +0.0240 to +0.0035. (source: notes/MODEL_IDEAS.md §3) — Owner: agent — **Done 2026-12-27.**
- [x] **Tour premium and rating lag, apart** — `dgpt/lab/lag.py`: the premium (strokes beyond a rating that caught up) shows nothing in either division; the lag (strokes beyond the rating then, by age of event: under 60 days, 60–180, 180–365, over a year) is real in FPO (+0.0211) and fades with age; the rating's 3/6/12-month move adds nothing. (source: notes/MODEL_IDEAS.md §3) — Owner: agent — **Done 2026-12-27.**
- [x] **Widen the score spread to 4.5** — `simulate.ROUND_SD` 4.2 to 4.5, refitted on the ratings players held at each event (x1.079 MPO / x1.068 FPO). Gains are clearest months ahead; at the next event it mainly fixes calibration (81% in the central 80%, from 78%). (source: notes/MODEL_IDEAS.md §2) — Owner: agent — **Done 2026-12-28.**
- [x] **Refit the rating slopes on at-event ratings** — tested over the live model and dropped: +0.0007 MPO and +0.0032 FPO, neither clear of zero, and no help picking winners. Stays 6.0 / 7.3. (source: notes/MODEL_IDEAS.md §3) — Owner: agent — **Closed 2026-12-28.**
- [x] **Retire the December rating-drift fit** — over the 4.5 spread it adds nothing clear at 3, 6 or 9-12 months. `dgpt/ratingdrift.py` and its switch are removed; the lab still grades the fit. (source: notes/MODEL_IDEAS.md §2) — Owner: owner's call — **Done 2026-12-28.**
- [ ] **FPO PDGA-number drift for events months ahead** — newer FPO members out-play their rating as months pass (+5.5 points [+2.4, +8.3] per 50,000 numbers over six months). As a forecast gain it is clear only 9-12 months out (+0.058 [+0.032, +0.081] on top of a refitted spread), not at 3 or 6, and it does not help pick winners. Treat Simon Lizotte's early number as a one-off exception. Age adds nothing at any horizon; the December fit's pull to the mean adds nothing. (source: notes/MODEL_IDEAS.md §2) — Owner: needs you
- [x] **Decide whether to switch on the rating-lag switch** — set `simulate.RATING_RECORD = record.WEIGHT`. It carries the rating's lag only (strokes beyond the at-event rating in events under 60 and 60–180 days old, weights MPO 0.26/0.04, FPO 0.46/0.19); the tour premium is computed but weighted 0, since the lab found none. On the 2027 preseason table it barely moves anything (model ratings sd 0.3 points MPO, 1.7 FPO; Eveliina Salonen No. 1 0.117→0.145) because no tour event ended in the last 60 days. If it goes on, say so in README's model description; `python -m dgpt.record` lists every player's components. (source: notes/MODEL_IDEAS.md §3) — Owner: needs you **Switched on 2026-12-27**, with spread by rating; README, how-it-works and the movers panel (`model change` driver, `predictions/model_changes.csv`) say so.
- [x] **One score model for simulate / project / sideodds** — `dgpt/scoremodel.py`: the formula in one place, `LIVE` picks the model, `MODELS` is what the lab grades. Every simulation in the suite and a full refresh came out identical. (source: notes/MODEL_IDEAS.md §3) — Owner: agent — **Done 2026-12-28.**
- [x] **Season-long errors and long absences** — the season forecast was overconfident: a player who moves on from today's rating misses it all year, and injured players miss months, neither of which one-event grades can see. `ScoreModel.season_share` and `dgpt/availability.py`, graded by `dgpt/lab/season.py`. Forecasting 2026 from the end of 2025, 80% ranges cover 75% / 69% (were 53% / 42%). (source: notes/MODEL_IDEAS.md §7) — Owner: agent — **Done 2026-12-28.**
- [ ] **Regrade the season-long share and absences on 2027** — fitted on 2022-2026, and the seasons disagree on attendance; rerun `python -m dgpt.lab.season` mid-season and after. (source: notes/MODEL_IDEAS.md §7) — Owner: agent, later
- [x] **Ship rating drift as default** — decided against; see the item above. — **Closed 2026-12-28.**
- [ ] **Freeze the model before the 2027 season** — no change to `scoremodel.LIVE`, `dgpt/availability.py` or how fields are drawn once the first points event, the Cherry Blossom Open, starts on 2027-02-26, so that 2027 is a clean test of one model. Fixes for bugs and new facts (points rules, fields, courses) are not model changes. — Owner: **decided 2026-12-30**; every switch has to be on or off by then
- [x] **Decide the skewed draw** — `ScoreModel.skew`. Better score forecasts and winner odds in the lab, before an event and during it (notes/LAB_LIVETAILS.md), and it now covers both, so nothing jumps at the first tee. (source: notes/MODEL_IDEAS.md §15, §13) — **Done 2026-12-30:** switched on (owner's call).
- [x] **Decide the narrower live spread** — MPO only: `ScoreModel.live_spread`, less luck in the holes left of a live event. Live winner odds improve 2.0% on its own and 2.7% with the skewed draw; it changes nothing before an event starts. (source: notes/MODEL_IDEAS.md §13, notes/LAB_LIVESPREAD.md) — **Done 2026-12-30:** switched on (owner's call).
- [x] **Decide on trimming the model** — which parts add nothing beside the rest. (source: notes/MODEL_IDEAS.md §16, notes/LAB_FACTORS.md) — Owner: needs you — **Done 2026-12-30:** one set of parts for both divisions, and a part goes only when it adds nothing in either: the long game against putting and the par-4 record are out (§17).
- [ ] **Retest every part on 2027** — once the season is archived, `python -m dgpt.archive --check --season 2027`, then `python -m dgpt.lab.factors --report notes/LAB_FACTORS.md`; its "What to keep" covers the retired parts too. (source: notes/MODEL_IDEAS.md §17) — Owner: unassigned, after the 2027 season
- [x] **How far players live, in who plays** — tour regulars play more events near home and fewer far away, and the forecast does not know it. — **Done 2026-12-30:** measured and left out. It guesses each event's field a little better, but final points and the Cup cut are no closer, and 2027 Cup odds move by half a point. Regrade after 2027 with `python -m dgpt.lab.home collect`, then `python -m dgpt.lab.home`. (source: notes/MODEL_IDEAS.md §18, notes/LAB_HOME.md)
- [ ] **Course-type variance multiplier** — test whether round SD tracks wooded vs open courses (or weather) more than rating; a lever or a confound for §1. (source: notes/MODEL_IDEAS.md §1 spin-offs; see also UX_IDEAS.md §7 "Course fit") — Owner: unassigned
- [x] **USDGC qualification model** — replace rate-based attendance for the 2027 USDGC with its invitation rules: past champions, the 2026 top 10, then top non-exempt finishers at the listed qualifiers (4 per major, 2 per other event) and 5 Monday qualifiers. Throw Pink has the same shape for FPO. Unblocked 2026-12-19: rules in notes/SEASON_ROLLOVER.md §5a. — Owner: rollover — **Done 2026-12:** invitational USDGC and Throw Pink fields shipped with the 2027 rollover.
- [ ] **2027 doubles registration URL** — ask the owner once the PDGA creates the 2027 Doubles event (it always appears before the registration). (source: notes/SEASON_ROLLOVER.md §5b item 17) — Owner: needs you, later
- [ ] **Play-in seats from signup placeholders** — check signup lists weekly for placeholder entries naming a qualification spot, and feed them to the participation model as seats not yet assigned. (source: notes/SEASON_ROLLOVER.md §5b item 18) — Owner: rollover
- [ ] **Backfill 2027 PDGA ids** — 3 of 29 points events known (Cherry Blossom 109873, Blue Ridge 109368, Tulsa 109619; the rest aren't on the PDGA yet, 2026-12-19); re-search as the PDGA creates events. (source: notes/SEASON_ROLLOVER.md §5b item 16) — Owner: rollover
- [x] **Confirm five age-list names** — Rainers Bolodis, Kona Montgomery, Anniken Steen, Ben Callaway (spelled differently in the archive) and KJ Nybo (retired, PDGA 28903) had no exact match; Joshua Anthon and Linus Carlsson matched outside the archived Worlds field. — Owner: needs you — **Done 2026-12-27:** all seven confirmed by the owner and noted in `note`; all 116 rows carry a PDGA number.
- [x] **EuroTour Tour Card displacement** — done 2026-12-30: the EuroTour is played on the DGPT projection's own seasons and Full Tour Cards earned there pass down (notes/MODEL_IDEAS.md §10)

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
- [x] **Live loop dispatches its own successor** — no PAT needed after all. (source: notes/HARDENING.md incidents 11 and 12) — Owner: agent: pipeline — **Done 2026-12:** `.github/dispatch-successor.sh`; also restarts the loop after a crash or an invariant alert.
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
- [x] **Every event on Event odds** — a dropdown of the season's events; a finished one keeps its race. Drawn from the permanent log. (source: owner, 2026-12-29) — Owner: agent — **Done 2026-12-29:** `dgpt/pastodds.py`; 2026 from Worlds on, when recording began.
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

- [ ] **Divisions in the Am planner** — women's-only events are spotted by name (`dgpt/womens.py`). The PDGA gives an event's divisions only once it has been played: checked 2026-12-29 on two 2027 events, whose pages list none, and on one of them the live API's `Divisions` is empty. So real filtering means last year's edition: `live_results_fetch_event` for past events, matched to this year's by `repeats.py`. That is one request per event, thousands in all, so a slow one-off collection kept in `data/`, not part of the daily run. New events stay unknown. — Owner: unassigned
- [x] **Planner map with pins** — both planners need a real map: event pins (sanctioned solid, likely repeats in the dashed-yellow `.tp-likely` style), the home, and the chosen trip drawn as a numbered route; tap a pin for the event (PDGA link) and, in the Tour planner, a town to make it home. It has to keep the site's rules: no build step or dependency, works offline through the service worker, both themes, touch first (no title-only tips), no sideways scroll on a phone. Two ways: (a) a self-drawn SVG over vendored, simplified US + Canada state/province outlines (Natural Earth, public domain), with no tiles and no third party, styled by tokens, but no street-level zoom; (b) vendored Leaflet over OpenStreetMap raster tiles: zoomable, but tiles are a third-party request on every pan, the OSM tile policy limits use and needs attribution, and dark mode needs its own tiles or a filter. Lean (a) first and add tiles only if zoom turns out to matter. (source: owner, 2026-12-27) — Owner: agent — **Done 2026-12-27, option (a):** `docs/js/planmap.js` over `docs/geo/outline.json` (Natural Earth 1:50m, built by `dgpt/geodata.py`), trip / region / all views, numbered route, ringed home bases, "Set home on map".
- [x] **Home finder: any address, not a list of towns** — today the Tour planner's home is a pick from the 173 routed venue towns and the Am planner's a type-ahead over its ~2,500 event towns (plus "Use my location"). Needed: type a ZIP / postal code, a town or an address and get a home. Two ways: (1) an offline gazetteer shipped as its own lazily fetched file: US Census ZCTA + place centroids (public domain) and Canadian postal-code / place centroids, so the lookup is instant and the reader's address never leaves the browser; (2) a live geocoder (Nominatim, Photon): street-level, but it sends what the reader types to a third party, and Nominatim's usage policy forbids type-ahead and caps requests at one a second. Lean (1): street precision is noise next to hours-long drives. A Tour planner home that isn't a routed town has no OSRM row, so its home legs are estimated: snap to the nearest routed town and add the straight-line remainder, marked "~" like the `est` venues. The "best home bases" ranking stays over routed towns, and a custom home shows its own trips beside them. (source: owner, 2026-12-27) — Owner: agent — **Done 2026-12-27, option (1):** `docs/js/homefind.js` + `geo.js` over `docs/geo/towns.json` (22,047 GeoNames towns) and `zips.json` (33,642 Census ZIPs); addresses are read for their ZIP or "Town, ST". Gap: no Canadian postal codes (no openly licensed source was reachable), so Canadians type a town.

## Lineage & streamlining

- [x] **Scorecard playoff markets grade the points cut** *(fix first: changes what the site shows)* — the history's `p_gmc`/`p_mvp` are P(inside the cut) while the bundle's are P(in the field); the Scorecard tab calls them "field". (source: notes/LINEAGE.md §1) — Owner: agent — **Done 2026-12-27:** relabelled "points cut"; grading the field itself needs a new history column (open).
- [x] **Carry the published bundle across in the daily refresh** *(fix first: changes what the site shows)* — `refresh.yml` publishes without restoring `docs/data` from `site`, so a failed projection, scorecard or swings stage deletes that file from the site. (source: notes/LINEAGE.md §2) — Owner: agent — **Done 2026-12-27.**
- [x] **Scorecard ignores flagged days** *(fix first: changes what the site shows)* — `scorecard.grade` should apply evaluate's `--exclude-flagged` logic (2026-07-24..26). (source: notes/LINEAGE.md §3) — Owner: agent — **Done 2026-12-27:** left out and listed on the tab; archived 2026 card regenerated.
- [ ] **Join players on PDGA numbers, not names** — tour-card list, StatMando card lists, validate, invitational fallback. (source: notes/LINEAGE.md §4) — Owner: unassigned
- [ ] **One rating resolver** — standings, roster and play-in each pick between four rating sources. (source: notes/LINEAGE.md §5) — Owner: unassigned
- [x] **Run context instead of re-reading the schedule CSV** — 18 `schedule.load()` calls; `schedule_2027.csv` has two loaders, and `simulate._prior_rows` re-implements the schedule parser. (source: notes/LINEAGE.md §6) — Owner: agent — **Done 2026-12-27:** `dgpt/context.py`; live-schedule reads per refresh 22 → 2, output identical.
- [x] **Compute standings once per refresh** — `simulate.run` recomputes the table refresh already has. (source: notes/LINEAGE.md §7) — Owner: agent — **Done 2026-12-27:** 6 → 2 per refresh (one per division).
- [ ] **Retire the flat 2026 playoff fields** — after item 1; readers move to `meta.playoffs` / `players[].playoffs[role]`. (source: notes/LINEAGE.md §8) — Owner: unassigned
- [ ] **One snapshot-row builder** — `movers._live_endpoint` duplicates `snapshot._rows`. (source: notes/LINEAGE.md §9) — Owner: unassigned
- [ ] **Pass the bundle in memory to movers / feed / scorecard** — instead of re-reading `docs/data/<div>.json`. (source: notes/LINEAGE.md §10) — Owner: unassigned
- [ ] **One source for the live season** — `config.SEASON` and `seasons.js` `LIVE`. (source: notes/LINEAGE.md §11) — Owner: unassigned
- [ ] **Use the captured archives or stop capturing** — `ratings_archive.csv` and `round_quality.csv` have no reader. (source: notes/LINEAGE.md §12) — Owner: unassigned
- [ ] **Drop unread outputs, or show `meta.season_spec`** — five unread meta keys; two write-only CSVs. (source: notes/LINEAGE.md §13) — Owner: unassigned
- [ ] **One points-curve builder** — `simulate._curve_vector` and `export.curve_vector` from `points.event_curve`. (source: notes/LINEAGE.md §14) — Owner: unassigned
- [ ] **Move amplan off the tourscan prototype** — shared pull, drive fit and weekend rule. (source: notes/LINEAGE.md §15) — Owner: unassigned
- [ ] **Make livecheck read-only** — its ratings call can sweep the API and rewrite `current_ratings.json`. (source: notes/LINEAGE.md §16) — Owner: unassigned
- [x] **Delete `config.JOMEZ_TIDS`** — written in three places, read nowhere. (source: notes/LINEAGE.md §17) — Owner: agent — **Done 2026-12-27.**
- [ ] **One field-overrides file** — `overrides/fields.csv` (missing) and `known_fields.json` (2026 only) have opposite precedence. (source: notes/LINEAGE.md §18) — Owner: unassigned
- [ ] **PDGA ids in the tour planner's events** — `events_2027.csv` has no id to link to the forecast or the PDGA. (source: notes/LINEAGE.md §19) — Owner: unassigned
- [ ] **Post-rollover name sweep** — stale docstrings, hardcoded `tourcards_2027/` and `tourcard_2026_*` paths, `cup_stats` in sideodds. (source: notes/LINEAGE.md §20) — Owner: unassigned

## Blue-sky (unprioritised)

- [ ] **Hole metadata from video** — a separate project, probably local to the owner's machine: turn hole flyovers and coverage into elevation change, woodedness and shape, by photogrammetry or similar, and write the results as rows of `data/hole_attributes.csv`. That file is the whole interface, so nothing here needs to know how a row was made (`source` says). The hand-labelled holes are its test set. — Owner: the owner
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

- [x] **Model lab** — `python -m dgpt.lab`: walk-forward backtest of candidate score models on the round archive, report in `notes/LAB.md`. First pass: the published model is calibrated out of sample; spread by rating helps in both divisions but is not yet conclusive; age, form, course difficulty, rest and travel add nothing (MODEL_IDEAS §3).

- [x] **Round archive** — every banked event-division's cards, hole by hole, in `data/archive/<season>/` (events, layouts with par and length per hole and SSA, rounds with hole scores, round rating, card and tee time). 2026 backfilled: 51 event-divisions, 13,117 player-rounds; every scored card's holes sum to its round score. (`dgpt/archive.py`, notes/LINEAGE.md)
- [x] **Player ages** — `data/player_ages.csv` from Ultiworld's 2026 Pro Worlds list (ages as of 2026-08-25), all 116 matched to PDGA numbers (111 by exact name, 5 confirmed by hand); players not on it have no known age. (`dgpt/ages.py`)

- [x] **Live forecast rolled to 2027** — season specs (`data/seasons/<year>.json`), events found by role, Ivy Hill / KC Wide Open playoffs, USDGC as an MPO major, per-season history; merged in #89 and live since 2026-12-19 (notes/SEASON_ROLLOVER.md).
- [x] **2026 archived, season dropdown** — `docs/archive/2026/`, `#2026/...` links.
- [x] **Season-specific audit** — notes/SEASON_ROLLOVER.md, with the owner's answers to the 2027 rule questions (§5a/§5b).
- [x] **2027 Tour Card dots** — green / yellow / red per player; StatMando's official qualified lists outrank the derived routes and refresh every run.
- [x] **PDGA API audit** — notes/PDGA_API_REVIEW.md; safe refactors landed, fetch changes deferred.
- [x] **Site copy review** — how-it-works ~31% shorter, one name per concept.
- [x] **2027 schedule from dgpt.com** — Cherry Blossom, Krokhol, Maple Hill renames; Latvian Open added; DGPT+ and playoffs default to 4 rounds.
- [x] **Preseason fixes** — leverage grid crash on JomezPro events, preseason contender pool, no dead links for placeholder events.
- [x] **Live loop starts the day before** — and refreshes at 20,000 seasons during play; hand-off tested on GitHub (#107).
- [x] **Site tests** — `tests/js/`: every tab in a browser over bundles from the real exporter, and the browser's simulations held to the pipeline's; gates every PR.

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
