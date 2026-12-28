"""Grading a whole season: what repeats all year, and who is missing for months.

The rest of the lab predicts one event at a time, and two things a season
forecast lives on cannot be seen there:

    a wrong rating      misses the same way at every event. One event at a time
                        that looks like luck, and twenty events of luck cancel
                        out where twenty of a wrong rating add up
    a long absence      a player who misses April usually misses May. One event
                        at a time, that looks like not turning up much

Four tables, on the archive:

    1. share        how much of a player's one-round spread is the same all
                    season: over every pair of events after an origin, the
                    average product of their two misses against the rating held
                    at the origin. Luck averages to nothing there; what repeats
                    does not. ScoreModel.season_share
    2. results      each season replayed from the ratings players started it
                    with and the fields that really played, with the share
                    fitted on the *other* season
    3. attendance   starts in the rest of 2026, forecast from everything before:
                    at the start of the season and at points through it
                    (dgpt/availability.py)
    4. both         2026's regular season forecast from the end of 2025:
                    who plays, how they play, where they finish

    python -m dgpt.lab.season [--report notes/LAB_SEASON.md]

Read it for what it is: two seasons, and the absence lengths were chosen
looking at tables 3 and 4's season. The players-per-season figures are not
independent of each other either: one player's rank is another's.
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
from collections import defaultdict
from pathlib import Path

import numpy as np

from .. import archive, availability, config, fields, points, postseason, scoremodel, signals
from . import data

DIVISIONS = ("MPO", "FPO")
NO_POINTS = ("championship", "odds_only")
AHEAD = 330                 # days after an origin that count as the same season
RECENT = 60                 # a rating held this many days before an origin still counts
EVERY = 4                   # origins: every fourth event
MIN_EVENTS = 4              # a player needs this many after the origin
SIMS = 3000
REGULAR = 0.4               # attendance rate that makes a player a regular (table 3)
CONTENDERS = {"MPO": 60, "FPO": 35}     # graded on rank: forecast median inside this
CUT = {"MPO": 20, "FPO": 10}
ABSENCES = (("coin flip per event (the model off)", None),
            ("once in 1,000 days, lasting 150 (shipped)", availability.Model(1000.0, 150.0)),
            ("once in 1,500 days, lasting 150", availability.Model(1500.0, 150.0)),
            ("once in 700 days, lasting 150", availability.Model(700.0, 150.0)),
            ("once in 1,000 days, lasting 100", availability.Model(1000.0, 100.0)),
            ("once in 1,000 days, lasting 250", availability.Model(1000.0, 250.0)))


# ------------------------------------------------------------ 1. the share

def model_ratings(e, model) -> np.ndarray:
    """The ratings the forecast would have drawn event `e` at, the day before."""
    if not model.moves_ratings:
        return e.rating.astype(float)
    known = {**(e.record or {}), **{k: v for k, v in (getattr(e, "signals", None) or {}).items() if k in signals.PLAYER}}
    return model.ratings(e.division, e.pdga, e.rating, components=known)


def misses(events, model) -> list[tuple[int, list[float]]]:
    """[(player, their misses)] per origin: strokes a round beyond the rating
    held at the origin, in units of their one-round spread. `events`: one
    division's, in start order."""
    held_at = [dict(zip(e.pdga.tolist(), model_ratings(e, model))) for e in events]
    out = []
    for o in range(0, len(events), EVERY):
        origin, held = events[o], {}
        for i in range(o + 1):
            if (origin.start - events[i].start).days <= RECENT:
                held.update(held_at[i])
        by = defaultdict(list)
        for e in events[o:]:
            if (e.start - origin.start).days > AHEAD:
                break
            ok = np.array([p in held for p in e.pdga.tolist()])
            if ok.sum() < 8:
                continue
            who = e.pdga[ok].tolist()
            r, s = np.array([held[p] for p in who]), e.score[ok]
            miss = (s - s.mean() - model.expected(e.division, r, r.mean(), e.rounds)) / e.rounds
            for p, z in zip(who, miss / model.spread(e.division, r, 1.0)):
                by[p].append(float(z))
        out += [(p, z) for p, z in by.items() if len(z) >= MIN_EVENTS]
    return out


def share(rows, boot: int = 400, seed: int = 0) -> tuple[float, float, float]:
    """(share, low, high): the season-long part of the one-round spread, with a
    90% interval from resampling players."""
    by = defaultdict(lambda: np.zeros(2))
    for p, z in rows:
        z = np.array(z)
        by[p] += (z.sum() ** 2 - (z ** 2).sum()) / 2, len(z) * (len(z) - 1) / 2
    a = np.array(list(by.values()))
    rng = np.random.default_rng(seed)

    def root(x):
        total = x[:, 0].sum() / x[:, 1].sum()
        return float(np.sign(total) * np.sqrt(abs(total)))
    lo, hi = np.percentile([root(a[rng.integers(0, len(a), len(a))]) for _ in range(boot)], [5, 95])
    return root(a), float(lo), float(hi)


# ------------------------------------------------- a season's points, simulated

def _curve(division: str, cls: str, n: int) -> np.ndarray:
    from ..simulate import _curve_vector
    return _curve_vector(division, cls, n)


def _ranks(totals: np.ndarray, rng) -> np.ndarray:
    c, n = totals.shape
    return postseason.rank_of(totals + rng.random((c, n)) * 1e-6, np.arange(c)[:, None], n)


def _season_points(division: str, evs, places: list[np.ndarray]) -> np.ndarray:
    """(sims, players) points under the season's counting caps. places[k] is
    (sims, players), 0 where a player did not play."""
    pools = defaultdict(list)
    for e, place in zip(evs, places):
        curve = _curve(division, e.cls, place.shape[1])
        curve[0] = 0.0
        pools[points.POOL_BY_CLS.get(e.cls, "dgpt")].append(curve[place])
    keep = {"dgpt": config.COUNT_DGPT, "major": config.COUNT_MAJOR}
    total = 0.0
    for pool, cols in pools.items():
        x = np.stack(cols, axis=2)
        total = total - np.sort(-x, axis=2)[:, :, : keep.get(pool)].sum(axis=2)
    return total


def simulate(division: str, evs, ids: list[int], rating: np.ndarray, model, plays, sims: int, seed: int = 1):
    """(sims, players) final ranks. plays(k, c, start) -> (c, players) bool."""
    rng = np.random.default_rng(seed)
    out, n = [], len(ids)
    for start in range(0, sims, 500):
        c = min(500, sims - start)
        rows = np.arange(c)[:, None]
        levels = model.season_levels(rng, division, rating, c)
        places = []
        for k, e in enumerate(evs):
            here = plays(k, c, start)
            avg = (here * rating).sum(axis=1) / np.maximum(here.sum(axis=1), 1)
            s = scoremodel.scores(rng, (c, n), model.expected(division, rating[None, :], avg[:, None], e.rounds),
                                  model.spread(division, rating, e.rounds), levels, e.rounds)
            place = postseason.rank_of(-np.where(here, s, np.inf), rows, n)
            places.append(np.where(here, place, 0))
        out.append(_ranks(_season_points(division, evs, places), rng))
    return np.concatenate(out)


def actual_ranks(division: str, evs, ids: list[int]) -> np.ndarray:
    at = {p: i for i, p in enumerate(ids)}
    places = []
    for e in evs:
        known = [j for j, p in enumerate(e.pdga.tolist()) if p in at]
        got = e.place[known]
        place = np.zeros((1, len(ids)), dtype=int)
        place[0, [at[int(e.pdga[j])] for j in known]] = (got[:, None] > got[None, :]).sum(axis=1) + 1
        places.append(place)
    return _ranks(_season_points(division, evs, places), np.random.default_rng(0))[0]


def grade_ranks(division: str, ranks: np.ndarray, truth: np.ndarray) -> dict:
    """How the forecast's ranges and odds held up."""
    near = np.median(ranks, axis=0) <= CONTENDERS[division]
    lo, hi = np.quantile(ranks[:, near], [0.1, 0.9], axis=0)
    got = truth[near]
    out = {"cover80": float(((got >= lo) & (got <= hi)).mean()), "n": int(near.sum())}
    k = CUT[division]
    p = np.clip((ranks <= k).mean(axis=0), 0.5 / len(ranks), 1 - 0.5 / len(ranks))
    y = truth <= k
    out["cut_loss"] = float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).sum())
    out["champion"] = float((ranks[:, int(np.argmin(truth))] == 1).mean())
    return out


# ------------------------------------------------------------ 2. the replay

def replay(events, model, division: str, year: int) -> dict:
    """The season's real fields, from the ratings players started it with."""
    evs = [e for e in events if e.division == division and e.start.year == year and e.cls not in NO_POINTS]
    first: dict[int, float] = {}
    for e in evs:
        for p, r in zip(e.pdga.tolist(), e.rating):
            first.setdefault(p, float(r))
    ids = sorted(first)
    field_ = [np.isin(ids, e.pdga) for e in evs]
    ranks = simulate(division, evs, ids, np.array([first[p] for p in ids]), model,
                     lambda k, c, _start: np.broadcast_to(field_[k], (c, len(ids))), SIMS)
    return grade_ranks(division, ranks, actual_ranks(division, evs, ids))


# -------------------------------------------------------- 3. the attendance

@dataclasses.dataclass
class Calendar:
    """One division's archived points events, as availability.read takes them."""
    rows: list[dict]
    came: dict[int, set[int]]
    names: dict[int, str]


def calendar(division: str, years) -> Calendar:
    rows, came, names = [], defaultdict(set), {}
    for year in years:
        folder = archive.season_dir(year)
        for r in archive._read(folder / "events.csv"):
            if r["division"] != division or r["cls"] in (*NO_POINTS, "doubles"):
                continue
            swing = "eu" if r["time_zone"].startswith("Europe") else "us"
            rows.append({"tournament_id": int(r["tournament_id"]), "cls": r["cls"], "group": swing,
                         "start_date": r["start_date"], "completed": True, "season": year,
                         "mpo": True, "fpo": True})
        for r in archive._read(folder / "rounds.csv"):
            if r["division"] == division:
                came[int(r["pdga_number"])].add(int(r["tournament_id"]))
                names[int(r["pdga_number"])] = r["name"]
    rows.sort(key=lambda r: (r["start_date"], r["tournament_id"]))
    return Calendar(rows, came, names)


def attendance(cal: Calendar, cut: int, model, division: str, sims: int = 600, seed: int = 1):
    """(ids, coming rows, (sims, players, events) plays, everyday rate) for the
    events after the first `cut`, from the ones before."""
    past, coming = cal.rows[:cut], [r for r in cal.rows[cut:] if r["cls"] not in availability.INVITED]
    seen = {r["tournament_id"] for r in past}
    came = {p: s & seen for p, s in cal.came.items() if s & seen}
    ids = list(came)
    plain = fields.participation_rates(past, came, division, cal.names)
    rng = np.random.default_rng(seed)
    if model is None:
        rates, fit = plain, True
    else:
        reading = availability.read(past, came, division, cal.names, model)
        rates = reading.rates
        start = dt.date.fromisoformat(coming[0]["start_date"]) - dt.timedelta(days=5)
        path = availability.paths(reading, ids, [(k, r["start_date"]) for k, r in enumerate(coming)],
                                  today=start, model=model)
        out = path.draw(rng, sims)
        fit = ~np.stack([out[k] for k in range(len(coming))], axis=2)
    rate = np.array([[rates[p].get(fields._event_group(r), 0.0) for r in coming] for p in ids])
    plays = (rng.random((sims, *rate.shape)) < rate) & fit
    usual = np.array([plain[p].get("us", 0.0) for p in ids])
    return ids, coming, plays, usual


def grade_attendance(cal: Calendar, cut: int, model, division: str) -> dict:
    ids, coming, plays, usual = attendance(cal, cut, model, division)
    reg = usual >= REGULAR
    truth = np.array([[r["tournament_id"] in cal.came[p] for r in coming] for p in ids])[reg]
    plays = plays[:, reg]
    p = np.clip(plays.mean(axis=0), 0.002, 0.998)
    starts, got, m = plays.sum(axis=2), truth.sum(axis=1), len(coming)
    lo, hi = np.quantile(starts, [0.1, 0.9], axis=0)
    dist = np.stack([(starts == k).mean(axis=0) for k in range(m + 1)]) * 0.98 + 0.02 / (m + 1)
    return {"event": float(-np.where(truth, np.log(p), np.log(1 - p)).mean()),
            "starts": float(-np.log(dist[got, np.arange(len(got))]).mean()),
            "ratio": float(p.sum() / truth.sum()),
            "cover80": float(((got >= lo) & (got <= hi)).mean()),
            "gone": float((starts < 0.4 * m).mean()), "gone_true": float((got < 0.4 * m).mean()),
            "n": int(reg.sum())}


def cuts(cal: Calendar, year: int) -> dict[str, list[int]]:
    before = sum(r["season"] < year for r in cal.rows)
    return {"before the season": [before], "during it": list(range(before + 4, len(cal.rows) - 7, 4))}


# ------------------------------------------------------- 4. the whole thing

def whole(events, cal: Calendar, model, absent, division: str, year: int) -> dict:
    """`year`'s regular season from the end of the one before: the players who
    were on tour then, at the last rating they held, ranked among themselves."""
    before = [e for e in events if e.division == division and e.start.year < year]
    held = {int(p): float(r) for e in before for p, r in zip(e.pdga, e.rating)}
    cut = sum(r["season"] < year for r in cal.rows)
    ids, coming, plays, _ = attendance(cal, cut, absent, division, sims=SIMS)
    by_tid = {e.tid: e for e in events if e.division == division and e.start.year == year}
    keep_e = [k for k, r in enumerate(coming) if r["tournament_id"] in by_tid]
    keep_p = [i for i, p in enumerate(ids) if p in held]
    evs = [by_tid[coming[k]["tournament_id"]] for k in keep_e]
    who = [ids[i] for i in keep_p]
    plays = plays[:, keep_p][:, :, keep_e]
    ranks = simulate(division, evs, who, np.array([held[p] for p in who]), model,
                     lambda k, c, start: plays[start: start + c, :, k], SIMS)
    return grade_ranks(division, ranks, actual_ranks(division, evs, who))


# -------------------------------------------------------------- the report

def report(events=None, years=None) -> str:
    events = data.load() if events is None else events
    years = years or sorted({e.start.year for e in events})
    live = scoremodel.LIVE
    off = dataclasses.replace(live, season_share=None)
    shipped = live.season_share or {}
    L = ["# The season lab: what lasts all year", "",
         "Generated by `python -m dgpt.lab.season`; its docstring says how each table is made. "
         f"Seasons: {', '.join(map(str, years))}.", "",
         "## 1. How much of a player's spread is the same all season", "",
         "| | " + " | ".join(map(str, years)) + " | both | shipped |", "|---|" + "---|" * (len(years) + 2)]
    fitted = {}
    for div in DIVISIONS:
        E = [e for e in events if e.division == div]
        cells = []
        for y in [*years, None]:
            s, lo, hi = share(misses([e for e in E if y is None or e.start.year == y], off))
            fitted[div, y] = s
            cells.append(f"{s:.2f} [{lo:.2f}, {hi:.2f}]")
        L.append(f"| {div} | " + " | ".join(cells) + f" | {shipped.get(div, 0):g} |")
    L += ["", "Share of the one-round spread, with a 90% interval from resampling players.", "",
          "## 2. Results: each season replayed with its real fields", "",
          "The share is fitted on the other season. 80% ranges should cover 80%.", "",
          "| | season | every event afresh: 80% range covers | cut log loss | with the share | cut log loss |",
          "|---|---|---|---|---|---|"]
    for div in DIVISIONS:
        for y in years:
            other = [z for z in years if z != y]
            s = np.mean([fitted[div, z] for z in other]) if other else shipped.get(div, 0.0)
            a = replay(events, off, div, y)
            b = replay(events, dataclasses.replace(live, season_share={div: float(s)}), div, y)
            L.append(f"| {div} | {y} | {a['cover80']:.0%} | {a['cut_loss']:.1f} | "
                     f"{b['cover80']:.0%} (share {s:.2f}) | {b['cut_loss']:.1f} |")
    L += ["", f"Ranges are graded on the {CONTENDERS['MPO']} MPO / {CONTENDERS['FPO']} FPO players the forecast put "
          f"highest; the cut is the top {CUT['MPO']} / {CUT['FPO']}. Lower log loss is better."]
    if len(years) < 2:
        return "\n".join(L)
    last = years[-1]
    cals = {div: calendar(div, years) for div in DIVISIONS}
    L += ["", f"## 3. Attendance: starts in the rest of {last}, for regulars", "",
          "| | forecast made | absences | per event | starts | forecast / real starts | 80% range covers | "
          "missed most of it: forecast | real |", "|---|---|---|---|---|---|---|---|---|"]
    for div in DIVISIONS:
        for when, at in cuts(cals[div], last).items():
            for label, m in ABSENCES:
                g = [grade_attendance(cals[div], c, m, div) for c in at]
                v = {k: np.mean([x[k] for x in g]) for k in g[0]}
                L.append(f"| {div} | {when} | {label} | {v['event']:.3f} | {v['starts']:.2f} | {v['ratio']:.2f} | "
                         f"{v['cover80']:.0%} | {v['gone']:.0%} | {v['gone_true']:.0%} |")
    L += ["", "Per event and starts are log losses: lower is better. \"Missed most\" is under 40% of the events left.", "",
          f"## 4. Both: {last}'s regular season from the end of {years[-2]}", "",
          "| | forecast | 80% range covers | cut log loss | chance given to the player who finished first |",
          "|---|---|---|---|---|"]
    for div in DIVISIONS:
        for label, model, absent in (("neither", off, None), ("season-long share", live, None),
                                     ("absences", off, availability.LIVE), ("both (shipped)", live, availability.LIVE)):
            g = whole(events, cals[div], model, absent, div, last)
            L.append(f"| {div} | {label} | {g['cover80']:.0%} | {g['cut_loss']:.1f} | {g['champion']:.0%} |")
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description="Grade the forecast a season at a time.")
    ap.add_argument("--report", type=Path, help="write the markdown here")
    args = ap.parse_args()
    text = report()
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
