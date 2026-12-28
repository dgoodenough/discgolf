"""Does a player's week so far make the live forecast better? Replay events and see.

    python -m dgpt.formreplay        # by hand, a minute or two

The live model counts the strokes a player has gained and then projects what is
left from their rating alone. But a good week lasts: part of how far a player
has beaten their rating carries into the rest of the event. This replays every
archived singles event and forecasts the finish two ways:

    today      as the site does now: score so far, then rating
    form       ScoreModel.form: score so far, then rating and the week so far

Cards go off at their real tee times and take PACE minutes a hole; a hole
counts, for the player and for the field they are compared with, only once it
is finished on that clock. Events are frozen when the last card has played
EARLY holes of each round before the last, and LATE holes of the last. The size
of a week is fitted for each event on events that ended before it, after WARMUP
events of its division. Both ways use the shipped model otherwise, each
player's rating at the event and its lag included. Graded on the players who
finished every round.

Per frozen moment, then averaged over the event:

    winner     -log P(the player who won)
    brier      squared error of the win probabilities, summed over the field
    score      root mean square error of the projected final score, against the
               field's average, over players with holes left
    spread     mean -log likelihood of those scores: is the uncertainty the
               right size as well as the middle

The bar, set before the first run (it missed: notes/MODEL_IDEAS.md §5): turn it on if the winner score improves by
at least 1% of today's with a 95% interval (tournaments resampled) clear of
zero, and neither brier nor score is clearly worse. `mean only` and `spread
only` are there to say which half does the work.

Added after the first run, so evidence for a later test and not a verdict:
`place` (root mean square error of the expected finishing place, over players
with holes left) and `not leaders` (form for everyone but whoever leads on
projected score, who are projected from rating as today).
"""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace

import numpy as np

from . import archive, scoremodel
from .lab import data, lag
from .liereplay import BOOT, PACE, _minutes, _normal_cdf, win_odds

EARLY = (9, 18)
LATE = (4, 9, 13, 16, 17)
WARMUP = 3
MIN_ON_HOLE = 5             # players a hole needs before it says anything about form
MEASURES = ("winner", "brier", "score", "spread", "place")
WAYS = ("form", "mean only", "spread only", "not leaders")


@dataclass
class Replay:
    tid: int
    division: str
    start: str
    end: str
    ratings: np.ndarray       # the model's: at the event, lag included
    done: np.ndarray          # (players,) finished every round
    won: np.ndarray
    # per hole played, any player: who, round (0-based), layout, hole, score, par, minute finished
    who: np.ndarray
    rnd: np.ndarray
    hole: np.ndarray          # an id shared by everyone on that layout's hole that round
    score: np.ndarray
    par: np.ndarray
    minute: np.ndarray        # from the round's last tee time; negative is earlier
    rounds: int


def load() -> list[Replay]:
    model = scoremodel.LIVE
    drawn = {}
    for e in data.load():
        r = model.ratings(e.division, e.pdga, e.rating, components={
            **{n: e.record.get(n, np.zeros(e.n)) for n in lag.RECORD_FEATURES}, **e.signals})
        drawn.update({(e.tid, e.division, int(p)): float(x) for p, x in zip(e.pdga, r)})
    out = []
    for year in data.seasons():
        where = archive.season_dir(year)
        layouts = {(r["tournament_id"], r["layout_id"]): r for r in archive._read(where / "layouts.csv")}
        held = archive.ratings_at_events(year)
        cards = defaultdict(list)
        for r in archive._read(where / "rounds.csv"):
            if r["status"] == "scored":
                cards[r["tournament_id"], r["division"]].append(r)
        for ev in archive._read(where / "events.csv"):
            key = (ev["tournament_id"], ev["division"])
            rows, tid = cards.get(key, []), int(ev["tournament_id"])
            known = held.get((tid, ev["division"])) or {}
            if not rows or not known or ev["cls"] == "doubles" or any(r["team"] for r in rows):
                continue
            seqs = sorted({int(r["seq"]) for r in rows})
            if len(seqs) < 2:
                continue
            players = sorted({int(r["pdga_number"]) for r in rows})
            at, floor = {p: i for i, p in enumerate(players)}, float(min(known.values()))
            tees = defaultdict(dict)
            for r in rows:
                tees[int(r["seq"])][at[int(r["pdga_number"])]] = _minutes(r["tee_time"]) if not r["tee_start"] else None
            cols, played, place = [], defaultdict(int), {}
            for r in rows:
                i, s = at[int(r["pdga_number"])], seqs.index(int(r["seq"]))
                lay = layouts.get((r["tournament_id"], r["layout_id"]))
                scores = [int(x) if x.isdigit() else 0 for x in r["hole_scores"].split(",")]
                pars = [int(p or 0) for p in lay["hole_pars"].split(",")] if lay else []
                if len(scores) != len(pars) or not all(scores) or not all(pars):
                    continue
                round_tees = tees[int(r["seq"])].values()
                off = 0.0 if None in round_tees else tees[int(r["seq"])][i] - max(round_tees)
                played[i] += 1
                if s == len(seqs) - 1 and r["place"]:
                    place[i] = int(r["place"])
                for h, (x, p) in enumerate(zip(scores, pars)):
                    # everyone's round is PACE x 18 long, as a shorter layout's is in liereplay
                    cols.append((i, s, hash((s, int(r["layout_id"]), h)), x, p, off + (h + 1) * PACE * 18 / len(scores)))
            done = np.array([played[i] == len(seqs) and i in place for i in range(len(players))])
            if done.sum() < 10:
                continue
            who, rnd, hole, score, par, minute = (np.array(c) for c in zip(*cols))
            best = min(place[i] for i in np.flatnonzero(done))
            out.append(Replay(
                tid, ev["division"], ev["start_date"], ev["end_date"],
                np.array([drawn.get((tid, ev["division"], p), float(known.get(p) or floor)) for p in players]),
                done, np.array([place.get(i) == best for i in range(len(players))]) & done,
                who, rnd, np.unique(hole, return_inverse=True)[1], score.astype(float), par.astype(float),
                minute, len(seqs)))
    return sorted(out, key=lambda r: (r.start, r.tid, r.division))


def so_far(e: Replay, seen: np.ndarray) -> scoremodel.Form:
    """Each player's strokes against the others on the same finished holes."""
    n, who, hole = len(e.ratings), e.who[seen], e.hole[seen]
    on = np.bincount(hole)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean, rated = np.bincount(hole, e.score[seen]) / on, np.bincount(hole, e.ratings[who]) / on
    ok = on[hole] >= MIN_ON_HOLE
    who, hole, score = who[ok], hole[ok], e.score[seen][ok]
    count = np.bincount(who, minlength=n)
    return scoremodel.Form(count / 18, np.bincount(who, score - mean[hole], minlength=n),
                           np.bincount(who, rated[hole], minlength=n) / np.maximum(count, 1))


def week_products(e: Replay, model: scoremodel.ScoreModel) -> tuple[float, float]:
    """(sum, count) of a player's strokes beyond rating in one round times those
    in another: luck cancels, what is left is the variance of a week."""
    rounds = []
    for s in range(e.rounds):
        f = so_far(e, e.rnd == s)
        rounds.append(np.where(f.played >= 0.5, (f.strokes - model.expected(e.division, e.ratings, f.against, f.played))
                               / np.maximum(f.played, 1e-9), np.nan))
    total = count = 0.0
    for a in range(e.rounds):
        for b in range(a):
            p = rounds[a] * rounds[b]
            total, count = total + np.nansum(p), count + np.isfinite(p).sum()
    return total, count


def moments(e: Replay) -> list[tuple[int, int]]:
    return [(s, at) for s in range(e.rounds) for at in (LATE if s == e.rounds - 1 else EARLY)]


def grade(e: Replay, size: float) -> np.ndarray:
    """(moments, 1 + ways, measures)"""
    today = scoremodel.LIVE
    model = replace(today, form={e.division: size})
    n, out = len(e.ratings), []
    to_par = np.bincount(e.who, e.score - e.par, minlength=n)
    holes = np.bincount(e.who, minlength=n)
    d = e.done
    for s, at in moments(e):
        seen = (e.rnd < s) | ((e.rnd == s) & (e.minute <= at * PACE + 1e-6))
        cur = np.bincount(e.who[seen], (e.score - e.par)[seen], minlength=n)
        rem = (holes - np.bincount(e.who[seen], minlength=n)) / 18
        form = so_far(e, seen)
        field = e.ratings[d].mean()
        args = (e.division, e.ratings, field, rem)
        old, new = today.remaining(*args), model.remaining(*args, form=form)
        ahead = np.where(d & (np.bincount(e.who[seen], minlength=n) > 0), cur + old[0], np.inf)
        leads = ahead <= ahead.min() + 1e-9
        rest = tuple(np.where(leads, a, b) for a, b in zip(old, new))
        finish = expected_place(to_par[d], np.zeros(d.sum()))
        row = []
        for left, sd in (old, new, (new[0], old[1]), (old[0], new[1]), rest):
            mu, sd = (cur + left)[d], sd[d]
            p = win_odds(mu, sd)
            out_there = rem[d] > 0
            truth = to_par[d] - to_par[d].mean()
            miss, spread = (truth - (mu - mu.mean()))[out_there], sd[out_there]
            row.append([-np.log(max(p[e.won[d]].sum(), 1e-6)),
                        ((p - e.won[d] / e.won[d].sum()) ** 2).sum(),
                        np.sqrt((miss ** 2).mean()),
                        (0.5 * (miss / spread) ** 2 + np.log(spread)).mean(),
                        np.sqrt(((expected_place(mu, sd) - finish)[out_there] ** 2).mean())])
        out.append(row)
    return np.array(out)


def expected_place(mu: np.ndarray, sd: np.ndarray) -> np.ndarray:
    """1 + the chance each other player finishes ahead, ties shared."""
    apart = np.sqrt(sd[:, None] ** 2 + sd[None, :] ** 2 + 0.05 ** 2)
    ahead = _normal_cdf((mu[:, None] - mu[None, :]) / apart)
    np.fill_diagonal(ahead, 0.0)
    return 1 + ahead.sum(axis=1)


def _one(job):
    e, size = job
    return grade(e, size)


def sizes(events: list[Replay]) -> list[float | None]:
    """The size of a week as known before each event; None while warming up."""
    products = [week_products(e, scoremodel.LIVE) for e in events]
    out = []
    for e in events:
        before = [p for b, p in zip(events, products) if b.division == e.division and b.end < e.start]
        total, count = np.sum(before, axis=0) if before else (0.0, 0.0)
        out.append(float(np.sqrt(max(total / count, 0.0))) if len(before) >= WARMUP else None)
    return out


def fitted(events: list[Replay]) -> dict[str, float]:
    """The size of a week over the whole archive: what ScoreModel.form ships with."""
    out = {}
    for div in scoremodel.DIVISIONS:
        total, count = np.sum([week_products(e, scoremodel.LIVE) for e in events if e.division == div], axis=0)
        out[div] = float(np.sqrt(total / count))
    return out


def compare(graded: list[tuple[Replay, np.ndarray]], way: int, keep, seed: int = 5) -> dict:
    """{measure: (today, change, low, high)} averaged over events; negative is better."""
    by = defaultdict(list)
    for e, g in graded:
        m = [i for i, x in enumerate(moments(e)) if keep(e, *x)]
        if m:
            by[e.tid].append((g[m, 0].mean(0), (g[m, way] - g[m, 0]).mean(0)))
    size = np.array([len(v) for v in by.values()], float)
    base = sum(b for v in by.values() for b, _ in v) / size.sum()
    diff = np.array([sum(x for _, x in v) for v in by.values()])
    pick = np.random.default_rng(seed).integers(0, len(size), (BOOT, len(size)))
    boot = diff[pick].sum(1) / size[pick].sum(1)[:, None]
    low, high = np.percentile(boot, [2.5, 97.5], axis=0)
    return {m: (base[i], diff[:, i].sum() / size.sum(), low[i], high[i]) for i, m in enumerate(MEASURES)}


def main() -> None:
    events = load()
    jobs = [(e, s) for e, s in zip(events, sizes(events)) if s is not None]
    with ProcessPoolExecutor(4) as pool:
        graded = [(e, g) for (e, _), g in zip(jobs, pool.map(_one, jobs, chunksize=2))]
    print(f"{len(graded)} event-divisions of {len({e.tid for e, _ in graded})} tournaments; the size of a week, "
          "strokes a round: " + ", ".join(f"{d} {v:.2f}" for d, v in fitted(events).items()))
    last = lambda e, s, at: s == e.rounds - 1
    parts = [("all", "whole event", lambda e, s, at: True), ("all", "before the last round", lambda e, s, at: not last(e, s, at)),
             ("all", "last round", last), *((d, "whole event", lambda e, s, at, d=d: e.division == d) for d in scoremodel.DIVISIONS)]
    print("| events | moments | way | measure | today | change | 95% interval |\n|---|---|---|---|---|---|---|")
    for who, when, keep in parts:
        for w, way in enumerate(WAYS, 1):
            if way in ("mean only", "spread only") and (who, when) != ("all", "whole event"):
                continue
            for m, (base, d, low, high) in compare(graded, w, keep).items():
                print(f"| {who} | {when} | {way} | {m} | {base:.4f} | {d:+.4f} | [{low:+.4f}, {high:+.4f}] |")


if __name__ == "__main__":
    main()
