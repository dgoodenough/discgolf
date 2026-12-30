"""Is a bad week further from the forecast than a good one? The live model drew
every total from a normal until this said otherwise (ScoreModel.skew); it is still "live" here.

    python -m dgpt.lab.tails [--report notes/LAB_TAILS.md]

The live model's centre and spread are kept, and only the shape of the draw
changes. Every shape here has mean 0 and standard deviation 1:

    normal    what the forecast drew
    skewed    a normal plus an exponential (blow-ups): `amount` is the share of the
              standard deviation the exponential is, 0 (normal) to 1
    fat       Student's t: both tails heavier, no lean. `amount` is 1 / degrees of freedom

Two controls keep the comparison honest. The live spread is a little wide the week
of an event (notes/LAB_CORE.md), so any second number could win by narrowing it:
`rescaled` is the normal with only that refitted. And `fat` says whether a gain is
the lean or just heavy tails.

Graded walking forward: each event with an amount (and a scale) fitted by likelihood
on the events that ended before it. The bar, set before the first run: `skewed`'s log
score gain over live is clear of zero, and it picks winners no worse.

Win chances are integrated rather than simulated, so a small difference between two
shapes is not simulation noise.
"""
from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .. import scoremodel
from . import data
from .models import Shipped

WARMUP = 3
BOOT = 2000
STEP = 0.01
GRID = np.arange(-15.0, 25.0, STEP)          # standardised scores a shape is tabulated at
AMOUNTS = {"normal": (0.0,),
           "skewed": tuple(round(0.05 * i, 2) for i in range(0, 20)),
           "fat": tuple(round(0.02 * i, 2) for i in range(0, 13))}
SCALES = tuple(round(0.85 + 0.01 * i, 2) for i in range(0, 26))
# name: (label, shape, is the scale refitted)
VARIANTS = {
    "live": ("Live: normal", "normal", False),
    "rescaled": ("Normal, spread refitted (control)", "normal", True),
    "fat": ("Fat tails, no lean (control)", "fat", False),
    "skewed": ("Skewed", "skewed", False),
    "skewed_rescaled": ("Skewed, spread refitted", "skewed", True),
}
TOP = {"MPO": 1030, "FPO": 955}              # the ratings that win events
BANDS = ((0, .01), (.01, .03), (.03, .10), (.10, .25), (.25, 1.01))


@lru_cache(maxsize=None)
def table(shape: str, amount: float) -> tuple[np.ndarray, np.ndarray]:
    """(log density, chance of a worse score) of a shape on GRID; high is bad."""
    x = GRID
    if amount == 0:
        log = -0.5 * x ** 2 - 0.5 * math.log(2 * math.pi)
    elif shape == "skewed":
        k, s = amount, math.sqrt(1 - amount ** 2)
        u = (x + k) / s - s / k
        below = np.array([0.5 * math.erfc(-v / math.sqrt(2)) for v in u])
        log = -math.log(k) + s * s / (2 * k * k) - (x + k) / k + np.log(np.maximum(below, 1e-300))
    elif shape == "fat":
        v = 1 / amount
        c = math.sqrt(v / (v - 2))                      # so the standard deviation is 1
        log = (math.lgamma((v + 1) / 2) - math.lgamma(v / 2) - 0.5 * math.log(v * math.pi)
               + math.log(c) - (v + 1) / 2 * np.log1p((c * x) ** 2 / v))
    else:
        raise ValueError(shape)
    p = np.exp(log)
    cdf = np.concatenate([[0.0], np.cumsum((p[1:] + p[:-1]) / 2) * STEP])
    return log, np.clip(1 - cdf / cdf[-1], 0.0, 1.0)


def loglik(z: np.ndarray, shape: str, amount: float, scale: float = 1.0) -> np.ndarray:
    """Log likelihood of misses `z`, in live spreads, up to the live spread itself."""
    return np.interp(z / scale, GRID, table(shape, amount)[0]) - math.log(scale)


def quantile(shape: str, amount: float, p: float) -> float:
    return float(np.interp(p, 1 - table(shape, amount)[1], GRID))


def win_chances(mean: np.ndarray, sd: np.ndarray, shape: str, amount: float, scale: float = 1.0) -> np.ndarray:
    """P(lowest total) for each player of a field."""
    log, worse = table(shape, amount)
    sd = sd * scale
    x = np.linspace((mean - 7 * sd).min(), (mean + 5 * sd).min(), 700)
    u = (x[:, None] - mean) / sd
    density = np.exp(np.interp(u, GRID, log)) / sd
    log_worse = np.log(np.maximum(np.interp(u, GRID, worse), 1e-300))
    p = (density * np.exp(log_worse.sum(axis=1, keepdims=True) - log_worse)).sum(axis=0)
    return p / p.sum()


def draw(rng: np.random.Generator, size, shape: str, amount: float) -> np.ndarray:
    if amount == 0:
        return rng.standard_normal(size)
    if shape == "skewed":
        return scoremodel.leaning(rng, size, amount)
    v = 1 / amount
    return rng.standard_t(v, size) / math.sqrt(v / (v - 2))


@dataclass
class Row:
    """One event as the live model forecast it."""
    event: data.Event
    mean: np.ndarray          # strokes against the field
    sd: np.ndarray
    z: np.ndarray             # how it came out, in spreads; positive is worse


def rows_for(events, division: str) -> list[Row]:
    live, out = Shipped("live", "", (), model=scoremodel.LIVE), []
    for e in events:
        if e.division == division:
            p = live.predict(e)
            mean, sd = e.rounds * p.mu, p.sd * math.sqrt(e.rounds)
            out.append(Row(e, mean, sd, (e.score - e.score.mean() - mean) / sd))
    return out


def options(variant: str) -> list[tuple[float, float]]:
    _, shape, rescaled = VARIANTS[variant]
    return [(a, s) for a in AMOUNTS[shape] for s in (SCALES if rescaled else (1.0,))]


def walk(rows: list[Row]) -> dict:
    """{"events": rows graded, variant: {"pick": [(amount, scale)], "ll": per event,
    "winner": per event, "p": win chances per event, "all": the fit on everything}}"""
    before = [[j for j, b in enumerate(rows) if b.event.end < r.event.start] for r in rows]
    graded = [i for i, b in enumerate(before) if len(b) >= WARMUP]
    out = {"events": [rows[i] for i in graded]}
    for name, (_, shape, _) in VARIANTS.items():
        opts = options(name)
        total = np.array([[loglik(r.z, shape, a, s).sum() for a, s in opts] for r in rows])
        g = {"pick": [], "ll": [], "winner": [], "p": [], "all": opts[int(total.sum(axis=0).argmax())]}
        for i in graded:
            best = int(total[before[i]].sum(axis=0).argmax())
            a, s = opts[best]
            r = rows[i]
            p = win_chances(r.mean, r.sd, shape, a, s)
            won = r.event.place == r.event.place.min()
            g["pick"].append((a, s))
            g["ll"].append(total[i, best])
            g["winner"].append(-math.log(max(p[won].sum(), 1e-6)))
            g["p"].append(p)
        out[name] = {**g, "ll": np.array(g["ll"]), "winner": np.array(g["winner"])}
    return out


def against(w: dict, name: str, base: str = "live", years=None, seed: int = 11) -> dict:
    """{measure: (value, low, high)} of one variant less another, events resampled."""
    keep = np.array([years is None or r.event.start.year in years for r in w["events"]])
    n = np.array([r.event.n for r in w["events"]], float)[keep]
    ll, win = (w[name]["ll"] - w[base]["ll"])[keep], (w[name]["winner"] - w[base]["winner"])[keep]
    idx = np.random.default_rng(seed).integers(0, len(n), (BOOT, len(n)))
    ends = lambda b: tuple(float(x) for x in np.percentile(b, [2.5, 97.5]))
    return {"ll": (float(ll.sum() / n.sum()), *ends(ll[idx].sum(axis=1) / n[idx].sum(axis=1))),
            "winner": (float(win.mean()), *ends(win[idx].mean(axis=1))),
            "better": int((ll > 0).sum()), "events": len(n)}


def moments(z: np.ndarray) -> tuple[float, float]:
    d = z - z.mean()
    return float((d ** 3).mean() / d.std() ** 3), float((d ** 4).mean() / d.var() ** 2 - 3)


def top10(w: dict, name: str, sims: int = 4000) -> float:
    miss, n = 0.0, 0
    for r, (a, s) in zip(w["events"], w[name]["pick"]):
        rng = np.random.default_rng([5, r.event.tid])
        t = r.mean + r.sd * s * draw(rng, (sims, r.event.n), VARIANTS[name][1], a)
        tenth = np.partition(t, min(9, r.event.n - 1), axis=1)[:, [min(9, r.event.n - 1)]]
        miss += float((((t <= tenth).mean(axis=0) - (r.event.place <= 10)) ** 2).sum())
        n += r.event.n
    return miss / n


def report(events) -> str:
    f = lambda t: f"{t[0]:+.4f} [{t[1]:+.4f}, {t[2]:+.4f}]"
    L = ["# The shape of a bad week: is the draw really a normal?", "",
         "Generated by `python -m dgpt.lab.tails`, which says how. Everything keeps the live model's centre;",
         "each event is graded with a shape fitted on events that ended before it. Brackets are 95% intervals",
         "from resampling events, over the live model; one that includes zero is not a finding.",
         "\"Live\" is the forecast without `ScoreModel.skew`, which this study switched on.", ""]
    for div in scoremodel.DIVISIONS:
        rows = rows_for(events, div)
        w = walk(rows)
        L += [f"## {div}: {len(w['events'])} events graded, {sum(r.event.n for r in w['events']):,} player-events", "",
              "| draw | log score gain (higher is better) | better in | winner (lower is better) | top 10 | fitted on everything |",
              "|---|---|---|---|---|---|"]
        for name, (label, shape, rescaled) in VARIANTS.items():
            a, s = w[name]["all"]
            fitted = "; ".join(([f"amount {a:g}"] if shape != "normal" else []) + ([f"spread x{s:g}"] if rescaled else [])) or "—"
            g = against(w, name)
            L.append(f"| {label} | " + (f"— | — | {w[name]['winner'].mean():.3f}" if name == "live" else
                     f"{f(g['ll'])} | {g['better']} of {g['events']} | {f(g['winner'])}")
                     + f" | {top10(w, name):.4f} | {fitted} |")
        g, c = against(w, "skewed_rescaled", "rescaled"), against(w, "skewed", "fat")
        L += ["", f"The lean on its own: skewed over normal, both with the spread refitted, {f(g['ll'])}; "
              f"skewed over fat tails, {f(c['ll'])}.", "",
              "| season | skewed over live, log score | winner |", "|---|---|---|"]
        for y in sorted({r.event.start.year for r in w["events"]}):
            g = against(w, "skewed", years={y})
            L.append(f"| {y} | {f(g['ll'])} | {f(g['winner'])} |")

        def tail(rs, label):
            z = np.concatenate(rs)
            sk, ku = moments(z)
            cells = [f"{int((z < -t).sum())} / {int((z > t).sum())}" for t in (2, 2.5, 3)]
            L.append(f"| {label} | {len(z):,} | {z.std():.2f} | {sk:+.2f} | {ku:+.2f} | " + " | ".join(cells) + " |")
        L += ["", "Misses in live spreads, good weeks / bad weeks. A normal is 0 and 0, and puts 2.3%, 0.6% and 0.13% past each side.", "",
              "| | player-events | size | lean | heaviness | past 2 | past 2.5 | past 3 |", "|---|---|---|---|---|---|---|---|"]
        tail([r.z for r in rows], "all")
        tail([r.z[r.event.rating >= TOP[div]] for r in rows], f"rated {TOP[div]}+")
        tail([r.z[r.event.rating < TOP[div]] for r in rows], f"under {TOP[div]}")
        for R in sorted({r.event.rounds for r in rows}):
            some = [r.z for r in rows if r.event.rounds == R]
            if len(some) >= 5:
                tail(some, f"{R} common rounds")
        a = w["skewed"]["all"][0]
        n = sum(r.event.n for r in rows)
        worse = {s: table(*s)[1] for s in (("normal", 0.0), ("skewed", a))}
        for s, name in ((("normal", 0.0), "a normal expects"), (("skewed", a), "the skewed draw expects")):
            at = lambda t: float(np.interp(t, GRID, worse[s]))
            L.append(f"| *{name}* | {n:,} | 1.00 | | | " + " | ".join(f"{n * (1 - at(-t)):.0f} / {n * at(t):.0f}" for t in (2, 2.5, 3)) + " |")

        L += ["", "Win chances by the live model's odds: winners expected against winners, one per event.", "",
              "| live odds | player-events | won | live expected | skewed expected |", "|---|---|---|---|---|"]
        p0, p1 = np.concatenate(w["live"]["p"]), np.concatenate(w["skewed"]["p"])
        won = np.concatenate([(r.event.place == r.event.place.min()) / (r.event.place == r.event.place.min()).sum() for r in w["events"]])
        for lo, hi in BANDS:
            m = (p0 >= lo) & (p0 < hi)
            L.append(f"| {lo:.0%} to {min(hi, 1):.0%} | {m.sum():,} | {won[m].sum():.0f} | {p0[m].sum():.1f} | {p1[m].sum():.1f} |")
        fav = [int(p.argmax()) for p in w["live"]["p"]]
        L += ["", f"The live favourite's average chance: {np.mean([p[i] for p, i in zip(w['live']['p'], fav)]):.1%} live, "
              f"{np.mean([p[i] for p, i in zip(w['skewed']['p'], fav)]):.1%} skewed; they won "
              f"{np.mean([r.event.place[i] == r.event.place.min() for r, i in zip(w['events'], fav)]):.1%}.", ""]
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--report", type=Path, help="write the markdown here (default: print it)")
    args = ap.parse_args()
    text = report(data.load())
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
