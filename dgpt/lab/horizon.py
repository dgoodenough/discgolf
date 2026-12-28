"""Forecasting an event months ahead: what the rating drift model is for.

The rest of the lab predicts each event from what was known the day before it.
A season forecast does not have that: in the preseason, and on the 2027 tab, an
October event is predicted from a rating published in December. This grades
that situation. Each archived event is predicted from each player's *origin*:
their latest archived event that started ORIGIN_MIN to ORIGIN_MAX days before
it, with the rating they held there and what was known about them then. A
player with no such event is left out of that event's grade; an event with
fewer than MIN_PLAYERS left is not graded.

A candidate moves each player's origin rating by an expected change, and may
widen the spread by how far a rating can wander in that time:

    stale              the origin rating as it is; with the spread by rating this is
                       what the forecast does now, and the reference
    + reversion        moved by the rating level: high ratings come down
    + catch-up         and by how far they beat their rating in the 60 days
                       before the origin (the rating catching up)
    + career stage     and by PDGA number (issued in order, so a career-stage
                       proxy every player has) and, where known, age
    + wander           the spread widened by the rating's uncertainty after
                       that long

Each expected change is a least-squares fit, refitted before every graded
event on pairs that ended before it started: an origin, and the same player's
play at an event ORIGIN_MIN-ORIGIN_MAX days later, against the field, in rating
points relative to the origin rating. The reference is the shipped model,
"stale" with the spread by rating; "at-event rating" (the rating held at the event itself,
which a forecast months ahead cannot know) is the ceiling.

    python -m dgpt.lab.horizon                      # 3, 6 and 9-12 months ahead
    python -m dgpt.lab.horizon --report notes/LAB_HORIZON.md
    python -m dgpt.lab.horizon --days 150 240       # one window
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math
from collections import defaultdict

import numpy as np

from .. import ages, scoremodel
from . import backtest, data, holes, lag
from .models import PUBLISHED_SIGMA, Prediction

ORIGIN_MIN, ORIGIN_MAX = 150, 240          # days before the event: about six months
MIN_PLAYERS = 8
MIN_PAIRS = 200                            # fit nothing until this many pairs exist
REFERENCE = "stale_sd"                     # every gain is over the model the forecast ships
CENTRE = {"MPO": 1000.0, "FPO": 930.0}
K = scoremodel.LIVE.points_per_stroke
# The rating drift model of December 2026, retired on the evidence below: each
# rating walks an Ornstein-Uhlenbeck path, pulled toward `mu` at rate `k` a
# year, spreading by sigma(rating) per sqrt(year). Fitted on five monthly PDGA
# updates, Jul-Nov 2026. FPO showed no pull, so it only spreads.
DECEMBER_DRIFT = {
    "MPO": {"k": 0.1593, "mu": 1017.0, "sigma_a": 9.915, "sigma_b": -0.09035,
            "center": 996.0, "sigma_lo": 5.675, "sigma_hi": 14.787},
    "FPO": {"k": 0.0, "mu": None, "sigma_a": 12.516, "sigma_b": -0.02836,
            "center": 909.0, "sigma_lo": 10.284, "sigma_hi": 14.993},
}
COVARIATES = {
    "reversion": ("level",),
    "catch-up": ("level", "lag60"),
    "career": ("level", "lag60", "vintage", "age", "age_known"),
    "age": ("age", "age_known"),
    "vintage": ("vintage",),
    "trend": ("trend",),
}


def _origin_features(div: str, p: int, entries: list[lag.Entry], i: int, table) -> dict:
    """What was known about player p at their entry i (the origin)."""
    x = entries[i]
    v = lag.values(entries, x.start, x.rating, holes.HOLE_SLOPE[div])
    age = ages.age_on(p, x.start, table)
    back = [y for y in entries[:i] if (x.start - y.start).days >= ORIGIN_MIN]
    return {
        "trend": (x.rating - back[-1].rating) / 10 if back else 0.0,   # the rating's move into the origin
        "level": (x.rating - CENTRE[div]) / 10,
        "lag60": -v["lag_0_60"] * K[div] / 10,        # +: beat the rating lately, per 10 points
        "vintage": (p - 100000) / 50000,
        "age": 0.0 if age is None else (age - 30) / 10,
        "age_known": 0.0 if age is None else 1.0,
    }


def _played(div: str, origin: lag.Entry, later: lag.Entry) -> float:
    """How the player played at `later`, against the field, in rating points
    relative to the origin rating (positive: better than it said)."""
    per_hole = later.resid / later.holes + (origin.rating - later.rating) * holes.HOLE_SLOPE[div]
    return -per_hole / holes.HOLE_SLOPE[div]      # back at the price the residuals were taken at


def build(events):
    """(pairs, graded): every origin -> later-event pair, and per graded event
    the players with an origin, their origin rating and features."""
    book = lag.ledger(events)
    table = ages.load()
    pairs = []
    for (div, p), entries in book.items():
        for i, x in enumerate(entries):
            later = next((y for y in entries[i + 1:]
                          if ORIGIN_MIN <= (y.start - x.start).days <= ORIGIN_MAX and y.holes), None)
            if later is not None:
                # the later event's own noise, in rating points: the shipped
                # spread (by rating) over its rounds, so the rating's wander can
                # be told from it
                noise = (_spread(div, np.array([x.rating]))[0] * K[div]) ** 2 / (later.holes / 18)
                pairs.append({"div": div, "end": later.end, "y": _played(div, x, later),
                              "noise": noise, **_origin_features(div, p, entries, i, table)})
    graded = []
    for e in events:
        rows = []
        for j, p in enumerate(e.pdga):
            entries = book.get((e.division, int(p)), [])
            cands = [i for i, x in enumerate(entries)
                     if ORIGIN_MIN <= (e.start - x.start).days <= ORIGIN_MAX]
            if cands:
                i = cands[-1]
                f = _origin_features(e.division, int(p), entries, i, table)
                f["years"] = (e.start - entries[i].start).days / 365.25
                rows.append((j, entries[i].rating, f))
        if len(rows) >= MIN_PLAYERS:
            graded.append((e, rows))
    return pairs, graded


def _spread(div, rating, level: float | None = None):
    """The live model's spread per sqrt(round), or the same shape at another level."""
    model = scoremodel.LIVE if level is None else dataclasses.replace(scoremodel.LIVE, spread_level=level)
    return np.broadcast_to(model.spread(div, rating, 1), np.shape(rating))


def _level0(history, div) -> float:
    """How much wider than the live level the spread should be for the *next* event
    (at-event ratings, no time passed): the root-mean-square standardised
    miss of the shipped model over `history`. Anything a candidate gains past
    this is the months, not the spread's level."""
    z = []
    for e in history:
        mu = -(e.rating - e.rating.mean()) / K[div]
        obs = e.score / e.rounds - (e.score / e.rounds).mean()
        z.append((obs - mu) * math.sqrt(e.rounds) / _spread(div, e.rating))
    z = np.concatenate(z)
    return float(np.sqrt(np.mean(z ** 2)))


def _fit(pairs, cols, level: float = 1.0):
    """(beta, wander): the least-squares fit, and how far a rating wanders in
    that time, in points: the residual spread less the later event's own
    noise at the spread's level `level`, which the score model already counts."""
    X = np.column_stack([np.ones(len(pairs))] + [[r[c] for r in pairs] for c in cols])
    y = np.array([r["y"] for r in pairs])
    beta = np.linalg.lstsq(X, y, rcond=None)[0]
    resid = y - X @ beta
    wander = float(np.mean(resid ** 2) - level ** 2 * np.mean([r["noise"] for r in pairs]))
    return beta, math.sqrt(max(wander, 0.0))


def _december(div, rating, years, spread: bool):
    """The drift model as fitted in December (DECEMBER_DRIFT): the
    Ornstein-Uhlenbeck mean after `years`, and its spread then."""
    f = DECEMBER_DRIFT[div]
    k = f["k"]
    if k and f["mu"] is not None:
        mean = f["mu"] + (rating - f["mu"]) * np.exp(-k * years)
    else:
        mean = rating.copy()
    if not spread:
        return mean, np.zeros_like(rating)
    sig = np.clip(f["sigma_a"] + f["sigma_b"] * (rating - f["center"]), f["sigma_lo"], f["sigma_hi"])
    var = sig ** 2 * ((1 - np.exp(-2 * k * years)) / (2 * k) if k else years)
    return mean, np.sqrt(var)


def _sub(e, idx):
    """The event restricted to the players at `idx`."""
    return dataclasses.replace(e, pdga=e.pdga[idx], names=[e.names[i] for i in idx],
                               rating=e.rating[idx], score=e.score[idx], place=e.place[idx])


def candidates():
    """(name, label, covariates (or "december"), spread, wander, use the at-event rating)."""
    return [
        ("stale", "Stale: the origin rating as it is, flat spread (2026's model)", None, "flat", False, False),
        (REFERENCE, "Stale + spread by rating (shipped: the reference)", None, "rating", False, False),
        ("old_level", "Stale + spread by rating at the old 4.2 (before 2026-12-28)", None, "old", False, False),
        ("level0", "Stale + spread by rating, its level refitted for the next event", None, "level0", False, False),
        ("level0_wander", "... + wander beyond that level", None, "level0", True, False),
        ("level0_vintage_wander", "... + wander + PDGA number", "vintage", "level0", True, False),
        ("dec_mean", "+ December drift fit, its pull to the mean", "december", "rating", False, False),
        ("dec_full", "+ December drift fit, pull and spread (retired)", "december", "rating", True, False),
        ("reversion", "+ reversion, refitted on play", "reversion", "rating", False, False),
        ("catchup", "+ reversion + catch-up", "catch-up", "rating", False, False),
        ("age", "+ age (where known)", "age", "rating", False, False),
        ("vintage", "+ PDGA number", "vintage", "rating", False, False),
        ("trend", "+ the rating's move over the six months before", "trend", "rating", False, False),
        ("career", "+ reversion + catch-up + PDGA number + age", "career", "rating", False, False),
        ("wander", "Stale + spread by rating + wander", None, "rating", True, False),
        ("all", "+ reversion + catch-up + PDGA number + age + wander", "career", "rating", True, False),
        ("vintage_wander", "+ PDGA number + wander", "vintage", "rating", True, False),
        ("oracle", "At-event rating (not knowable months ahead)", None, "rating", False, True),
        ("oracle0", "At-event rating, spread level refitted (the ceiling)", None, "level0", False, True),
    ]


def walk(events, seed: int = 7) -> dict:
    pairs, graded = build(events)
    out = {}
    for div in ("MPO", "FPO"):
        grades = defaultdict(list)
        n_graded = []
        for e, rows in graded:
            if e.division != div:
                continue
            hist = [r for r in pairs if r["div"] == div and r["end"] < e.start]
            if len(hist) < MIN_PAIRS:
                continue
            idx = np.array([j for j, _, _ in rows])
            sub = _sub(e, idx)
            origin = np.array([r for _, r, _ in rows])
            n_graded.append(sub.n)
            fits = {name: _fit(hist, cols) for name, cols in COVARIATES.items()}
            level = _level0([b for b in events if b.division == div and b.end < e.start], div)
            fits0 = {name: _fit(hist, cols, level) for name, cols in COVARIATES.items()}
            years = np.array([f["years"] for _, _, f in rows])
            for name, _label, cov, spread, wander, oracle in candidates():
                rating = sub.rating.astype(float) if oracle else origin.copy()
                pick = fits0 if spread == "level0" else fits
                wander_sd = np.full(sub.n, pick[cov if cov in pick else "reversion"][1])
                if cov == "december":
                    rating, wander_sd = _december(div, rating, years, spread=wander)
                elif cov:
                    beta, _ = pick[cov]
                    X = np.array([[1.0] + [f[c] for c in COVARIATES[cov]] for _, _, f in rows])
                    rating = rating + X @ beta
                mu = -(rating - rating.mean()) / K[div]
                if spread == "rating":
                    sd = _spread(div, rating)
                elif spread == "level0":
                    sd = _spread(div, rating) * level
                elif spread == "old":
                    sd = _spread(div, rating, PUBLISHED_SIGMA)
                else:
                    sd = np.full(sub.n, PUBLISHED_SIGMA)
                if wander:
                    # a rating error d (points) shifts every round alike: d/k a round,
                    # so R*d/k over the event, i.e. sqrt(R)*d/k per sqrt(round)
                    sd = np.sqrt(sd ** 2 + sub.rounds * (wander_sd / K[div]) ** 2)
                rng = np.random.default_rng([seed, e.tid])
                grades[name].append(backtest._grade(sub, Prediction(mu=mu, sd=sd), rng))
        out[div] = {"grades": dict(grades), "players": n_graded}
    return out


def report(result, seed: int = 11) -> str:
    lines = [f"# Months ahead: rating drift candidates (origin {ORIGIN_MIN}-{ORIGIN_MAX} days before each event)", ""]
    for div, res in result.items():
        g = res["grades"]
        if not g:
            continue
        base = g[REFERENCE]
        n = np.array([r["n"] for r in base], float)
        lines += [f"## {div}: {len(base)} events, {int(n.sum()):,} player-events with an origin", "",
                  "| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |", "|---|---|---|---|---|"]
        for name, label, *_ in candidates():
            rng = np.random.default_rng(seed)       # the same resamples for every candidate
            rows = g[name]
            d = np.array([a["ll"] - b["ll"] for a, b in zip(rows, base)])
            gain = float((d * n).sum() / n.sum())
            boot = [float((d[ix] * n[ix]).sum() / n[ix].sum())
                    for ix in (rng.integers(0, len(d), len(d)) for _ in range(2000))]
            lo, hi = np.percentile(boot, [2.5, 97.5])
            wm = lambda k: sum(r[k] * r["n"] for r in rows) / n.sum()
            cell = "—" if name == REFERENCE else f"{gain:+.4f} [{lo:+.4f}, {hi:+.4f}]"
            better = "—" if name == REFERENCE else f"{int((d > 0).sum())} of {len(d)}"
            lines.append(f"| {label} | {cell} | {better} | {wm('winner'):.3f} | {wm('cover80'):.2f} |")
        lines.append("")
    return "\n".join(lines)


WINDOWS = ((60, 120), (150, 240), (270, 365))


def main() -> None:
    import argparse
    global ORIGIN_MIN, ORIGIN_MAX
    ap = argparse.ArgumentParser(description="Grade drift candidates months ahead.")
    ap.add_argument("--days", type=int, nargs=2, metavar=("MIN", "MAX"),
                    help="one window: how long before each event the origin is (default: all three)")
    ap.add_argument("--report", help="write the markdown here")
    args = ap.parse_args()
    events = data.load()
    parts = []
    for lo, hi in ([tuple(args.days)] if args.days else WINDOWS):
        ORIGIN_MIN, ORIGIN_MAX = lo, hi
        parts.append(report(walk(events)))
    text = "\n".join(parts)
    if args.report:
        open(args.report, "w", encoding="utf-8").write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
