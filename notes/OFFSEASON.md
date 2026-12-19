# Offseason checklist — 2026/27

Every open item from the four design notes, in one place. Compiled 2026-12-08
from `notes/HARDENING.md`, `notes/MODEL_IDEAS.md`, `notes/MOVERS_DESIGN.md`
and `notes/UX_IDEAS.md`. The notes stay the record of *why*; this file is the
list of *what's left*. Tick items here as they land, and mark them shipped in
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

- [ ] **Grade the 2026 season** — run `python -m dgpt.evaluate` over the frozen 2026 predictions (Brier, calibration) as the baseline every model change is judged against. (source: notes/MODEL_IDEAS.md §intro) — Owner: agent: model-research
- [ ] **Rating-dependent round SD: fit** — fit linear slope (MPO) and two-tier step (FPO) for `ROUND_SD(rating)`, cross-validated across events; check WD rates by rating first (999 truncation confound). (source: notes/MODEL_IDEAS.md §1) — Owner: agent: model-research
- [ ] **Rating-dependent round SD: per-tier PIT** — add a per-tier PIT table to `calibrate.py` and compare flat vs rating-dependent SD out-of-sample. (source: notes/MODEL_IDEAS.md §1) — Owner: agent: model-research
- [ ] **Rating-dependent round SD: prototype** — swap the scalar for `sd(rating)` at `simulate.draw_event`'s two draw sites, behind an off-by-default flag. (source: notes/MODEL_IDEAS.md §1) — Owner: agent: model-research
- [ ] **Rating drift (OU) fit** — fit `Δrating = -k(rating-mu)Δt + sigma(rating)·sqrt(Δt)·eps` per division on the full ratings snapshot; check age/career-stage and ceiling-vs-shelf confounds; fit alongside §1, not blind to it. (source: notes/MODEL_IDEAS.md §2) — Owner: agent: model-research
- [ ] **Rating drift prototype** — apply drift to future events behind a flag; re-run the 2027 tab with and without it (favourite off 43%? bigger contending pack?). (source: notes/MODEL_IDEAS.md §2) — Owner: agent: model-research
- [ ] **Ship rating-dependent SD as default** — decide against the §1 worth-it gate (≥~0.4–0.5 strokes across range AND per-tier PIT improves). (source: notes/MODEL_IDEAS.md §1) — Owner: needs you
- [ ] **Ship rating drift as default** — decide against the §2 gate (widens 2027 tab without degrading 2026 calibration); if immaterial, say so on the tab instead. (source: notes/MODEL_IDEAS.md §2) — Owner: needs you
- [ ] **Course-type variance multiplier** — test whether round SD tracks wooded vs open courses (or weather) more than rating; a lever or a confound for §1. (source: notes/MODEL_IDEAS.md §1 spin-offs; see also UX_IDEAS.md §7 "Course fit") — Owner: unassigned
- [ ] **USDGC qualification model** — replace rate-based attendance for the 2027 USDGC with its invitation rules: past champions, the 2026 top 10, then top non-exempt finishers at the listed qualifiers (4 per major, 2 per other event) and 5 Monday qualifiers. Throw Pink has the same shape for FPO. Unblocked 2026-12-19: rules in notes/SEASON_ROLLOVER.md §5a. — Owner: rollover
- [ ] **2027 doubles registration URL** — ask the owner once the PDGA creates the 2027 Doubles event (it always appears before the registration). (source: notes/SEASON_ROLLOVER.md §5b item 17) — Owner: needs you, later
- [ ] **Play-in seats from signup placeholders** — check signup lists weekly for placeholder entries naming a qualification spot, and feed them to the participation model as seats not yet assigned. (source: notes/SEASON_ROLLOVER.md §5b item 18) — Owner: rollover
- [ ] **Backfill 2027 PDGA ids** — 3 of 34 known (Cherry Blossom 109873, Blue Ridge 109368, Tulsa 109619); re-search as the PDGA creates events. (source: notes/SEASON_ROLLOVER.md §5b item 16) — Owner: rollover
- [ ] **EuroTour Tour Card displacement** — resolve the ET card race jointly with 2028 Full Tour Card qualification. Parked: high coupling for a one-or-two-spot payoff. (source: notes/MODEL_IDEAS.md §Backlog) — Owner: needs you

## Pipeline & hardening

- [ ] **Per-event structural points check** — recompute each banked event's points from its cached final sheet and diff against the standings delta right after banking; run validate's cross-check per event as well as weekly (downgrades StatMando regex-parse failures to "lost redundancy"). (source: notes/HARDENING.md §7, §9) — Owner: agent: pipeline
- [ ] **`--resnapshot`** — `python -m dgpt.refresh --resnapshot` replaces the current day's snapshot block instead of skipping. (source: notes/HARDENING.md §8) — Owner: agent: pipeline
- [ ] **Invariant-gated snapshot recording** — skip (and say so) when item-3 ingest checks fail, rather than freezing a known-bad day. (source: notes/HARDENING.md §8) — Owner: agent: pipeline
- [ ] **Flag broken-window snapshots in `evaluate`** — let grading discount snapshots taken while the pipeline was known broken (e.g. the 2026-07-24..26 contaminated-roster days). (source: notes/HARDENING.md §8, incident 8) — Owner: agent: pipeline
- [ ] **Pin `requirements.txt`** — currently bare `numpy`. (source: notes/HARDENING.md §9) — Owner: agent: pipeline
- [ ] **Pin action SHAs** — replace action major tags with commit SHAs. (source: notes/HARDENING.md §9) — Owner: agent: pipeline
- [ ] **Weekly results-cache key** — stop saving `pdga-cache-2026-${{ github.run_id }}` every run (`refresh.yml`, `live-refresh.yml`); use a stable weekly key. (source: notes/HARDENING.md §9) — Owner: agent: pipeline
- [ ] **Clock-shifted test job** — scheduled run of the suite at +7d/+30d/+120d to catch wall-clock time bombs. (source: notes/HARDENING.md §9) — Owner: agent: pipeline
- [ ] **Gate MVP last phase on GMC `completed`** — `REG_PHASES["mvp"]` "GMC performance qualifiers" opens on a date (`2026-09-21`), not on GMC being played. (source: notes/HARDENING.md §9) — Owner: agent: pipeline
- [ ] **Dated ratings archive** — keep a dated history of ratings during refresh (`data/current_ratings.json` holds only the latest) so the drift fit has more than ~2 updates. (source: notes/MODEL_IDEAS.md §2 confounds) — Owner: agent: pipeline
- [ ] **Per-round WD-rate summary** — capture a per-round data-quality / WD-rate summary during refresh for the variance fit. (source: notes/MODEL_IDEAS.md §1 spin-offs; HARDENING.md §2) — Owner: agent: pipeline
- [ ] **Promote invariant violations to hold + banner** — hard violations hold that event's live projection and show a banner instead of publishing suspect odds. (source: notes/HARDENING.md §3) — Owner: needs you
- [ ] **Last-write-wins daily snapshots** — let a day converge on its final state; sequence after item 6 (done). (source: notes/HARDENING.md §8) — Owner: needs you
- [ ] **Live loop dispatches its own successor** — needs a PAT; today a missing successor is a loud stall, not a recovery. (source: notes/HARDENING.md incident 11) — Owner: needs you
- [ ] **Watch `data/current_ratings.json` size** — 200 KB on one line, rewritten on any rating change; left alone deliberately, revisit if it gets chattier (interacts with the dated archive above). (source: notes/HARDENING.md §6 "Remaining") — Owner: unassigned

## Movers panel

- [ ] **"Driver" tag per mover row** — one-word precedence tag (result → ratings → registration → field drift), labelled as inference; read-side only. (source: notes/MOVERS_DESIGN.md §9b) — Owner: agent: site-features
- [ ] **Full "why" decomposition** — replay sim inputs one change at a time (ratings, results, field) per mover; decide if 3 extra sim passes per division is worth it. (source: notes/MOVERS_DESIGN.md §9b) — Owner: needs you
- [ ] **Cup strokes-in-hand story** — "X starts the Cup N strokes ahead of Y"; head-start median/p10–p90 column, a header stakes line, and "this week was worth +1 stroke" in movers. The seed→strokes table already exists as `config.CUP_START_STROKES` (2026 ladder, MPO −7..E / FPO −6..E) and the bundle already exports a per-player starting-strokes distribution (`export.py` `strokes`, `meta.start_strokes`); nothing is in `data/pointslogic/` (only `base_curves_2025.csv`). So the blocker is gone; what remains is confirming the 2027 ladder and deciding placement. (source: notes/MOVERS_DESIGN.md §9c) — Owner: needs you
- [ ] **Round-to-round (intra-day) movers** — needs a new append-only intra-event capture during live refresh. (source: notes/MOVERS_DESIGN.md §8 D2) — Owner: needs you
- [ ] **Per-player odds timeseries + sparklines on expanded rows** — optional stage 5: a downsampled `history.json` so any row can show its odds arc. (source: notes/MOVERS_DESIGN.md §4, §7 stage 5) — Owner: unassigned

## Website

- [ ] **Search + contenders default** — jump-to-player search; default to contenders (`p_champ ≥ 0.1%` or in a live field) with "show all" beneath. (source: notes/UX_IDEAS.md rec 2, §6) — Owner: agent: site-table
- [ ] **Sticky Player column on phones** — horizontal scroll on data columns instead of tier-hiding, so sparklines survive on mobile. (source: notes/UX_IDEAS.md rec 3, §6) — Owner: agent: site-table
- [ ] **Light mode** — honour `prefers-color-scheme`, add a toggle, persist it; `.ledger-light` already exists in `tokens.css`. (source: notes/UX_IDEAS.md rec 10) — Owner: agent: site-table
- [ ] **Inline first-use acronym expansion** — across the site and "how it works", beyond the column guide. (source: notes/UX_IDEAS.md Q5) — Owner: agent: site-table
- [ ] **Split the bundle** — light first-paint payload; cutline array and per-player distributions fetched on demand. (source: notes/UX_IDEAS.md rec 4) — Owner: agent: site-data
- [ ] **Service-worker stale-while-revalidate** — render last good bundle instantly with a "showing 08:41, reconnecting" state. (source: notes/UX_IDEAS.md rec 5) — Owner: agent: site-data
- [ ] **App state in the URL** — view, division, sort addressable and shareable. (source: notes/UX_IDEAS.md rec 6) — Owner: agent: site-data
- [ ] **Public scorecard page** — reliability curve, running Brier vs naive baseline, "when we said 40%…". (source: notes/UX_IDEAS.md rec 7) — Owner: agent: site-features
- [ ] **Live tab default + biggest hole swings** — event-odds tab is default during play; biggest single-hole win-probability swings per event and a season leaderboard. (source: notes/UX_IDEAS.md rec 9) — Owner: agent: site-features
- [ ] **Per-player social cards** — generated card (name, rank, Cup odds, sparkline) per permalink; needs a build step. (source: notes/UX_IDEAS.md rec 6, §2) — Owner: needs you
- [ ] **Leverage in the player row** — "Idlewild is worth ±19 pts of auto-bid odds to you"; depends on Q4. (source: notes/UX_IDEAS.md rec 8, §5) — Owner: needs you
- [ ] **Q3: is FPO first-class?** — incl. whether the default division follows whichever has an event live. (source: notes/UX_IDEAS.md Q3, §4) — Owner: needs you
- [ ] **Q4: on a phone, fan or pro?** — holds up rec 2's defaults and rec 8. (source: notes/UX_IDEAS.md Q4) — Owner: needs you
- [ ] **Uncertainty disclosure as house style** — say on the page that round SD is a provisional single constant and the rating→strokes map is linear; carry the "about a point of Monte Carlo noise" note beyond the leverage panel. (source: notes/UX_IDEAS.md §3) — Owner: unassigned
- [ ] **"Cheapest path to 90%"** — inverse what-if: the minimum set of finishes that reaches a target probability. (source: notes/UX_IDEAS.md §5) — Owner: unassigned
- [ ] **Push notifications** — real push on big odds moves; the RSS feed shipped as the cheap intermediate. (source: notes/UX_IDEAS.md §4) — Owner: unassigned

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
