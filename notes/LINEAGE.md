# Data lineage — where every element enters, rests and meets

A map of the whole system's data, traced from the source at main @ 2c444b9
(2026-12-25), and the streamlining backlog that came out of tracing it. Read
this when you change where data comes from, where it is kept between runs, or
who reads it. Line references are to that commit; they drift, the reasoning
should not.

Nothing here was run against live sources. Item 1 was confirmed against
`predictions/outcomes.json`, and item 13 by searching `docs/` and `dgpt/` for
every exported meta key.

## The map, in one picture

Data moves top to bottom. Dashed (`- ->`) arrows are read back on the *next*
run; everything else happens within one refresh.

```
ENTERS        PDGA REST (events, player-statistics, players)   PDGA live scoring
              PDGA event pages (signups; results: at-event ratings, age divisions)   Disc Golf Scene (doubles, 2026 only)
              StatMando (rankings, card lists; player event histories: ageest, by hand)
              pdga.com/news, Nominatim, OSRM (by hand)
              PDGA Live hole maps (assets.pdga.com), caddie books (dgpt.com -> Google Drive),
              Tesseract's English data (GitHub): dgpt.media, by hand
              people: DGPT announcements, owner edits, browser captures, credentials,
              Ultiworld's Pro Worlds age list (pasted in by hand)
                 |
KEPT BY HAND  seasons/<year>.json, base_curves_2025.csv, schedule_2027.csv,
              tourcard_2026_<div>.csv, known_fields.json, flagged_snapshots.csv,
              tourcards_2027/{rules.json, europe_standings_*}, tourcards_2028/rules.json,
              euro_starts.csv, atier_starts.csv (PDGA live scoring, by hand), simulate.py constants,
              docs/js/seasons.js, docs/archive/2026/, player_ages.csv,
              player_age_{evidence,estimates}.csv (python -m dgpt.ageest build),
              player_age_overrides.csv, hole_attributes.csv (empty until someone fills it in),
              lie_strokes.csv (python -m dgpt.lies, from data/archive/*/throws.csv; lies.py reads it
              for a live event when the score model has `lies` on),
              hole_meta/staged_attributes.csv (on trial; dgpt.media writes it, only
              lab/holeaudit.py reads it), media/{caddie_books,hole_visual_meta}.csv
              (dgpt.media's index of books and the rules as printed; nothing reads them yet)
                 |
FETCHED       live_api (normalize, cache; the lie off each round-sheet row)  schedule.build  ratings  refresh_official
              gates: any_live -> livecheck (stdlib, decides whether to refresh)
                 |
BETWEEN RUNS  schedule_live_2027.csv  side_events_2027.csv  current_ratings.json
              player_countries.csv  official_<div>.csv  live_signature.txt
              final_2026_<div>.json  schedule_2026.csv  tourplan/*
              CI cache (evictable): results/, live/, flight/, amplan_events.json,
              events_<year>.json
                 |
COMBINED      points engine, fields, standings.compute, banked, postseason ladder,
              record (data/archive/ -> rating lag -> model ratings, when the score model has a lag),
              asis, Cup live model, tourcards.annotate, ageest.annotate (players[].age)
                 \______________________ simulate.run ______________________/
                                          project.run + whatif (daily only)
                 |
WRITTEN       export  snapshot.record  liveodds.record  oddslog.record
              countries.backfill
              capture (ratings archive, round quality, round archive)
              invariants  validate  tourplan.export  amplan.build
                 |
RECORDED      docs/data/<div>{,.core,.detail}.json, dgpt_/et_<div>.json,
              tourplan.json, amplan.json  | predictions/history_*, data/live_odds.csv,
              data/live_odds_log/<season>/,
              ratings_archive.csv, round_quality.csv, data/archive/<season>/
              | cache/invariant_violations.txt
                 |
RE-READ       movers -> feed   liveodds.write_json   swings   scorecard
                 |
PANEL FILES   movers.json  movers.xml  liveodds.json  swings.json  scorecard.json
              odds/<tid>-<div>.json (pastodds, from live_odds_log/)
              hole_swings.csv  outcomes.json
                 |
SHIPPED       site branch (whole docs/ tree, force-pushed) - -> carried back into
              the live loop; season-end bundles - -> final_2026, card facts, archive
                 |
READ BY       forecast table, row what-if, What's left, Event odds, swings, movers,
              Scorecard, 2027 / EuroTour, What-if, planners, 2026 archive, RSS, CI
```

The forecast's data meets in one place, `simulate.run`. The planners
(`tourplan`, `amplan`) share nothing with the forecast but the site branch and,
since 2026-12-27, the 2027 calendar: `tourplan` reads its DGPT stops and majors
from `schedule_2027.csv` and `schedule_live_2027.csv`. Their map and home finder
read `docs/geo/`, static files built by hand (`dgpt/geodata.py`).

## Where it rests

| how long it lives | what |
|---|---|
| tracked on main, written by the daily workflow | `data/archive/<season>/throws.csv` (PDGA's throw feed, `python -m dgpt.throws`, a step after the publish; earlier seasons by hand; read only by `dgpt/lab/`) |
| tracked on main, built by hand once a season | `rookies_<season>.csv` (`python -m dgpt.rookies build`: tour starts and rookie years before the season, from the archive, PDGA results pages and StatMando's Tour Card and rookie lists) |
| tracked on main, written by the pipeline | `schedule_live_<season>.csv`, `side_events_<season>.csv`, `current_ratings.json`, `player_countries.csv`, `player_pool.csv` (names and countries of rated players, off the ratings sweep), `tourcards_2027/official_<div>.csv`, `live_signature.txt`, `predictions/history_*`, `live_odds.csv`, `hole_swings.csv`, `ratings_archive.csv`, `round_quality.csv`, `data/archive/<season>/{events,layouts,rounds,event_ratings}.csv`, `predictions/model_changes.csv`, `predictions/outcomes.json` |
| tracked on main, frozen or kept by hand | everything under *kept by hand* above (including `lie_strokes.csv`, `euro_starts.csv`, `atier_starts.csv`, `sponsors.csv` (disc sponsors by season, from Ultiworld Disc Golf, Disc Golf Fanatic and Innova), `player_ages.csv` and the `player_age_*.csv` files), plus `final_2026_<div>.json`, `schedule_2026.csv`, `tourcards_2027/facts_<div>.json`, `data/tourplan/*`, `tests/fixtures/payloads/` |
| in the code | the score models in `scoremodel.py` (numbers from `calibrate` and the lab), `LIVE` in `seasons.js` |
| CI cache, one Actions entry per ISO week, evictable | `data/cache/{results,live,flight}/`, `amplan_events.json`, `events_<year>.json` (finished years, for the planners' likely repeats), `pdga_session.json`, `ratings_fetch_stamp`, `invariant_violations.txt` |
| site branch, regenerated, then the reader's service worker | everything in `docs/data/` |
| git history | every version of `current_ratings.json` |
| written, never read | `data/standings_<div>_<season>.csv`, `results/<season>/projections_<div>.csv` |
| documented, missing | `data/overrides/fields.csv` |

## Elements that enter more than one way

Most elements have one door. These have several, and each is a place where the
precedence is decided in code rather than written down:

- **Rating:** player-statistics, the round sheet's `Rating` (the rating held
  when the player played), the registration roster, `known_fields.json`.
- **Who plays:** PDGA Live's staged roster, the event page's signup list, DGS
  (doubles), `known_fields.json`, `data/overrides/fields.csv`.
- **Player identity:** PDGA numbers on every live sheet, but *names* in the
  2026 tour-card list, StatMando's card lists and StatMando's rankings.
- **2027 events:** the DGPT calendar (`event_id` 2700xx + pinned `pdga_id`),
  the PDGA REST listing (`tournament_id`), the tour planner's scrape (no id).
- **The live season:** `config.SEASON` and `seasons.js` `LIVE`.

---

## Backlog

Grouped by what goes wrong if it is left. None is urgent before the first 2027
event (2027-02-26) except 1–3, which change what the site shows.

### Fix first — the site says something it shouldn't

#### 1. The scorecard grades the playoff points cut and calls it the field *(fixed 2026-12-27: relabelled)*

`snapshot._rows` writes the history's `p_gmc` / `p_mvp` from `res.p_gmc`, which
is P(inside the points cut) (`dgpt/snapshot.py:99`). `export` gives the
bundle's `p_gmc` the other meaning, P(in the field), and moves the cut to
`p_gmc_cut` (`dgpt/export.py:99–101`); the site's playoff column shows the
field. `scorecard.MARKETS` grades the history column as "GMC field" and "MVP
Open field" (`dgpt/scorecard.py:72`), and the 2026 outcomes it recorded are
exactly 100 / 50 and 72 / 36 players: the points cuts, not the fields, which
filled to 120 / 60 and added 8 / 4 performance spots. `evaluate.py` already
describes the same column as the points gates.

*Suggested:* give each probability one name on both sides of export — rename
the history columns `p_gmc_cut` / `p_mvp_cut` and add the field probabilities
as new columns, or relabel the two markets "inside the points cut".
`outcomes.json` is write-once by design, so 2026's two playoff markets need a
new label, not a regrade.

*Done:* relabelled. The markets are "GMC points cut" / "MVP Open points
cut" (2027: "<playoff> points cut"), and the docstrings say what the history
column is. No column was renamed, so nothing that reads the history changed;
grading the *field* would need the field probability recorded as its own
history column first, which is still open.

#### 2. A panel that fails in the daily run is deleted from the site *(fixed 2026-12-27)*

`publish-site.sh` force-pushes the whole `docs/` tree and merges nothing. The
live loop and *Publish docs* restore `docs/data` from `site` first
(`live-refresh.yml:108`, `publish-docs.yml:58`); `refresh.yml` does not. The
daily run is the only one that regenerates the projection, tourplan and amplan
bundles, so a projection that throws — caught on purpose by
`refresh.project_season`, whose docstring promises "the previously published
bundle stays up" (`dgpt/refresh.py:86`) — empties the 2027, EuroTour and
What-if tabs until the next good run. The same goes for `scorecard.json`,
`swings.json` and `movers.xml`, whose writers also swallow their failures.

*Suggested:* add the live loop's carry-across step to `refresh.yml`, before the
refresh, so a stage that fails leaves yesterday's file in place.

*Done:* `refresh.yml` restores `docs/data` from `site` before the refresh. The
cost: a file the pipeline stops writing is now never dropped by a daily run;
retiring one means deleting it from `site` by hand.

#### 3. The public scorecard grades days already flagged as wrong *(fixed 2026-12-27)*

`predictions/flagged_snapshots.csv` marks 2026-07-24 to 07-26 (unpaired
doubles rosters), and every history row carries `checks`. Only the `evaluate`
CLI reads either (`--exclude-flagged`, `dgpt/evaluate.py:61`).
`scorecard.grade` reads neither, so those three days count in every 2026
market on the Scorecard tab.

*Suggested:* reuse evaluate's exclusion inside `scorecard.grade`, and say on
the tab which days were left out.

*Done:* `scorecard._trusted` drops `evaluate.flagged_dates` from resolution and
grading, and the card lists them (`excluded`), which the tab prints. The
archived 2026 `scorecard.json` was regenerated (archive `rev` 2): every 2026
market moved in the fourth decimal of Brier, by under 0.01 of skill.

### Streamline — one fact with more than one copy, reader or name

#### 4. Players are joined by name in four places

`tourcard_2026_<div>.csv` has names only (read by `fields` for the tour-card
cohort and by `tourcards` for prior holders); StatMando's official card lists
are keyed by name and slug (`tourcards`); invitational qualifiers fall back to
normalized names (`dgpt/simulate.py:1109`); and `validate` meets StatMando on
exact, unnormalized names (`dgpt/validate.py:116`), so a spelling variant
becomes a warning instead of a check.

*Suggested:* resolve names to PDGA numbers once, when a list is captured (a
`pdga_number` column, plus a small alias file for misses), and join on numbers
from there on.

#### 5. A rating comes in four ways, and three places choose between them

`standings.compute` prefers official, else the last event's
(`dgpt/standings.py:119`); `simulate._build_roster` prefers official, else the
roster's (`dgpt/simulate.py:243`); the play-in builder repeats it
(`dgpt/simulate.py:991`).

*Suggested:* one `ratings.resolve(pdga, fallback)` with the order written down
once.

#### 6. The schedule CSV is the bus between stages *(fixed 2026-12-27: the run context)*

`schedule.build` returns its rows, but 15 modules call `schedule.load()` again
(18 call sites); `points` keeps a class cache that must be cleared by hand
after each build; `simulate._prior_rows` re-implements the CSV parser for
`schedule_2026.csv` (`dgpt/simulate.py:347`); and `schedule_2027.csv` is
parsed by two loaders (`schedule.load_calendar`, `schedule.py:133`, and
`season2027.load`, `season2027.py:85`).

*Suggested:* build a run context once per refresh — schedule rows, roles,
ratings, standings — and pass it down; keep one reader per file.

#### 7. Standings are computed twice per division in every refresh *(fixed 2026-12-27)*

`refresh` computes the table and hands it to `banked` (`dgpt/refresh.py:150`);
`simulate._build_roster` calls `standings.compute` again
(`dgpt/simulate.py:218`), re-reading every cached result and asking for doubles
pairings again. `validate` and `banked.run_checks` compute their own copy,
which is right for checks meant to stand apart.

*Suggested:* pass the refresh's table into `simulate.run`.

*Done (with item 6):* `dgpt/context.py`. refresh builds one `Context` after
`schedule.build` (the schedule as written, the odds-only events, the live
sets, the roles, each division's standings table, computed once) and passes
it to every stage; a stage called alone builds one from disk. Measured on one
refresh: live-schedule reads 22 → 2 (the build's own, the context's), odds-only
reads 7 → 2, standings computes 6 → 2, and every published file, projection
CSV and tracked-state row identical to the run before it, timestamps aside.
`simulate._prior_rows` now uses `schedule.load(path)`, though the frozen 2026
schedule is still read once per use (six times a refresh); season2027.load still
parses `schedule_2027.csv` on its own.

#### 8. Two playoff schemas ride in every bundle and in the history

The flat 2026 names (`p_gmc`, `p_mvp`, `reg_gmc`, `gmc_tid`, `mvp_perf`, …)
are filled by role with 2027's Ivy Hill and Kansas City, beside the generic
`meta.playoffs` and `players[].playoffs[role]`. `forecast.js`,
`movers.signup_tids` and scorecard's `FIELD_TID` still read the flat names, and
the 2027 history file names its columns after 2026's events. Sequence with 1.

*Suggested:* move the readers to the role-keyed fields, then retire the flat
names slowly, as `dgpt/CLAUDE.md` asks.

#### 9. movers rebuilds a snapshot row from the bundle

`movers._live_endpoint` (`dgpt/movers.py:127`) re-derives `registered` and
`signed` from the bundle and says it "mirrors snapshot._rows": one row shape
built by two functions from two sources, `SimResult` and the exported JSON.

*Suggested:* expose one row builder and call it from both.

#### 10. Published files are read back as pipeline input

`movers`, `feed` and `scorecard` re-read `docs/data/<div>.json` in the run that
wrote it, which is the main reason the whole bundle is still written beside
core and detail. A change made for the site can then break a pipeline stage.

*Suggested:* hand the bundle dict to those stages in memory; keep the file as
the site's fallback only.

#### 11. The live season is set in two places

`config.SEASON = 2027` (`dgpt/config.py:23`) and `LIVE = 2027`
(`docs/js/seasons.js:24`), and `publish-site.sh` greps `seasons.js` with a
regex for archive paths. Every bundle already carries `meta.season`.

*Suggested:* let the site take the live year from the bundle, or generate
`seasons.js` at publish time.

#### 12. A ratings archive nothing reads

`ratings.archive` appends every change to `data/ratings_archive.csv` for the
offseason drift fit, which was retired on 2026-12-28. It is the only dated
record of the whole ratings pool. `round_quality.csv`,
captured for the SD fit, is also read only by tests, and `calibrate`'s only
input is the evictable sheet cache.

*Suggested:* wire `round_quality` into `calibrate`, or stop capturing it. Since 2026-12-27 the round archive
(`data/archive/<season>/`, `dgpt/archive.py`) is the durable copy of every
banked event's sheets, so `calibrate` should read it rather than the cache.

### Tidy — dead weight and loose ends

#### 13. Exported or written, never read

Bundle meta that nothing in `docs/` or `dgpt/` reads: `top_n_finishes`,
`playin_tid`, `invitationals`, `prior_season`, and `season_spec` — the list of
2027's assumed rules, which the live forecast never shows although every one
of its rules is an assumption. `data/standings_<div>_<season>.csv`
(`standings.write_csv`) and `results/<season>/projections_<div>.csv`
(`simulate.write_csv`) are written every refresh and read by nothing.

*Suggested:* show `meta.season_spec` on the forecast, as the projection tabs
show `meta.notes`, or stop exporting it; drop the two CSV writers.

#### 14. The points curve is built in three places

`points.assign_points`, `simulate._curve_vector` and `export.curve_vector` each
extend the curve past place 144, and export's docstring says "all three have to
agree". `banked`'s separate copy is deliberate and should stay.

*Suggested:* derive the simulate and export vectors from `points.event_curve`.

#### 15. The daily Am planner runs on the prototype module

`amplan.build` imports `pull` and `calibrate` from `tourscan.py`
(`dgpt/amplan.py:113, 131`), which describes itself as a read-only prototype.
The weekend rule is written three times: `tourplan.weekend_index`,
`amplan.weekend_ord`, `tourscan.weekend`.

*Suggested:* move the pull, the drive-time fit and the weekend rule into a
small shared module.

#### 16. The cheap change-check can write tracked state

`livecheck.signature` asks `ratings.signature_component`, which calls
`refresh_if_stale` (`dgpt/ratings.py:89, 139`): once the 6 h stamp is old it
sweeps player-statistics and may rewrite `current_ratings.json` before any
refresh has decided to run. When a refresh fails, the loop restores only
`live_signature.txt`.

*Suggested:* hash the file as it stands in the gate, and leave the sweep to
refresh.

#### 17. Season and run state live in mutable globals *(JOMEZ_TIDS deleted 2026-12-27; the rest open)*

`config.use_season` rewrites about 30 module globals and re-runs hooks that
move module-level paths (`dgpt/config.py:120`). `schedule.build` fills
`config.JOMEZ_TIDS` in three places (`schedule.py:110, 241, 277`) and nothing
reads it; `points` reads classes from the CSV instead.

*Suggested:* delete `JOMEZ_TIDS`; pass a Season object rather than switching
globals (pairs with 6).

#### 18. Two roster fallbacks with opposite precedence, one of them missing

`data/overrides/fields.csv` is documented as outranking the published list
(`dgpt/fields.py:4`, `:27`), but the directory does not exist;
`data/known_fields.json` ranks below both live sources, has a different shape,
and holds only 2026 Pro Worlds (97344).

*Suggested:* one overrides file with a precedence column (pin or fallback),
cleared of past seasons.

#### 19. Three copies of the 2027 calendar with no shared key

The DGPT calendar (`schedule_2027.csv`), the PDGA REST listing, and the tour
planner's scrape of pdga.com (`data/tourplan/events_2027.csv`, no id at all),
so a planner event can't be linked to the forecast or to its PDGA page.

*Suggested:* carry the PDGA `tournament_id` into `events_2027.csv` from the
REST listing, which has every sanctioned event.

*Partly done 2026-12-27:* the planner's DGPT stops, majors and JomezPro stops
now come from the calendar, with the PDGA ids the refresh links in. The other
A-tiers are still the scrape's, with no id.

#### 20. Names and docstrings that outlived the rollover

`sideodds`' docstring points at `side_events_2026.csv`; `project.py` says
"simulate.py forecasts 2026"; the Cup's live model (`sideodds.cup_stats`) lives
in the module for events with no points; `tourcards` hardcodes
`tourcards_2027/` and `tourcard_2026_<div>.csv` (`dgpt/tourcards.py:49, 180`)
while `fields` reads the card list's path from the season spec.

*Suggested:* a rollover sweep, and move `cup_stats` next to simulate's live
path.
