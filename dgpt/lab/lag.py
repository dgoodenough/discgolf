"""Tour premium and rating lag: a player's record against their rating, taken apart.

At a tour event, a player's strokes beyond what their rating predicts
(lab.holes: their score on each hole against the players who played it, less
the rating gap's worth) mix two different things:

    premium   how the player plays at tour events against their whole record,
              every rated round anywhere: the "raises (or drops) their game on
              tour" effect. If it exists it persists.
    lag       how far the rating trails the player's current level. A PDGA
              rating is built from about a year of rounds and updates monthly,
              so a rising player beats it and a fading one trails it until it
              catches up. It fades as the rating catches up.

Measured apart, each from events that ended before the one being predicted:

    premium         strokes a round beyond a *caught-up* rating: for each past
                    event, the rating the player held at their first archived
                    event CATCH_UP days or more later (this event's included),
                    which by then counts that event's rounds and the ones around
                    it, so the lag is gone. Only events whose caught-up rating
                    is known by now count. The caught-up rating also counts tour
                    rounds, which dilutes the premium; the fitted weight absorbs
                    that.
    lag_<a>_<b>     strokes a round beyond the rating held at the time, from
                    events that ended a to b days ago (`lag_365_up`: more than a
                    year). The pattern across windows is the lag's shape: if the
                    rating is slow, the recent windows carry the most.
    trend_<d>       how many points the rating has moved in d days: the rating
                    now less the one held at the player's latest archived event
                    d or more days earlier (0 with none).

Strokes a round are negative where a player beats the rating; trend is in
rating points, positive where it rose. Every value is shrunk toward zero by
SHRINK holes of evidence, as the record is.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from . import holes

CATCH_UP = 180                                       # days until a rating has caught up
WINDOWS = ((0, 60), (60, 180), (180, 365), (365, None))
TRENDS = (90, 180, 365)
SHRINK = holes.SKILL_SHRINK
PER_ROUND = 18


def window_name(lo: int, hi: int | None) -> str:
    return f"lag_{lo}_{hi}" if hi is not None else f"lag_{lo}_up"


NAMES = ("premium",) + tuple(window_name(a, b) for a, b in WINDOWS) + tuple(f"trend_{d}" for d in TRENDS)
# What dgpt/record.py computes for the forecast: the premium, and the lag from
# events under 180 days old. The switch weights only the lag (SWITCH_FEATURES):
# the premium earned nothing in the lab, and older windows and the trends
# added nothing either (notes/LAB.md), so those stay lab-only.
RECORD_FEATURES = ("premium", "lag_0_60", "lag_60_180")
SWITCH_FEATURES = ("lag_0_60", "lag_60_180")


@dataclass
class Entry:
    """One player at one event: what the archive says about it."""
    start: dt.date
    end: dt.date
    rating: float        # held at the event
    resid: float         # strokes beyond that rating, summed over the holes
    holes: int


def ledger(events) -> dict[tuple[str, int], list[Entry]]:
    """{(division, pdga): entries in start order} for every graded player-event."""
    out: dict[tuple[str, int], list[Entry]] = defaultdict(list)
    for e in sorted(events, key=lambda e: e.start):
        if e.h_i is None or not len(e.h_i):
            continue
        y, x = holes.relative(e)
        resid = y + x * holes.HOLE_SLOPE[e.division]
        sums = np.bincount(e.h_i, resid, minlength=e.n)
        counts = np.bincount(e.h_i, minlength=e.n)
        for p, r, s, c in zip(e.pdga, e.rating, sums, counts):
            out[(e.division, int(p))].append(Entry(e.start, e.end, float(r), float(s), int(c)))
    return out


def values(entries: list[Entry], when: dt.date, rating_now: float, slope: float) -> dict[str, float]:
    """Every NAMES value for a player about to play on `when` at `rating_now`."""
    past = [x for x in entries if x.end < when]
    out: dict[str, float] = {}
    num = den = 0.0
    for x in past:
        later = next((y for y in entries if y.start >= x.end + dt.timedelta(days=CATCH_UP)
                      and y.start <= when), None)
        if later is None:
            continue
        # the same strokes, against the rating that caught up: each hole's
        # expected score moves by the rating difference's worth
        num += x.resid + x.holes * (later.rating - x.rating) * slope
        den += x.holes
    out["premium"] = num / (den + SHRINK) * PER_ROUND
    for lo, hi in WINDOWS:
        sel = [x for x in past if (when - x.end).days >= lo and (hi is None or (when - x.end).days < hi)]
        s, n = sum(x.resid for x in sel), sum(x.holes for x in sel)
        out[window_name(lo, hi)] = s / (n + SHRINK) * PER_ROUND
    for d in TRENDS:
        before = [x for x in entries if x.start <= when - dt.timedelta(days=d)]
        out[f"trend_{d}"] = rating_now - before[-1].rating if before else 0.0
    return out


def add_record(events) -> None:
    """Fill e.record[name] for every NAMES value, from events before each one."""
    book = ledger(events)
    for e in events:
        slope = holes.HOLE_SLOPE[e.division]
        rows = [values(book.get((e.division, int(p)), []), e.start, float(r), slope)
                for p, r in zip(e.pdga, e.rating)]
        e.record = {name: np.array([row[name] for row in rows]) for name in NAMES}
