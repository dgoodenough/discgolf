# dgpt/ — the pipeline

Python, stdlib plus numpy. Reads the PDGA API and PDGA live scoring, computes
points and standings, simulates the rest of the season, and writes the JSON
bundle the site reads.

## The run

`python -m dgpt.refresh` is the orchestrator, and the order matters:

```
schedule.build()        the season's points-eligible events, from the PDGA API
  -> points.refresh_classes()
invariants.live_violations()   ingest checks, early: they gate the snapshot
standings.compute()     per division, from banked results
  -> banked.check_division()   recompute each banked event, diff the table
  -> simulate.run()     the Monte Carlo
     -> export.export()     docs/data/<div>{,.core,.detail}.json  <- the seam with docs/
     -> snapshot.record()   predictions/history_*.csv <- the scorecard,
                            skipped for a division with any violation
     -> liveodds.record()   the live win-probability series
     -> sideodds.record()   the same, for no-points events (USDGC, Throw Pink)
  -> project.run()      the experimental 2027 / EuroTour tabs
     -> whatif.Kit         the drop-in summary the What-if tab reads
movers / feed / liveodds.write_json()
swings.write()          data/hole_swings.csv + docs/data/swings.json, never fatal
scorecard.write_json()  predictions/outcomes.json + docs/data/scorecard.json, never fatal
capture()               data/ratings_archive.csv, data/round_quality.csv:
                        append-only offseason records, never fatal
tourplan.export()       docs/data/tourplan.json, offline, never fatal
amplan.build()          docs/data/amplan.json: every sanctioned amateur event
                        from the PDGA API (~1 min), never fatal, daily only
invariants.run_checks()   the marker: live keys + banked keys
```

`--resnapshot` replaces today's snapshot block instead of keeping the day's
first write (also the `resnapshot` input on the *Refresh forecast* dispatch):
the correction for a day recorded mid-incident. `python -m dgpt.banked` runs
the banked-points cross-check alone (exit 1 on disagreement); `validate` runs
it before the StatMando diff. `python -m dgpt.evaluate ... --exclude-flagged`
drops snapshots recorded `checks=unchecked` or listed in
`predictions/flagged_snapshots.csv`.

`tourplan.py` is the one stage that does its network work out of band.
`python -m dgpt.tourplan` (by hand, when the PDGA updates the 2027 schedule)
scrapes pdga.com/news/2027schedule, geocodes new towns with OpenStreetMap
Nominatim and rebuilds the road-time matrix with the public OSRM server, all
into tracked files under `data/tourplan/`. The refresh only re-encodes those
files. Eligibility the PDGA table under-labels (women-only, juniors-only
events listed plain "Pro/Am") is corrected in
`data/tourplan/eligibility_overrides.csv`. Known gap: masters (40+) events are
excluded outright; planning a masters tour needs a masters division here and
on the page.

`amplan.py` is the Am planner's bundle: every sanctioned event open to
amateurs in the US and Canada for this season and next, pulled month by month
from the PDGA REST API (which carries coordinates, so no geocoding). The last
good pull is cached in `data/cache/amplan_events.json` — the daily workflow
restores that directory — so a failed pull re-exports yesterday's events. Drive
times there are a straight-line fit to the Tour planner's OSRM matrix.
`tourscan.py` is the prototype scan that measured all of this (run by
`.github/workflows/tourscan.yml`, read-only).

`whatif.py` is a summary of a projection rather than a stage of one: it rides
along with `project.run` and reduces the 2027 DGPT standings ladder, both
playoff gates and the Cup seed profile to a ~25 KB block in `meta.whatif`, so
the browser can rank an invented player against the field without re-simulating
it. Its docstring is the argument for why quantiles are enough. It is emitted
only for a tour with a postseason — the EuroTour bundle carries none.

`asis.py` rides along with `simulate.run` the same way: while an event is live
it freezes it where it stands (`live_api.counted_standing`: complete rounds in
full, a round in progress only on the holes every player has completed),
banks that through `points`, and re-ranks the season — `meta.as_is` and
`players[].as_is`, the site's "If over now" column. A side panel: `asis.run`
swallows its own failures, so it can never cost the forecast a publish.

`sideodds.py` is the odds-only path for events that award no points
(`config.SIDE_EVENTS`). They live in their own `data/side_events_2026.csv`,
never the points schedule, so standings, movers, the scorecard and
`validate` cannot see them; they share only the score model. The live loop's
gates ask `sideodds.any_live()` (points events or these). `sideodds.record`
swallows its own failures, like `asis.run`.

`scorecard.py` is `evaluate` run on every refresh: once a market is decided
(standings final, a playoff field published and played, the Cup played) it
records who it happened for in `predictions/outcomes.json`, never rewriting a
recorded market, then grades only the snapshots taken while that market was
still open, against the naive "if the season ended today" forecast.
`swings.py` cuts the biggest single-hole win-probability swings out of
`data/live_odds.csv` into `data/hole_swings.csv`, which keeps an event's top
swings after `liveodds.KEEP_EVENTS` prunes it — that ledger is the season
leaderboard. Both swallow their own failures, like `feed.write_feed`.

`tourcards.py` is the Tour Card dot beside each name: guaranteed / unknown /
unlikely for next season's card, with a one-line reason. Deliberately not a
model — a lookup of the DGPT's published routes
(`data/tourcards_2027/rules.json`, with source URL and date) against frozen
final-season facts. `python -m dgpt.tourcards build --bundle-dir DIR` (by hand,
once the season is final) derives `facts_<div>.json` from the final bundles
plus a few PDGA live-API calls (the previous Cup's field, majors outside the
points schedule); the DGPT Europe standings are a hand-captured snapshot
(`europe_standings_2026_<div>.csv`, from dgpt.com — that page needs a browser).
"Guaranteed" only when a route is met by final data; Europe displacement is
computed so it can only err towards "unknown". The export hook is one line,
`tourcards.annotate(bundle, division)`, which never raises and leaves the
fields out on failure. Next offseason: new rules file, rebuild the facts.

Supporting modules: `pdga_api` (authenticated REST, needs `.env`), `live_api`
(public live scoring, no auth), `ratings`, `fields` (who plays what),
`config` + `points` (the 2026 rules), `calibrate` (refits the score model),
`evaluate` (the grading functions; `scorecard` publishes them), `banked` (the
fetch-free points cross-check), `roundquality` (per-round withdrawal summary), `ratingdrift` (offseason
rating-drift fit; its sampler runs only when `season2027.RATING_DRIFT` is on).

## Rules

- **`dgpt/export.py` is the schema.** It is the only contract with `docs/`.
  Changing a field there means changing the site in the same commit — and the
  site is served from the last *published* bundle, so removing or renaming a
  field breaks the live page until the next refresh lands. Add fields; retire
  them slowly.

- **Standings must match StatMando exactly.** They administer the official
  points. `python -m dgpt.validate` diffs them and exits 1 on any mismatched
  total; CI runs it after every refresh. A points change that makes them
  disagree is wrong until proven otherwise. (Name-only spelling mismatches are
  warnings, not failures.)

- **Nothing in the publish path may block the publish.** The guards run
  *after* the data commit and turn a problem into a red CI run rather than a
  stale site: `validate` exits non-zero, `invariants` writes
  `data/cache/invariant_violations.txt` for the workflow to read (and
  `banked` writes its keys into the same file). What a violation *does*
  withhold is the day's prediction snapshot — a missing day is cheaper than
  a wrong one. Keep that
  posture — a check that can wedge the pipeline is worse than the bad number
  it was meant to catch.

- **`project.py` is deliberately separate from `simulate.py`.** The live 2026
  forecast is the product and republishes every fifteen minutes during play;
  it must not grow a "no results yet" mode. They share what must not fork —
  the score model, the points curves, the participation model, the ranking
  helpers — and nothing else. Every assumption the forward projection makes
  lives in `season2027.py`, is emitted in `meta.notes`, and is rendered above
  the numbers on the page, so the page cannot drift from what the code did.

- **An experimental tab never fails the run.** `refresh.project_season` wraps
  each projection in a bare `except` on purpose: a bad 2027 schedule row must
  not take down the 2026 forecast. Anything else failing *should* be loud.

- **The live loop is cost-shaped.** `livecheck.py` runs first without numpy and
  skips the heavy work when nothing moved, so the 15-minute cron idles between
  rounds. The loop also passes `--skip-projection` and carries the last
  published projection bundles across. Do not make the hot path more
  expensive without checking `.github/workflows/live-refresh.yml`.

- **Cross-run state is tracked; generated output is not.** `data/live_signature.txt`,
  `data/current_ratings.json`, `data/live_odds.csv`, `data/hole_swings.csv`,
  `data/ratings_archive.csv`, `data/round_quality.csv`, `predictions/history_*.csv`,
  `predictions/flagged_snapshots.csv` and `predictions/outcomes.json` are read
  back on the next run and stay in git.
  `docs/data/`, `results/` and `data/standings_*.csv` are gitignored.

## Tests

`python -m pytest tests -q` — 466 tests, ~4s, gates every PR.
`.github/workflows/clock-shift.yml` reruns it weekly under libfaketime at
+7d/+30d/+120d (locally: `faketime -f +30d python -m pytest tests -q`); a test
that reads the wall clock should pin it instead. `tests/fixtures/`
holds captured PDGA payloads (the regression corpus from
`notes/HARDENING.md` item 1); `tests/fixtures/capture.py` adds new ones. When a
live-API shape change bites, the fix is a fixture plus a test, not just a
patch — that file has already changed shape six times this season.
