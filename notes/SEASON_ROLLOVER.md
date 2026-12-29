# Season rollover — what the code assumes about 2026, and what 2027 breaks

Companion to [HARDENING.md](HARDENING.md). That file is about the pipeline
failing loudly; this one is about the pipeline *succeeding* at the wrong
question. The live forecast was built around one calendar: GMC and the MVP
Open as the two playoffs, the USDGC as an odds-only side event, a Cup at Ivy
Hill. 2027 changes all three (`data/schedule_2026.csv` vs
`data/schedule_2027.csv`):

| | 2026 | 2027 (as announced) |
|---|---|---|
| Green Mountain Championship | `playoff` #1 (Sep 17–20) | `elite_plus` (Sep 16–19) |
| MVP Open x OTB | `playoff` #2 (Sep 24–27) | `elite_plus` (Sep 23–26) |
| USDGC | odds-only, XM tier, no points | MPO `major` (Oct 7–10) |
| Playoff #1 | GMC | DGPT Playoffs at Ivy Hill (Oct 14–17) |
| Playoff #2 | MVP Open | Kansas City Wide Open (Oct 21–24) |
| Powerball Cup | Ivy Hill, Oct 15–18 | Austin, Nov 4–7 |
| MPO majors | 3 (CC, EO, Worlds) | 4 (+ USDGC) |

Status: **the pipeline rollover has shipped (2026-12-19); see §7 for what
shipped and what is deferred.** The audit below is kept as written: line
numbers are against `main` as of 2026-12-09 (343 tests passing), so grep the
symbol, not the line.

Classes used throughout:

- **A** — season data, correct for 2026, that belongs in a per-season file.
- **B** — logic that assumes the 2026 format and would be wrong in 2027.
  Severity: **silent** (publishes a wrong number) > **crash** (red run, last
  good bundle stays up) > **cosmetic** (wrong words, right numbers).
- **C** — fine / generic / already season-keyed.

---

## 1. The headline: identity by tournament id

Almost every B item has the same root. The 2026 code finds *roles* — "the
first playoff", "the event the Cup's performance spots come from", "the
doubles event", "the Cup" — by comparing against a hardcoded 2026 tournament
id (`config.TID_GMC`, `TID_MVP`, `TID_DOUBLES`, `TID_CHAMPIONSHIP`,
`TID_WORLDS`, `MAJOR_TIDS_*`, `fields.EU_TIDS`). In 2027 none of those ids
exist, and every one of those lookups returns "not found" **without raising**:

```
simulate._build_qual:   gmc_ei = next((... == config.TID_GMC), None)   -> None
                        mvp_ei = ...                                   -> None
```

`None` is a legitimate in-season state (it is what "GMC already banked"
looks like), so the code takes the after-the-playoffs branch for a season
whose playoffs have not started. Nothing checks that a `cls == "playoff"` row
exists without a role. This is why most B items below are **silent**.

The second root is `schedule.build`, which decides what counts by a 2026 id
allowlist (majors) and by 2026 PDGA naming conventions (ES classes), and only
fetches the tiers that held 2026's points events.

`season2027.py` / `project.py` already avoid the first root — they find the
playoffs by role (`TourSpec.playoff1/playoff2` matched on `short_name`,
`project.py:481-505`) — but borrow every 2026 *number* (section 4).

---

## 2. Findings

### 2.1 `dgpt/config.py` — the 2026 rulebook

| # | file:line | what | class | 2027 failure |
|---|---|---|---|---|
| 1 | `config.py:19` | `SEASON = 2026` | A | the one knob everything keys off; flipping it alone fixes nothing below |
| 2 | `config.py:17` | `base_curves_2025.csv` | A | curves "unchanged for 2026"; 2027 unpublished |
| 3 | `config.py:22-30` | `MULTIPLIERS` per class | A | playoff = 5/3 (250) assumed; is a 2027 playoff still 250? |
| 4 | `config.py:34-38` | `COUNT_DGPT/PLAYOFF/MAJOR`, `TOP_N_FINISHES` | A | comment "3 for MPO, 4 for FPO" majors is stale: MPO has 4 in 2027 |
| 5 | `config.py:41`, `schedule.py:47` | `TID_HEINOLA` → `fpo_points=False` | A | per-season "no FPO points" list; inert in 2027 |
| 6 | `config.py:42` | `TID_DOUBLES` | B silent | see #33, #34 |
| 7 | `config.py:47`, `live_api.py:459` | `DOUBLES_REG_URL` = the **2026** DGS registration page | B silent | 2027 pairings read from 2026 entries until PDGA Live stages the event; `standings._doubles_points` (`standings.py:31`) pays the *2026 partner* |
| 8 | `config.py:48-49` | `TID_GMC`, `TID_MVP` | B silent | root of #35-#37, #44, #50-51, #56 |
| 9 | `config.py:50` | `TID_CHAMPIONSHIP` | B silent | `classify_es` has a name fallback, but live Cup odds are keyed on the id (#39, #59) |
| 10 | `config.py:51` | `TID_USWDGC` | B silent | `schedule.py:55` drops the 2027 USWDGC: an FPO major missing |
| 11 | `config.py:52,86-89`, `schedule.py:42-69` | USDGC is a `SIDE_EVENTS` odds-only entry; `schedule.build` fetches only ES / M / A tiers, and the USDGC is XM | B silent | the 2027 MPO points race is missing a major; the forecast never draws it, and when it is played it banks nowhere |
| 12 | `config.py:53,76-78` | `TID_WORLDS`, `TID_WORLDS_PLAYIN`, `WORLDS_PLAYIN_SPOTS` | A / B silent | `simulate._build_playin` (`simulate.py:824-831`) finds Worlds by id: no 2027 play-in modelled (`p_playin` = 0 for all) |
| 13 | `config.py:68-70` | `END_DATE_EXTENSIONS = {TID_MVP: "2026-09-28"}` | A | inert (id absent); keep the mechanism, move the data |
| 14 | `config.py:116-119` | `PLAYOFF_QUAL` keyed `"gmc"` / `"mvp"` | A (values) + B silent (shape) | numbers are 2026's; the *keys* are event names, so there is no slot for "playoff #1 = Ivy Hill" |
| 15 | `config.py:138` | `CUP_ROUNDS = 4` | A | duplicated at `season2027.py:318` |
| 16 | `config.py:140-143` | `CUP_START_STROKES` (−7…E MPO, −6…E FPO; 28 / 18 deep) | A | 2026's seed table; 2027 unpublished. Ladder depth doubles as the standings cut |
| 17 | `config.py:169-194` | `REG_PHASES` (ISO dates, waves, 1010/930 tour-card route, GMC-perf phase "2026-09-21") | A (data) + B silent (shape) | keyed `"gmc"`/`"mvp"`; see #44 |
| 18 | `config.py:196-197` | `MAJOR_TIDS_MPO/FPO` = three 2026 ids (+USWDGC) | **B silent** | `schedule.py:53` adds an M-tier event *only if its id is listed*: **every 2027 major is dropped** |
| 19 | `config.py:201` | `JOMEZ_TIDS = {102001}` seed | C | filled at runtime by `schedule.build`; only `simulate.py:231` reads it |
| 20 | `config.py:93` | `SIDE_SEARCH_TIERS` | C | |

### 2.2 `dgpt/schedule.py`, `points.py`, `standings.py`

| # | file:line | what | class | 2027 failure |
|---|---|---|---|---|
| 21 | `schedule.py:17` | `SCHEDULE_CSV = "schedule_2026.csv"` — a literal, not `config.SEASON` | B crash/silent | flip `SEASON` and 2027 events are written into a file named 2026. Parameterise it naively (`schedule_{SEASON}.csv`) and it **overwrites `data/schedule_2027.csv`**, the projection's input, with a different column set; `season2027.load()` then raises `KeyError: 'event_id'`, which `refresh.project_season`'s bare `except` swallows — the 2027 tab silently freezes. The refresh gate (`refresh.yml:70`, `sideodds.any_live` → `schedule.load`) reads the same file before the first build and would crash on the projection's columns |
| 22 | `schedule.py:24-33` | `classify_es`: `DGPT+` prefix → `elite_plus`, `"Playoffs"` in name → `playoff` | **B silent** | 2026 PDGA names were "DGPT Playoffs - Green Mountain…" and "DGPT - … Kansas City Wide Open". If PDGA keeps either convention for 2027, GMC/MVP come out `playoff` (×5/3, playoff pool) and KC comes out `elite` (×1, DGPT pool). Order matters too: a "DGPT+ Playoffs …" name would read `elite_plus` |
| 23 | `schedule.py:62-66` | JomezPro found by `"JomezPro"` in name, `"Finale"` excluded | A / B silent | seven 2027 stops; a listing without the token is a missing bonus event (validate catches it after the fact) |
| 24 | `schedule.py:98,124` | live / completed by `date.today()` | C | generic |
| 25 | `points.py:42` | `JOMEZ_BANDS` 20/10/5 | A | reverse-engineered from 2026 |
| 26 | `points.py:75-79,104-119` | `POOL_BY_CLS` + `season_total` with the four 2026 pools hardwired | A | class-based, so 2027 GMC/MVP correctly land in `dgpt`; the pool *set* and caps are season data. Duplicated in `simulate._apply_caps`, `season2027.Pool`, `cells.js:120-133`, `sim.js:147` |
| 27 | `points.py:101` | unknown tid → `"elite"` → `dgpt` pool | C | masks #18/#11 only for events outside the schedule, which standings never sees anyway |
| 28 | `standings.py:133` | `standings_{div}_{SEASON}.csv` | C | season-keyed |

### 2.3 `dgpt/simulate.py` — the live forecast

| # | file:line | what | class | 2027 failure |
|---|---|---|---|---|
| 29 | `simulate.py:44-46` | `STANDINGS_CUT {28,18}`, `FIELD_SIZE {32,20}` | A | duplicated at `season2027.py:316-317`; also implied by the ladder depth (#16) |
| 30 | `simulate.py:41,1304` | `ROUNDS = {"major": 4}`, default 3 | C (pre-existing) | **Fixed 2026-12-20:** the season spec's `schedule.default_rounds` — 2027 assumes 4 for every major, DGPT+ and playoff event (owner); 2026 keeps majors only, so its goldens hold |
| 31 | `simulate.py:157` | roster-add skips `playoff`/`championship` rows | C | class-based; 2027 GMC/MVP registrants get rows, correctly |
| 32 | `simulate.py:199-205,1270` | banked `majors` array is `len(MAJOR_TIDS)` wide; filled by `event_pool` (schedule class) | B crash (latent) | any schedule row with `cls=major` not in the id set — e.g. the USDGC added via the schedule but not the set — overflows `majors[i, m]` for a player with 4 majors: `IndexError` |
| 33 | `simulate.py:231` | Cup-invite exclusion `JOMEZ_TIDS` plus `{TID_DOUBLES}` (banked) | **B silent** | the 2027 doubles winners get `has_win` → **Cup = 100%**. The simulated path (`simulate.py:1021-1024`) and `asis._invite_tid` use class and are right; banked uses ids and is wrong |
| 34 | `simulate.py:298` | doubles found by `TID_DOUBLES` | B silent | pairings ignored; event drawn as a singles field on the doubles curve (the documented pre-pairing fallback, so bounded) |
| 35 | `simulate.py:713-735` | `_build_qual` finds both playoffs by `TID_GMC`/`TID_MVP` | **B silent (worst)** | both `None` → Ivy Hill and KC fall into `pre_eis`; gates, signups, `p_gmc*`/`p_mvp*` all zero |
| 36 | `simulate.py:1021-1029` | the pre-playoff loop routes by class with an `else: dgpt_cols` | **B silent** | a `playoff`-class event drawn there (i.e. #35) banks its points into the **best-10 DGPT pool**, while the same event once *banked* goes to the playoff pool via `event_pool`. Attendance is the ungated participation rate |
| 37 | `simulate.py:729,1076-1095` | Cup performance spots = `FIELD_SIZE − STANDINGS_CUT` from the **MVP Open** result (`mvp_banked_place` keyed `TID_MVP`) | B silent | with #35 there is no second-playoff place, so no performance bids at all; p_champ drops to auto bid + invites |
| 38 | `simulate.py:824-831` | play-in by `TID_WORLDS` | B silent (minor) | see #12 |
| 39 | `simulate.py:1247` | live Cup by `TID_CHAMPIONSHIP` | B silent | 2027 Cup never goes live: Win Cup frozen at pre-event odds — the 2026-10-15 bug, back |
| 40 | `simulate.py:1264`, `sideodds.py:318,341` | `seed=2026` | C | an RNG seed |
| 41 | `simulate.py:1374` | `results/{SEASON}` | C | |

### 2.4 `dgpt/fields.py`, `asis.py`, `sideodds.py`, `live_api.py`

| # | file:line | what | class | 2027 failure |
|---|---|---|---|---|
| 42 | `fields.py:29-32` | `EU_TIDS` = four 2026 ids | **B silent** | 2027's European swing (Euro Festival, Elite TBA, European Open) is grouped `"us"`: Europeans' US rates inflated, Americans' EU attendance priced at their US rate. `season2027.rate_group` (`season2027.py:325-330`) already does this by `tour`, generically |
| 43 | `fields.py:54-63` | `tourcard_2026_{div}.csv` literal | A | cohort priors from the 2026 card list; silently empty if renamed |
| 44 | `fields.py:131,160-167` | `PHASE_KEY_BY_TID = {TID_GMC: "gmc", TID_MVP: "mvp"}`; unknown id → "all waves open" | B silent | once #35 is fixed, a staged Ivy Hill roster reads as **final immediately** and zeroes the bubble — the exact failure `_waves_all_open` exists to prevent |
| 45 | `fields.py:34-37` | `EU_COUNTRIES` | C | |
| 46 | `asis.py:90-98` | "If over now" MVP-performance bids from `frozen.get(TID_MVP)` | B silent | no 2027 performance bids in the decides-the-Cup view (side panel) |
| 47 | `asis.py:26,141-143` | invite exclusion by class | C | the right way |
| 48 | `sideodds.py:33` | `side_events_{SEASON}.csv` | C | season-keyed already |
| 49 | `sideodds.py:327-331` | `cup_stats` on `TID_CHAMPIONSHIP` + 2026 ladder | B silent | with #39 |
| 50 | `live_api.py:250-271` | Cup "* adv" round detected by label | C | |
| 51 | `live_api.py:512` | `known_fields.json` keyed by tid | C | stale 2026 entries are inert |

### 2.5 Export, history, movers, the rest of the run

| # | file:line | what | class | 2027 failure |
|---|---|---|---|---|
| 52 | `export.py:95-104,160-184` | schema named after the events: `p_gmc`, `p_mvp`, `p_mvp_qual`, `reg_gmc`, `gmc_tid`, `mvp_cut`, `reg_phases.gmc`… | B cosmetic (schema) | numbers would be right once #35 is fixed, but every consumer says "GMC". Per the export rule, add generic fields and retire these slowly |
| 53 | `export.py:186-192` | play-in meta | A | |
| 54 | `snapshot.py:47-51` | `signed` column hardwired to `(TID_GMC, TID_MVP)` | B silent | 2027 playoff sign-ups never recorded |
| 55 | `movers.py:79` | `SIGNUP_TIDS = (TID_GMC, TID_MVP)` | B silent | "Registration changes" never reports a 2027 playoff entry |
| 56 | `snapshot.py:89`, `movers.py:438`, `evaluate.py:31` | `predictions/history_{div}.csv` — no season in the name or the window logic | B silent | 2027 snapshots append to 2026's; month/season movers windows and `evaluate` span both seasons in January |
| 57 | `evaluate.py:4,24-25` | actuals `made_gmc`, `made_mvp` | A | |
| 58 | `liveodds.py:33` | `live_odds.csv` | C | tid-keyed, harmless |
| 59 | `refresh.py:67` | `table[0]` | B crash | preseason (2027 standings empty) → `IndexError` before anything else runs. `simulate.py:1274` then raises on purpose if no roster exists either. Loud, last bundle stays up, but the daily run is red from rollover until a 2027 event is banked |
| 60 | `refresh.py:29-31` | projects `season2027.DGPT/EUROTOUR` with the live `rows` passed as `sched_2026` | B silent (experimental) | after rollover the "next season" tab projects the *current* season, with participation rates measured on a near-empty 2027 schedule |
| 61 | `validate.py:24` | StatMando URL carries no season | B crash (false alarm) | when StatMando's page flips seasons out of step with `config.SEASON`, validate diffs the wrong season and goes red |
| 62 | `ratings.py:82` | `player_statistics(year=SEASON)` | C | thin early-2027 payloads trip `MIN_PLAYERS` and keep the snapshot |
| 63 | `calibrate.py:1,161` | "2026 rounds" in cache | C | cache will mix seasons; fine for a refit |
| 64 | `feed.py:168` | RSS description "simulation of the 2026 DGPT season" | B cosmetic | |
| 65 | `movers.py:382` | fallback cut 28 | C | reads `meta.cut` first |
| 66 | `tourplan.py:42-45` | `SEASON = 2027`, source URL, `events_2027.csv` | A | its own season knob; independent of `config.SEASON` |

### 2.6 `dgpt/season2027.py` and `dgpt/project.py`

What they get **right** for 2027:

- The calendar is data (`schedule_2027.csv`): GMC/MVP as `elite_plus`, USDGC
  as an MPO-only `major`, Ivy Hill / KC as `playoff`, Cup in Austin.
- Playoffs found by **role** (`TourSpec.playoff1/playoff2/championship`,
  matched on `short_name`, and it *raises* on a mismatch,
  `project.py:483-490`). This is the pattern the live model needs.
- Counting by `Pool` (`season2027.py:177-194`) is parameterised and already
  supports both tours' rules.
- `rate_group` by `ev.tour`, not by id (`season2027.py:325-330`).
- Rounds by dates (`season2027.py:53-54`).
- Every assumption emitted in `meta.notes` and rendered on the page.

What they **borrow from 2026**:

| # | file:line | what | class | note |
|---|---|---|---|---|
| 67 | `season2027.py:226-230` | pools use `config.COUNT_*` | A | |
| 68 | `season2027.py:311-314` | `PLAYOFF_QUAL = {"playoff1": config.PLAYOFF_QUAL["gmc"], "playoff2": …["mvp"]}` | A (borrowed) | Ivy Hill inherits GMC's 100/120 · 50/60; KC inherits MVP's 72/36 + 8/4 perf. Unpublished |
| 69 | `season2027.py:316-318` | `STANDINGS_CUT`, `FIELD_SIZE`, `CUP_ROUNDS` | A (duplicated) | copies of `simulate.py:45-46`, `config.py:138` |
| 70 | `project.py:495,653,793` | Cup ladder = `config.cup_start_strokes` / `CUP_START_STROKES` | A (borrowed) | |
| 71 | `project.py:551-562` | each playoff gated on the standings **immediately before it** | B silent (experimental) | the 2026 rule was one snapshot after Pro Worlds for both (`config.py:100-115`). 2027 now has the USDGC (MPO only) between the regular season and Ivy Hill; which table gates is unknown, and FPO has no USDGC |
| 72 | `project.py:551-553` | playoff 1 = top `fill1` only | B silent (minor) | the 2026 tour-card/1010-rated route (`REG_PHASES["gmc"][0]`) is not modelled |
| 73 | `project.py:466-505,551-590`; `whatif.py`; `sim.js:442-528` | exactly two playoffs, perf path 1→2 and 2→Cup, hardwired | B silent (structural) | right *if* 2027 keeps the 2026 shape; any other shape is a rewrite of three copies |
| 74 | `season2027.py:244-248` | USDGC attendance modelled as an open US stop | A | needs its invitation rules |
| 75 | `project.py:765-766` | `season`, `base_season` | C | |
| 76 | `season2027.py:44-45` | `SEASON`, `SCHEDULE_CSV` | A | |

**Duplicated rather than parameterised** (the refactor's real target):

| concept | live 2026 copy | 2027 copy | others |
|---|---|---|---|
| playoff ladder + Cup draw | `simulate._simulate` 1039-1134 | `project._one_chunk` 551-610 | `sim.js` drop-in, `whatif.Kit` |
| qualification struct | `simulate._Qual` 634-665 | `project._Postseason` 464-505 | |
| cut / field / Cup rounds | `simulate.py:45-46`, `config.py:138` | `season2027.py:316-318` | |
| pool caps | `points.season_total`, `simulate._apply_caps` | `season2027.Pool`, `project._pool_total` | `cells.js:120-133`, `sim.js:147` |
| event → attendance group | `fields._event_group` (ids) | `season2027.rate_group` (tour) | |
| rounds per event | `simulate.ROUNDS` (class) | `season2027.rounds_for` (dates) | |
| schedule schema | `schedule_2026.csv` (tournament_id, fpo_points, completed) | `schedule_2027.csv` (event_id, short_name, location, tour, et_cat) | `tourplan/events_2027.csv` |

### 2.7 The site (`docs/`)

| # | file:line | what | class | 2027 failure |
|---|---|---|---|---|
| 77 | `how-it-works.html:7,148-260` | the 2026 rules as fact: "Playoffs (GMC + MVP Open)", "USDGC awards no points", 32/20 field, 28/18 cut, 4/2 MVP wildcards, the wave table (Mar 23 … Sep 20), Cup at Ivy Hill Oct 15–18, the −7 ladder, play-in 6/2 | B cosmetic (worst of them) | wrong in every particular the day 2027 goes live |
| 78 | `index.html:7,10` | meta/OG description "2026" | B cosmetic | |
| 79 | `forecast.js:43-45` | glossary: GMC = first playoff, MVP Open = second | B cosmetic | |
| 80 | `forecast.js:97,132-135,164,169-171,221` | columns "GMC", "MVP", "MVP Bid", "GMC pts cut"; titles with `gmc_cut`/`mvp_perf` fallbacks 120 / 8 | B cosmetic | |
| 81 | `forecast.js:366-372` | playoff-row chip by `gmc_tid`/`mvp_tid` | B cosmetic | every 2027 playoff row shows "qualification only"; sign-ups never shown |
| 82 | `forecast.js:412`, `possible.js:896` | "both playoffs", "2026 counting caps" | B cosmetic | |
| 83 | `cells.js:48-62` | `pendingWaves` keyed `gmc`/`mvp`; "GMC-performance wave" | B cosmetic | |
| 84 | `cells.js:65-92` | `playoffNote` names GMC / the MVP Open | B cosmetic | |
| 85 | `cells.js:111` | `shortName` strips `/^2026 PDGA /` | B cosmetic | "2027 PDGA Champions Cup" stays long |
| 86 | `cells.js:117-133`, `sim.js:147` | client copy of the pool caps | A | must track `points.py` |
| 87 | `possible.js:229-233` | `closingEvent` = MVP Open by `mvp_tid`, else last event | C | falls back to the last event, which in 2027 is KC — right by accident |
| 88 | `possible.js:614-630,813,885-890` | "MVP" door copy | B cosmetic | |
| 89 | `projection.js:34-58,248`; `whatif.js:38-41,236-238,295-300` | "2027" tab copy; "2026 seed ladder" | A | a "next season" tab hardcoded to one year; at rollover it needs 2028 or retirement |
| 90 | `tourplan.js`, `amplan.js` | 2027 planner copy | A | follows `tourplan.SEASON` |
| 91 | `app.js:3,54-73,120` | comments; generic headline | C | |
| 92 | `race.js:540` | comment: USDGC odds-only | C | |

### 2.8 Workflows and tests

| # | file:line | what | class | 2027 failure |
|---|---|---|---|---|
| 93 | `refresh.yml:115-116`, `live-refresh.yml:75-76` | cache key `pdga-cache-2026-*` | A | tid-keyed so harmless, but a season key lets 2027 start a fresh cache |
| 94 | `refresh.yml:51-52` | comment: gate reads `schedule_2026.csv` | C | but see #21 |
| 95 | `tourscan.yml:17,42` | default years `"2026 2027"` | A | |
| 96 | `conftest.py:217` | `SCHEDULE_CSV` → `schedule_2026.csv` | A | |
| 97 | `conftest.py:244-247` | `tiny_world` builds GMC → MVP → Cup from `config.TID_*` | **B tests** | every playoff test encodes the 2026 shape *by construction*, so the suite stays green while 2027 is wrong. There is no 2027-shaped world |
| 98 | `test_playoff_fields.py:25-60,194,320` | `tight_qual` keyed gmc/mvp; `waves_before_gmc` pinned to 2026-09-02 | B tests | correctly pinned (not wall-clock), but to the 2026 table |
| 99 | `test_playoff_fields.py:459-576` | REG_PHASES ↔ PLAYOFF_QUAL consistency | A | good invariants; rekey with the data |
| 100 | `test_smoke.py:284-313`, `test_asis.py:165-248`, `test_movers.py:300-346` | GMC/MVP-specific | B tests | same as #97 |
| 101 | `test_schedule.py:181` | asserts `END_DATE_EXTENSIONS[TID_MVP] == "2026-09-28"` | A | |
| 102 | `test_project_2027.py:256-267` | `test_playoff_gates_are_2026s` asserts the borrowing | A | deliberate; update when rules land |
| 103 | `test_project_2027.py:35,42` | 2027 schedule dates | A | |
| 104 | `test_start_strokes.py` | the 2026 ladder | A | |
| 105 | `conftest.py:203`, `test_cup_live.py:21`, `test_schedule.py:24`, `test_sideodds.py:18`, … | dates relative to `date.today()` | C | the right pattern; nothing here rots with the calendar |
| 106 | `test_feed.py`, `test_movers.py` literals | 2026 dates as pure data | C | |

(Aside: `CLAUDE.md` and `dgpt/CLAUDE.md` say 243 tests; the suite is 343.)

### 2.9 Counts

| class | count |
|---|---|
| A | 32 |
| B | 49 (silent 31 · crash 3 · cosmetic 12 · test coverage 3) |
| C | 25 |
| total | 106 |

(Rows that carry two classes — #12, #14, #17, #21, #23 — are counted once,
under the more severe; #21 is counted silent.)

---

## 3. The B list, ranked

Silent first, by how much of the published page each one moves.

| rank | # | what goes wrong | when it shows |
|---|---|---|---|
| 1 | 18, 10 | `schedule.build` keeps an M-tier event only if its id is in the 2026 allowlist → **no 2027 majors at all** (CC, Worlds, EO, USWDGC) | from the first refresh; validate goes red only after the Champions Cup banks (April) |
| 2 | 35, 36, 37 | playoffs found by 2026 id → Ivy Hill / KC drawn ungated, their points in the best-10 DGPT pool, no playoff gates, no Cup performance bids | every refresh until the end of October; nothing ever goes red |
| 3 | 11 | USDGC configured odds-only and its XM tier never fetched → MPO race missing a major, then banked nowhere | all season; validate red after Oct 10 |
| 4 | 22 | ES class by 2026 PDGA naming → GMC/MVP as playoffs or KC as elite, wrong multiplier and pool | as soon as PDGA lists the events |
| 5 | 16, 29, 37, 46 | Cup cut / field / perf-path source / seed ladder are 2026's — p_champ, Win Cup and starting strokes rest on them | all season (unknowable until published) |
| 6 | 33, 7, 34 | doubles: banked winners get a Cup invite (100%); pairings from the 2026 DGS page pay the wrong partner | from the doubles event (Aug 13) |
| 7 | 39, 49 | live Cup keyed on the 2026 id → Win Cup frozen through the 2027 Cup | Nov 4–7 |
| 8 | 42 | European swing priced at US participation rates | June–July |
| 9 | 44 | (after #2 is fixed) staged 2027 playoff rosters read as final immediately | the weeks before Ivy Hill |
| 10 | 54, 55, 56 | playoff sign-ups never snapshotted or reported; history mixes seasons | January onward |
| 11 | 60, 71, 72, 73 | experimental tab projects the live season; gate timing / tour-card route / two-playoff shape assumed | rollover |
| 12 | 12, 38 | no 2027 play-in model | Worlds week |
| 13 | 23 | Jomez stops missed if not named "JomezPro" | per stop |
| 14 | 21 | schedule file name collision with the projection's `schedule_2027.csv` | the moment someone parameterises it |
| crash | 59 | `refresh.py:67` `IndexError` on empty preseason standings | rollover → first 2027 event |
| crash | 32 | banked-majors array overflow on a 4th major | after #11 is half-fixed |
| crash | 61 | validate against the wrong StatMando season | StatMando's own rollover |
| crash | 21 | gate crashes on projection columns | if the file is renamed first |
| cosmetic | 77 | how-it-works states every 2026 rule as fact | rollover |
| cosmetic | 52, 79-85, 88, 64, 78 | GMC/MVP labels, chips, waves, "2026" strings | rollover |

---

## 4. Proposed structure: one season file, roles not ids

### 4.1 `data/seasons/<year>.json` + `dgpt/season.py`

JSON (stdlib, and the site could fetch it later), loaded once into a frozen
dataclass. `config.py` keeps re-exporting the names it has today so nothing
moves at once.

```jsonc
{
  "season": 2027,
  "status": "announced",              // announced | provisional | official — rendered on the page
  "schedule_csv": "data/schedule_live_2027.csv",   // never the projection file (#21)

  "points": {
    "base_curves": "data/pointslogic/base_curves_2025.csv",
    "multipliers": {"elite": 1.0, "elite_plus": 1.3333, "playoff": 1.6667, "major": 2.0,
                    "doubles": 1.0, "jomez": 0.0, "championship": 0.0},
    "jomez_bands": [[1, 20], [5, 10], [10, 5]],
    "pools": [
      {"name": "dgpt",    "classes": ["elite", "elite_plus", "doubles"], "keep": 10},
      {"name": "playoff", "classes": ["playoff"], "keep": 2},
      {"name": "major",   "classes": ["major"],   "keep": 2},
      {"name": "jomez",   "classes": ["jomez"],   "keep": null}
    ],
    "invite_classes": ["elite", "elite_plus", "major", "playoff"]
  },

  "classify": {                         // how schedule.build turns PDGA listings into rows
    "tiers": ["ES", "M", "A", "XM"],
    "by_tid": {"<usdgc tid>": {"cls": "major", "mpo": true, "fpo": false}},
    "es_name_rules": [["Powerball Cup", "championship"], ["Doubles", "doubles"],
                      ["^DGPT\\s*\\+", "elite_plus"], ["Playoffs", "playoff"]],
    "major_name_rules": ["Champions Cup", "European Open", "Professional .* World", "Women's", "United States Disc Golf Championship"],
    "jomez_name": "JomezPro", "jomez_exclude": ["Finale"],
    "fpo_no_points": [],
    "eu_events": "by_tour_column",     // or a tid list
    "end_date_extensions": {}
  },

  "events": {                           // roles the code needs, by role
    "doubles":  {"tid": null, "reg_url": null},
    "worlds":   {"tid": null, "playin_tid": null, "playin_spots": {"MPO": 6, "FPO": 2}, "playin_rounds": 1}
  },

  "postseason": {
    "playoffs": [
      {"role": "playoff1", "match": {"cls": "playoff", "order": 1}, "short": "Ivy Hill",
       "gate": {"snapshot": "after:<event or date>", "cut": {"MPO": 100, "FPO": 50},
                "fill": {"MPO": 120, "FPO": 60},
                "routes": [{"label": "Full Tour Card", "min_rating": {"MPO": 1010, "FPO": 930}}]},
       "reg_phases": [{"opens": "…", "label": "…", "top": {"MPO": 60, "FPO": 30}}]},
      {"role": "playoff2", "match": {"cls": "playoff", "order": 2}, "short": "KC Wide Open",
       "gate": {"snapshot": "…", "cut": {"MPO": 72, "FPO": 36}},
       "perf": {"from": "playoff1", "spots": {"MPO": 8, "FPO": 4}},
       "reg_phases": []}
    ],
    "championship": {
      "match": {"cls": "championship"},
      "standings_cut": {"MPO": 28, "FPO": 18}, "field_size": {"MPO": 32, "FPO": 20},
      "perf": {"from": "playoff2"},          // spots = field_size − standings_cut
      "rounds": 4,
      "start_strokes": {"MPO": [[1,-7],[2,-6],[4,-5],[8,-4],[12,-3],[16,-2],[24,-1],[28,0]],
                        "FPO": [[1,-6],[2,-5],[4,-4],[8,-3],[12,-2],[16,-1],[18,0]]}
    }
  },

  "side_events": [{"key": "throw-pink", "name": "Throw Pink", "divisions": ["FPO"]}],
  "tour_cards": {"MPO": "data/tourcard_2026_mpo.csv", "FPO": "data/tourcard_2026_fpo.csv"},
  "projection": {"next_season": 2028, "schedule_csv": null}
}
```

Design rules:

- **Roles resolve against the schedule at load and fail loudly.** `match:
  {cls: playoff, order: 1}` finds the first `playoff` row by date. If the
  number of `playoff` rows ≠ `len(postseason.playoffs)`, or a role matches
  nothing while its event is unplayed, raise — the inverse of today's silent
  `None`. Ids, where needed (doubles, Worlds), are filled by `schedule.build`
  from the listing, the way `JOMEZ_TIDS` already is.
- **"Banked" is a fact about the row, not a missing index.** `_build_qual`
  should ask "is the playoff1 row completed?" instead of reading "not in
  `remaining`" as "played".
- **Route by `points.event_pool`, never by an `else`.** Fixes #36 for any
  future class.
- **One postseason engine.** A `dgpt/postseason.py` that both
  `simulate._simulate` and `project._one_chunk` call with a resolved spec.
  The 2026 live model then *is* a spec with two playoffs and a perf chain,
  and `season2027` stops being a second copy of it.
- **Export generic, keep legacy.** Add `meta.playoffs: [{role, tid, short,
  cut, fill, perf, signups, field_set, reg_phases}]` and
  `players[].playoffs: {role: {p_field, p_cut, reg}}` alongside today's
  `gmc_*`/`mvp_*`, which the 2026 spec keeps filling for one season.
- **Every number carries provenance.** `status` (and per-block overrides)
  is emitted into `meta`, so the page can say "2026 rules, assumed" next to
  any figure the owner has not confirmed — the `season2027` notes
  discipline, extended to the live forecast.

### 4.2 Migration order

Each step is behaviour-preserving for 2026 and testable on its own. Start
after the concurrent `config` / `fields` / `refresh` / `export` work lands.

1. **`data/seasons/2026.json` + `season.py`, `config` re-exports.** A test
   asserts every legacy constant equals its spec value. Zero behaviour change.
2. **A 2027-shaped test world** (fixes #97): `tiny_world` parametrised over
   season spec — elite_plus "GMC", two playoffs that are *not* GMC/MVP, an
   MPO-only major, a doubles event without a 2026 id. Write the failing
   assertions now: they are the regression net for every later step.
3. **Roles instead of ids in the live engine**: `_build_qual`, the pre-loop
   pool routing, `_split_banked` invites (class), `_build_doubles` (class),
   live Cup (class), `fields.PHASE_KEY_BY_TID` → role, `asis` perf source,
   `snapshot`/`movers` signup tids → roles. Fixes ranks 2, 5-plumbing, 6, 7,
   9, 10.
4. **`schedule.build` from the spec**: tiers incl. XM, major/ES name rules,
   `by_tid` overrides, side events. Rename the live file
   `schedule_live_{season}.csv` and move the projection's file under
   `data/projection/`. Fixes ranks 1, 3, 4, 13, 14. `fields.EU_TIDS` →
   `tour` column or spec list (rank 8).
5. **One postseason engine** shared by `simulate` and `project`; `season2027`
   becomes `data/seasons/2027.json` with `status: announced`.
6. **Export generic playoff fields**; site reads them with the legacy
   fallback (docs/CLAUDE.md's back-compat pattern). Copy from `meta`
   (`playoffs[].short`, cut sizes) instead of literals. `how-it-works.html`
   gets a per-season rules section or a "these are the 2026 rules" banner
   until rewritten.
7. **Season-partition history**: `history_{div}_{season}.csv` (or a season
   column with windows clipped to it).
8. **Rollover mechanics**: refresh with empty standings and no rosters skips
   `simulate` and leaves the final 2026 bundle up (not a "no results" mode
   in `simulate`, which `dgpt/CLAUDE.md` forbids); `refresh.py:67` guarded;
   workflow cache key by season; validate pins the StatMando season; the
   "next season" tab rekeyed to 2028 or hidden.
9. **Flip `SEASON`** — a one-line change to which file `season.py` loads,
   on a date the owner picks.

---

## 5. What only the owner can supply (official 2027 rules)

Everything below is currently filled with 2026's value, or not modelled.
None of it should be guessed into the spec; leave `status: announced` until
each is sourced.

*Items 1–19 are answered in §5a and §5b below; 20 and 21 are open.*

**Points**
1. Class multipliers for 2027 — is a playoff still 250 for a win, DGPT+ 200,
   major 300? Base curves unchanged from 2025?
2. Counting caps: best 10 of the DGPT pool (now 14 events)? both playoffs?
   best 2 majors when MPO has **four** and FPO has four?
3. USDGC: confirmed MPO-only, class `major` (×2)? Its PDGA tier (XM in 2026)
   and tournament id. How its field is invited (the attendance model).
4. JomezPro bonus bands still 20 / 10 / 5? Will all seven stops carry
   "JomezPro" in their PDGA names?
5. Any event without FPO points (2026: Heinola)?

**Playoffs**
6. Ivy Hill: is the field **standings-gated**? Points cut and fill per
   division; any tour-card / rating route; registration wave dates.
7. Kansas City Wide Open: standings-gated? Points cut; is there a
   performance path from Ivy Hill (how many per division)? Is its field a
   subset of Ivy Hill's?
8. **Which standings snapshot** gates each playoff — after Pro Worlds (2026's
   rule), after the USDGC (Oct 10; MPO only — what then for FPO?), or after
   Ivy Hill for KC?
9. Do both playoff results count, and at what multiplier?
10. Is a 2027 Ivy Hill / KC win an event-winner Cup invite?

**Powerball Cup**
11. Standings cut (2026: 28 / 18) and field size (32 / 20).
12. Where the non-standings spots come from (2026: top MVP Open finishers
    outside the cut — in 2027, KC? Ivy Hill? both?) and how many.
13. Event-winner special invite: still on? which classes (does a USDGC,
    Jomez, doubles or playoff win count)?
14. Starting-strokes ladder per division (2026: −7 … E MPO, −6 … E FPO).
15. Rounds (assumed 4 for Nov 4–7) and the Austin venue.

**Ids and names** (fillable as PDGA lists events)
16. PDGA tournament ids for every 2027 points event, and whether the names
    keep the "DGPT+ " / "DGPT Playoffs - " prefixes `classify_es` reads.
17. Doubles: 2027 DGS registration URL.
18. Pro Worlds play-in: does it exist in 2027; id; spots.
19. 2027 side events (Throw Pink again?).
20. The 2027 tour-card list (for the participation cohort priors).
21. When the live forecast should roll over (Jan 1, first Elite event, or
    when the PDGA lists the season), and what StatMando shows in between.


### 5a. Owner answers, 2026-12-19

Answers to items 1–5 and 19. Each one is a working assumption until the DGPT
publishes the 2027 rules, so the spec should carry these as
`status: assumed`, not `official`.

| # | Answer | Spec consequence |
|---|---|---|
| 1 | Not published yet. **Assume 2026's multipliers** (playoff 250 for a win, DGPT+ 200, major 300) and the 2025 base curves. | Copy 2026's points block; mark it `assumed`. |
| 2 | **Assume best 10 of the DGPT pool** (now 14 events), **both playoffs**, **best 2 majors** (MPO has four in 2027, FPO four). | Same pools as 2026; the majors pool grows to four events in both divisions. The banked-majors array must take four (audit crash item, `simulate.py:199`). |
| 3 | The **USDGC is an MPO-only PDGA Major** (Oct 7–10, Rock Hill); the 2027 qualifying document is attached, summarised below. | Class `major` in MPO, absent from FPO. Its field needs an invitation model, not a rate-based attendance guess (below). |
| 4 | **Keep the 20 / 10 / 5 JomezPro bonus bands** until told otherwise. **Don't rely on "JomezPro" in the PDGA name**: take which stops are JomezPro events from the DGPT's own schedule (<https://www.dgpt.com/schedule/>). | The Jomez flag becomes a per-event field in the season file, sourced from dgpt.com, not a regex over PDGA names (`schedule.py:24-33`). See the next subsection. |
| 5 | **No FPO-points exemption expected.** Heinola's was a one-off for travel: most of the FPO field went from Finland to Utah for the USWDGC the next weekend. In 2027 the events around the USWDGC are in the US. | `no_fpo_points: []`. Keep the mechanism; it's cheap. |
| 19 | **Throw Pink returns**: FPO, PDGA A-tier, same week and venue as the USDGC (Oct 7–10, Winthrop). A draft qualifying document is attached. | Stays an odds-only side event (`config.SIDE_EVENTS`), now with an invitation-based field (below). |

#### JomezPro stops and the DGPT schedule (read 2026-12-19)

Read from <https://www.dgpt.com/schedule/> (2027 tab). An event is a JomezPro
stop when its own card carries "Watch on JomezPro". There are **seven**, and
they match the seven `jomez` rows in `data/schedule_2027.csv`:

| DGPT schedule | `schedule_2027.csv` |
|---|---|
| **Cherry Blossom Open** (Conyers, GA, Feb 26–28) | 270001 "Greater Atlanta Open", **renamed** |
| Blue Ridge Championship (Apr 9–11) | 270005 |
| Tulsa Open at POSTOAK (Apr 23–25) | 270007 |
| Morley Field Classic (May 14–16) | 270009 |
| Redwood Open at Brooktrails (May 28–30) | 270012 |
| Eagles Crossing Open (Jul 30–Aug 1) | 270021 |
| Discraft Greater Toronto Open (Sep 10–12) | 270027 |

Every other DGPT and Major card says DGN. Several cards carry a **2026**
"CHAMPIONS (JomezPro Series)" heading; that describes last year's winners,
not 2027's coverage, so a parser must read the "Watch on" line only.

The page disagrees with our PDGA-sourced schedule in places the spec must
follow:

- **"MVP Open x OTB" (270030) is listed as "Classic at Maple Hill"**
  (Leicester, MA, Sep 23–26). The USDGC document (Oct 28) still calls it the
  MVP Open; the DGPT page is newer. Anything matching it by name, including
  the 2026 code's MVP-Open-specific playoff logic and site copy, must stop
  doing so.
- **"Event TBA (European Elite Series)" (270018) is the Krokhol Open**
  (Siggerud, Norway, Jul 16–18), listed with DGN coverage.
- **The Latvian Open** (Riga, Sep 3–5, EuroTour) is on the DGPT page but not
  in `schedule_2027.csv`.
- **"European National Championship Weekend" (270020)** is in our file but
  not on the DGPT page.
- Small differences: Big Easy Mar 19–21 (the USDGC document says Mar 17–21);
  "Idlewild Open" (our "LWS Open at Idlewild"); European Open at Nol, Sweden.

Rule for the spec: **the DGPT schedule decides the Jomez flag, names and
dates; PDGA supplies tournament ids**, joined by date and city rather than
by name. `dgpt/tourplan.py`'s scrape of pdga.com/news/2027schedule is the
current source of `schedule_2027.csv` and is behind on these renames.

#### USDGC 2027 field (from "2027 USDGC Qualifying Information", revised 10.28.26)

The field is **invitational, not standings-gated**. A player is in by any one
of these routes:

1. **Every past USDGC champion.** In the current pro field that is Heimburg,
   Barela, Buhr, Klein, McBeth, Dickerson, Conrad, Sexton and Koling; older
   champions are on the list too.
2. **The top 10 of the 2026 USDGC**, with ties (10 names): Heimburg, Wysocki,
   Buhr, Robinson, Anttila, Ford, B. Williams, Sayer, McBeth, S. Schultz.
3. **Champions of other events.** These are amateur, masters, junior, deaf
   and college titles, plus the 2026 NADGT. Irrelevant to the pro standings;
   ignore them.
4. **Qualifying events**, the **top non-exempt finishers**, once per player
   ("competitors who are already USDGC-eligible will be excluded from the
   qualifying process", so spots pass down the results):
   - **Majors, 4 spots each:** Champions Cup, Pro Worlds, European Open.
   - **2 spots each** at DGPT, international and A-tier events. Those in our
     2027 schedule: Supreme Flight, Big Easy, Queen City, Blue Ridge, Tulsa,
     Austin, OTB, Cascade, European Disc Golf Festival, Eagles Crossing,
     Ledgestone, Great Lakes, Idlewild, Greater Toronto, GMC and MVP Open,
     plus EuroTour's RPM, Turku, European Championships and Pärnu.
   - There are 11 more A-tiers we don't simulate: Myrtle Beach and Las Vegas
     (both Nov 2026), La Mirada, Tallahassee, Mobile, Reidy Creek, 303, The
     Majestic, Greater Raleigh, Keeper of the Chains and Maine State.
5. **Monday qualifying, 5 spots** (Oct 4, at Winthrop).

**Not qualifiers**, though they're in our schedule:
- **DGPT stops:** Greater Atlanta Open, Morley Field Classic, Redwood Open,
  the European Elite Series TBA, and Doubles.
- **Women-only and after the USDGC:** the USWDGC, the playoffs and the Cup.

**What it means for the model:**
- **Most of the field is pre-set now.** Routes 1 and 2 are named players.
  They are the bulk of the top of the field, and every 2027 sim gets them
  for free.
- **Route 4 is a sequential, per-sim draw.** After each qualifying event in a
  simulated season, the top N finishers not already exempt or qualified earn
  a spot. That fits the existing per-event draw loop: it is the same shape as
  2026's GMC-performance path into the MVP Open, run over a list of events.
- **Unsimulated A-tiers, Monday qualifying and the non-pro champions** go in
  as a fixed count of "unknown" entrants. They fill the field but take no
  spots from modelled players, apart from an A-tier winner who is also a
  modelled player. Ignore that case at first.
- **Attendance:** a qualified player is assumed to play, as with the 2026
  playoff fields. The USDGC's 300-point major weight then lands only on the
  invited field, which is the point: the rate-based attendance model gets
  this event wrong in both directions (MODEL_IDEAS backlog).
- Spot counts per event and the qualifier list go in the season file. The
  document says "events and dates subject to change", so expect revisions.

#### Throw Pink 2027 field (from the *DRAFT* qualifying document, revised 10.28.26)

The same structure as the USDGC, for FPO, at half the spots:
- Past Throw Pink champions: Gannon, Allen, Handley, Lätt.
- The 2026 top 3: Handley, Scoggins, Salonen.
- A set of champion invites that **do not pass down** if the winner already
  qualified. Unlike the USDGC, this includes the **2027 U.S. Women's
  Champion (FPO)**, a pro route that must be modelled: the USWDGC winner in
  each sim.
- **2 spots** each at the three majors, **1 spot** at each event on the same
  DGPT / international / A-tier list.
- **2** Monday qualifiers.

It is an A-tier side event awarding no points, so it only moves the
odds-only Throw Pink tab, not the standings.

Sources: the two qualifying documents the owner supplied (USDGC "revised
10.28.26"; Throw Pink "*DRAFT*", same date). They are published Google Docs
that update in place, so check them again before the spec is filled in.



### 5b. Owner answers, 2026-12-19 (items 6–18)

Every rule here is a **2026 rule carried forward** until the DGPT publishes
2027's, so the spec should mark it `status: assumed`.

**Playoffs (6–10)**

- **6–7. Ivy Hill and Kansas City take 2026's two playoff rules, by role.**
  - **Ivy Hill (playoff 1) gets GMC's rule:** top 100 MPO / 50 FPO on
    points, filling to 120 / 60 if it doesn't fill.
  - **KC (playoff 2) gets the MVP Open's rule:** top 72 MPO / 36 FPO on
    points, plus the top 8 MPO / 4 FPO Ivy Hill finishers from outside that
    line.
  - The numbers come from `config.PLAYOFF_QUAL`. The spec keys them by
    playoff order, not by event.
- **8. Each playoff field is decided by the standings after the most recent
  event before it.**
  - Ivy Hill: the standings after the USDGC (Oct 10) for MPO, and after the
    last FPO points event for FPO.
  - KC: the standings after Ivy Hill.
  - This changes 2026's rule, where both gates read one snapshot taken after
    Pro Worlds. In the sim, each gate ranks the simulated table as it stands
    after the event before it, which is what `project.py` already does
    (audit §2.6, "possibly wrong" — it turns out to be right).
- **Early-invite waves are ignored for now.** Historically, players inside a
  line such as the top 30 have been able to sign up before the real cutoff.
  That almost never changes who ends up in the field, so it isn't modelled.
  2026's wave table (`REG_PHASES`) is not carried into 2027.
- **9. Both playoff results count, at 2026's playoff multiplier** (250 for a
  win).
- **10. A playoff win earns a Cup invite only where it did in 2026.** Same
  rule as last year.

**Powerball Cup (11–15): 2026 assumptions throughout**

- **11.** Standings cut top 28 MPO / 18 FPO; field 32 / 20.
- **12.** The four MPO / two FPO spots outside the cut go to the **final
  playoff's** top finishers from outside the cut. That is KC in 2027, in the
  role 2026's MVP Open held.
- **13.** The event-winner invite works as in 2026: same rule, same event
  classes.
- **14.** Starting strokes as in 2026: MPO −7 down to even, FPO −6 down to
  even (`config.CUP_START_STROKES`).
- **15.** Four rounds, Nov 4–7. The venue doesn't matter to the model.

**Ids and names (16–18)**

- **16. PDGA tournament ids.** Filled in where the PDGA has created the
  event; ids get backfilled as the rest appear. Searched 2026-12-19 across
  every tier and every page of A-tier results.

  | Event | PDGA id | PDGA tier | Name on PDGA |
  |---|---|---|---|
  | Cherry Blossom Open (Feb 26–28) | **109873** | A (Pro) | "Cherry Blossom Open" |
  | Blue Ridge Championship (Apr 9–11) | **109368** | A (Pro) | "DGPT/JomezPro - Blue Ridge Championship" |
  | Tulsa Open at POSTOAK (Apr 23–25) | **109619** | A (Pro) | "Tulsa Open at POSTOAK" (109620 "Tulsa Open" is the Pro-Am side, not ours) |

  - **Not created yet:** every Elite Series, Major, playoff and Cup event;
    the other four JomezPro stops (Morley Field, Redwood, Eagles Crossing,
    Greater Toronto); and the EuroTour A-tiers.
  - **Names aren't consistent:** only Blue Ridge carries a "DGPT/JomezPro"
    prefix, so names can't be trusted to identify a stop.
  - **PDGA tiers differ from ours:** the PDGA tiers the JomezPro stops as
    plain A-tier, matching 2026, where `cls=jomez` came from our schedule
    rather than from a PDGA tier.
  - Our file still uses placeholder ids (`270001`…). The spec adds a
    `pdga_id` field rather than overwriting those, so the projection's keys
    stay stable.
- **17. Doubles registration URL:** ask the owner once the PDGA has created
  the 2027 Doubles event, which always comes first.
- **18. Play-ins.** There will probably be one-day play-ins for several
  events. They are created late, so they can't be listed now. Instead, check
  each event's signup list weekly for placeholder entries naming a
  qualification spot, and size the play-in from those. This joins the
  MVP-roster logic as a "seats not yet assigned" input to the participation
  model.

**Also applied (2026-12-19):** `data/schedule_2027.csv` takes the DGPT
schedule's names:
- 270001 is now Cherry Blossom Open;
- 270018 is now Krokhol Open (Siggerud, Norway), the second European Elite
  Series stop, which the announcement left "to be announced";
- 270030 is now The Classic at Maple Hill.

`tests/test_project_2027.py` follows these names. `data/tourplan/events_2027.csv`
still carries the PDGA scrape's old names; it is rebuilt by
`python -m dgpt.tourplan`, so it has been left alone. (Since 2026-12-27 the
Tour planner takes its DGPT stops and majors from `schedule_2027.csv` itself
and only its other A-tiers from the scrape, so these names no longer reach
the page.) **Added 2026-12-20 (owner):**
the Latvian Open (270035, Riga, Sep 3–5) as a EuroTour A-tier, category 3
(150 for a win), and the European Open's location as Nol, Sweden. The
announcement counts three EuroTour A-tiers; with Latvia the DGPT page shows
four (RPM, Turku, Latvia, Pärnu), and the page is what we follow.

**Still open:** items 20 (tour-card list) and 21 (when to roll over).

---

## 6. What is published (checked 2026-12-09)

Searches of dgpt.com / PDGA announcements found the **calendar and the
postseason cadence, and nothing about qualification**:

- dgpt.com, "Announcing the 2027 Disc Golf Pro Tour Schedule"
  (<https://www.dgpt.com/announcements/2027-season-schedule/>): the USDGC
  enters the DGPT World Standings race for the first time, for MPO, "at the
  final Major of the year before the Playoffs begin"; "DGPT Playoffs at Ivy
  Hill · Lynchburg / Bedford County, VA · October 14 – 17"; "DGPT Playoffs ·
  Kansas City Wide Open · Liberty, MO · October 21 – 24"; Powerball Cup in
  Austin, Nov 4–7, venue to be announced.
- Ticket pages agree on the dates (<https://tickets.dgpt.com/event/2027-dgpt-playoffs-at-ivy-hill-r3csq5>,
  <https://tickets.dgpt.com/event/2027-powerball-cup-uqub97>), and the PDGA
  calendar (<https://www.pdga.com/news/2027schedule>) lists the events.
- **Not found:** any 2027 points table, playoff qualification counts,
  standings snapshot rule, Cup field size, wildcard / performance path, seed
  ladder, or event-winner invite rule. The 2026 Cup page said the wider
  format review would be announced "later this year, for 2027"
  (quoted at `how-it-works.html:222-223`); no such announcement turned up.

**Read in full, 2026-12-19** (dgpt.com is now reachable from this
environment). The announcement confirms the following, and still says
nothing about playoff qualification, Cup field size, the seed ladder or
invites:

- **GMC and "The Classic at Maple Hill (formerly the MVP Open)"** stay on the
  schedule as **DGPT+** events, no longer playoffs.
- **Kansas City Wide Open is "upgraded to Playoff status".** The Ivy Hill
  playoff is run with the Ledgestone team at Ivy Hill Golf Club, Forest, VA:
  four days, ahead of KC.
- **The Elite Series opens with the Supreme Flight Open** in mid-March, so
  the Cherry Blossom Open (Feb 26–28) is a JomezPro-only stop before it.
- **The EuroTour becomes a season-long points race**, May–September: the
  European Open, two DGPT Elite Series events (European Disc Golf Festival
  plus one "to be announced soon"), the European Championships (EuroTour
  points for the first time), three EuroTour A-tiers, and designated
  National / Regional Championships. It ends at the Pärnu finale, and 2028
  Full and EuroTour Cards still come from the final standings. This bears on
  `season2027.ET_CARDS` and the EuroTour tab.

Caveats on this section (as of 2026-12-09, now superseded for the
announcement itself): the quotes above came from search-result extracts.
Direct fetches of dgpt.com and discgolf.ultiworld.com failed (those hosts
are not reachable from the session that wrote this note), so the pages were
not read in full and a qualification section further down the announcement
cannot be ruled out. Read the announcement before filling section 5. One
search result was this site's own `how-it-works.html`; it is a model
description, not a source.


---

## 7. What shipped (2026-12-19)

The pipeline half of the rollover, following §4.2's order. `config.SEASON` is
2027; the next daily refresh builds the 2027 schedule and publishes a
preseason 2027 forecast.

| §4.2 step | shipped as | audit items closed |
|---|---|---|
| 1 season spec | `data/seasons/2026.json` + `dgpt/season.py`; `config.use_season()` re-exports it under the old names. `tests/test_season.py` pins it to the old literals; `tests/test_golden_2026.py` pins three tiny-world bundles and the projection byte-identical (every pre-existing field) | 1-20 (as data) |
| 1b 2027 spec | `data/seasons/2027.json`: §5a/§5b by role, every block `status: assumed` with a `why`, emitted as `meta.season_spec.assumed` | 67-69 |
| 2 2027 world | `tests/world_2027.py`, `tests/test_rollover_2027.py` (calendar build, Ivy Hill / KC, GMC as DGPT+, MPO-only USDGC, FPO-only USWDGC -> Throw Pink, doubles and placeholder with no 2026 ids, preseason, end-to-end refresh) | 97 |
| 3 roles | `season.roles()` raises on a misfit. simulate: playoffs, Cup, doubles, Worlds by role; routing by pool (no `else`); banked invites by class; majors array widens; live Cup by role. fields: phases by role, `after_role`; 2027 lists final only once the event before is banked (per division). asis perf source, snapshot `signed`, movers signups by role | 6-9, 32-39, 44, 46, 49, 54, 55 |
| 4 schedule | `schedule.build` dispatches on `schedule.mode`. 2026 `pdga_listing` unchanged, rules from the spec. 2027 `calendar`: the DGPT calendar decides names, dates, classes, Jomez; PDGA ids linked by date + tier + half the name, never a guessed tie; unlinked events keep a 2700xx placeholder id (never fetched, never banked, a red invariant once started). Live file `data/schedule_live_2027.csv`; the calendar `data/schedule_2027.csv` (+ `pdga_id`) is never overwritten. EU group from the calendar's tour | 10, 11, 18, 21-23, 42 |
| 5 one engine | `dgpt/postseason.py`: the ladder (gate, fill, perf path, signup list, banked result) and the Cup perf path; simulate and project both run it (projection golden byte-identical) | 73 (engine), 71 |
| 6 export | generic fields added, legacy kept and filled by role (below) | 52 (schema) |
| 7 history | `snapshot.history_path`: 2026 keeps `history_<div>.csv` (untouched), 2027+ `history_<div>_<season>.csv`; evaluate / scorecard / movers / ratingdrift read by season | 56 |
| 8 mechanics | `refresh` survives an empty table (#59) and projects 2027 from the frozen 2026 table (#60, What-if and EuroTour unchanged); `validate` skips (said so) preseason and while StatMando shows another season (#61), URL from the spec; cache key by season (#93); ratings read the previous year under a thin new one | 59-61, 93 |
| 9 flip | `config.SEASON = 2027`; `data/schedule_live_2027.csv` committed for the gate | — |

Also new: `dgpt/priorseason.py` + `data/seasons/final_2026_{mpo,fpo}.json`
(frozen from the published 2026-12-18 bundles: 689 MPO / 209 FPO rows) — the
preseason roster, the prior-season participation base, and the projection's
table. Invitational fields (spec `invitationals`): the USDGC field is
exempt names + top non-exempt finishers at each listed qualifier, in date
order, banked or per sim (44 unmodelled entrants counted, not drawn); Throw
Pink the same at half the spots plus the USWDGC champion, published as
`players[].invites`.

### Export fields (the site reads `export.py`)

Kept, now filled by role: `gmc_tid` / `mvp_tid` (2027: Ivy Hill / KC),
`gmc_cut`, `gmc_fill`, `mvp_cut`, `mvp_perf`, `gmc_signups`, `mvp_signups`,
`gmc_field_set`, `mvp_field_set`, `reg_phases.gmc` / `.mvp` (empty in 2027),
`dbl_tid`, `worlds_tid`, players' `p_gmc`, `p_mvp`, `p_gmc_cut`, `p_mvp_cut`,
`p_mvp_qual` (Cup spot via the final playoff), `reg_gmc`, `reg_mvp`.

Added: `meta.season_spec {season, status, assumed[]}`, `meta.preseason`,
`meta.playoffs[] {role, legacy, tid, name, short, start, end, completed,
placeholder, cut, fill, perf_from, perf_spots, signups, field_set}`,
`meta.championship {tid, name, short, perf_from, cut, field_size, rounds}`,
`meta.invitationals {key: {label, tid, points, unmodelled, exempt, signups,
field_set}}`, `meta.prior_season`; `players[].playoffs {role: {p_field,
p_cut, reg}}`, `players[].invites {usdgc|throw-pink: p}`, `players[].prior
{rank, points}`; `schedule[].short`, `schedule[].placeholder`;
`events[].short`, `events[].placeholder`.

### Deferred

- **Site copy** (§2.7, #77-#90): columns and chips still say GMC / MVP, and
  how-it-works states the 2026 rules. The data is right; the labels are the
  site's (`meta.playoffs[].short`). A placeholder tid must not be linked to
  pdga.com (`schedule[].placeholder`).
- **The "2027" projection** keeps generating: the What-if tab reads its
  `meta.whatif` and the EuroTour tab shares its engine. Its own tab duplicated
  the live forecast and was removed (2026-12-28); retire the bundle once
  What-if reads the live one.
- **EuroTour tab vs §6**: it models the published categories, but its roster
  is still the 2026 DGPT table's Europeans (domestic-only players missing),
  the Latvian Open is now in the calendar (2026-12-20), "designated" nationals are
  assumed to be every federation, and it projects from 2026 rather than
  banking 2027 EuroTour results. Not rebuilt. Its score model is the DGPT's in
  full since 2026-12-29 (MODEL_IDEAS §9).
- **Play-ins (#12, #38, §5b 18)**: no 2027 play-in is modelled; the weekly
  "qualification spot" placeholder check on signup lists is not built.
- **Doubles registration URL (§5b 17)**: ask the owner when the PDGA lists the
  2027 Doubles (`events.doubles.reg_url`).
- **Unmodelled invitational entrants** are counted, not drawn as opponents
  (the USDGC's 44 are mostly below the modelled field, so places move little).
- **Early-invite waves** (§5b) not modelled, by the owner's choice.
- **Tour cards**: cohort priors still read the 2026 lists (#43, §5 item 20);
  the tour-card status dots are another branch's `dgpt/tourcards.py`.
- **Participation weighting**: the 2026 season counts at full weight for all
  of 2027 (no decay).
- **swings / live odds**: `swings.json` is per season (empty until a 2027
  event is live); `liveodds.json` keeps showing the last 2026 event until one.
- **StatMando's 2027 URL** is unknown (statmando.com was not reachable from
  here); `validate.statmando_url` takes `{season}` once it is.

