# DGPT Standings Forecast

**Live: [dgoodenough.github.io/discgolf](https://dgoodenough.github.io/discgolf/)**

I built this to answer one question all season: who makes the Powerball Cup?
It simulates the 2027 Disc Golf Pro Tour season 100,000 times (20,000 during live play) and
publishes qualification odds for every player, updated within 15 minutes
during events. The DGPT has published 2027's calendar but not its points
rules, so 2026's are carried forward and marked as assumed. The
[finished 2026 season](https://dgoodenough.github.io/discgolf/#2026) stays up
as an archive. Points are explained for newcomers at
[how it works](https://dgoodenough.github.io/discgolf/how-it-works.html).

I first built a version of this in 2021 as a Jupyter notebook fed by
hand-pulled CSVs (preserved in [archive/2021](archive/2021/)). This is the
rebuild: PDGA API data, exact points rules, and a site that maintains itself.

## What it does

- **Standings, computed independently.** Results come from PDGA live scoring,
  points from my implementation of the 2026 rules: per-place curves, class
  multipliers, tie splitting, per-class counting caps, winner invites, the
  doubles team curve, Jomez bonuses. Totals match StatMando, the official
  administrator, exactly. Once a season has results, a CI check re-verifies
  that after every daily refresh and fails loudly if we ever drift.
- **A calibrated simulation.** Scores are drawn from PDGA ratings. The
  model is fitted on every tour event from 2022 to 2026, against the ratings
  players held at the time: about 6.2 rating points equal one stroke per round
  in MPO (7.3 in FPO), with a 4.5-stroke event-level round spread, narrower for
  higher-rated players and wider for lower-rated ones, and bad weeks that run
  further than good ones (`notes/LAB_TAILS.md`). Each player is drawn
  at a *model rating*: their rating,
  moved by part of how far they have beaten or trailed it at tour events in
  the last six months, since PDGA ratings lag, or against a rating that has
  since caught up, and a little for six smaller
  things a rating leaves out: its six-month trend, how new the player's PDGA
  number is, age, how much of a high rating has been
  shown at tour events, and, where the course is known,
  their record on long holes and how hard it is
  (`notes/LAB_SIGNALS.md`). All were graded walking
  forward over those five seasons, or on seasons they were not fitted on
  (`notes/MODEL_IDEAS.md` §3, §8); the ratings shown stay official.
  Part of each player's spread lasts the whole season rather than one event,
  because the forecast knows today's rating and not the ones that will replace it
  each month, and players can be out for months
  at a time, or not come back the next season (`dgpt/availability.py`); `notes/LAB_SEASON.md` grades both on
  whole seasons. Fields use real registration lists where they
  exist and cohort-based participation rates (tour card, European) where
  they don't. The playoffs read their published signup lists and take them
  literally — an entered player is in that field however the standings
  finish — and fall back to the qualification ladder for everyone else.
  Worlds included its one-round play-in in 2026 (6 MPO / 2 FPO spots, raced
  against the real entry list); 2027's is added once one is listed.
- **Live events, modeled mid-round.** During play, each player's current
  score is locked in and only their remaining holes are simulated, so odds
  track the actual tournament instead of resetting to priors. In MPO those holes
  get less luck than their share of a whole event (`notes/LAB_LIVESPREAD.md`).
- **The live race, kept as a series.** The simulation answers "who wins this
  tournament" every time it runs; those answers are now recorded, so the
  **Event odds** tab draws every contender's win probability through the event
  — including the players who led it and lost it — over a table of everyone
  still above 0.1%. Under it, the **fork line**: how far back the tournament is
  still live, drawn at three tolerances. Each line is the score the eventual
  winner beats 4 times in 5, 19 in 20, or 199 in 200, so the label on a line is
  how often calling everyone below it done is wrong. Both charts run on a clock
  with the hours nobody was playing cut out of it, or on the field's own
  progress through the holes, and either crops to one day's play. Under the
  axis, a tally of skulls — one per player who, at that moment, took none of
  the ten thousand simulated tournaments — and a phoenix for anyone who climbs
  back out. The table lists the whole field with the moment each one went.
- **The seed, not just the spot.** The Cup starts every qualifier on a score
  set by their World Standings position — -7 for the MPO No. 1, -6 for FPO,
  down to even for the bottom seeds. The **Starting strokes** column runs every
  simulated season through that ladder, so one row carries both the score a
  player would tee off on and how often they get no tee time at all.
- **The championship, played out.** Once the seed is known the Cup is a
  four-round tournament like any other, so the model runs it: scores from
  ratings, the seed's head start added to the total, low score wins. The
  **Win Cup** column is the result, and unlike qualification odds it is a race
  — the field's numbers add to 100%.
- **Rookie of the Year.** The **Rookies** tab: the top rookie in every simulated standings, by the
  DGPT's own rule for who counts as one (`dgpt/rookies.py`). The real award is
  one-third standings and two-thirds votes; this is the standings part.
- **Disc sponsors, for reference.** A column under Advanced, from `data/sponsors.csv`. Not in the
  model: tested, with no sign that a brand, or a change of brand, moves scores.
- **A what-if for every player.** Expand any row, toggle which events they
  will attend, and their Cup odds recompute in under 100ms against 25,000
  frozen simulation cutlines.
- **Its own scorecard.** Every meaningful forecast is snapshotted to
  [predictions/](predictions/) so the model can be graded (Brier,
  calibration), on the **Scorecard** tab or with `python -m dgpt.evaluate`.
- **A EuroTour projection, clearly labelled as a guess.** The **EuroTour** tab
  projects the 2027 EuroTour from the announcement, today's ratings and who
  played in Europe in 2025 and 2026; see [what it assumes](#the-experimental-tabs) below. Its
  rows open to a what-if too: decide which events a player enters and their
  Tour Card odds follow.
- **And one for a player who doesn't exist.** The **What if** tab drops an
  invented player into the projected 2027 field: set a rating and how many
  DGPT, DGPT+, major and JomezPro events they enter, and their odds are
  recomputed in the browser, 8,000 simulated seasons per
  slider move. The playoffs are not sliders — those are earned on points,
  which is half of what is being computed.
- **Two trip planners.** The **Tour planner** finds where to base a driving
  trip around the 2027 schedule, and which events to play: so many Elite
  Series and Majors, and so many A-tiers around them. It can drive the whole
  way, or fly and rent a car, which puts the European stops in reach. The **Am planner**
  (alpha) does the same from your own home for every event the PDGA sanctions,
  anywhere in the world, for amateurs and pros. Flights are estimates of
  time, not fares. Star the events you are definitely going to, in either, and
  every trip is planned around them; skip the ones that are not for you,
  and pick the dates or the weekends you can travel.

## The experimental tabs

`dgpt/project.py` forecasts a season that has not started. It is deliberately
separate from `simulate.py` — the live forecast is the product and updates
every fifteen minutes during play — but the two share what must not fork: the
score model, the points curves, the participation model and the ranking helpers.

Every assumption lives in `dgpt/season2027.py`, is emitted with the data, and
is shown on the page above the numbers. In short:

- **The calendar is real.** `data/schedule_2027.csv` is the announcement,
  transcribed. Round counts come from the dates (three-day stop, three rounds),
  which is the rule every 2026 event obeys. Event ids are synthetic — the PDGA
  has created only a few of the 2027 events — so nothing on these tabs links
  out to a PDGA event page yet.
- **2027 DGPT assumes 2026's rules.** Same curves, class multipliers,
  per-class counting caps, playoff windows and Cup seed ladder, with Ivy Hill
  inheriting the Green Mountain Championship's qualification and the Kansas
  City Wide Open the MVP Open's. The announcement changes the calendar and the
  postseason cadence, not the points structure. What is genuinely new is data:
  the USDGC joins the MPO race as a fourth major, and the JomezPro Series
  triples to seven all-counting stops.
- **Players carry today's ratings and 2026's attendance rate.** Each is
  projected to play the same *share* of US stops, European stops and JomezPro
  stops as in 2026 — on a longer calendar, so more starts. Some won't be back
  at all. Nobody improves.
- **New faces are in it.** Everyone rated 985+ (MPO) or 895+ (FPO) who wasn't on tour in
  2026 is in the table with a small chance of playing, and so is every European who might
  start on the EuroTour (`dgpt/pool.py`).
- **The EuroTour's points structure is the published one.** Three categories
  paying 250 / 200 / 150 for a win, counted best 1-of-2, 2-of-3 and 3-of-4 —
  six results, and 1,100 for a perfect season, which `season2027.max_points()`
  asserts. The Latvian Open joined category 3 later and it still counts three. Ours is only the shape of each curve *below* first
  place: the DGPT's own per-place curve scaled to the published win value,
  which lands category 3 on exactly the Elite Series curve and 2 and 1 on the
  DGPT+ and Playoff multipliers.
- **The EuroTour's field is everyone we have seen play in Europe.** European
  players in the 2026 DGPT World Standings, plus the other rated Europeans who
  played an A-Tier, a national championship or a DGPT stop there in 2026
  (`data/euro_starts.csv`). Who turns up is fitted on who came back from 2025 to
  2026 (`dgpt/eurofield.py`). Europeans who were at none of those events
  are in it too, each with a small chance of starting. Missing are players
  from outside Europe, who can't earn these cards.
- **Tour Cards pass down as the rules say.** The EuroTour is played on the DGPT
  projection's own simulated seasons (`dgpt/eurotour.py`), so a European who
  earns a Full Tour Card there passes their EuroTour place to the next player.
  The Full cards go to the first 6 MPO / 3 FPO without one, the EuroTour Cards to
  the next 24 / 12. The rules, their source and our readings of them are in
  `data/tourcards_2028/rules.json`.

Both run at 20,000 simulated seasons in the daily refresh
(`--project-sims`, or `--skip-projection` to leave them alone, which is what
the live loop does).

### The What-if tab

`dgpt/whatif.py` rides along with the 2027 DGPT projection and reduces it to a
~25 KB summary — the season total sitting at each standings position as a
quantile ladder, both playoff qualification lines, the odds a given finish at a
playoff event wins a Cup place, how well the player behind each Cup seed is
playing that season, and each event's field as twenty equal-weight rating bands. `dropIn()` in
`docs/js/sim.js` draws seasons against it in the browser.

It is held to the full simulation: the site tests put the same invented player
in the field and compare. These approximations are the tab's own, on top of
everything the 2027 projection already assumes, and the page lists them:

- **The field is frozen.** A dropped-in player is *added* to the standings,
  not swapped into them, so the points they win are not taken off anybody.
  It matters at the very top, where their odds of winning the standings read a
  few points low: rivals keep the points they would have lost. Correcting it
  needs a re-simulation of the field, which a slider cannot do between frames;
  it is the same trade the forecast table's own what-if makes.
- **Which events is a draw, not a plan.** Each simulated season picks a fresh
  random subset of the size asked for, because nothing here knows which stops
  a given player would choose.
- **The doubles championship is left out.** It needs a partner, and 2027
  pairings cannot be known.
- **Winnings are last season's.** Each place pays what it averaged at that class
  of event in 2026 (`data/prizes_2026.csv`, from the PDGA's event pages): prize
  money only, since 2027's purses aren't announced.
- **They never miss an event and have no record.** Real players can be out for
  months; and only the rating, and how hard each course is, moves this one.

The ladder is shipped as marginal quantiles per rank and read at one uniform,
which is a comonotone approximation of the joint distribution. It is exact for
every number the tab prints, because each is a statement about a single rank:
`P(rank <= r)` is `P(total > the r-th best total)`, and that rank keeps its
true marginal. `dgpt/whatif.py`'s docstring is the full argument.

## Running it

```
pip install -r requirements.txt
cp .env.example .env        # PDGA API credentials (developer program)
python -m dgpt.refresh --sims 100000
```

That rebuilds the schedule, banks any newly finished events, re-runs the
simulation, and regenerates the site data in `docs/`. GitHub Actions runs it
daily, plus every 15 minutes during live play (a cheap change-check
skips the heavy work between rounds). `python -m dgpt.validate` diffs the
standings against StatMando; `python -m dgpt.calibrate` refits the score
model from cached rounds.

## Data sources

- [PDGA REST API](https://www.pdga.com/dev/api/rest/v1/services) (schedule,
  ratings; requires developer credentials), PDGA live scoring (results,
  registrations), and PDGA event pages (signup lists for the playoffs and the
  Worlds play-in, which live scoring doesn't carry until event week). Event
  and player data © 2026 PDGA. PDGA Authorized Developer.
- [DGPT points structure](https://www.dgpt.com/announcements/2026-points-structure/)
  and [playoff qualification](https://www.dgpt.com/announcements/playoff-qualification-update/)
- The DGPT's 2027 schedule announcement (Elite Series, JomezPro Series and
  EuroTour), transcribed by hand into `data/schedule_2027.csv` — it is the live
  forecast's calendar and the only source the experimental tabs have
- [StatMando](https://statmando.com/rankings/dgpt/mpo) for validation only
- [Ultiworld Disc Golf](https://discgolf.ultiworld.com/2026/08/25/how-old-are-the-competitors-at-the-pdga-pro-world-championships-2026-update/)
  for player ages (`data/player_ages.csv`), research only for now

Styled with [Ledger](https://github.com/dgoodenough/style). Inspired by
FiveThirtyEight's sports forecasts.

## License

[MIT](LICENSE).
