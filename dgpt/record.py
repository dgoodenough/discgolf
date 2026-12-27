"""Each player's record against their rating, for the score model. Off by default.

The model lab's biggest gain in both divisions (notes/MODEL_IDEAS.md §3,
notes/LAB.md, candidate "+ each player's record against their rating"): on
every archived hole, a player's strokes relative to the players who played
that same hole, less what the rating gap between them predicts, averaged and
shrunk toward zero (lab.holes.SKILL_SHRINK holes of evidence count half).
About half of it carries into the next event. Ratings lag, and some players
keep beating theirs (or trailing them) for longer than the rating admits.

The switch is `simulate.RATING_RECORD`: None (off) or WEIGHT below, the share
of a player's record that carries, as the lab fitted it. When on, every score
draw uses a *model rating*:

    model rating = rating - weight * record (strokes a round) * rating points a stroke

so a player who has beaten their rating by a stroke a round plays about three
points above it. The official rating is still what the site shows, the
history records and players[].rating exports.

Everything here reads only the tracked round archive (data/archive/<season>/),
through the lab's own loader, so the forecast and the lab measure the same
thing. A player with no archived holes has no record and keeps their rating.

    python -m dgpt.record              # the strongest and weakest records
    python -m dgpt.record --division FPO --top 30
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from functools import lru_cache

import numpy as np

# The lab's fitted carry, 2025-2026 archive: notes/LAB.md, "+ each player's
# record against their rating, every hole" ("overall skill x0.53" / "x0.42").
# Refit by rerunning `python -m dgpt.lab` and reading that line.
WEIGHT = {"MPO": 0.53, "FPO": 0.42}
HOLES_PER_ROUND = 18


def records_from(events, division: str) -> dict[int, tuple[float, int]]:
    """{pdga: (strokes a round versus their rating, holes behind it)} from
    lab events: the lab's `overall` hole skill (lab.holes.add_skills) as it
    would stand for an event after all of them, times 18."""
    from .lab import holes

    num: dict[int, float] = defaultdict(float)
    den: dict[int, float] = defaultdict(float)
    for e in events:
        if e.division != division or e.h_i is None or not len(e.h_i):
            continue
        y, x = holes.relative(e)
        resid = y + x * holes.HOLE_SLOPE[division]
        sums = np.bincount(e.h_i, resid, minlength=e.n)
        counts = np.bincount(e.h_i, minlength=e.n)
        for p, s, c in zip(e.pdga, sums, counts):
            num[int(p)] += float(s)
            den[int(p)] += float(c)
    return {p: (num[p] / (den[p] + holes.SKILL_SHRINK) * HOLES_PER_ROUND, int(den[p]))
            for p in num}


@lru_cache(maxsize=None)
def _records() -> dict[str, dict[int, tuple[float, int]]]:
    from .lab import data
    events = data.load(features=False)
    return {div: records_from(events, div) for div in ("MPO", "FPO")}


def strokes_per_round(division: str) -> dict[int, float]:
    """{pdga: strokes a round the player beats (negative) or trails their rating by}."""
    return {p: r for p, (r, _n) in _records().get(division, {}).items()}


def model_ratings(division: str, pdga_numbers, ratings, weight: float,
                  points_per_stroke: float) -> np.ndarray:
    """`ratings` shifted by `weight` of each player's record, in rating points."""
    rec = strokes_per_round(division)
    shift = np.array([rec.get(int(p), 0.0) for p in pdga_numbers], dtype=float)
    return np.asarray(ratings, dtype=float) - weight * shift * points_per_stroke


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--division", choices=("MPO", "FPO"), default="MPO")
    ap.add_argument("--top", type=int, default=15)
    args = ap.parse_args(argv)
    from . import simulate
    from .lab import data

    names = {int(p): n for e in data.load(features=False) if e.division == args.division
             for p, n in zip(e.pdga, e.names)}
    recs = _records()[args.division]
    k = simulate.RATING_PTS_PER_STROKE[args.division]
    w = WEIGHT[args.division]
    order = sorted(recs, key=lambda p: recs[p][0])
    print(f"{args.division}: {len(recs)} players with archived holes. Negative beats the rating;")
    print(f"the model rating moves by -{w} x record x {k} rating points.\n")
    print(f"{'player':<28}{'record':>8}{'holes':>7}{'model shift':>13}")
    for p in order[: args.top] + [None] + order[-args.top:]:
        if p is None:
            print("  ...")
            continue
        r, n = recs[p]
        print(f"{names.get(p, p)!s:<28}{r:>+8.2f}{n:>7}{-w * r * k:>+13.1f}")


if __name__ == "__main__":
    main()
