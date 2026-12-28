# Hardening — offseason engineering backlog

Companion to [MODEL_IDEAS.md](MODEL_IDEAS.md). That file is model levers
(changes that alter published odds); this one is engineering: making the
pipeline harder to break, faster to diagnose, and louder when it fails.
Same freeze rule applies loosely — anything touching the publish path waits
for the offseason — but several items here are purely additive (capture,
alerting, tests) and are safe to land mid-season. Each item says which.

## What this season's incidents actually were

Every fix below shipped *after* the site published something wrong. The
pattern across them, not any single bug, is what this backlog addresses.

1. **PDGA live-API shape variants, discovered one incident at a time.**
   Four separate live-scoring fixes: not-yet-started players missing from
   the latest sheet (08d1e53), events that populate only `RoundtoPar`
   (6e99dd4), fields built from the latest sheet instead of all sheets
   (5094f16), and `ToPar` not being comparable across sheets at
   multi-layout events (b4cfb56 — the model had the eventual winner at
   100% to finish 2nd). Each variant was real, none was known in advance,
   and each was diagnosed live.
2. **Debugging requires committing one-shot probe workflows.** Seven
   probe-and-remove cycles this season (Jomez finals, USWDGC sheet state,
   StatMando FPO page, ratings payload, …) because live payloads can't be
   reproduced locally after the fact.
3. **Fix verification is per-session and discarded.** Fixes get
   mock-tested against captured payloads in the session that writes them,
   then the mocks are thrown away. The `simulate.run` shadowing crash
   (c287e19) shipped exactly this way: the mock suite for the neighboring
   change exercised `standings.compute` but never entered `simulate.run`,
   and the first post-merge refresh crashed.
4. **Failures inside the live loop are silent.** `live-refresh.yml` runs
   without `set -e`; if `dgpt.refresh` or the change-check throws, the
   loop just continues and the run stays green. A persistent crash during
   play means the site quietly serves stale odds until someone notices.
   (The weekly workflow got this right after 2026-07-13 — validate now
   fails the run *after* the deploy — but the live loop has no equivalent.)
5. **StatMando is a single, fragile validation source.** Mid-update empty
   tables (57a9a98, c3c6dbf), regex-parsed HTML, weekly cadence only — so
   engine drift mid-week has no independent check.
6. **Registration-diff semantics produced false alarms twice.** Completed
   events shown as dropped registrations (0d5b05e), standings-gated
   playoff fields shown as churn (7b94e9a). Both were display-layer
   interpretations of correct data.
7. **The repo is drowning in machine commits.** ~690 of 825 commits are
   live-refresh data commits; the pack is 46 MiB and grows all season.
8. **A snapshot written mid-incident becomes canonical for a week.**
   `snapshot.record` keeps at most one snapshot per calendar day, first
   write wins. On 2026-07-27 that write landed at 00:20:31Z — nine
   minutes *before* the doubles pairing fix (dfc802b) — and froze the
   broken roster (58 doubles registrations instead of 106, every team a
   solo). The corrected refresh nine minutes later could not replace it,
   and because the movers panel anchors both endpoints to Mondays, the
   7/20→7/27 window would have served false "dropped registration" rows
   until Aug 3. Correcting it meant hand-editing committed prediction
   history (1f355ec). Note the two failure modes are independent: a
   first-write-wins record, and a weekly panel that reads one specific
   day. The 7/24–7/26 snapshots still carry the contaminated roster —
   they feed no panel, but they do feed end-of-season grading.

9. **A fifth live-API shape variant — and the first one a check caught.**
   `FinalRound` is not a round count: where a round is labelled "Finals" it
   is that round's ID. Ledgestone 2026 reported `FinalRound: 12` with
   `RoundsList {1, 2, 3, 12: "Finals"}`, so the remaining-holes model read
   ~11 rounds left for the whole field and flattened the live odds
   (fixed in `live_api._round_plan`). The first fix then over-corrected by
   excluding the finals id as a shootout, making it a 3-round event when
   Ledgestone plays 4 — the "Finals" sheet carries the full field over 18
   holes on its own layout. Worth noting the checks did not catch that
   second error: rem=2 is as plausible to a bounds test as rem=3, and it
   took the owner knowing the tournament. Structural facts that no
   invariant can infer are exactly where a fixture pinned from a real
   payload earns its keep. Two things worked as designed this
   time: the item-3 rem-bounds invariant flagged it within a refresh
   instead of it being noticed by eye days later, and the publish-first
   posture meant the site kept updating while the run went red. Item 1's
   corpus is why the fix ships with the variant pinned as a test rather
   than a probe workflow. This is the pattern of incident 1 continuing —
   the variants are not exhausted — but the detection loop now works.

10. **The live window closed mid-final-round; the site froze overnight on
    the second-to-last hole.** `live_events` was purely date-based
    (`start <= today <= end`, UTC). Ledgestone ended Sunday 2026-08-02; a
    6pm CDT finish is 23:00Z, and at 00:00Z Monday the loop declared
    nothing live and exited while the lead card was still on the course.
    Last capture 23:17Z: the eventual winner at 23% with one hole to
    play, served all night — nothing recomputes between the loop's exit
    and the Monday 11:00Z cron. This was a known, flagged risk ("Sunday
    overrun") that was left unfixed until it bit. Fix: a one-day grace
    window past `end_date`, open only until a refresh banks the event
    (`completed=True` in the committed schedule closes it). The grace
    period exposed a second, worse latent bug: banking is also
    date-based, and `final_results` caches sheets permanently once the
    end date passes — a refresh triggered at 00:05Z mid-final-round
    would have frozen partial results as the event's permanent record.
    So during the grace night (before 06:00Z) the scoreboard outranks
    the calendar: `event_complete` gets the banking veto, with the
    date-based answer as the fallback after 06:00Z or on API error, so a
    player abandoned mid-round without a WD marker can only delay
    banking a few hours, never past the Monday cron. Lesson twice over:
    every place the pipeline consults the calendar about live play is a
    UTC-rollover bug waiting for a US Sunday finish, and the second one
    (permanent caching keyed on date) was sitting behind the first.

11. **The live loop yielded into an empty slot; nobody was told.** The
    68-minute gap on 2026-09-17 (round 1, Green Mountain Championship) was
    not a crash — every guard in `live-refresh.yml` worked, and the run
    that stopped updating the site finished green. The loop survives
    GitHub's 6h job ceiling by yielding at 5.5h to a successor the coarse
    cron leaves queued, and it never checked that one was there. A
    concurrency group holds exactly one *pending* run, so any arrival
    evicts whatever is queued: the daily `refresh.yml`, which shared the
    group, fired late at 15:29Z, displaced the queued live-refresh run,
    and inherited the slot the loop yielded at 17:00Z. It was not a
    workflow that continues the loop, so live scoring simply stopped, and
    the cron — best-effort, 1.5-3h in practice — had not minted a
    replacement 68 minutes later. Two smaller bugs rode along: that daily
    run checked out the SHA pinned when it was *created* (no `ref:`), 95
    minutes stale by the time the slot freed, so its `git push` was
    rejected non-fast-forward with no rebase fallback — it lost its state
    commit and went red for a reason that had nothing to do with why it
    mattered. Fixed 2026-09-17 by giving `refresh.yml` and
    `publish-docs.yml` their own groups (they gate on `live_events()`
    instead, which can only cost a superseded force-push), and by making
    the yield verify a queued successor exists and fail the run when it
    does not. That check was itself wrong, see 12.

12. **The successor check cried wolf at every yield.** It counted runs with
    status `queued`, but a run waiting on a concurrency group is `pending`,
    so it always found none and failed the run. All 31 long runs that went
    red from 2026-10-08 to 2026-10-19 ended that way, and nearly every one
    had a successor that started within seconds: about four false alarms a
    day, hiding any real one. Item 11 also said the loop could not dispatch
    its own successor without a PAT. It can: `workflow_dispatch` is a
    documented exception to the rule that `GITHUB_TOKEN` events start no
    runs. Fixed 2026-12-28: the yielding run dispatches its successor and
    confirms it exists (`.github/dispatch-successor.sh`, first written for
    #56 after a 3h16m gap at Worlds on 2026-08-27), and a crash or an
    invariant alert, which end the run and so the loop, restart it the same
    way, at most once per 30 minutes. What still rode on the cron: starting
    the loop when play begins, and recovery if the runner itself dies.
    The first is covered since 2026-12-28 by starting early. The cron asks for
    every 15 minutes and from late October to December got a run every 6.5
    hours, 26 at worst, which could miss a round. So a run that finds an event
    starting tomorrow (`schedule.starting_soon`) stays up, hands itself on, and
    gives the event to a fresh run when its first day (UTC) begins. The same
    change refreshes at 20,000 seasons during play, not 100,000.
    `handoff_test` on the workflow's dispatch form tries the hand-off alone.

## The plan

Ordered by expected payoff. "In-season safe" = additive, can't change a
published number.

*Items 1-5 shipped mid-season (2026-07): the fixture corpus + suite live in
`tests/` (gated by `.github/workflows/tests.yml`), the flight recorder in
`dgpt/live_api.py`, the invariant checks in `dgpt/invariants.py`, and the
failure posture in `.github/workflows/live-refresh.yml`. Item 6 shipped
2026-08 (`.github/publish-site.sh`). Items 7, 8 (all but last-write-wins)
and 9 shipped 2026-12: `dgpt/banked.py`, `snapshot.record`'s gate and
`--resnapshot`, `evaluate --exclude-flagged`, and the pins / weekly cache /
`clock-shift.yml` hygiene.*

### 1. Commit the regression corpus; make it a test suite *(shipped 2026-07)*

The captured payloads that verified this season's fixes (Jomez
multi-layout, USWDGC `RoundtoPar`-only, weather suspension, Heinola R1,
not-yet-started rows, withdrawal 999s) are the most valuable diagnostic
asset the project has produced, and none of them are in the repo. Add
`tests/fixtures/` with those payloads and a pytest suite over
`live_api.live_field` / `final_results` asserting the known-correct
leaderboards. Add one end-to-end smoke test that runs the full
`refresh` path — `simulate.run` included — against fixture data with a
tiny sim count. The smoke test alone would have caught c287e19 before
merge; the fixtures make every future live-API fix start from "add the
failing payload" instead of "write a probe workflow."

### 2. Flight recorder: archive raw payloads during live refresh *(shipped 2026-07)*

Every one-shot probe existed because the payload that caused a wrong
number was gone by the time we investigated. During live refresh, write
each fetched round sheet to the results cache (they're small JSON; the
cache already persists across runs) keyed by event/division/round/time,
keeping the last N snapshots per sheet. Any future "why did it say
that?" becomes a local replay instead of a CI probe. Bonus: this is the
per-round WD-rate capture MODEL_IDEAS' variance work wants anyway.

### 3. Publish-gate invariants at ingest *(flag-only version shipped 2026-07)*

The Buhr inversion was detectable at ingest: our reconstructed totals
disagreed with the sheet's own `RunningPlace` ordering. Check a small
set of invariants each refresh — reconstructed leaderboard order vs
`RunningPlace`, no unknown round ids, per-round scores within sane
bounds, field size vs registration sanity — and on violation, warn
loudly (fail the run, keep the data commit, same posture as validate).
Offseason, consider promoting hard violations to "hold this event's
live projection and show a banner" rather than publishing known-suspect
odds.

### 4. Make the live loop fail loudly *(shipped 2026-07)*

Wrap the refresh call in the loop so an exception marks the run failed
(notifying the owner) instead of scrolling past; keep looping on
transient errors but fail after N consecutive. Add a staleness
watchdog to the same loop: if an event is live and the published
`generated` timestamp is older than ~30 minutes, that's a failure even
if nothing threw. Cheap, and it converts every future silent-stale
incident into a push notification.

### 5. CI gate on pull requests *(shipped 2026-07)*

There is currently no workflow that runs on PRs — the first execution
of merged code is a production refresh. Add a PR workflow running the
item-1 suite. And retire the reused `claude/standings-attendance-bug-*`
branch: fifteen PRs of unrelated fixes shipped under a branch name
describing a bug fixed in April. Fresh branch per change.

### 6. Move data commits off main *(shipped 2026-08)*

Generated output no longer lands on main. `.github/publish-site.sh`
builds a tree from `docs/` and force-pushes it to the `site` branch as
a single **parentless** commit, so the published payload has exactly one
version at any time and accumulates no history. Pages serves `site`
/docs.

One consequence worth knowing before it confuses someone: **the static
pages now go live on the next publish, not on merge.** Pages used to
rebuild from any commit touching `docs/` on main, so a copy fix appeared
as soon as it landed. It now rides along with the data bundle, so it
waits for the 11:00 UTC refresh or a live-refresh iteration.
`.github/workflows/publish-docs.yml` (dispatch-only) exists for when
that wait is wrong: it republishes `docs/` in under a minute with no pip
and no simulation, carrying the currently-published bundle across
untouched. `publish-site.sh` refuses to run if that bundle is absent,
because it force-pushes and a fresh checkout of main has the pages but
no `docs/data` — publishing that would blank the live site.

Bootstrapping is ordered: the branch does not exist until the publish
step has run once, and the Pages settings dropdown will not offer a
branch that does not exist. So run *Refresh forecast* first (the
force-push creates the ref — nothing is created by hand), then point
Settings → Pages at `site` /docs. Between those two steps Pages keeps
serving main/docs, so the site freezes rather than breaking, which is
the failure mode most likely to go unnoticed.

The split follows the "inputs as well as outputs" caution above, which
is what makes this in-season safe rather than offseason work:

| | |
|---|---|
| Published to `site`, gitignored on main | `docs/data/*.json` |
| Untracked, local build products | `results/`, `data/standings_*.csv` |
| Still committed to main (state the pipeline reads back) | `data/live_signature.txt`, `data/current_ratings.json`, `data/schedule_2026.csv`, `predictions/history_*.csv` |

Nothing reads `results/` or `data/standings_*.csv` back — they are
written and never opened again (`simulate.write_csv`,
`standings.write_csv`), so untracking them loses no input. The
prediction history stays on main: `evaluate` and `movers` both read it,
README advertises it, and it is appended at most once per calendar day
rather than once per refresh.

Before: ~1.6MB of JSON rewritten on main every ~6 minutes during play,
48 of the last 50 commits machine output. After: a live iteration that
only moves scores makes **no commit to main at all**.

Remaining: `data/current_ratings.json` is 200KB on one line and is
rewritten whenever any rating moves. That is rare (`refresh_if_stale`
writes only on an actual change) so it was left alone, but it is the
next-largest thing on main if it ever gets chattier.

### 7. Reduce single-source validation risk *(shipped 2026-12)*

Keep StatMando, but add a second, structural check that doesn't depend
on their publishing cadence: recompute each banked event's points from
the cached final sheet and diff against the standings delta (catches
engine drift per-event, immediately after banking, with no external
fetch). Run validate's cross-check per-event as well as weekly.

Shipped as `dgpt/banked.py` (`python -m dgpt.banked`). It recomputes each
banked event from the cached final results with its own tie / doubles /
Jomez / cap code — not `points.assign_points` — and diffs both the award
and the standings delta (total with the event minus without). Every refresh
runs it, so an event is checked in the run that banks it; its keys ride
`invariant_violations.txt`, so a disagreement is a red run after the
publish, same posture as the invariants. `validate` runs it first, so a
mid-update StatMando page is now lost redundancy rather than a blind spot.
What it cannot see: a wrong results sheet or a wrong rule table — both
sides read the same ones. Those stay StatMando's.

### 8. Make daily snapshots correctable *(shipped 2026-12, except last-write-wins)*

Nothing today can revise a snapshot once written, so a bad one is
load-bearing until the next calendar day — and for whatever the movers
panel anchors to, a bad *Monday* is load-bearing for a week. Three
pieces, cheapest first:

- Add `python -m dgpt.refresh --resnapshot` to replace the current
  day's block instead of skipping it, so a correction is a dispatch
  rather than a hand-edit of `predictions/*.csv`.
- Gate recording on the item-3 invariants: if ingest checks fail, skip
  the snapshot and say so, rather than freezing a known-bad state as
  the day of record. A missing day is far cheaper than a wrong one.
- Consider last-write-wins per day, so a day converges on its final
  state instead of its first. The objection is commit churn — a ~650-row
  block rewritten every live refresh — which item 6 defuses by moving
  data commits off main; sequence it after that.

Also worth a flag in `evaluate`: grading currently trusts every
snapshot equally, including ones taken while the pipeline was known
broken.

Shipped: `--resnapshot` (also a `resnapshot` input on the *Refresh
forecast* dispatch); refresh runs the ingest checks before recording, and a
division with any ingest or banked-points violation skips its snapshot
with a `::warning::`. Rows carry `checks` (`ok` / `unchecked` when the
checks could not run / blank before the gate). `evaluate` marks dates
recorded `unchecked` or listed in `predictions/flagged_snapshots.csv`
(seeded with 7/24–7/26, the unpaired doubles roster) and drops them with
`--exclude-flagged`. **Last-write-wins is not done** — it is the owner's
call; item 6 has removed the churn objection.

### 9. Small hygiene *(shipped 2026-12)*

- Pin `requirements.txt` (it's just unpinned `numpy`) and pin action
  majors to SHAs.
- The results cache saves a new cache entry every run
  (`…-${{ github.run_id }}`); with per-run growth all season it churns
  against the 10 GiB eviction limit. Save under a stable weekly key
  instead. *Shipped: numpy and pytest pinned; actions pinned to SHAs
  (`tests/test_hygiene.py` keeps them so); the cache is one entry per ISO
  week, deleted and re-saved in place (a key is immutable, so a plain
  weekly key would freeze at the week's first save), skipped when its
  content fingerprint is unchanged — needs `actions: write`.*
- `validate.py`'s HTML parsing is regex over `<tr>`; if item 7 lands,
  a parse failure downgrades from "blind spot" to "lost redundancy,"
  which is the right severity for it. *(Item 7 has landed: it is.)*
- **Tests that read the wall clock are time bombs.**
  `test_a_staged_mvp_roster_still_admits_gmc_performers` let
  `fields._waves_all_open` reach the real `now()`, so it asserted something
  true only between Sep 1 and Sep 21 and turned CI red on 2026-09-21 with
  nothing in the code having changed. Fixed by pinning the date the phase
  table is read at, which is what the two roster-staging tests beside it
  already did. Running the suite with the clock shifted (+7d, +30d, +120d)
  finds these in seconds and would be cheap to add as a scheduled job.
  *Shipped: `.github/workflows/clock-shift.yml`, weekly, libfaketime at
  +7d/+30d/+120d. Its first local run (2026-12-08, also +200d/+300d/-80d)
  found nothing.*
- **The MVP's last phase is dated rather than gated.** `REG_PHASES["mvp"]`
  carries "GMC performance qualifiers" as `2026-09-21T00:00:00Z`, "the day
  after GMC ends" — a proxy for the thing it actually means, which is that
  GMC has been *played*. The two agree whenever GMC runs to schedule and
  came apart never in 2026, but a rain-delayed GMC would open the phase
  early and let a staged MVP roster read as final while the spots it awards
  are still unknown: exactly the bug the phase was added to prevent.
  Keying it off the schedule row's `completed` would close that.
  *Shipped: the phase carries `after_event` and `fields._waves_all_open`
  opens it only once GMC's row is `completed`. This is the 2026 playoff
  format; 2027's playoffs are different events and need their own table.*
