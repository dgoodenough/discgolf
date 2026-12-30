"""Fit and grade the score model's small signals (dgpt/signals.py).

    python -m dgpt.lab.signals [--report notes/LAB_SIGNALS.md]

A season forecast is about next week and about October, so the signals are
fitted and graded at four distances: from what was known at the event itself,
and from each player's latest archived event 60-120, 150-240 and 270-365 days
before it. What they explain is what the live model without them leaves: the
rating then, its lag, and the shipped rating points a stroke all stay put.

Each weight is a least-squares fit pulled toward zero. PULL is the size, in
strokes a round for one typical step of a signal, that we believed in before
looking; the fit moves past it only as the evidence allows. It was set at 0.1
before the first run, and half and double are here to show it is not the
choice that makes the result. Graded walking forward: each event by weights
fitted on events that ended before it began.

    log score    mean log likelihood of each player's event total: the gain over
                 the live model without signals, above zero is better
    explained    points of the variance of event results explained beyond it
    winner       change in -log P(the player who won), below zero is better
"""
from __future__ import annotations

import argparse
import dataclasses
from collections import defaultdict
from pathlib import Path

import numpy as np

from .. import scoremodel, signals
from ..liereplay import win_odds
from . import backtest, data, lag

DISTANCES = (("at the event", 0, 0), ("2-4 months", 60, 120), ("5-8 months", 150, 240), ("9-12 months", 270, 365))
PULL = 0.1
NOISE = 20.0                  # variance of a round beyond the rating, strokes squared
WARMUP = 3
MIN_PLAYERS = 8
BOOT = 2000
ALL = signals.NAMES + signals.RETIRED      # what the lab measures; the live model draws with signals.NAMES
SETS = (("All together", PULL, signals.NAMES), ("All, pulled twice as hard", PULL / 2, signals.NAMES),
        ("All, pulled half as hard", PULL * 2, signals.NAMES), ("All, no pull", None, signals.NAMES),
        ("Player signals only", PULL, signals.PLAYER), ("All, and the retired ones", PULL, ALL),
        *((f"Only {n}" + " (retired)" * (n in signals.RETIRED), PULL, (n,)) for n in ALL))


def add_style(events, only=None) -> None:
    """Fill e.record["style"] from the throws of every event before each one."""
    from .. import archive
    from . import throwtest
    years = [y for y in sorted({e.start.year for e in events}) if (archive.season_dir(y) / "throws.csv").exists()]
    throwtest.split(events, throwtest._cards(years))
    throwtest.add_history(events, window=None, only=only)
    for e in events if only is None else only:
        e.record["style"] = e.record["t_long_game"] - e.record["t_putting"]


def add_known(events) -> None:
    """Fill e.signals with every signal as it stood the day before each event."""
    add_style(events)
    book, ages = lag.ledger(events), signals.load_ages()
    for e in events:
        rows = [signals.player_values([x for x in book.get((e.division, int(p)), []) if x.start <= e.start],
                                      int(p), e.start, float(r), e.division, ages)
                for p, r in zip(e.pdga, e.rating)]
        e.signals = dict(zip(signals.PLAYER, np.array(rows, dtype=float).T))
        e.signals["style"] = e.record["style"]
        for n in ("par4", "length"):
            e.signals[n] = e.skill[n] * e.exposure[n]
        past = [b for b in events if b.division == e.division and b.end < e.start]
        e.signals["course"] = (e.rating - signals.CENTRE[e.division]) / 10 * signals.course_scale(e, past)


@dataclasses.dataclass
class Row:
    """One event seen from one distance."""
    event: data.Event
    distance: int
    values: np.ndarray        # (n, ALL)
    rating: np.ndarray        # the live model's, without signals
    actual: np.ndarray        # strokes a round against the field
    beyond: np.ndarray        # the same, less what `rating` expects
    won: np.ndarray


def rows_for(events, div: str) -> list[Row]:
    mine = [e for e in events if e.division == div]
    at = {(int(p), e.start): (e, j) for e in mine for j, p in enumerate(e.pdga)}
    book = lag.ledger(mine)
    plain = dataclasses.replace(scoremodel.LIVE, signals=None)
    out = []
    for e in mine:
        for d, (_, lo, hi) in enumerate(DISTANCES):
            who, values, rating, parts = [], [], [], defaultdict(list)
            for j, p in enumerate(e.pdga):
                seen = [x for x in book.get((div, int(p)), []) if lo <= (e.start - x.start).days <= hi]
                if not seen:
                    continue
                o, i = at[int(p), seen[-1].start]
                centre = signals.CENTRE[div]
                gap = e.rating[j] - centre
                scale = e.signals["course"][j] / gap if gap else 0.0
                had = {**{n: o.signals[n][i] for n in (*signals.PLAYER, "style")}, "course": (o.rating[i] - centre) * scale,
                       **{n: o.skill[n][i] * e.exposure[n][j] for n in ("par4", "length")}}
                values.append([had[n] for n in ALL])
                for n in lag.RECORD_FEATURES:
                    parts[n].append(o.record[n][i])
                rating.append(o.rating[i])
                who.append(j)
            if len(who) < MIN_PLAYERS:
                continue
            drawn = plain.ratings(div, e.pdga[who], rating, components={n: np.array(v) for n, v in parts.items()})
            y = e.score[who] / e.rounds
            y = y - y.mean()
            place = e.place[who]
            out.append(Row(e, d, np.array(values, dtype=float), drawn, y,
                           y - plain.expected(div, drawn, drawn.mean(), 1), place == place.min()))
    return out


def ranges(rows: list[Row]) -> np.ndarray:
    """(signals, 3): the average, and the 1st and 99th percentiles (the most seen, for signals.WHOLE_RANGE)."""
    X = np.vstack([r.values for r in rows])
    out = np.column_stack([np.nanmean(X, axis=0), *np.nanpercentile(X, [1, 99], axis=0)])
    for n in signals.WHOLE_RANGE:
        i = ALL.index(n)
        out[i, 2] = np.nanmax(X[:, i])
    return out


def _use(X: np.ndarray, lim: np.ndarray) -> np.ndarray:
    return np.clip(np.where(np.isnan(X), lim[:, 0], X), lim[:, 1], lim[:, 2]) - lim[:, 0]


def fit(rows: list[Row], names=signals.NAMES, pull: float | None = PULL) -> tuple[np.ndarray, np.ndarray]:
    """(weights for ALL, 0 where not in `names`; ranges)"""
    lim, cols = ranges(rows), [ALL.index(n) for n in names]
    X = np.vstack([(lambda u: u - u.mean(0))(_use(r.values, lim)[:, cols]) for r in rows])
    y = np.concatenate([r.beyond for r in rows])
    w = np.concatenate([np.full(len(r.beyond), r.event.rounds / len(DISTANCES)) for r in rows])
    size = np.sqrt((w[:, None] * X ** 2).sum(0) / w.sum())
    size[size == 0] = 1.0
    Z = X / size
    lam = NOISE / pull ** 2 if pull else 1e-6
    out = np.zeros(len(ALL))
    out[cols] = np.linalg.solve((Z.T * w) @ Z + lam * np.eye(len(cols)), (Z.T * w) @ y) / size
    return out, lim


def grade(r: Row, weights=None, lim=None) -> tuple[float, float, float]:
    """(log score summed, -log P(winner), squared error of the total)"""
    div, R = r.event.division, r.event.rounds
    rating = r.rating
    if weights is not None:
        rating = rating - scoremodel.LIVE.points_per_stroke[div] * (_use(r.values, lim) @ weights)
    mu = scoremodel.LIVE.expected(div, rating, rating.mean(), R)
    sd = np.broadcast_to(scoremodel.LIVE.spread(div, rating, R), mu.shape)
    miss = r.actual * R - mu
    p = win_odds(mu, sd)
    return (float((-0.5 * (miss / sd) ** 2 - np.log(sd)).sum()), float(-np.log(max(p[r.won].sum(), 1e-6))),
            float((miss ** 2).sum()))


def walk(rows: list[Row]) -> dict:
    """{(set, distance): (events, 5): log score gain, players, winner change, error removed, variance}"""
    out = defaultdict(list)
    for r in rows:
        past = [b for b in rows if b.event.end < r.event.start]
        if len({b.event.tid for b in past}) < WARMUP:
            continue
        base = grade(r)
        for label, pull, names in SETS:
            new = grade(r, *fit(past, names, pull))
            out[label, r.distance].append((new[0] - base[0], len(r.actual), new[1] - base[1], base[2] - new[2],
                                           float((r.actual ** 2).sum()) * r.event.rounds ** 2))
    return {k: np.array(v) for k, v in out.items()}


def summary(g: np.ndarray, seed: int = 3) -> dict:
    """{measure: (value, low, high)}, tournaments resampled."""
    pick = np.random.default_rng(seed).integers(0, len(g), (BOOT, len(g)))

    def of(f):
        return (f(g), *np.percentile([f(g[i]) for i in pick], [2.5, 97.5]))
    return {"log": of(lambda q: q[:, 0].sum() / q[:, 1].sum()), "winner": of(lambda q: q[:, 2].mean()),
            "explained": of(lambda q: 100 * q[:, 3].sum() / q[:, 4].sum())}


def report(events) -> str:
    out = ["# The small signals: does the live model do better with them?", "",
           "Generated by `python -m dgpt.lab.signals`, which says how. Gains are over the live model without",
           "signals, 95% intervals from resampling events; one that includes zero is not a finding."]
    code = {"WEIGHT": {}, "RANGE": {}}
    for div in scoremodel.DIVISIONS:
        rows = rows_for(events, div)
        graded = walk(rows)
        out += ["", f"## {div}", "", "| signals | " + " | ".join(f"{n}, log score" for n, *_ in DISTANCES) + " |",
                "|---|" + "---|" * len(DISTANCES)]
        s = {k: summary(g) for k, g in graded.items()}
        cell = lambda v, d: f"{v[0]:+.{d}f} [{v[1]:+.{d}f}, {v[2]:+.{d}f}]"
        for label, *_ in SETS:
            out.append(f"| {label} | " + " | ".join(cell(s[label, d]["log"], 4) for d in range(len(DISTANCES))) + " |")
        out += ["", "| all together | events | explained, points | winner |", "|---|---|---|---|"]
        for d, (name, *_) in enumerate(DISTANCES):
            v = s[SETS[0][0], d]
            out.append(f"| {name} | {len(graded[SETS[0][0], d])} | {cell(v['explained'], 2)} | {cell(v['winner'], 3)} |")
        names = signals.NAMES
        weights, lim = fit(rows, names)
        size = np.concatenate([_use(r.values, lim) - _use(r.values, lim).mean(0) for r in rows]).std(0)
        code["WEIGHT"][div] = {n: round(float(w), 3) for n, w in zip(ALL, weights) if n in names}
        code["RANGE"][div] = {n: tuple(round(float(x), 3) for x in l) for n, l in zip(ALL, lim) if n in names}
        out += ["", "Fitted on every event, strokes a round for one typical step (negative is better): "
                + ", ".join(f"{n} {w * z:+.3f}" for n, w, z in zip(ALL, weights, size) if n in names) + "."]
    out += ["", "## For dgpt/signals.py", "", "```python", *(f"{k} = {v}" for k, v in code.items()), "```", ""]
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--report", type=Path, help="write the markdown here (default: print it)")
    args = ap.parse_args()
    text = report(data.load())
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
