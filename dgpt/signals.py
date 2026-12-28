"""The small things a rating leaves out, each worth a little: the score model's `signals`.

Seven facts about a player, or a player at a course, move the rating they are
drawn at. None is worth much alone; held close to zero until the archive
supports them, together they beat the model without them at every distance
tested, from the next event to a year out (dgpt/lab/signals.py,
notes/LAB_SIGNALS.md).

About the player, the same at every event (ScoreModel.ratings):

    trend      the rating's move over the last 180 days, per 10 points
    number     PDGA number, a stand-in for how new they are, per 50,000 past 100,000
    age        years past 30, per 10. Published, or estimated (dgpt/ageest.py);
               a player with none counts as average
    style      strokes a round their long game loses to their rating, less what
               their putting does, over every archived throw

About the player at one event, so only where we know the course (ScoreModel.at_event):

    par4       their record on par 4s times how many this course has
    length     their record on long holes times how long these are
    course     the rating gap, times how much more or less a stroke is worth at
               a course this hard

The course is last year's at the same place, named by hand for each event in
the season file's `venues` (data/seasons/<year>.json). An event with none there
gets no course adjustment. Travel was tried too and is not here: whether a
player's last event was on another continent is unknown until the week, and
before then it is the same guess for everyone, which moves nobody.

Everything is read from the tracked archive, which the refresh keeps current as
events finish. The exception is throws.csv (style), which is updated by hand
(python -m dgpt.throws); until it is, style rests on older events, not on nothing.

    python -m dgpt.signals [--division FPO] [--event 270022]    # who moves, and why
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
from functools import lru_cache

import numpy as np

PLAYER = ("trend", "number", "age", "style")
EVENT = ("par4", "length", "course")
NAMES = PLAYER + EVENT
CENTRE = {"MPO": 1000.0, "FPO": 930.0}     # a middling tour rating, where `course` moves nobody

# Fitted by `python -m dgpt.lab.signals` on 2025-2026: strokes a round per unit of
# each (negative: more of it is better), the tour average it is measured
# from, and the 1st and 99th percentiles it is held within, so nobody is
# extrapolated past the players it was learned from.
WEIGHT = {
    "MPO": {"trend": 0.486, "number": -0.104, "age": 0.224, "style": 0.029,
            "par4": 0.284, "length": 0.687, "course": -0.217},
    "FPO": {"trend": 0.072, "number": -0.221, "age": 0.017, "style": 0.05,
            "par4": 0.365, "length": 0.443, "course": -0.661},
}
RANGE = {
    "MPO": {"trend": (0.055, -0.8, 1.3), "number": (-0.232, -1.769, 2.572), "age": (-0.29, -1.18, 1.16), "style": (-0.068, -3.172, 2.382),
            "par4": (0.002, -0.268, 0.265), "length": (-0.009, -0.967, 0.947), "course": (0.112, -0.555, 1.183)},
    "FPO": {"trend": (0.226, -1.4, 3.994), "number": (0.326, -1.443, 3.557), "age": (-0.136, -1.38, 1.57), "style": (-0.122, -4.668, 3.262),
            "par4": (0.004, -0.209, 0.224), "length": (-0.008, -0.697, 0.668), "course": (-0.093, -1.058, 0.756)},
}


def player_values(entries, pdga: int, when: dt.date, rating: float, slope: float, style: float, ages) -> list[float]:
    """The PLAYER signals on `when`, from what was known then. NaN: not known."""
    from . import ageest
    from .lab import lag
    age = ageest.player_age(int(pdga), when, *ages)
    return [lag.values(entries, when, rating, slope)["trend_180"] / 10, (pdga - 100000) / 50000,
            np.nan if age is None else (age["mid"] - 30) / 10, style]


def load_ages() -> tuple:
    from . import ageest, ages
    return ageest.load_estimates(), ageest.load_overrides(), ages.load()


def add_style(events, only=None) -> None:
    """Fill e.record["style"] from the throws of every event before each one."""
    from . import archive
    from .lab import throwtest
    years = [y for y in sorted({e.start.year for e in events}) if (archive.season_dir(y) / "throws.csv").exists()]
    throwtest.split(events, throwtest._cards(years))
    throwtest.add_history(events, window=None, only=only)
    for e in events if only is None else only:
        e.record["style"] = e.record["t_long_game"] - e.record["t_putting"]


def course_scale(e, history) -> float:
    """How much more than usual a rating gap is worth at e's course: 0 is usual."""
    from .lab import models
    if not e.feet_per_hole or not history:
        return 0.0
    a, b, c = models._ssa_from_layout(history)
    return models._course_scale(a + b * e.par_per_hole + c * e.feet_per_hole) - 1


def strokes(division: str, values: dict, weights: dict) -> np.ndarray:
    """Strokes a round (negative is better) for {signal: (n,) values}."""
    total = 0.0
    for name, x in values.items():
        centre, lo, hi = RANGE[division][name]
        x = np.asarray(x, dtype=float)
        total = total + weights[name] * (np.clip(np.where(np.isnan(x), centre, x), lo, hi) - centre)
    return total


# ------------------------------------------------------------------ today

@dataclasses.dataclass
class _Today:
    entries: dict      # pdga -> lab ledger entries
    style: dict        # pdga -> strokes a round
    skill: dict        # par4 / length -> {pdga: skill}
    venues: dict       # calendar id -> {par4, length, course}


@lru_cache(maxsize=None)
def _today(when: dt.date) -> dict[str, _Today]:
    """What the archive says on `when`, read once a run."""
    from . import season
    from .lab import data, holes, lag
    events = data.load(data.live_seasons(), features=False)
    known = {int(k): int(v) for k, v in (season.current().raw.get("venues") or {}).items() if k.isdigit()}
    book = lag.ledger(events)
    probes, visits = {}, {}
    none = np.zeros(0, dtype=int)
    for div in ("MPO", "FPO"):
        mine = [e for e in events if e.division == div]
        if not mine:
            continue
        everyone = np.array(sorted({int(p) for e in mine for p in e.pdga}))
        # an event today with everyone in it and nothing played: the lab then
        # says what it would have known about each of them
        probes[div] = dataclasses.replace(
            mine[-1], start=when, end=when, pdga=everyone, rating=np.zeros(len(everyone)), record={},
            **{f: none for f in ("h_i", "h_seq", "h_layout", "h_course", "h_no", "h_score", "h_par", "h_len")}, ids=None)
        by_tid = {e.tid: e for e in mine}
        for cal, tid in known.items():
            if tid in by_tid:
                visits[div, cal] = dataclasses.replace(by_tid[tid], start=when, end=when, ids=None, record={})
    add_style(events + list(probes.values()), only=list(probes.values()))
    holes.add_skills(events + list(probes.values()) + list(visits.values()), names=("par4", "length"))
    out = {}
    for div, probe in probes.items():
        history = [e for e in events if e.division == div and e.end < when]
        who = [int(p) for p in probe.pdga]
        out[div] = _Today(
            entries={p: x for (d, p), x in book.items() if d == div},
            style=dict(zip(who, probe.record["style"])),
            skill={n: dict(zip(who, probe.skill[n])) for n in ("par4", "length")},
            venues={cal: {**{n: float(np.mean(v.exposure[n])) for n in ("par4", "length")}, "course": course_scale(v, history)}
                    for (d, cal), v in visits.items() if d == div})
    return out


def today(division: str, pdga_numbers, ratings, when: dt.date | None = None) -> dict[str, np.ndarray]:
    """The PLAYER signals for players about to play on `when` (default today)."""
    from .lab import holes, lag
    when = when or dt.date.today()
    know, ages = _today(when).get(division), load_ages()
    rows = []
    for p, r in zip(pdga_numbers, ratings):
        now = lag.Entry(when, when, float(r), 0.0, 0)
        past = know.entries.get(int(p), []) if know else []
        rows.append(player_values(past + [now], int(p), when, float(r), holes.HOLE_SLOPE[division],
                                  know.style.get(int(p), 0.0) if know else 0.0, ages))
    return dict(zip(PLAYER, np.array(rows, dtype=float).reshape(-1, len(PLAYER)).T))


@lru_cache(maxsize=None)
def _calendar_ids(season_year: int) -> dict[int, int]:
    """Tournament id -> calendar id: an event keeps its calendar id when the PDGA gives it its own."""
    from . import schedule
    return {int(r["tournament_id"]): int(r["calendar_id"]) for r in schedule.load() if r.get("calendar_id")}


def at_course(division: str, pdga_numbers, ratings, event_id: int, when: dt.date | None = None
              ) -> dict[str, np.ndarray] | None:
    """The EVENT signals at an event (by tournament or calendar id); None if its course is not known."""
    from . import config, season
    venues = season.current().raw.get("venues") or {}
    if str(event_id) not in venues:
        event_id = _calendar_ids(config.SEASON).get(int(event_id), event_id) if venues else event_id
        if str(event_id) not in venues:
            return None
    know = _today(when or dt.date.today()).get(division)
    course = know.venues.get(int(event_id)) if know else None
    if course is None:
        return None
    out = {n: np.array([know.skill[n].get(int(p), 0.0) for p in pdga_numbers]) * course[n] for n in ("par4", "length")}
    out["course"] = (np.asarray(ratings, dtype=float) - CENTRE[division]) / 10 * course["course"]
    return out


def main(argv=None) -> None:
    from . import ratings as current, scoremodel
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--division", choices=("MPO", "FPO"), default="MPO")
    ap.add_argument("--event", type=int, help="also at this event (tournament or calendar id)")
    ap.add_argument("--top", type=int, default=12)
    args = ap.parse_args(argv)
    div, w = args.division, WEIGHT[args.division]
    now = current.current(div)
    know = _today(dt.date.today())[div]
    from .lab import data
    names = {int(p): n for e in data.load(data.live_seasons(), features=False) if e.division == div for p, n in zip(e.pdga, e.names)}
    pdga = [p for p in know.entries if now.get(p)]
    rtg = np.array([float(now[p]) for p in pdga])
    values = today(div, pdga, rtg)
    if args.event:
        values |= at_course(div, pdga, rtg, args.event) or {}
    k = scoremodel.LIVE.points_per_stroke[div]
    each = {n: -k * strokes(div, {n: v}, w) for n, v in values.items()}
    total = sum(each.values())
    order = np.argsort(-total)
    print(f"{div}: rating points each signal moves a player\n\n{'player':<26}{'rating':>7}"
          + "".join(f"{n:>8}" for n in each) + f"{'total':>8}")
    for i in [*order[:args.top], None, *order[-args.top:]]:
        print("  ..." if i is None else f"{names.get(pdga[i], pdga[i])!s:<26.25}{rtg[i]:>7.0f}"
              + "".join(f"{x[i]:>+8.1f}" for x in each.values()) + f"{total[i]:>+8.1f}")


if __name__ == "__main__":
    main()
