"""Tour premium and rating lag, for the score model. Off by default.

A player's strokes beyond their rating at tour events mix two things, and the
model lab measures them apart (dgpt/lab/lag.py, notes/MODEL_IDEAS.md §3,
notes/LAB.md):

    premium      how they play at tour events against a rating that has caught
                 up (the one they held six months or more later): the "raises
                 their game on tour" effect. The lab finds none, so the switch
                 gives it no weight; it is computed so it can be looked at.
    lag          how they have played against the rating they held at the
                 time, in events that ended in the last 60 days, and 60 to 180
                 days ago: the rating not having caught up yet. Real in FPO,
                 small in MPO, and it fades with the event's age.

A score model carries it as `lag` (dgpt/scoremodel.py): None, or WEIGHT below, the share
of each component that carries into the next event, as the lab fitted it.
When on, every score draw uses a *model rating*:

    model rating = rating - (sum of weight x component, strokes a round) x rating points a stroke

so an FPO player who has beaten their rating by two strokes a round over the
last 60 days plays about 7 points above it. Between seasons the last-60-days
window is empty, so the switch moves little until the season is under way. The official rating is still what
the site shows, the history records and players[].rating exports.

Everything here reads only the tracked round archive (data/archive/<season>/,
at-event ratings from event_ratings.csv) through the lab's own loader and the
lab's own lag.values, so the forecast and the lab compute the same numbers.
A player with no archived holes keeps their rating.

    python -m dgpt.record              # the biggest model-rating moves
    python -m dgpt.record --division FPO --top 30
"""
from __future__ import annotations

import argparse
import datetime as dt
from functools import lru_cache

import numpy as np

from .lab import lag

# The lab's fitted carries, 2025-2026 archive on at-event ratings: notes/LAB.md,
# "+ rating lag, last 180 days (the forecast switch's shape)". Refit by
# rerunning `python -m dgpt.lab` and copying that line's weights. The premium
# is computed (and listed by the CLI) but carries nothing: it earned nothing in
# the lab, alone or beside the lag. Its fitted weights there, 0.20 MPO / 0.11
# FPO, are what to try if a later archive says otherwise.
WEIGHT = {
    "MPO": {"premium": 0.0, "lag_0_60": 0.26, "lag_60_180": 0.04},
    "FPO": {"premium": 0.0, "lag_0_60": 0.46, "lag_60_180": 0.19},
}


@lru_cache(maxsize=None)
def _ledgers() -> dict[str, dict[int, list[lag.Entry]]]:
    """{division: {pdga: archived entries in start order}}, read once."""
    from .lab import data
    out: dict[str, dict[int, list[lag.Entry]]] = {"MPO": {}, "FPO": {}}
    for (div, p), entries in lag.ledger(data.load(data.live_seasons(), features=False)).items():
        out.setdefault(div, {})[p] = entries
    return out


def components(division: str, pdga_numbers, ratings, when: dt.date | None = None
               ) -> dict[str, np.ndarray]:
    """{component: (n,) strokes a round} for players about to play on `when`
    (default today) at `ratings`. Today's rating counts as caught up for any
    event 180 days or more back, as the predicted event's own rating does in
    the lab."""
    from .lab import holes
    when = when or dt.date.today()
    book = _ledgers().get(division, {})
    slope = holes.HOLE_SLOPE[division]
    rows = []
    for p, r in zip(pdga_numbers, ratings):
        now = lag.Entry(when, when, float(r), 0.0, 0)
        rows.append(lag.values(book.get(int(p), []) + [now], when, float(r), slope))
    return {name: np.array([row[name] for row in rows], dtype=float) for name in lag.RECORD_FEATURES}


def model_ratings(division: str, pdga_numbers, ratings, weights: dict[str, float],
                  points_per_stroke: float, when: dt.date | None = None,
                  known: dict[str, np.ndarray] | None = None) -> np.ndarray:
    """`ratings` moved by each weighted component, in rating points.
    `known` stands in for today's components, read from the archive."""
    ratings = np.asarray(ratings, dtype=float)
    comp = components(division, pdga_numbers, ratings, when) if known is None else known
    strokes = sum(w * comp[name] for name, w in weights.items())
    return ratings - strokes * points_per_stroke


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--division", choices=("MPO", "FPO"), default="MPO")
    ap.add_argument("--top", type=int, default=15)
    args = ap.parse_args(argv)
    from . import ratings as current, scoremodel
    from .lab import data

    names = {int(p): n for e in data.load(data.live_seasons(), features=False) if e.division == args.division
             for p, n in zip(e.pdga, e.names)}
    now = current.current(args.division)
    pdga = [p for p in _ledgers()[args.division] if now.get(p)]
    rtg = np.array([float(now[p]) for p in pdga])
    k = scoremodel.LIVE.points_per_stroke[args.division]
    w = WEIGHT[args.division]
    comp = components(args.division, pdga, rtg)
    shift = model_ratings(args.division, pdga, rtg, w, k) - rtg
    order = np.argsort(-shift)
    print(f"{args.division}: {len(pdga)} rated players with archived holes, as of today. Components in")
    print("strokes a round (negative beats the rating); weights " +
          ", ".join(f"{n} {v}" for n, v in w.items()) + f"; {k} rating points a stroke.\n")
    print(f"{'player':<28}{'rating':>7}" + "".join(f"{n:>12}" for n in lag.RECORD_FEATURES) + f"{'model shift':>13}")
    for i in list(order[: args.top]) + [None] + list(order[-args.top:]):
        if i is None:
            print("  ...")
            continue
        print(f"{names.get(pdga[i], pdga[i])!s:<28}{rtg[i]:>7.0f}"
              + "".join(f"{comp[n][i]:>+12.2f}" for n in lag.RECORD_FEATURES) + f"{shift[i]:>+13.1f}")


if __name__ == "__main__":
    main()
