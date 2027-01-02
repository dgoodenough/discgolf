# dgpt/ — the pipeline

Python, stdlib plus numpy. Reads the PDGA API and PDGA live scoring, computes
points and standings, simulates the rest of the season, and writes the JSON
bundle the site reads.

## The season

`config.SEASON` is the live season (2027 since the rollover). Every rule that
used to be a 2026 literal lives in `data/seasons/<year>.json`, loaded by
`dgpt/season.py`; `config.use_season(year)` re-exports it under the names
`config` always had (`MULTIPLIERS`, `COUNT_*`, `PLAYOFF_QUAL`, `REG_PHASES`,
`CUP_START_STROKES`, ...). 2026's file is held to the old literals by
`tests/test_season.py` and the pipeline's output by `tests/test_golden_2026.py`;
2027's is 2026's rules carried forward by role, every block `status: assumed`
(notes/SEASON_ROLLOVER.md §5a/§5b), emitted as `meta.season_spec`.

Events are found by **role**, never by id: `season.roles(sched)` matches the
playoffs (`playoff`-class rows in date order), the Cup, the doubles event,
Pro Worlds and the invitationals to schedule rows, and raises `SeasonError`
when the schedule does not fit the spec. `config.TID_GMC` & co. exist only
under the 2026 spec. The postseason ladder (gates, fill, performance paths,
signup lists, banked results) is `dgpt/postseason.py`, shared by `simulate`
and `project`.

`schedule.build` follows the spec's `schedule.mode`: `pdga_listing` (2026,
the PDGA listing is the schedule) or `calendar` (2027: the DGPT calendar
`data/schedule_2027.csv` decides names, dates, classes and the JomezPro flag;
the PDGA supplies ids, linked by date, tier and name into
`data/schedule_live_2027.csv`). An event the PDGA has not created keeps a
synthetic placeholder id (2700xx): never fetched (`live_api._get` refuses it),
never banked, and an invariant violation once it starts unlinked — pin its
`pdga_id` in the calendar. Preseason the roster and the participation rates
come from the previous season's frozen final standings
(`dgpt/priorseason.py`, `data/seasons/final_2026_<div>.json`). Prediction
history is one file per season (`snapshot.history_path`): 2026's keeps the
name `history_<div>.csv`, later seasons are `history_<div>_<season>.csv`.

## The run

`python -m dgpt.refresh` is the orchestrator, and the order matters:

```
schedule.build()        the season's points events (spec mode: PDGA listing / DGPT calendar)
  -> Context            dgpt/context.py: the schedule, odds-only events, live sets,
                        roles and per-division standings, read once and passed to
                        every stage below as `ctx`
  -> points.refresh_classes()
modelchange.record()    predictions/model_changes.csv: the score model in force, dated
                        when it changes, never fatal
invariants.live_violations()   ingest checks, early: they gate the snapshot
standings.compute()     per division, from banked results
  -> banked.check_division()   recompute each banked event, diff the table
  -> simulate.run()     the Monte Carlo
     -> export.export()     docs/data/<div>{,.core,.detail}.json  <- the seam with docs/
     -> snapshot.record()   predictions/history_*.csv <- the scorecard,
                            skipped for a division with any violation
     -> liveodds.record()   the live win-probability series
     -> oddslog.record()    data/live_odds_log/<season>/<tid>-<div>.csv, never fatal
     -> sideodds.record()   the same, for no-points events (Throw Pink; the USDGC
                            too in 2026, a points major from 2027)
  -> project.run()      the What-if and EuroTour projections (from the frozen
                        2026 table since the rollover: refresh.projection_base).
                        The EuroTour's is eurotour.run(), played on the DGPT
                        run's own seasons (its `feed`)
     -> whatif.Kit         the drop-in summary the What-if tab reads
movers / feed / liveodds.write_json()
pastodds.write()        docs/data/odds/: every event so far, from the odds log, never fatal
swings.write()          data/hole_swings.csv + docs/data/swings.json, never fatal
scorecard.write_json()  predictions/outcomes.json + data/win_calibration.csv (racecal)
                        + docs/data/scorecard.json, never fatal
capture()               data/ratings_archive.csv, data/round_quality.csv,
                        data/archive/<season>/: append-only research records,
                        never fatal
amplan.build()          docs/data/amplan.json: every sanctioned event in the
                        world from the PDGA API (~1 min), plus likely repeats
                        (repeats.py), never fatal, daily only
tourplan.export()       docs/data/tourplan.json, offline but for data/cache's
                        history, never fatal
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
files. The scrape supplies only the A-tiers: the DGPT stops, majors, JomezPro
stops, playoffs and Cup come from the season calendar the forecast already
keeps (`data/schedule_2027.csv`, with the PDGA ids and dates
`schedule_live_2027.csv` links in daily), so a DGPT rename or move reaches the
planner without a re-scrape. A new calendar town still needs one run of
`python -m dgpt.tourplan` to be routed: the export refuses an unrouted venue,
and `tests/test_tourplan.py` checks every calendar town is routed, so the
calendar edit that adds one goes red in CI before it can leave the tab on
its last published bundle. The calendar's European stops (the DGPT's and the
EuroTour's) go out as `europe`, at venues after the drivable ones marked
`sea`, with their own little road matrix (`drive_minutes_eu.json`); the page
plays them only when flying. Eligibility the PDGA table under-labels (women-only, juniors-only
events listed plain "Pro/Am") is corrected in
`data/tourplan/eligibility_overrides.csv`. Known gap: masters (40+) events are
excluded outright; planning a masters tour needs a masters division here and
on the page.

`amplan.py` is the Am planner's bundle: every sanctioned event but
leagues, for this season and next, pulled month by month
from the PDGA REST API (which carries coordinates, so no geocoding). The last
good pull is cached in `data/cache/amplan_events.json` — the daily workflow
restores that directory — so a failed pull re-exports yesterday's events. Drive
times there are a straight-line fit to the Tour planner's OSRM matrix.
`events` is only what a North American amateur can drive to; the pro-only
events and every other country's are in `more` (same columns), so an older
cached page reads the bundle unchanged. `lands.py` says which countries share
roads; a country it doesn't know is reported in the refresh log and is an
island until added.
`tourscan.py` is the prototype scan that measured all of this (run by
`.github/workflows/tourscan.yml`, read-only).

`womens.py` says which of those are for women only, by name, because the feed
has no divisions. The bundle lists their ids as `women` and the page hides
them unless asked. Unsure means no: a name that also mentions a men's
division, or adds the event on ("+ WGE"), stays in.

`repeats.py` is both planners' "+ Likely repeats" mode: events held each of
the two previous years (matched year to year by name, place and weekend; its
docstring has the bands and how they measured) that have no listing in the
planned year yet, projected to the same weekend a year on. Two things end
the guess: A-tiers and up lock when the PDGA publishes them (6 December, so
the Tour planner has no likely events from then until its next season), and
nothing is predicted under `LEAD_DAYS` from its start (28 for a B-tier, 14
for a C-tier: the docstring has the measurement). The Am planner's
bundle carries them as `likely` rows; the Tour planner's as `likely` events,
A-tiers only, with any venue the OSRM matrix lacks appended as an `est`
venue on straight-line times. The finished years they need are pulled once
each by `amplan.build` into `data/cache/events_<year>.json`; a year that
can't be had means no likely rows, never a failed run.

`geodata.py` is the planners' map and home finder, built by hand like
`tourplan.py`'s network half and never by the refresh: `python -m
dgpt.geodata` fetches five npm packages at pinned versions (refusing any
whose sha512 differs from the pin), and writes `docs/geo/outline.json`
(Natural Earth states, provinces, Mexico and lakes, projected and
simplified), `towns.json` (GeoNames, with population) and `zips.json` (the
Census ZCTA gazetteer), `world.json` (every other country, unprojected) and
`airports.json` (OurAirports, those with scheduled service, by land). Those are tracked static source, like
`docs/archive/`. The projection's parameters travel inside `outline.json`
so the page projects its pins with exactly the builder's numbers;
`tests/test_geodata.py` holds the files to that and to size limits.

`whatif.py` is a summary of a projection rather than a stage of one: it rides
along with `project.run` and reduces the 2027 DGPT standings ladder, both
playoff gates and the Cup seed profile to a ~25 KB block in `meta.whatif`, so
the browser can rank an invented player against the field without re-simulating
it. Its docstring is the argument for why quantiles are enough.
A change to the score model or the Cup has to reach it too: `make_bundles.py`
simulates an invented player outright and `sim.test.mjs` compares the tab.
Its Winnings are `prizes.py`: `data/prizes_2026.csv` is what each place paid
at every 2026 event, off the PDGA event pages, read once by hand
(`python -m dgpt.prizes --season <year>`) and never by the refresh. It is emitted
only for a tour with a postseason. The EuroTour's rows have a what-if of their
own (`cardSeason` in `sim.js`), and `project.export` gives its bundle what that
needs: `meta.lines` (points at the edge of each card band), `meta.curves`,
`meta.finish_cards`, `schedule[].outside` / `outside_nat` (opponents with no row
on the page), and each player's `nat`, `course_shift`, `p_gone`, `p_dgpt` (a Full
Tour Card from the DGPT) and `p_dgpt_else` (without a finish at a shared event).
`make_bundles.py` simulates the same clicks outright (`cards.json`).

`eurotour.py` is the EuroTour projection. Everything that ties the two tours
together comes over from the DGPT run in `eurotour.Feed`, chunk by chunk, so the
shared events and each player's season are the same ones; only the EuroTour's own
events are drawn there. Who gets a card is `data/tourcards_2028/rules.json`, read
once off the DGPT's pages, and `tests/test_eurotour_2027.py` holds the rule to the
cards the DGPT really gave in 2026. `eurofield.py` is who else plays: `python -m
dgpt.eurofield build` reads `data/euro_starts.csv` from PDGA live scoring by hand
(add the new season's events to `EVENTS` first), `fit` prints the attendance
numbers to copy in. No refresh fetches it (notes/MODEL_IDEAS.md §10).

`pool.py` is everyone good enough for the tour who wasn't on it last season, in both
forecasts (notes/MODEL_IDEAS.md §11). They are always the end of the table, from
`roster.n0` on, with no points: a player who starts an event or is on an entry list moves
into the table proper. `guests.py` draws them, scoring only the ones who turn up; with
nobody in the pool it is the old code draw for draw. Names and countries come off the
ratings sweep into `data/player_pool.csv` (one nobody has named stays out), A-tier starts
from `python -m dgpt.pool build <season>`, by hand once a season, then `fit <season>`.
Their ages, which move how often they play (`pool.AGE`) and how they score, come from
`python -m dgpt.ageest add --bundle-dir docs/data` after a refresh, also by hand.

`asis.py` rides along with `simulate.run` the same way: while an event is live
it freezes it where it stands (`live_api.counted_standing`: complete rounds in
full, a round in progress only on the holes every player has completed),
banks that through `points`, and re-ranks the season — `meta.as_is` and
`players[].as_is`, the site's "If over now" column. A side panel: `asis.run`
swallows its own failures, so it can never cost the forecast a publish.

`sideodds.py` is the odds-only path for events that award no points
(`config.SIDE_EVENTS`). They live in their own `data/side_events_<season>.csv`,
never the points schedule, so standings, movers, the scorecard and
`validate` cannot see them; they share only the score model. The live loop's
gates ask `sideodds.any_live()` (points events or these). `sideodds.record`
swallows its own failures, like `asis.run`.

`scorecard.py` is `evaluate` run on every refresh: once a market is decided
(standings final, a playoff field published and played, the Cup played) it
records who it happened for in `predictions/outcomes.json`, never rewriting a
recorded market, then grades only the snapshots taken while that market was
still open, against the naive "if the season ended today" forecast.
`oddslog.py` keeps every live event's projection for good, one block per
quarter-hour, where `live_odds.csv` drops an event after two more: win odds and
the projected finishing place (mean and quantiles, `simulate.PLACE_Q`) for the
whole field. It is the raw record for measuring the live model; its docstring
says how to read gaps, and what the backfilled 2026 files lack.
`racecal.py` is `scorecard.py`'s grading for the in-play event-win odds, which are in
`data/live_odds.csv` rather than the snapshots: each finished event's odds are
cut into per-band counts in `data/win_calibration.csv` before
`liveodds.KEEP_EVENTS` prunes them, and `scorecard.json` carries the season's
total under `<div>.curves` (curve only, no Brier table row; the MVP Bid is
there too, having no naive forecast to beat).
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
**StatMando's official qualified lists come first**
(`official_<div>.csv`, refreshed by `tourcards.refresh_official()` at the start
of every refresh, never fatal — a failed fetch or a page that no longer parses
keeps the cached copy): a player on them is guaranteed, with StatMando's
route as the reason, which also covers Q-Series, amateur majors and
exemptions as they are awarded. Otherwise "guaranteed" only when a route is met by final data; Europe displacement is
computed so it can only err towards "unknown". The export hook is one line,
`tourcards.annotate(bundle, division)`, which never raises and leaves the
fields out on failure. Next offseason: new rules file, rebuild the facts.

`rookies.py` is Rookie of the Year: P(top rookie in the final standings), in
`players[].roy` / `meta.roy`. A player's rookie year is the first in which they
start with a Tour Card, play six points events, reach ten in their career or make
the Cup, so `simulate._simulate` settles it per simulated season. It is counted,
never drawn, so it can't move another number. Past starts and rookie years are
`data/rookies_<season>.csv`; without the file there is no forecast of the award.
**Next offseason, once the season is archived: `python -m dgpt.rookies build`.**
It reads StatMando's rookie standings for the finished season, so run it before
they roll over (it refuses if they have). Those catch rookies on exemption,
partial and European cards, which no other list shows.

`sponsors.py` reads `data/sponsors.csv`, each player's disc sponsor by season, kept
by hand, into `players[].sponsor` for a column under Advanced. Add a row when a
deal is reported. Nothing in the forecast reads it (MODEL_IDEAS §20).

`countries.py` keeps `data/player_countries.csv` whole: after each division's
simulation, refresh asks the PDGA player search (200 numbers a request) for
roster players it cannot place, records what comes back, and writes a dated
blank for a private location (asked again after 90 days). Never fatal.

`archive.py` is the research record: every banked event-division's cards,
hole by hole, written once to `data/archive/<season>/` (`events.csv`,
`layouts.csv` with par and length per hole and the scratch scoring average,
`rounds.csv` with each card's hole scores, round rating, layout, card and tee
time, `event_ratings.csv` with the rating each player held at the event, read
from its PDGA results page by `archive.rate`). Model with `event_ratings.csv`:
`rounds.csv`'s `rating` is what live scoring showed on the day the sheet was
read, which for a season backfilled later is a rating from after the event
(look-ahead; every season to 2026 was). The model lab reads it back, and so does `record.py` for the
live model's rating lag; it exists so model research does not depend on
the evictable results cache. A few event-divisions per refresh
(`refresh.capture`); a past season by hand, `python -m dgpt.archive --season
2026`, since live scoring still serves finished events. A season the pipeline
never ran has no schedule file: `--discover` builds `data/archive/<season>/
schedule.csv` from PDGA's public event search (2022 to 2025 are archived this
way; their classes come from event names, and 2022 and 2023 have no `throws.csv`). The lab
and the live model read every season. `ages.py` reads
`data/player_ages.csv` (ages as a published list printed them on a date, matched
to PDGA numbers by exact name through the archive); a player not on it has no
known age, and `ages.age_on` returns None.

`ageest.py` estimates everyone else's age, as a range, from their PDGA record.
`python -m dgpt.ageest build --bundle-dir docs/data` (by hand, never by the
refresh; ~1 request a second, cached in `data/cache/ageest/`) reads each
rostered player's whole event history, with each event's division, from
their StatMando profile (599 of 898; PDGA's own player pages sit behind a bot
check), and for everyone a scan of the PDGA results pages of every major and
every junior or masters event (a partial record for the players StatMando
lacks). It writes `data/player_age_evidence.csv` (one row per player, season
and division, with the PDGA results page of its first event) and
`data/player_age_estimates.csv` (a distribution over birth years per player,
its range on the build date, what it rests on and a one-line `basis`).
Junior and masters seasons bound the birth year (the PDGA rule, read a year
looser for the pre-2018 junior codes); the last junior season and the first
masters season are usually within a year or two of aging out / in; the
prior is the age at the first PDGA event, from 0 up, anchored on the first
season on record (the number only when there is none). All of it is
calibrated on the published ages, which always win; `python -m dgpt.ageest
validate` grades it leave-one-out on them (the table is in the module
docstring). `--pdga-api` would take whole histories from the PDGA REST API
for the players StatMando lacks (needs `.env`; not yet run).
No estimate is kept or shown for a player who is probably under 18
(`ageest.ADULT`; the tracked files are public); `data/player_age_withheld.csv` holds
their PDGA numbers alone, and the model counts them as 18 (`ageest.model_age`). `data/player_age_overrides.csv`
hides a player's age or sets it by hand. The
export hook, `ageest.annotate(bundle)`, adds `players[].age` =
`{lo, hi, mid, known, basis}` on the bundle's own date, absent when nothing is
known, and never raises.

`lab/` is the model lab, run by hand and never by the refresh: `python -m
dgpt.lab` loads the archive as events (`lab/data.py`, every feature computed
from events that ended before), fits each candidate in `lab/models.py` on
earlier events only, and grades it walking forward (`lab/backtest.py`):
log-likelihood of each player's total, winner and top-10 odds, 80% coverage,
against a refitted baseline with intervals from resampling events. A
candidate is a feature set plus a spread model and answers in the score model's
terms (mu and sd per player), so a winner can become a `scoremodel.ScoreModel`. `lab/lag.py` splits the record against rating into a tour premium and the
rating's lag at several cutoffs. `lab/horizon.py` grades forecasting an event
months ahead, from what was known 3, 6 or 9-12 months before (the rating drift
question; `notes/LAB_HORIZON.md`). `lab/season.py` grades whole seasons, the only
place a change to what ties a player's events together shows
(`notes/LAB_SEASON.md`). `lab/tails.py` grades the shape of the draw itself
(`notes/LAB_TAILS.md`), and `lab/livetails.py` the same over the holes left in
an event in progress, on `formreplay`'s replay (`notes/LAB_LIVETAILS.md`); `lab/livespread.py` grades how wide that
draw is (`notes/LAB_LIVESPREAD.md`). `lab/factors.py` refits the whole model without each part in
turn, to find duplicates and overfitting (`notes/LAB_FACTORS.md`). `lab/home.py` is home-field
advantage (`notes/LAB_HOME.md`); the hometowns it reads stay in `data/cache/home/`, never in the repo.
`lab/shortened.py` is events that lost a round (`notes/LAB_SHORTENED.md`): the list is `data/shortened_events.csv`, kept by hand, and
`data/event_lengths.csv` is 2017-2021 off the PDGA results pages (`collect`, once). `lab/holes.py` reads every hole of every card: what a hole
asks of the field, and each player's record against their rating and on kinds
of hole. Hole facts beyond par and length (elevation, direction, woodedness)
go in `data/hole_attributes.csv`, one fact per row
(`course_id,layout_id,hole,attribute,value,source`), and every hole
candidate picks up every attribute in it with no code change, so an attribute
on trial stays in `data/hole_meta/staged_attributes.csv`, which only
`lab/holeaudit.py` reads (`notes/LAB_HOLES.md`: how big a hole-type skill must be
to matter). `media/` fills that table from the tour's own hole maps, by hand
(`python -m dgpt.media discover|text|vision`, `requirements-media.txt`):
printed rules and elevation by OCR, ratings of trees, bend and OB squeeze by
looking. An unread rules box must stay unknown, never "no OB", and a row
entered by hand is never overwritten. Results:
`notes/LAB.md`, read with MODEL_IDEAS §3.

`scoremodel.py` is how a rating becomes a score, and the only place that is
written: the rating each player is drawn at, their expected strokes against the
field, and the spread. `simulate`, `project` and `sideodds` ask
`scoremodel.LIVE` and nothing else; `docs/js/sim.js` keeps the browser's one
copy, fed by `LIVE.bundle()`. To try a model, make one (`dataclasses.replace(LIVE,
...)`, or a subclass that overrides a method) and add it to `scoremodel.MODELS`:
`python -m dgpt.lab` then grades it exactly as it would run, beside the live
one. To ship it, point `LIVE` at it. Never write the formula out at a draw site.
The test suite runs `MODEL_2026` unless a test asks for `shipped_model`
(`tests/conftest.py`), so its goldens pin the 2026 forecast byte for byte
(`tests/test_scoremodel.py`). `modelchange.py` dates every change of
`LIVE.signature()` in `predictions/model_changes.csv`, recorded by the refresh
before it simulates; the movers panel reads it to say "model change" rather
than "field drift".

`ScoreModel.skew` draws bad weeks that run further than good ones (notes/MODEL_IDEAS.md §15);
`scoremodel.NORMAL` is the forecast without it, for the lab. A draw site passes
`model.lean(division, cls)` to `scoremodel.scores`, for a whole event and for the holes left of one
in progress alike, so its odds do not move when it starts. Doubles (`cls`, paired up or not) and the
play-in stay normal, because nothing has been graded there.

`ScoreModel.live_spread` narrows the spread over the holes left of an MPO event in progress
(notes/MODEL_IDEAS.md §13). It acts
only inside `ScoreModel.remaining`, so nothing before an event starts moves, and `python -m dgpt.lab`
cannot see it.

`throws.py` reads where every throw of an archived card landed (PDGA Live's public
throw feed, one request per card) into `data/archive/<season>/throws.csv`, daily for the live season and by hand for another:
`python -m dgpt.throws --season 2026`, resumable. A hole is kept only if its
throws and penalties add up to its score. **The feet in it leak the outcome**: a
made putt always has its distance, a missed one mostly not, so never condition on
feet (or on their absence) without `lies._logs_misses`.

`lies.py` is the lie on the hole being played: `read` takes it from
`PlayerThrowStatus` on the round sheet `live_field` already fetches (no extra
request; `live_field` adds it as `lie`, never in `cur` or `thru`), and
`data/lie_strokes.csv` says what each lie is worth (refit: `python -m dgpt.lies`).
`ScoreModel.remaining` is the only place it enters a score, and only with
`ScoreModel.lies`, **off as shipped**: add `lies=True` to `scoremodel.LIVE` to turn
it on (`signature()` then says so, and the refresh dates it). It covers singles,
odds-only events and the Cup, not the doubles teams. Anything unrecognised is no
lie, which is exactly the forecast without it. `liereplay.py` grades it on archived
final rounds (notes/MODEL_IDEAS.md §4). What the status looks like mid-hole has not
been seen yet: `python -m dgpt.lies --check data/cache/flight` reads it off the
sheets saved during a live event.

`formreplay.py` tests in-event form (`ScoreModel.form`: part of a player's week so
far carries on) by replaying archived events; it missed its bar and the live path
never passes it (MODEL_IDEAS §5).

`record.py` is the live model's rating lag (`ScoreModel.lag`, `record.WEIGHT`).
It takes a player's record against their rating apart the way `lab/lag.py`
does, with the lab's own code (held to it by `tests/test_record.py`): a tour
premium (against a rating that caught up, weighted 0: the lab finds none) and
the rating's lag (strokes beyond the rating then, in events under 60 and
60-180 days old). The official rating moved by the weighted lag is the model
rating every score is drawn at (`players[].model_rating`); the shown rating
stays official. `python -m dgpt.record` lists every player's components.

`signals.py` is the live model's small signals (`ScoreModel.signals`,
`signals.WEIGHT`; notes/LAB_SIGNALS.md). Four are about the player and move the
model rating with the lag. Two are about the player at a course, so
`ScoreModel.at_event` gives each event its own ratings
(`players[].course_shift` in the bundle); the course comes from the season file's
`venues`, by calendar id. Doubles, the play-in and events with no venue use the
plain model rating. Refit with `python -m dgpt.lab.core` first (`points_per_stroke`,
`record.WEIGHT`), then `python -m dgpt.lab.signals`, and paste the block it ends with. `python -m dgpt.signals --event 270022` lists who moves and why.
Both divisions run the same signals, at their own weights: one goes only when it adds
nothing in either. `signals.RETIRED` (`style`, `par4`) were taken out that way; nothing live
computes them, but `lab/signals.py` and `lab/factors.py` still measure them every run, so
trying them again is `python -m dgpt.lab.factors` (notes/MODEL_IDEAS.md §17). What that
needs is collected by the daily workflow: `archive.record` in the refresh, `throws.csv` in a
step of its own after the publish (`python -m dgpt.throws --limit 4`), and `python -m
dgpt.archive --check` turns the run red when an event over two weeks old has not left its
cards, at-event ratings, layouts or throws.

`availability.py` is long absences (injury, family, a break): each player is
available, out, or gone for the season (`Model.away`: decided at the turn of the
year, likelier for players who were there less and, in MPO, for lower ratings),
read off attendance alone, since nobody publishes who is hurt. Being on any
published list clears `gone`. Given ratings, a player's rate leans on players rated
like them (`fields.NEARBY`) instead of on the whole tour.
`read` gives the rates `fields.play_probabilities` uses (P(plays | available), so
a lost summer does not read as part-time) and how likely each player is out now;
`Paths.draw` gives whole absences per simulated season, which `simulate` and
`project` take out of every field, playoffs and the Cup's tee sheet included. A
place earned stays earned: `p_champ`, `p_cut` and the playoff field odds do not
drop for it, only starts, points and `p_cup_win`. A published list ends an absence
that began before today. So `att` no longer reaches 1 for a registered player:
`players[].reg` (`SimResult.registered`) is who is on a list. `LIVE = None`
switches it off, exactly. To overrule it for a known injury, use
`data/overrides/fields.csv`.

The other thing that lasts a season is `ScoreModel.season_share`: part of each
player's spread is drawn once per simulated season (`season_levels`) and taken out
of each event's own noise, so single-event odds are unchanged and `python -m
dgpt.lab` cannot see it. Grade either with `python -m dgpt.lab.season`. Both draw
from spawned generators.

`context.py` is the refresh's shared view: a stage that takes `ctx` reads
the schedule and standings from it, and a stage called on its own (a test, a
CLI) builds one from disk with `Context.from_disk()`. Add a new stage's reads
there rather than calling `schedule.load()` again.

Supporting modules: `pdga_api` (authenticated REST, needs `.env`), `live_api`
(public live scoring, no auth), `ratings`, `fields` (who plays what),
`config` + `season` + `points` (the season's rules), `postseason` (the
shared playoff ladder), `priorseason` (last season's frozen table),
`calibrate` (refits the score model),
`evaluate` (the grading functions; `scorecard` publishes them), `banked` (the
fetch-free points cross-check), `roundquality` (per-round withdrawal summary).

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

- **`project.py` is deliberately separate from `simulate.py`.** The live
  forecast is the product and republishes every fifteen minutes during play.
  They share what must not fork — the score model, the points curves, the
  participation model, the ranking helpers and, since the rollover, the
  postseason ladder (`postseason.py`) — and nothing else. The live forecast's
  "no results yet" state is not a mode of its own: a preseason is the prior
  season's table as roster rows with zero points, and every path below that
  is the in-season one. Every assumption the forward projection makes lives
  in `season2027.py` (its numbers in `data/seasons/2027.json`), is emitted in
  `meta.notes`, and is rendered above the numbers on the page.

- **Roles, never ids, for season-shaped events.** A new rule for "the first
  playoff" or "the Cup" goes in the season spec and is found through
  `season.roles`; a lookup that can come back None for a role the season has
  is the silent-2027 bug (notes/SEASON_ROLLOVER.md §1).

- **An experimental tab never fails the run.** `refresh.project_season` wraps
  each projection in a bare `except` on purpose: a bad 2027 schedule row must
  not take down the live forecast. Anything else failing *should* be loud.

- **The live loop is cost-shaped.** `livecheck.py` runs first without numpy and
  skips the heavy work when nothing moved, so the 15-minute cron idles between
  rounds. The loop starts the day before an event and waits
  (`schedule.starting_soon`), refreshes at 20,000 seasons, passes `--skip-projection` and carries the last
  published projection bundles across. Do not make the hot path more
  expensive without checking `.github/workflows/live-refresh.yml`. Note the
  2027 preseason roster is the whole 2026 table (689 MPO / 209 FPO) plus the
  pool (dgpt/pool.py, about 1,080 / 140) against 27 remaining events: 100k sims
  measured ~200 s MPO + ~75 s FPO locally before the pool, which adds about
  three quarters to the drawing (`guests.py` is what keeps it from tripling),
  falling as events bank.

- **Cross-run state is tracked; generated output is not.** `data/live_signature.txt`,
  `data/current_ratings.json`, `data/live_odds.csv`, `data/hole_swings.csv`,
  `data/win_calibration.csv`, `data/live_odds_log/`,
  `data/ratings_archive.csv`, `data/round_quality.csv`, `data/player_countries.csv`, `data/player_pool.csv`, `predictions/history_*.csv`,
  `data/archive/<season>/*.csv`, `data/player_ages.csv`, `data/player_age_*.csv`,
  `data/schedule_live_<season>.csv`, `data/seasons/final_<season>_<div>.json`,
  `predictions/flagged_snapshots.csv`, `predictions/model_changes.csv` and
  `predictions/outcomes.json` are read back on the next run and stay in git.
  `docs/data/`, `results/` and `data/standings_*.csv` are gitignored.

## Tests

`python -m pytest tests -q` — 870 tests, ~45s, gates every PR. The suite's
reference season is 2026 (`tests/conftest.py` switches to it); 2027 tests
opt in with the `season_2027` fixture, and `tests/world_2027.py` is the
2027-shaped world (calendar build, Ivy Hill / KC, the invited USDGC).
The site tests run on bundles `tests/js/make_bundles.py` exports from that
world, so a renamed bundle field fails there (`docs/CLAUDE.md`, "Tests").
`.github/workflows/clock-shift.yml` reruns it weekly under libfaketime at
+7d/+30d/+120d (locally: `faketime -f +30d python -m pytest tests -q`); a test
that reads the wall clock should pin it instead. `tests/fixtures/`
holds captured PDGA payloads (the regression corpus from
`notes/HARDENING.md` item 1); `tests/fixtures/capture.py` adds new ones. When a
live-API shape change bites, the fix is a fixture plus a test, not just a
patch — that file has already changed shape six times this season.
A new module-level path into `docs/data/` or `data/cache/` (an output
bundle, a cache file) goes in `tests/conftest.py`'s `REPO_OUTPUTS`, which
re-roots it at `tmp_path` for every test; `tests/test_isolation.py` fails
until it is listed, and the suite fails if it changed either directory.
