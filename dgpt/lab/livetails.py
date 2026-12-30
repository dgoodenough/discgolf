"""Once an event is under way, does what is left still lean? The skewed draw
(ScoreModel.skew, dgpt.lab.tails) was graded on events that had not started. This
replays archived events and grades it on the holes left.

    python -m dgpt.lab.livetails [--report notes/LAB_LIVETAILS.md]

The replay is dgpt.formreplay's: real tee times, PACE minutes a hole, frozen when
the last card has played 9 and 18 holes of each round before the last, and 4, 9, 13,
16 and 17 of the last; the live model's own ratings and its `remaining`. Only the
shape of the draw over the holes left changes:

    live      a normal, as the forecast drew it before ScoreModel.skew
    skewed    the lean of an event not yet started, whatever is left of it. With this
              an event's odds do not move when it starts
    adds up   that lean at the start, more as holes run out: rounds that lean
              independently average out, so a short stretch leans more than an event,
              by (rounds in the event / rounds left) ^ 1/6
    in play   one amount of its own, fitted on events in progress

The live spread is too wide late in an event (notes/MODEL_IDEAS.md §13), and any new
shape could win by narrowing it. So `rescaled` is the normal with the spread
refitted for each stretch in LEFT, and `skewed rescaled` the same for `skewed`.

Every number is fitted by likelihood on events of the division that ended before the
one graded, after WARMUP of them. Graded per moment, then averaged over the event:

    score     mean log chance of the final score, to the stroke, over players with
              holes left (higher is better)
    winner    -log P(the player who won) (lower is better)
    brier     squared error of the win odds, summed over the field (lower is better)

The bar, set before the first run, for each division on its own: `skewed`'s score gain
over live is clear of zero, and winner is no worse, both before the last round and in
it. `adds up` and `in play` say whether a better number was there to be had; picking
one of them because it won here would be choosing after the fact.
"""
from __future__ import annotations

import argparse
import math
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from .. import formreplay, scoremodel
from ..liereplay import PACE
from .tails import GRID, moments as shape_of, table

WARMUP = 3
BOOT = 4000
AMOUNTS = tuple(round(0.05 * i, 2) for i in range(20))
SCALES = tuple(round(0.6 + 0.05 * i, 2) for i in range(15))
ONE = SCALES.index(1.0)
LEFT = (0.0, 0.34, 1.01, 2.01, 9.0)          # rounds left: the edges of the stretches
STRETCHES = ("under 6 holes", "6 holes to a round", "1 to 2 rounds", "over 2 rounds")
WAYS = ("live", "rescaled", "skewed", "skewed rescaled", "adds up", "in play")
CONTENDER = 0.03                             # a live win chance that makes a player one
BANDS = ((0, .01), (.01, .05), (.05, .15), (.15, .40), (.40, .70), (.70, 1.01))


@dataclass
class Frame:
    """One event at one moment. `at` is holes of round `rnd` the last card has played;
    (0, 0) is before the first tee, for fitting the lean of a whole event."""
    rnd: int
    at: int
    mean: np.ndarray        # projected final score, to par
    sd: np.ndarray          # 0 for a player who is in
    rounds: np.ndarray      # left
    miss: np.ndarray        # final score against the field's, less the forecast's


@dataclass
class Event:
    tid: int
    division: str
    start: str
    end: str
    rounds: int
    won: np.ndarray
    frames: list[Frame]     # the first is before the first tee


def frames_of(e: formreplay.Replay) -> Event:
    n, d = len(e.ratings), e.done
    to_par, holes = np.bincount(e.who, e.score - e.par, minlength=n), np.bincount(e.who, minlength=n)
    truth, out = to_par[d] - to_par[d].mean(), []
    model = replace(scoremodel.LIVE, live_spread=None)      # what the draws here are held against, switched on or not
    for s, at in [(0, 0), *formreplay.moments(e)]:
        seen = (e.rnd < s) | ((e.rnd == s) & (e.minute <= at * PACE + 1e-6)) if at else np.zeros(len(e.who), bool)
        cur = np.bincount(e.who[seen], (e.score - e.par)[seen], minlength=n)
        rem = (holes - np.bincount(e.who[seen], minlength=n)) / 18
        left, sd = model.remaining(e.division, e.ratings, e.ratings[d].mean(), rem)
        mean = (cur + left)[d]
        out.append(Frame(s, at, mean, np.broadcast_to(sd, n)[d], rem[d], truth - (mean - mean.mean())))
    return Event(e.tid, e.division, e.start, e.end, e.rounds, e.won[d], [f for f in out if (f.rounds > 0).any()])


def worse(u: np.ndarray, amount) -> np.ndarray:
    """P(a draw above u); `amount` may differ by player (the last axis)."""
    amount = np.broadcast_to(amount, u.shape[-1:])
    out = np.empty(u.shape)
    for k in np.unique(amount):
        out[..., amount == k] = np.interp(u[..., amount == k], GRID, table("skewed", float(k))[1])
    return out


def chance(f: Frame, amount, scale=1.0) -> np.ndarray:
    """Log chance of each still-playing player's score, to the stroke."""
    out = f.rounds > 0
    sd = (f.sd * scale)[out]
    amount = np.broadcast_to(amount, f.sd.shape)[out]
    p = worse((f.miss[out] - 0.5) / sd, amount) - worse((f.miss[out] + 0.5) / sd, amount)
    return np.log(np.maximum(p, 1e-9))


def growing(amount: float, rounds: np.ndarray, event: float) -> np.ndarray:
    """`adds up`: the third moment of a stretch is its share of the event's."""
    k = amount * (event / np.maximum(rounds, 1 / 18)) ** (1 / 6)
    return np.round(np.minimum(k, scoremodel.MAX_SKEW) * 20) / 20


def win_odds(f: Frame, amount=0.0, scale=1.0) -> np.ndarray:
    """P(lowest score) for each player, integrated. A player who is in keeps a sliver
    of spread, so a tie is an even split (as liereplay.win_odds)."""
    sd = np.maximum(f.sd * scale, 0.05)
    amount = np.where(f.rounds > 0, amount, 0.0)
    x = np.arange((f.mean - 6 * sd).min(), (f.mean + 5 * sd).min() + 0.02, 0.02)
    edge = np.log(np.maximum(worse((x[:, None] - f.mean) / sd, amount), 1e-300))
    middle = (edge[1:] + edge[:-1]) / 2
    p = (-np.diff(np.exp(edge), axis=0) * np.exp(middle.sum(axis=1, keepdims=True) - middle)).sum(axis=0)
    return p / p.sum()


def stretch(rounds: np.ndarray) -> np.ndarray:
    return np.clip(np.searchsorted(LEFT, rounds, side="left") - 1, 0, len(STRETCHES) - 1)


def likelihoods(e: Event) -> tuple[np.ndarray, np.ndarray]:
    """(whole event by amount, in progress by stretch x amount x scale), summed over players."""
    whole = np.array([chance(e.frames[0], a).sum() for a in AMOUNTS])
    live = np.zeros((len(STRETCHES), len(AMOUNTS), len(SCALES)))
    for f in e.frames[1:]:
        s = stretch(f.rounds[f.rounds > 0])
        for i, a in enumerate(AMOUNTS):
            for j, c in enumerate(SCALES):
                live[:, i, j] += np.bincount(s, chance(f, a, c), minlength=len(STRETCHES))
    return whole, live


def fit(before: list[tuple[np.ndarray, np.ndarray]]) -> dict:
    whole, live = (sum(b[i] for b in before) for i in (0, 1))
    k = int(whole.argmax())
    return {"whole": AMOUNTS[k], "in play": AMOUNTS[int(live[:, :, ONE].sum(axis=0).argmax())],
            "normal scale": [SCALES[j] for j in live[:, 0].argmax(axis=1)],
            "skewed scale": [SCALES[j] for j in live[:, k].argmax(axis=1)],
            "by stretch": [AMOUNTS[i] for i in live[:, :, ONE].argmax(axis=1)],
            "by stretch, rescaled": [AMOUNTS[i] for i in live.max(axis=2).argmax(axis=1)]}


def grade(job) -> tuple[np.ndarray, list, np.ndarray]:
    """((frames, ways, 3), each frame's win odds (ways, players), the first tee's (2, players))"""
    e, m = job
    out, odds = [], []
    for f in e.frames[1:]:
        s = stretch(f.rounds)
        ways = {"live": (0.0, 1.0), "rescaled": (0.0, np.array(m["normal scale"])[s]), "skewed": (m["whole"], 1.0),
                "skewed rescaled": (m["whole"], np.array(m["skewed scale"])[s]),
                "adds up": (growing(m["whole"], f.rounds, e.rounds), 1.0), "in play": (m["in play"], 1.0)}
        ps = np.array([win_odds(f, *ways[w]) for w in WAYS])
        out.append([(chance(f, *ways[w]).mean(), -math.log(max(p[e.won].sum(), 1e-6)),
                     ((p - e.won / e.won.sum()) ** 2).sum()) for w, p in zip(WAYS, ps)])
        odds.append(ps)
    return np.array(out), odds, np.array([win_odds(e.frames[0], a) for a in (0.0, m["whole"])])


def compare(graded, way: str, keep=lambda e, f: True, base: str = "live", seed: int = 5, ways=WAYS) -> np.ndarray:
    """(score, winner, brier) x (change, low, high), events resampled."""
    a, b, rows = ways.index(way), ways.index(base), []
    for e, g in graded:
        m = [i for i, f in enumerate(e.frames[1:]) if keep(e, f)]
        if m:
            rows.append((g[0][m, a] - g[0][m, b]).mean(axis=0))
    rows = np.array(rows)
    pick = np.random.default_rng(seed).integers(0, len(rows), (BOOT, len(rows)))
    return np.vstack([rows.mean(axis=0), np.percentile(rows[pick].mean(axis=1), [2.5, 97.5], axis=0)]).T


def replayed(pool) -> list[Event]:
    return list(pool.map(frames_of, formreplay.load(), chunksize=8))


def report(events: list[Event], pool) -> str:
    f3 = lambda t: f"{t[0]:+.4f} [{t[1]:+.4f}, {t[2]:+.4f}]"
    L = ["# In progress: does what is left of an event lean?", "",
         "Generated by `python -m dgpt.lab.livetails`, which says how and what the bar was. Brackets are 95%",
         "intervals from resampling events, over the live model; one that includes zero is not a finding.",
         "\"Live\" is the forecast without `ScoreModel.skew` and `ScoreModel.live_spread`, since switched on.", ""]
    sums = dict(zip([(e.tid, e.division) for e in events], pool.map(likelihoods, events, chunksize=4)))
    last = lambda e, f: f.rnd == e.rounds - 1
    for div in scoremodel.DIVISIONS:
        own = [e for e in events if e.division == div]
        jobs = []
        for e in own:
            before = [sums[b.tid, div] for b in own if b.end < e.start]
            if len(before) >= WARMUP:
                jobs.append((e, fit(before)))
        graded = [(e, g) for (e, _), g in zip(jobs, pool.map(grade, jobs, chunksize=2))]
        base = np.array([g[0][:, 0].mean(axis=0) for _, g in graded]).mean(axis=0)
        L += [f"## {div}: {len(graded)} events, {sum(len(g[0]) for _, g in graded):,} moments", "",
              f"Live: score {base[0]:.4f}, winner {base[1]:.4f}, brier {base[2]:.4f}.", "",
              "| draw | score (higher is better) | winner (lower is better) | brier (lower is better) |", "|---|---|---|---|"]
        for w in WAYS[1:]:
            L.append(f"| {w} | " + " | ".join(f3(t) for t in compare(graded, w)) + " |")
        L.append("| skewed over normal, both rescaled | " + " | ".join(f3(t) for t in compare(graded, "skewed rescaled", base="rescaled")) + " |")
        L += ["", "| skewed, over live | score | winner | brier |", "|---|---|---|---|"]
        parts = [("before the last round", lambda e, f: not last(e, f)), ("last round", last),
                 *((f"last round, {a} holes in", lambda e, f, a=a: last(e, f) and f.at == a) for a in formreplay.LATE),
                 *((y, lambda e, f, y=y: e.start[:4] == y) for y in sorted({e.start[:4] for e, _ in graded}))]
        for name, keep in parts:
            L.append(f"| {name} | " + " | ".join(f3(t) for t in compare(graded, "skewed", keep)) + " |")
        m = fit([sums[e.tid, div] for e in own])
        L += ["", f"Fitted on everything: a whole event {m['whole']:g}, in play {m['in play']:g}.", "",
              "Misses in live spreads, less their average at the moment. A normal has no lean; "
              f"the skewed draw's is {2 * m['whole'] ** 3:+.2f}.", "",
              "| left to play | player-moments | size | lean | contenders' lean | best amount | the same, spread refitted | spread, normal | spread, skewed |",
              "|---|---|---|---|---|---|---|---|---|"]
        cols: list[list] = [[] for _ in STRETCHES]
        for e, g in graded:
            for f, p in zip(e.frames[1:], g[1]):
                out = f.rounds > 0
                z = f.miss[out] / f.sd[out]
                for s in np.unique(stretch(f.rounds[out])):
                    here = stretch(f.rounds[out]) == s
                    cols[s].append(np.vstack([z[here] - z[here].mean(), p[0][out][here]]))
        for s, name in enumerate(STRETCHES):
            z, p = np.hstack(cols[s])
            L.append(f"| {name} | {len(z):,} | {z.std():.2f} | {shape_of(z)[0]:+.2f} | {shape_of(z[p >= CONTENDER])[0]:+.2f} | "
                     f"{m['by stretch'][s]:g} | {m['by stretch, rescaled'][s]:g} | x{m['normal scale'][s]:g} | x{m['skewed scale'][s]:g} |")
        L += ["", "Win odds by the live model's, every event counting once: winners expected against winners.", "",
              "| live odds | won | live expects | skewed expects |", "|---|---|---|---|"]
        p0, p1, won, weight = (np.concatenate(c) for c in zip(*[
            (ps[0], ps[WAYS.index("skewed")], e.won / e.won.sum(), np.full(len(e.won), 1 / len(g[1])))
            for e, g in graded for ps in g[1]]))
        for lo, hi in BANDS:
            b = (p0 >= lo) & (p0 < hi)
            L.append(f"| {lo:.0%} to {min(hi, 1):.0%} | " + " | ".join(f"{(weight * v)[b].sum():.1f}" for v in (won, p0, p1)) + " |")
        step = np.array([(p[0].max(), p[1][p[0].argmax()] - p[0].max()) for _, (_, _, p) in graded])
        L += ["", "The step at the first tee if only events not yet started lean: the favourite falls "
              f"{100 * np.median(step[:, 1]):.1f} points in the median event, {100 * step[:, 1].max():.1f} at most.", ""]
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--report", type=Path, help="write the markdown here (default: print it)")
    args = ap.parse_args()
    with ProcessPoolExecutor(4) as pool:
        text = report(replayed(pool), pool)
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
