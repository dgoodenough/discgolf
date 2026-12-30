"""Is every part of the score model still earning its place, beside all the others?

    python -m dgpt.lab.factors [--report notes/LAB_FACTORS.md]

Each part was graded when it was added, most of them against a plain baseline. This
takes the whole model apart at once. Every number in it is refitted from nothing,
the way it was first fitted, on some seasons and graded on another:

    alone     the bare model (a rating, one stroke value, one spread, a normal
              draw) with only this part added
    last in   the full model, less the full model refitted without this part. What
              only this part knows: anything it shares, the rest have picked up

Parts that were taken out (signals.RETIRED) are measured the same way, last in being what
putting one back would add to the full model. That is the retest: nothing to switch on.
Both divisions run the same parts, so one goes only when it adds nothing in either.

A part that gains alone and nothing last in is a duplicate. Three seasons-apart
fits say whether it is noise:

    left out  fitted on the other four seasons, graded on the one left out
    forward   fitted on the seasons before, graded on the next
    seen      fitted on everything and graded on the same: what a part looks like
              it is worth to the data that made it. Seen less left out is overfitting

And a yardstick: placebos, a number drawn at random for each player and kept all
career, put through the same fit as the small signals. A part that gains no more
than those do has shown nothing.

Measured three ways: the log score of each player's event total and the size of the
miss (score accuracy), -log P(the winner) (event odds), and the log loss of finishing
inside the Cup's points cut, from whole seasons replayed off what was known when
each player started them (Cup odds). Winning the Cup itself has happened five times
a division in the archive: nothing here can grade it.
"""
from __future__ import annotations

import argparse
import dataclasses
import itertools
import math
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from .. import availability, scoremodel, signals
from . import data, lag, season, tails
from .signals import ALL, DISTANCES, MIN_PLAYERS, NOISE, PULL

RECORD = lag.RECORD_FEATURES
COLUMNS = ("rating", *RECORD, *ALL)
MOVES = {"premium": ("premium",), "lag": ("lag_0_60", "lag_60_180"), **{n: (n,) for n in ALL}}
SWITCHES = ("stroke", "shape", "skew")          # refit the stroke's worth; spread by rating; the lean
FACTORS = tuple(p for p in (*SWITCHES, *MOVES) if p not in signals.RETIRED)     # the full model
PARTS = (*FACTORS, *signals.RETIRED)            # everything graded
WORDS = {"stroke": "what a stroke is worth, refitted", "shape": "spread by rating", "skew": "skewed draw",
         "premium": "tour premium", "lag": "rating lag", "trend": "rating's six-month trend", "number": "PDGA number",
         "age": "age", "style": "long game against putting", "untested": "untested rating", "par4": "par-4 record",
         "length": "long-hole record", "course": "course difficulty", "share": "season-long share"}
STROKE = scoremodel.MODEL_2026.points_per_stroke
CUP_CUT = {"MPO": 28, "FPO": 18}
ROUNDS_OF_FIT = 4
PLACEBOS = 200
BAR = 0.0005                  # what a part must add to stay in the trimmed model: about the best 1 in 10 placebos
BOOT = 2000
SIMS = 4000


@dataclasses.dataclass
class Row:
    """One event from one distance: what was known about each player then."""
    event: data.Event
    distance: int
    X: np.ndarray             # (n, COLUMNS); rating as points below zero, so more is worse
    y: np.ndarray             # strokes a round against the field
    won: np.ndarray
    who: list                 # (n,) PDGA numbers


def known(o, i: int, e, j: int, div: str) -> list[float]:
    """COLUMNS for player j of event `e`, from what stood at their event `o` (its player i)."""
    gap = e.rating[j] - signals.CENTRE[div]
    scale = e.signals["course"][j] / gap if gap else 0.0
    had = {**{n: o.signals[n][i] for n in (*signals.PLAYER, "style")}, "course": (o.rating[i] - signals.CENTRE[div]) * scale,
           **{n: o.skill[n][i] * e.exposure[n][j] for n in ("par4", "length")}}
    return [-o.rating[i], *(o.record[n][i] for n in RECORD), *(had[n] for n in ALL)]


def rows_for(events, div: str) -> list[Row]:
    mine = [e for e in events if e.division == div]
    seen: dict[int, list] = {}
    for e in mine:
        for j, p in enumerate(e.pdga.tolist()):
            seen.setdefault(p, []).append((e, j))
    out = []
    for e in mine:
        for d, (_, lo, hi) in enumerate(DISTANCES):
            who, X = [], []
            for j, p in enumerate(e.pdga.tolist()):
                then = [(o, i) for o, i in seen[p] if lo <= (e.start - o.start).days <= hi] if d else [(e, j)]
                if then:
                    who.append(j)
                    X.append(known(*then[-1], e, j, div))
            if len(who) >= MIN_PLAYERS:
                y, place = e.score[who] / e.rounds, e.place[who]
                out.append(Row(e, d, np.array(X, dtype=float), y - y.mean(), place == place.min(), e.pdga[who].tolist()))
    return out


# ------------------------------------------------------------------ the fit

@dataclasses.dataclass
class Fit:
    b: np.ndarray             # strokes a round per unit of each column
    lim: np.ndarray           # (columns, 3): average and range, as signals.RANGE
    line: tuple               # the spread: at `centre`, per rating point, lowest, highest
    centre: float
    skew: float

    def use(self, X: np.ndarray) -> np.ndarray:
        return clipped(X, self.lim)

    def spread(self, X: np.ndarray) -> np.ndarray:
        a, b, lo, hi = self.line
        return np.clip(a + b * (-X[:, 0] - self.centre), lo, hi)


def clipped(X: np.ndarray, lim: np.ndarray) -> np.ndarray:
    return np.clip(np.where(np.isnan(X), lim[:, 0], X), lim[:, 1], lim[:, 2]) - lim[:, 0]


def ranges(X: np.ndarray, names) -> np.ndarray:
    """(columns, 3). Only the small signals are held in a range; an unknown is average."""
    out = np.column_stack([np.zeros(X.shape[1]), np.full(X.shape[1], -np.inf), np.full(X.shape[1], np.inf)])
    first = 1 + len(RECORD)
    out[first:, 0] = np.nanmean(X[:, first:], axis=0)
    out[first:, 1:] = np.nanpercentile(X[:, first:], [1, 99], axis=0).T
    for n in signals.WHOLE_RANGE:
        out[names.index(n), 2] = np.nanmax(X[:, names.index(n)])
    return out


@dataclasses.dataclass
class Stack:
    """The rows a fit is made on, prepared once for every set of parts."""
    X: np.ndarray             # used values, less their field's average
    raw: np.ndarray
    y: np.ndarray
    rounds: np.ndarray
    here: np.ndarray          # at the event itself
    lim: np.ndarray


def stack(rows: list[Row], names=COLUMNS) -> Stack:
    raw = np.vstack([r.X for r in rows])
    lim = ranges(raw, list(names))
    X = np.vstack([(lambda u: u - u.mean(axis=0))(clipped(r.X, lim)) for r in rows])
    n = [len(r.y) for r in rows]
    return Stack(X, raw, np.concatenate([r.y for r in rows]), np.repeat([r.event.rounds for r in rows], n).astype(float),
                 np.repeat([r.distance == 0 for r in rows], n), lim)


def fit(s: Stack, on, div: str, names=COLUMNS) -> Fit:
    """Every number of the model with the parts `on`: the stroke and the record
    against the rating at the event itself, the small signals at every distance and
    pulled toward zero, each given the other, as dgpt.lab.core and dgpt.lab.signals do."""
    on, names = set(on), list(names)
    b = np.zeros(len(names))
    b[0] = 1 / STROKE[div]
    first = 1 + len(RECORD)
    big = ([0] if "stroke" in on else []) + [names.index(c) for p in ("premium", "lag") if p in on for c in MOVES[p]]
    small = [i for i, n in enumerate(names) if i >= first and n in on]
    r = -s.raw[:, 0]
    rel = scoremodel.LIVE.spread(div, r, 1.0) / scoremodel.LIVE.spread_level if "shape" in on else np.ones(len(r))
    w = s.rounds / rel ** 2
    H, wh = s.X[s.here], w[s.here]
    ws = w / len(DISTANCES)
    if big:
        A = np.linalg.pinv((H[:, big].T * wh) @ H[:, big])
    if small:
        Z = s.X[:, small]
        size2 = (ws[:, None] * Z ** 2).sum(axis=0) / ws.sum()
        size2[size2 == 0] = 1.0
        B = np.linalg.inv((Z.T * ws) @ Z + np.diag(NOISE / PULL ** 2 * size2))
    for _ in range(ROUNDS_OF_FIT if big and small else 1):
        if big:
            b[big] = 0.0
            b[big] = A @ ((H[:, big].T * wh) @ (s.y[s.here] - H @ b))
        if small:
            b[small] = 0.0
            b[small] = B @ ((Z.T * ws) @ (s.y - s.X @ b))
    miss = (s.y - s.X @ b) * np.sqrt(s.rounds)
    centre = float(r.mean())
    if "shape" in on:
        c1, c2 = np.linalg.lstsq(np.column_stack([np.ones(len(r)), r - centre]), np.abs(miss) * math.sqrt(math.pi / 2), rcond=None)[0]
        ends = np.sort(c1 + c2 * (np.percentile(r, [1, 99]) - centre))
        line = np.array([c1, c2, *ends])
        line *= np.sqrt(np.mean((miss / np.clip(c1 + c2 * (r - centre), *ends)) ** 2))
    else:
        sd = float(np.sqrt(np.mean(miss ** 2)))
        line = np.array([sd, 0.0, sd, sd])
    out = Fit(b, s.lim, tuple(line), centre, 0.0)
    if "skew" in on:
        z = miss / out.spread(s.raw)
        out.skew = max(tails.AMOUNTS["skewed"], key=lambda k: tails.loglik(z, "skewed", k).sum())
    return out


def grade(r: Row, f: Fit, winner: bool = True) -> tuple[float, ...]:
    """(log score summed, -log P(winner), squared miss of the total summed), and to see
    whether the odds were right, not just sharp: (the favorite's chance, their win, and the
    same for everyone under 1%). A shared win is split."""
    R = r.event.rounds
    mu = f.use(r.X) @ f.b
    mu, sd = (mu - mu.mean()) * R, f.spread(r.X) * math.sqrt(R)
    miss = r.y * R - mu
    ll = float((tails.loglik(miss / sd, "skewed", f.skew) - np.log(sd)).sum())
    if not winner:
        return ll, 0.0, float((miss ** 2).sum()), 0.0, 0.0, 0.0, 0.0
    p = tails.win_chances(mu, sd, "skewed", f.skew)
    won, low = r.won / r.won.sum(), p < 0.01
    return (ll, float(-np.log(max(p[r.won].sum(), 1e-6))), float((miss ** 2).sum()), float(p.max()),
            float(won[p.argmax()]), float(p[low].sum()), float(won[low].sum()))


# ----------------------------------------------------------- what to compare

def variants() -> dict[str, tuple]:
    out = {"full": FACTORS, "bare": ()}
    out.update({f"less {f}": tuple(x for x in FACTORS if x != f) for f in FACTORS})
    out.update({f"plus {f}": (*FACTORS, f) for f in signals.RETIRED})
    out.update({f"only {f}": (f,) for f in PARTS})
    out["less signals"] = tuple(x for x in FACTORS if x not in signals.NAMES)
    out["less record"] = tuple(x for x in FACTORS if x not in ("premium", "lag"))
    return out


def last_in(part: str) -> tuple[str, str]:
    """The two variants whose difference is what `part` adds beside the rest."""
    return (f"plus {part}", "full") if part in signals.RETIRED else ("full", f"less {part}")


def folds(years) -> dict[str, list[tuple[int, list[int]]]]:
    """{how: [(season graded, seasons fitted on)]}"""
    return {"left out": [(y, [z for z in years if z != y]) for y in years],
            "forward": [(y, [z for z in years if z < y]) for y in years[1:]],
            "seen": [(y, list(years)) for y in years]}


def run(rows: list[Row], div: str, winner: bool = True) -> dict:
    """{(how, variant): (rows, grades)}, rows in the order `order[how]` gives as (row, season)."""
    years = sorted({r.event.start.year for r in rows})
    stacks, fits, out, order = {}, {}, {}, {}
    for how, plan in folds(years).items():
        order[how] = [r for y, _ in plan for r in rows if r.event.start.year == y]
        for name, on in variants().items():
            got = []
            for y, use in plan:
                key = tuple(use)
                if key not in stacks:
                    stacks[key] = stack([r for r in rows if r.event.start.year in use])
                if (key, name) not in fits:
                    fits[key, name] = fit(stacks[key], on, div)
                got += [grade(r, fits[key, name], winner and how != "seen") for r in rows if r.event.start.year == y]
            out[how, name] = np.array(got)
    # what 2026 ran, never refitted
    old, sd = np.zeros(len(COLUMNS)), scoremodel.MODEL_2026.spread_level
    old[0] = 1 / STROKE[div]
    for y in years:
        key = tuple(z for z in years if z != y)
        fits[key, "2026"] = Fit(old, stacks[key].lim, (sd, 0.0, sd, sd), 0.0, 0.0)
    out["left out", "2026"] = np.array([grade(r, fits[key, "2026"], winner) for r in order["left out"]])
    alone = {y: fit(stack([r for r in rows if r.event.start.year == y]), PARTS, div) for y in years}
    return {"graded": out, "order": order, "fits": fits, "years": years, "alone": alone}


def keepers(rows: list[Row], div: str, bar: float = BAR) -> tuple:
    """The parts whose last-in gain clears `bar`, each season of `rows` graded by the others."""
    years = sorted({r.event.start.year for r in rows})
    won = dict.fromkeys(FACTORS, 0.0)
    for y in years:
        s, test = stack([r for r in rows if r.event.start.year != y]), [r for r in rows if r.event.start.year == y]
        full = sum(grade(r, f, False)[0] for f in [fit(s, FACTORS, div)] for r in test)
        for p in FACTORS:
            f = fit(s, [x for x in FACTORS if x != p], div)
            won[p] += full - sum(grade(r, f, False)[0] for r in test)
    n = sum(len(r.y) for r in rows)
    return tuple(p for p in FACTORS if won[p] / n > bar)


def trim(rows: list[Row], res: dict, div: str) -> None:
    """Add "trimmed" to `res`: a season's parts are chosen on the other four alone,
    then fitted on them, so the choosing is graded along with the fitting."""
    got, res["kept"] = [], {}
    for y, use in folds(res["years"])["left out"]:
        some = [r for r in rows if r.event.start.year in use]
        res["kept"][y] = keepers(some, div)
        res["fits"][tuple(use), "trimmed"] = f = fit(stack(some), res["kept"][y], div)
        got += [grade(r, f) for r in rows if r.event.start.year == y]
    res["graded"]["left out", "trimmed"] = np.array(got)
    res["kept"]["all"] = keepers(rows, div)


def live_fit(rows: list[Row], div: str) -> Fit:
    """The numbers the forecast runs, in this module's terms."""
    m, s = scoremodel.LIVE, scoremodel.SHAPE_2026[div]
    k = 1 / m.points_per_stroke[div]
    b = np.array([k, *(m.lag[div][n] for n in RECORD), *(m.signals[div].get(n, 0.0) for n in ALL)])
    free = [(0.0, -np.inf, np.inf)] * (1 + len(RECORD))
    lim = np.array([*free, *(signals.RANGE[div].get(n, (0.0, -np.inf, np.inf)) for n in ALL)])
    return Fit(b, lim, tuple(m.spread_level * np.array([s["a"], s["b"], s["lo"], s["hi"]])), s["center"], m.skew[div])


def gain(res: dict, how: str, a: str, b: str, near: bool, seed: int = 5) -> dict:
    """What `a` has over `b`: (value, low, high) a measure, tournaments resampled."""
    order = res["order"][how]
    keep = np.array([(r.distance == 0) == near for r in order])
    A, B = res["graded"][how, a][keep], res["graded"][how, b][keep]
    tid = np.array([r.event.tid for r in order])[keep]
    n = np.array([len(r.y) for r in order], float)[keep]
    total = np.array([float((r.y ** 2).sum()) * r.event.rounds ** 2 for r in order])[keep]
    _, at = np.unique(tid, return_inverse=True)
    add = lambda v: np.bincount(at, v)
    parts = {"score": (add(A[:, 0] - B[:, 0]), add(n)), "winner": (add(A[:, 1] - B[:, 1]), add(np.ones(len(n)))),
             "explained": (100 * add(B[:, 2] - A[:, 2]), add(total))}
    pick = np.random.default_rng(seed).integers(0, at.max() + 1, (BOOT, at.max() + 1))
    out = {}
    for k, (top, under) in parts.items():
        boot = top[pick].sum(axis=1) / under[pick].sum(axis=1)
        out[k] = (float(top.sum() / under.sum()), *map(float, np.percentile(boot, [2.5, 97.5])))
    return out


# ------------------------------------------------------------- the yardsticks

def placebos(rows: list[Row], div: str, count: int = PLACEBOS) -> np.ndarray:
    """(count, 2): log score a random lifelong trait adds to the full model, left out and seen."""
    years, names = sorted({r.event.start.year for r in rows}), (*COLUMNS, "placebo")
    who = sorted({p for r in rows for p in r.event.pdga.tolist()})
    at = {p: i for i, p in enumerate(who)}
    ids = [[at[p] for p in r.who] for r in rows]
    n = sum(len(r.y) for r in rows)
    out = []
    for c in range(count):
        trait = np.random.default_rng([17, c]).standard_normal(len(who))
        some = [dataclasses.replace(r, X=np.column_stack([r.X, trait[i]])) for r, i in zip(rows, ids)]
        line = []
        for use_of in (lambda y: [z for z in years if z != y], lambda y: years):
            total, made = 0.0, {}
            for y in years:
                key = tuple(use_of(y))
                if key not in made:
                    s = stack([r for r in some if r.event.start.year in key], names)
                    made[key] = fit(s, (*FACTORS, "placebo"), div, names), fit(s, FACTORS, div, names)
                a, b = made[key]
                total += sum(grade(r, a, False)[0] - grade(r, b, False)[0] for r in some if r.event.start.year == y)
            line.append(total / n)
        out.append(line)
    return np.array(out)


def overlap(rows: list[Row]) -> tuple[np.ndarray, np.ndarray]:
    """(correlations between the columns within a field, how much each one's variance
    the others explain, as 1 / (1 - R squared))"""
    s = stack(rows)
    c = np.corrcoef(s.X.T)
    return c, np.diag(np.linalg.inv(c))


# ----------------------------------------------------------------- the Cup

def season_inputs(events, div: str, year: int):
    """(events, ids, field masks, columns a event): the season's real fields, each
    player as they stood at their first event of it."""
    evs = [e for e in events if e.division == div and e.start.year == year and e.cls not in season.NO_POINTS]
    first = {}
    for e in evs:
        for j, p in enumerate(e.pdga.tolist()):
            first.setdefault(p, (e, j))
    ids = sorted(first)
    here, Xs = [], []
    for e in evs:
        at = {p: j for j, p in enumerate(e.pdga.tolist())}
        X = np.array([known(*first[p], e, at[p], div) if p in at else known(*first[p], *first[p], div) for p in ids], float)
        here.append(np.array([p in at for p in ids]))
        Xs.append(X)
    return evs, ids, here, Xs


def replay(inputs, f: Fit, div: str, share: float | None, sims: int = SIMS, seed: int = 1) -> np.ndarray:
    """(players,) chance of finishing inside the Cup's points cut."""
    evs, ids, here, Xs = inputs
    rng, n, hits = np.random.default_rng(seed), len(ids), np.zeros(len(ids))
    sd = f.spread(Xs[0])
    mus = []
    for h, X in zip(here, Xs):
        mu = f.use(X) @ f.b
        mus.append(mu - mu[h].mean())
    for _ in range(0, sims, 500):
        level = rng.normal(0.0, 1.0, (500, n))
        levels = None if share is None else scoremodel.Levels(sd * share, level * sd * share)
        places = []
        for e, h, mu in zip(evs, here, mus):
            s = scoremodel.scores(rng, (500, n), mu * e.rounds, sd * math.sqrt(e.rounds), levels, e.rounds, f.skew)
            place = season.postseason.rank_of(-np.where(h, s, np.inf), np.arange(500)[:, None], n)
            places.append(np.where(h, place, 0))
        hits += (season._ranks(season._season_points(div, evs, places), rng) <= CUP_CUT[div]).sum(axis=0)
    return hits / sims


def cup(events, res: dict, div: str, sims: int = SIMS) -> dict:
    """{variant: (players over every season,) log loss of making the points cut}, by left-out fits."""
    out, years = {}, res["years"]
    for y in years:
        inputs = season_inputs(events, div, y)
        made = season.actual_ranks(div, inputs[0], inputs[1]) <= CUP_CUT[div]
        key = tuple(z for z in years if z != y)
        share = scoremodel.LIVE.season_share[div]
        runs = {name: (res["fits"][key, name], share) for name in (*variants(), "trimmed", "2026") if not name.startswith("only")}
        runs["less share"] = runs["full"][0], None
        runs["bare"], runs["2026"] = (runs["bare"][0], None), (runs["2026"][0], None)
        for name, (f, sh) in runs.items():
            p = np.clip(replay(inputs, f, div, sh, sims), 0.5 / sims, 1 - 0.5 / sims)
            out.setdefault(name, []).append(-(made * np.log(p) + ~made * np.log(1 - p)))
        p = np.clip(replay(inputs, runs["full"][0], div, share, sims, seed=2), 0.5 / sims, 1 - 0.5 / sims)
        out.setdefault("full, drawn again", []).append(-(made * np.log(p) + ~made * np.log(1 - p)))
    return {k: np.concatenate(v) for k, v in out.items()}


def cup_gain(c: dict, a: str, b: str, seed: int = 5) -> tuple[float, float, float]:
    """Log loss `a` saves over `b`, summed over the seasons, players resampled."""
    d = c[b] - c[a]
    boot = d[np.random.default_rng(seed).integers(0, len(d), (BOOT, len(d)))].sum(axis=1)
    return float(d.sum()), *map(float, np.percentile(boot, [2.5, 97.5]))


def turning_up(events, div: str) -> list[tuple[str, float, list[float]]]:
    """[(what is taken out of who plays, Cup-cut log loss over the offseasons, by season)], from
    the end of the season before (lab/season.py, table 5), each season's `away` fitted on the others."""
    years = sorted({e.start.year for e in events})[1:]
    cals = {y: season.calendar(div, [y - 1, y]) for y in years}
    base = availability.Model(availability.LIVE.onset_days, availability.LIVE.out_days)
    D = {y: season.turnover(events, cals[y], div, y, base) for y in years}
    away = {y: dataclasses.replace(base, away={div: season.fit_gone([D[z] for z in years if z != y], div)}) for y in years}
    live, was = scoremodel.LIVE, season.CUT
    season.CUT = CUP_CUT
    try:
        ways = (("nothing", live, away, True), ("absences and leaving", live, None, False),
                ("leaving", live, {y: base for y in years}, True), ("rates by rating", live, away, False),
                ("season-long share", dataclasses.replace(live, season_share=None), away, True))
        out = []
        for name, model, absent, near in ways:
            loss = [season.whole(events, cals[y], model, absent and absent[y], div, y, near=near)["cut_loss"] for y in years]
            out.append((name, sum(loss), loss))
        return out
    finally:
        season.CUT = was


# -------------------------------------------------------------- the report

JOBS = ("model", "turning", "placebo")


def job(task: tuple) -> dict:
    div, what, events = task
    if what == "turning":
        return {"turning": turning_up(events, div)}
    rows = rows_for(events, div)
    if what == "placebo":
        return {"placebo": placebos(rows, div)}
    res = run(rows, div)
    trim(rows, res, div)
    return {"rows": rows, "res": res, "cup": cup(events, res, div)}


def _cell(v, d: int = 4) -> str:
    return f"{v[0]:+.{d}f} [{v[1]:+.{d}f}, {v[2]:+.{d}f}]"


def section(div: str, got: dict) -> list[str]:
    res, c, rows = got["res"], got["cup"], got["rows"]
    n = sum(len(r.y) for r in rows if r.distance == 0)
    L = ["", f"## {div}", "", f"{len({r.event.tid for r in rows})} events, {n:,} player-events.", "",
         "### Together", "", "| | score, at the event | score, months ahead | variance explained, months ahead | "
         "winner, at the event | winner, months ahead | Cup cut, log loss saved |", "|---|---|---|---|---|---|---|"]
    for label, a, b in (("full over 2026's published model", "full", "2026"), ("full over bare", "full", "bare"), ("the small signals, last in", "full", "less signals"),
                        ("premium and lag, last in", "full", "less record"),
                        ("full over trimmed", "full", "trimmed")):
        h, f = gain(res, "left out", a, b, True), gain(res, "left out", a, b, False)
        L.append(f"| {label} | {_cell(h['score'])} | {_cell(f['score'])} | {_cell(f['explained'], 2)} | "
                 f"{_cell(h['winner'], 3)} | {_cell(f['winner'], 3)} | {_cell(cup_gain(c, a, b), 1)} |")
    kept = lambda k: ", ".join(WORDS[p] for p in res["kept"][k])
    L += ["", f"Trimmed keeps only the parts that add {BAR} or more last in, chosen without the season being graded. "
          f"On every season it would keep: {kept('all')}. Always kept: "
          + ", ".join(WORDS[p] for p in FACTORS if all(p in res["kept"][y] for y in res["years"])) + ".",
          "", "### Each part", "", "| part | alone, at the event | last in, at the event | alone, months ahead | last in, months ahead | "
          "winner, at the event | winner, months ahead | Cup cut, log loss saved |", "|---|---|---|---|---|---|---|---|"]
    for p in PARTS:
        line, (a, b) = [], last_in(p)
        for near in (True, False):
            line += [_cell(gain(res, "left out", f"only {p}", "bare", near)["score"]),
                     _cell(gain(res, "left out", a, b, near)["score"])]
        win = [_cell(gain(res, "left out", a, b, near)["winner"], 3) for near in (True, False)]
        L.append(f"| {_name(p)} | " + " | ".join(line + win) + f" | {_cell(cup_gain(c, a, b), 1)} |")
    L.append(f"| {WORDS['share']} | | | | | | | {_cell(cup_gain(c, 'full', 'less share'), 1)} |")
    L += ["", f"The Cup column's own noise: the full model drawn a second time differs by {cup_gain(c, 'full', 'full, drawn again')[0]:+.1f}. "
          f"The full model's total is {c['full'].sum():.1f}, the bare one's {c['bare'].sum():.1f}.",
          "", "### Are the win odds right?", "", "At the event: wins the odds added up to, against wins.", "",
          "| model | favorites, expected | won | players under 1%, expected | won |", "|---|---|---|---|---|"]
    here = np.array([r.distance == 0 for r in res["order"]["left out"]])
    names = {"2026": "2026's published model", "bare": "bare", "less shape": "full, less spread by rating", "less skew": "full, less the skewed draw",
             "less signals": "full, less the small signals", "trimmed": "trimmed", "full": "full"}
    for name, label in names.items():
        L.append(f"| {label} | " + " | ".join(f"{x:.1f}" for x in res["graded"]["left out", name][here].sum(axis=0)[3:7]) + " |")
    L += ["", "### Overfitting", "", "Last-in log score, every distance together.", "",
          "| part | seen | left out | forward | weight, every season | " + " | ".join(map(str, res["years"])) + " |",
          "|---|---|---|---|---|" + "---|" * len(res["years"])]
    s = stack(rows)
    size = s.X.std(axis=0)
    pooled = lambda how, a, b: _pooled(res, how, a, b)
    for p in PARTS:
        cells = [f"{pooled(how, *last_in(p)):+.4f}" for how in ("seen", "left out", "forward")]
        whole = res["fits"][tuple(res["years"]), f"plus {p}" if p in signals.RETIRED else "full"]
        L.append(f"| {_name(p)} | " + " | ".join(cells) + " | "
                 + " | ".join(_weight(p, f, size) for f in (whole, *res["alone"].values())) + " |")
    L.append("| **full over bare** | " + " | ".join(f"{pooled(h, 'full', 'bare'):+.4f}" for h in ("seen", "left out", "forward"))
             + " | |" + " |" * len(res["years"]))
    lf = live_fit(rows, div)
    total = sum(len(r.y) for r in rows)
    shipped = sum(grade(r, lf, False)[0] for r in rows) / total
    ours = {h: res["graded"][h, "full"][:, 0].sum() / total for h in ("seen", "left out")}
    q = np.percentile(got["placebo"], [50, 95, 100], axis=0)
    L += ["", f"The shipped numbers score {shipped - ours['left out']:+.4f} against the left-out fits, and {shipped - ours['seen']:+.4f} against a fit on everything.",
          "", f"{len(got['placebo'])} placebos, middle / 95th percentile / best: left out "
          + " / ".join(f"{x:+.4f}" for x in q[:, 0]) + "; seen " + " / ".join(f"{x:+.4f}" for x in q[:, 1]) + ".",
          "", "### Duplicates", ""]
    corr, vif = overlap(rows)
    pairs = sorted(itertools.combinations(range(len(COLUMNS)), 2), key=lambda t: -abs(corr[t]))[:6]
    L += ["Closest pairs, within a field: " + ", ".join(f"{COLUMNS[i]} and {COLUMNS[j]} {corr[i, j]:+.2f}" for i, j in pairs) + ".", "",
          "Variance inflation (1 is unrelated to the rest, 5 is trouble): "
          + ", ".join(f"{n} {v:.1f}" for n, v in zip(COLUMNS, vif)) + ".", "",
          "### Who plays", "", "From the end of the season before; log loss of the Cup's points cut, lower is better.", "",
          "| taken out | total | by season |", "|---|---|---|"]
    L += [f"| {name} | {t:.1f} | " + " / ".join(f"{x:.1f}" for x in by) + " |" for name, t, by in got["turning"]]
    return L


def _pooled(res: dict, how: str, a: str, b: str) -> float:
    d = res["graded"][how, a][:, 0] - res["graded"][how, b][:, 0]
    return float(d.sum() / sum(len(r.y) for r in res["order"][how]))


def _weight(p: str, f: Fit, size: np.ndarray) -> str:
    """The fitted number: strokes a round for one typical step, or the thing itself."""
    if p == "stroke":
        return f"{1 / f.b[0]:.2f}"
    if p == "skew":
        return f"{f.skew:.2f}"
    if p == "shape":
        return f"{100 * f.line[1] / f.line[0]:+.0%}"
    return " / ".join(f"{f.b[COLUMNS.index(c)] * size[COLUMNS.index(c)]:+.2f}" for c in MOVES[p])


def _name(p: str) -> str:
    return WORDS[p] + (" (retired)" if p in signals.RETIRED else "")


def verdict(got: dict[str, dict]) -> list[str]:
    """The rule, applied: both divisions run the same parts."""
    adds = {p: [_pooled(g["res"], "left out", *last_in(p)) for g in got.values()] for p in PARTS if p != "stroke"}
    say = lambda some: ", ".join(f"{_name(p)} ({' / '.join(f'{x:+.4f}' for x in adds[p])})" for p in some) or "none"
    nothing = [p for p in adds if max(adds[p]) < BAR]
    return ["", "## What to keep", "", f"Both divisions run the same parts, so one goes only when it adds less than {BAR} last in "
            f"in both, left out, every distance together ({' / '.join(got)}). What a stroke is worth is not on trial: "
            "the model needs one either way.", "",
            f"- In the model and adding nothing in either: {say(p for p in nothing if p in FACTORS)}.",
            f"- Retired and still adding nothing in either: {say(p for p in nothing if p not in FACTORS)}.",
            f"- Retired and worth putting back: {say(p for p in signals.RETIRED if p not in nothing)}."]


def report(got: dict[str, dict]) -> str:
    L = ["# Every part of the score model, beside the others", "",
         "Generated by `python -m dgpt.lab.factors`, which says how. Gains are over the model without the part, refitted;",
         "above zero is better for the score and the Cup cut, below zero for the winner. Brackets are 95% intervals from",
         "resampling events (players, for the Cup cut); one that includes zero is not a finding. \"Months ahead\" is the",
         "average of 2-4, 5-8 and 9-12 months. Weights are strokes a round for one typical step, points a stroke, the",
         "spread's change per 100 rating points, or the lean."]
    L += verdict(got)
    for div, g in got.items():
        L += section(div, g)
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--report", type=Path, help="write the markdown here (default: print it)")
    args = ap.parse_args()
    events, got = data.load(), {div: {} for div in scoremodel.DIVISIONS}
    tasks = [(div, what, events) for what in JOBS for div in scoremodel.DIVISIONS]
    with ProcessPoolExecutor() as pool:
        for (div, *_), part in zip(tasks, pool.map(job, tasks)):
            got[div].update(part)
    text = report(got)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
        print(f"wrote {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
