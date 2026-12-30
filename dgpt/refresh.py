"""Refresh everything: schedule -> results -> standings -> projections.

Usage:
    python -m dgpt.refresh [--sims 10000] [--skip-sim] [--skip-projection] [--resnapshot]

--resnapshot replaces today's prediction snapshot instead of skipping it
(notes/HARDENING.md item 8) — the dispatchable correction for a day recorded
mid-incident. Without it the day's first write wins.

The 2027 / EuroTour projections (dgpt.project) ride along at the end of each
division, off the standings table this run just computed. They are a season
away and move only as slowly as the participation rates they are fit to, so
the live loop turns them off with --skip-projection and republishes the last
published bundle instead — see .github/workflows/live-refresh.yml.
"""
from __future__ import annotations

import argparse

from . import (banked, export, feed, liveodds, movers, oddslog, pastodds, project, schedule,
               scorecard, season2027, sideodds, simulate, snapshot, standings, swings)


def banked_check(division: str, table: list[dict], sched: list[dict] | None = None) -> list[str]:
    """dgpt.banked over this refresh's standings table, per banked event.

    Runs in every refresh, so an event is cross-checked in the same run that
    banks it. Never raises — a crash in the checker becomes a violation key,
    which reddens the run like any disagreement would, after the publish.
    """
    try:
        return banked.check_division(division, table, sched)
    except Exception as e:  # noqa: BLE001 - loud via the marker, never fatal here
        print(f"  BANKED-POINTS CHECK CRASHED for {division}: {type(e).__name__}: {e}")
        return [f"banked check-error {division}"]


def ingest_checks(ctx=None) -> list[str] | None:
    """The invariants' live ingest checks, run before any snapshot is taken.

    None when the checks themselves crashed: the snapshot is then recorded
    but marked "unchecked", and the end-of-run invariants pass retries them
    for the marker.
    """
    try:
        from . import invariants
        return invariants.live_violations(ctx)
    except Exception as e:  # noqa: BLE001
        print(f"  INGEST CHECKS COULD NOT RUN ({type(e).__name__}: {e}) — snapshots marked unchecked")
        return None


def snapshot_gate(division: str, ingest: list[str] | None, banked_keys: list[str]) -> list[str] | None:
    """The violations that gate this division's snapshot (None = unchecked)."""
    from . import invariants
    mine = invariants.for_division(banked_keys, division)
    if ingest is None:
        return mine or None
    return invariants.for_division(ingest, division) + mine


def projection_base(division: str, table: list[dict], sched: list[dict]) -> tuple[list, list]:
    """(table, schedule) the experimental projection forecasts FROM.

    Through 2026 that was the live season itself. After the rollover the live
    season is 2027 and the projection is still "2027 from 2026" (season spec
    `projection.base_season`): its table is 2026's frozen final standings
    (dgpt.priorseason) and its participation is measured on 2026's schedule,
    so the 2027 / EuroTour / What-if tabs publish what they always did
    instead of projecting an empty preseason (audit #60).
    """
    from . import config, season, simulate
    from . import priorseason
    base = (season.current().raw.get("projection") or {}).get("base_season")
    if not base or base == config.SEASON:
        return table, sched
    return priorseason.load(base, division), simulate._prior_rows(base)


def project_season(division: str, table: list[dict], sched: list[dict], n_sims: int) -> None:
    """Run the experimental forward-season projections for one division.

    Never fatal. These tabs are labelled experimental on the page and are not
    what anyone comes here for; a bad 2027 schedule row or an empty European
    roster must not take down the refresh that publishes the live 2026
    forecast. The failure is printed and the previously published bundle stays
    up until the next run fixes it.
    """
    feed = None
    for spec in (season2027.DGPT, season2027.EUROTOUR):
        try:
            res = project.run(spec, division, *projection_base(division, table, sched),
                              n_sims=n_sims, feed=feed)
            feed = res.feed          # the EuroTour is played on the DGPT's seasons
            project.export(res)
        except Exception as e:  # noqa: BLE001 - an experimental tab never fails the run
            print(f"  {spec.label} {division} projection skipped ({e})")


def capture(ctx=None) -> None:
    """Additive, append-only records for the offseason model work: the dated
    ratings archive, the per-round withdrawal summary of banked events
    (notes/MODEL_IDEAS.md items 1 and 2) and the round archive (dgpt/archive.py).
    Never fatal — losing a day of capture must not cost the forecast its
    publish."""
    from . import archive, ratings, roundquality
    for label, fn in (("ratings archive", ratings.archive),
                      ("round quality", lambda: roundquality.record(ctx=ctx)),
                      ("round archive", lambda: archive.record(ctx=ctx))):
        try:
            print("  " + fn())
        except Exception as e:  # noqa: BLE001 - capture never fails the run
            print(f"  {label} skipped ({type(e).__name__}: {e})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sims", type=int, default=simulate.DEFAULT_SIMS)
    ap.add_argument("--skip-sim", action="store_true", help="standings only")
    ap.add_argument("--project-sims", type=int, default=project.DEFAULT_SIMS,
                    help="runs for the experimental 2027 / EuroTour projections")
    ap.add_argument("--skip-projection", action="store_true",
                    help="don't re-run the 2027 / EuroTour projections (they barely move day to day)")
    ap.add_argument("--only-if-live", action="store_true",
                    help="exit early unless an event is in progress (for the frequent live cron)")
    ap.add_argument("--resnapshot", action="store_true",
                    help="replace today's prediction snapshot instead of skipping (correct a bad day)")
    args = ap.parse_args()

    print("building schedule from PDGA API ...")
    rows = schedule.build()
    # Everything below reads the schedule through this one Context: the file
    # build just wrote, read once, plus the odds-only events and, per
    # division, the standings table (dgpt/context.py).
    from .context import Context
    ctx = Context.from_disk()
    from . import points
    points.refresh_classes(ctx.schedule)  # event classes from the fresh schedule
    done = sum(1 for r in rows if r["completed"])
    print(f"  {len(rows)} points-relevant events, {done} completed")

    if args.only_if_live:
        live = ctx.live + ctx.side_live
        if not live:
            print("no live event — skipping refresh")
            return
        print(f"  live now: {', '.join(r['name'][:40] for r in live)}")

    # The score model in force, dated when it changes, before anything is
    # simulated with it (dgpt/modelchange.py; the movers panel reads it).
    # Never fatal: a model change the panel misnames costs less than a publish.
    from . import modelchange
    try:
        print("  " + modelchange.record())
    except Exception as e:  # noqa: BLE001
        print(f"  score model: not recorded ({type(e).__name__}: {e})")

    # Before anything is recorded: a division failing these skips its snapshot.
    # The official tour-card lists (StatMando), before export reads them for
    # the dots. Never fatal: a failed fetch keeps the cached copy.
    from . import tourcards
    print("  " + tourcards.refresh_official())

    ingest = ingest_checks(ctx)
    banked_violations: list[str] = []
    for division in ("MPO", "FPO"):
        print(f"computing {division} standings ...")
        table = ctx.standings(division)
        standings.write_csv(division, table)
        # preseason (nothing banked yet) the table is empty: say so rather
        # than IndexError before anything else runs (audit #59)
        print(f"  #1: {table[0]['name']} ({table[0]['points']})" if table
              else f"  no {division} points banked yet this season (preseason)")
        banked_violations += banked_check(division, table, ctx.schedule)
        if not args.skip_sim:
            print(f"simulating {division} ({args.sims} runs) ...")
            res = simulate.run(division, n_sims=args.sims, ctx=ctx)
            # flags for anyone the country table can't place, before export
            # reads it (never fatal; dgpt/countries.py). The pool's come with
            # their names, off the ratings sweep (dgpt/pool.py).
            from . import countries
            print("  " + countries.backfill(p for i, p in enumerate(res.pdga_numbers) if not res.in_pool(i)))
            simulate.write_csv(res)
            export.export(res, ctx=ctx)
            print("  " + snapshot.record(
                res, division,
                violations=snapshot_gate(division, ingest, banked_violations),
                replace_today=args.resnapshot, ctx=ctx))
            print("  " + liveodds.record(res, division))
            print("  " + oddslog.record(res, division))
            # no-points events (USDGC, Throw Pink): odds only, never fatal
            print("  " + sideodds.record(division, n_sims=args.sims, ctx=ctx))
        if not args.skip_projection:
            project_season(division, table, ctx.schedule, args.project_sims)

    if not args.skip_sim:
        movers.write_movers()
        print("  " + feed.write_feed())
        print("  " + liveodds.write_json(ctx))
        # every event so far, for the Event odds dropdown; never fatal
        print("  " + pastodds.write(ctx))
        # Read-side panels over the tracked history; both swallow their own
        # failures, so neither can cost the forecast a publish.
        print("  " + swings.write(ctx))
        print("  " + scorecard.write_json())

    capture(ctx)

    # The planners. Never fatal, for the same reason as the projections — and
    # the live loop carries the last published copies across.
    if not args.skip_projection:
        # The amateur planner pulls every sanctioned event (~1 min of API
        # calls), so it rides the daily run only — never the live loop. It
        # goes first: its pull (and the finished years it caches for the
        # likely repeats, dgpt/repeats.py) is what the tour planner's likely
        # repeats read.
        try:
            from . import amplan
            print("  " + amplan.build())
        except Exception as e:  # noqa: BLE001 - an experimental tab never fails the run
            print(f"  amplan export skipped ({e})")
        # The tour planner's bundle: a re-encode of tracked files under
        # data/tourplan/ and the 2027 calendar, plus data/cache's history.
        try:
            from . import tourplan
            print("  " + tourplan.export())
        except Exception as e:  # noqa: BLE001 - an experimental tab never fails the run
            print(f"  tourplan export skipped ({e})")

    # Publish-gate invariants (flag-only): the refresh must still succeed —
    # the workflows read the marker file after committing and turn violations
    # into a red run, so bad-looking data alerts without the site going stale.
    # The banked-points cross-check (dgpt.banked) rides in the same marker.
    try:
        from . import invariants
        invariants.run_checks(live=ingest, extra=banked_violations, ctx=ctx)
    except Exception as e:
        print(f"  invariant checks skipped ({e})")


if __name__ == "__main__":
    main()
