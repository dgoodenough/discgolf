"""Publish-gate sanity checks on live-event data (flag loudly, never block).

Every wrong live number this season shipped through a gap that was visible at
ingest: the Jomez leaderboard inversion (b4cfb56) put the model's reconstructed
totals in a different order than the sheet's own authoritative RunningPlace.
These checks compare what the model is about to publish for each live event
against the sheet's own account of the leaderboard, plus cheap bounds that
catch parsing the wrong field (a to-par of -62, nine "rounds remaining").

Posture matches validate.py: the refresh and its data commit always proceed.
Violations are written to data/cache/invariant_violations.txt and the
workflows turn a non-empty marker into a red run AFTER the publish, so the
owner is notified without the site going stale. Marker lines are stable keys
(no scores in them) so the workflows can de-duplicate alerts; the human-
readable detail goes to the run log.

Runs inside every refresh (the fetches are memoized per process, so it adds
no extra API traffic) and standalone:

    python -m dgpt.invariants [--strict]
"""
from __future__ import annotations

import itertools
import sys

from . import config, live_api, schedule

MARKER = config.CACHE_DIR / "invariant_violations.txt"
# Event to-par outside this = wrong field parsed. PER ROUND, because the bound
# has to hold for a 4-round major as well as a 3-round elite stop: a flat
# window sized for three rounds reads a legitimate fourth round as a
# violation. Chosen so three rounds reproduces the old flat (-45, +80).
#
# The width is also the depth of the field, not just its length. A DGPT stop
# is ~150 touring pros; Pro Worlds admits qualifiers rated a hundred points
# below that, and the model's own arithmetic puts a 900-rated player in a
# 1010-rated field around +15 a round before any bad luck at all — comfortably
# past a flat +80 over four rounds, for a score that is entirely real.
CUR_MIN_PER_ROUND, CUR_MAX_PER_ROUND = -15.0, 27.0
REM_MAX = 6.0    # DGPT events run <= 5 rounds incl. finals; more = bad FinalRound math
MAX_PAIRS = 5    # ordering violations reported per event/division


def check_event(tid: int, division: str) -> list[str]:
    """Stable violation keys for one live event's division ([] when clean)."""
    out: list[str] = []
    field = live_api.live_field(tid, division)
    if not field:
        # An event in progress that we can see NOTHING about — no scores and no
        # registration list — is the loudest signal there is, and this check
        # used to treat it as clean. Pro Worlds' round-1 sheet went empty on
        # the morning of the event; the pipeline stopped knowing who was in the
        # 208-player field, fell back to participation rates, and published
        # that for six hours without a word (2026-08-26).
        #
        # Both sources have to be dark before this fires. A live event with no
        # scores yet is normal for the hours between the UTC date rolling over
        # and the first tee time — its roster is readable throughout, so the
        # ordinary morning stays quiet.
        #
        # PDGA not listing the division at all is a different fact — the
        # division is not playing here (USWDGC carries no MPO) — and the rest
        # of the pipeline already reads it that way. Only a division PDGA
        # agrees is playing can be one we have gone blind on.
        try:
            event = live_api.fetch_event(tid)
            divs = {d.get("Division") for d in (event.get("Divisions") or [])}
        except Exception:  # noqa: BLE001 - a failed fetch is not a data violation
            return out
        # Deliberately the two LIVE sources, not registered_roster — that now
        # falls back to a committed last-known-good roster, which is exactly
        # what keeps the forecast sane while PDGA is dark and exactly what
        # must not be allowed to report that PDGA is back.
        dark = not (live_api._live_roster(tid, division) or live_api.page_registrants(tid))
        if division in divs and dark:
            out.append(f"{tid} {division} no-field")
            print(f"  invariant: event is live but neither scores nor a registration list are readable ({tid} {division})")
            _describe_dark(tid, division, event)
        return out

    event = live_api.fetch_event(tid)
    n_rounds = len(live_api._real_rounds(event)) or 3
    cur_min, cur_max = CUR_MIN_PER_ROUND * n_rounds, CUR_MAX_PER_ROUND * n_rounds
    for pdga, rec in field.items():
        if not (cur_min <= rec["cur"] <= cur_max):
            out.append(f"{tid} {division} bounds cur {rec['name'] or pdga}")
            print(f"  invariant: {rec['name']} cur={rec['cur']:+g} outside [{cur_min}, {cur_max}] ({tid} {division})")
        if not (0.0 <= rec["rem"] <= REM_MAX):
            out.append(f"{tid} {division} bounds rem {rec['name'] or pdga}")
            print(f"  invariant: {rec['name']} rem={rec['rem']} rounds outside [0, {REM_MAX}] ({tid} {division})")

    # Ordering: our reconstructed totals must agree with the latest sheet's
    # own RunningPlace wherever both exist. A strict inversion (worse score,
    # better place) is exactly the Jomez failure signature.
    div = next((d for d in event.get("Divisions", []) if d.get("Division") == division), None)
    latest = div.get("LatestRound") if div else None
    if not latest:
        return out
    try:
        scores = live_api.fetch_round(tid, division, latest).get("scores") or []
    except Exception:
        return out
    place = {
        s["PDGANum"]: int(s["RunningPlace"])
        for s in scores
        if s.get("PDGANum") and s.get("RunningPlace")
    }
    # The sheet ranks on its own total, which at the Powerball Cup includes the
    # "* adv" starting strokes that live_field keeps out of `cur`.
    rows = sorted(
        (rec["cur"] + rec.get("adv", 0.0), place[p], rec["name"] or str(p))
        for p, rec in field.items()
        if p in place
    )
    reported = 0
    for (ca, pa, na), (cb, pb, nb) in itertools.combinations(rows, 2):
        if cb > ca + 1e-9 and pb < pa:  # b scored worse yet placed better
            out.append(f"{tid} {division} inversion {nb} ahead-of {na}")
            if reported < MAX_PAIRS:
                print(f"  invariant: {nb} ({cb:+g}) holds place {pb} ahead of {na} ({ca:+g}, place {pa}) ({tid} {division})")
            reported += 1
    if reported > MAX_PAIRS:
        print(f"  invariant: ... {reported - MAX_PAIRS} more inversions ({tid} {division})")
    return out


def _describe_dark(tid: int, division: str, event: dict) -> None:
    """Say what we actually saw when an event reads as dark.

    "We cannot see it" and "there is nothing to see" need different fixes, and
    the alert could not tell them apart — a whole day of Pro Worlds went by
    with the answer only obtainable by opening PDGA by hand. The four numbers
    below separate them: no LatestRound means PDGA has not opened scoring, a
    LatestRound with an empty sheet means it is open and unpopulated, and rows
    on the sheet with no field built from them means the bug is ours.

    Best-effort and log-only: never raises, and never touches the marker file,
    whose lines have to stay stable keys for the workflows to de-duplicate on.
    """
    try:
        div = next((d for d in (event.get("Divisions") or [])
                    if d.get("Division") == division), {})
        latest = div.get("LatestRound")
        rounds = sorted(str(k) for k in (event.get("RoundsList") or {}))
        print(f"  invariant: {tid} {division} LatestRound={latest!r} "
              f"FinalRound={event.get('FinalRound')!r} Rounds={event.get('Rounds')!r} "
              f"RoundsList={rounds}")
        for rnd in dict.fromkeys([1, int(latest)] if latest else [1]):
            try:
                body = live_api.fetch_round(tid, division, rnd)
            except Exception as e:  # noqa: BLE001
                print(f"  invariant: {tid} {division} round {rnd} fetch failed: {type(e).__name__} {e}")
                continue
            scores = body.get("scores")
            keys = sorted(body)[:8]
            n = len(scores) if isinstance(scores, list) else "n/a"
            print(f"  invariant: {tid} {division} round {rnd}: body keys={keys} "
                  f"scores={type(scores).__name__} n={n}")
            # What ARE the rows? A handful of rows on a 200-player sheet is not
            # a field, and the row keys say what it is instead — player rows
            # carry PDGANum, anything else is a container we are meant to
            # descend into (Pro Worlds, 2026-08-27: two rows for two courses).
            for row in (scores or [])[:2] if isinstance(scores, list) else []:
                if isinstance(row, dict):
                    ident = {k: row[k] for k in
                             ("PDGANum", "Name", "Pool", "RoundPool", "Division", "LayoutID")
                             if k in row}
                    print(f"  invariant: {tid} {division} round {rnd} row keys={sorted(row)[:14]}")
                    print(f"  invariant: {tid} {division} round {rnd} row ident={ident}")
                else:
                    print(f"  invariant: {tid} {division} round {rnd} row is {type(row).__name__}: {str(row)[:120]}")
    except Exception as e:  # noqa: BLE001 - diagnostics must never fail a check
        print(f"  invariant: could not describe {tid} {division}: {type(e).__name__} {e}")


def live_violations(ctx=None) -> list[str]:
    """The ingest checks over every live points event (no marker written).

    refresh runs this BEFORE recording the day's prediction snapshot, so a
    division failing it skips the snapshot rather than freezing a known-bad
    state as the day of record (notes/HARDENING.md item 8). The fetches are
    memoized per process, so running it early costs nothing extra.
    """
    violations: list[str] = unlinked_events(ctx.schedule if ctx else None)
    for row in (ctx.live if ctx else schedule.live_events()):
        for division in ("MPO", "FPO"):
            if not row[division.lower()]:
                continue
            try:
                violations += check_event(row["tournament_id"], division)
            except Exception as e:
                # a transient fetch failure is not a data violation; just note it
                print(f"  invariant check skipped for {row['tournament_id']} {division}: {e}")
    return violations


def unlinked_events(rows: list[dict] | None = None, today=None) -> list[str]:
    """A calendar event that has reached its start date with no PDGA id.

    It carries a synthetic placeholder id (season spec `placeholder_ids`),
    which is never fetched and never banked: left alone it would be drawn as
    still to play forever while its real results go uncounted. So it is
    loud from the first day — the fix is its pdga_id in the calendar, or the
    listing that links it. Two weeks out it is a warning only.
    """
    import datetime as dt
    today = today or dt.date.today()
    try:
        rows = rows if rows is not None else schedule.load()
    except Exception:  # noqa: BLE001 - no schedule is the build's problem, not this check's
        return []
    out = []
    for r in rows:
        if not r.get("placeholder"):
            continue
        start = dt.date.fromisoformat(r["start_date"])
        if start <= today:
            print(f"  UNLINKED: {r['name']} started {r['start_date']} with no PDGA id "
                  f"(placeholder {r['tournament_id']}) — pin pdga_id in the calendar")
            out += [f"{r['tournament_id']} {d} unlinked-event-started" for d in ("MPO", "FPO")
                    if r.get(d.lower())]
        elif (start - today).days <= 14:
            print(f"::warning::{r['name']} starts {r['start_date']} and has no PDGA id yet")
    return out


def for_division(violations: list[str], division: str) -> list[str]:
    """The keys that concern one division. Live keys read "<tid> <DIV> ...",
    banked-points keys "banked <tid|total> <DIV> ..."."""
    return [v for v in violations if division in v.split()[:3]]


def run_checks(write_marker: bool = True, *, live: list[str] | None = None,
               extra: list[str] | None = None, ctx=None) -> list[str]:
    """Check every live points event; write the marker file (empty = clean).

    `live` reuses violations refresh already computed with live_violations();
    `extra` folds in other publish-gate keys (dgpt.banked) so the workflows
    read one marker for every check.
    """
    violations = list(live_violations(ctx) if live is None else live) + list(extra or ())
    if write_marker:
        MARKER.parent.mkdir(parents=True, exist_ok=True)
        MARKER.write_text("".join(v + "\n" for v in sorted(violations)), encoding="utf-8")
    if violations:
        print(f"  INVARIANT VIOLATIONS: {len(violations)} (marker: {MARKER})")
    else:
        print("  invariants: clean")
    return violations


def main() -> None:
    strict = "--strict" in sys.argv
    violations = run_checks()
    sys.exit(1 if strict and violations else 0)


if __name__ == "__main__":
    main()
