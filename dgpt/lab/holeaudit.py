"""Can the lab see a hole-type skill at all? The checks to run before collecting
hole attributes at scale (`python -m dgpt.lab.holeaudit [--report PATH]`).

Attributes come from a staged table, data/hole_meta/staged_attributes.csv (the
schema of data/hole_attributes.csv, which every hole candidate reads by
itself): `wooded`, 0-3 for every hole of 15 courses, read off PDGA Live's hole
maps (0 open, 1 scattered trees or one side, 2 trees both sides or a wooded
green, 3 tight corridor; a half where two years' readings of one hole differ);
from the same maps `ob_tight` 0-3 (none, loose, firm, a narrow strip or island),
`green_ob` 0-3 (none in the drawn circles, clips the outer one, close on one
side, surrounded), `turn_right` -2 to 2 (sharp left to sharp right, the net
finish seen by the thrower) and `carry` 0-2 (none, on a later throw or
avoidable, the drive); and the OB / water / island / mando / hazard flags of the caddie books whose
par and lengths match an archived layout exactly. Each is tried alone, never
pooled.

    size        how much players really differ on a kind of hole: the
                covariance of a player's record between different events, which
                noise within an event cannot fake. Gives the right shrinkage
                (noise variance / skill variance).
    strict      the same size, with everything else a player is good at taken out
    sweep       the same candidate at several shrinkages and residual rules
    slices      the gain where the attribute is known, not diluted by the rest
    flags       how much of a rare flag's evidence sits on its few holes
    planted     the archive's own scores with a known skill added: how often
                would the backtest notice one of that size?
"""
from __future__ import annotations

import argparse
import copy
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from .. import config
from . import backtest, data, holes, models

STAGED = config.DATA_DIR / "hole_meta" / "staged_attributes.csv"
READ = ("wooded", "ob_tight", "green_ob", "turn_right", "carry")     # scales read off maps
FLAGS = ("ob", "water", "mando", "island", "hazard")
SHRINKS = (60, 150, 300, 600, 1200)
DIVISIONS = ("MPO", "FPO")
COVERED = 0.5         # an event is annotated when half its holes are
PRIOR_HOLES = 108     # and a player once they have two events on annotated holes
PLANT_SHRINK = 300.0
PLANTS = (0.0, 0.3, 0.6, 0.9)     # planted skill SD, strokes a round
REPS = 20

_events: list = []


def _load() -> list:
    if not _events:
        _events.extend(data.load())
        for e in _events:
            holes.hole_ids(e)
    return _events


def _map(fn, jobs) -> list:
    _load()                                    # before the fork: shared, not reloaded
    with ProcessPoolExecutor(max_workers=min(os.cpu_count() or 1, len(jobs))) as pool:
        return list(pool.map(fn, jobs))


# ------------------------------------------------------------------- size

def _records(evs, name: str, rating_lines: bool) -> tuple[np.ndarray, ...]:
    """(player, strokes x attribute, attribute squared) per player-event, with
    the scale and the rating's worth fitted on the whole archive (a
    description, not a forecast)."""
    scale = holes.scales(evs, [name])
    scale["means"] = {name: float(np.mean(np.concatenate(
        [holes.standardised(e, name, scale) for e in evs])))}
    yx = [holes.relative(e) for e in evs]
    if rating_lines and name != "overall":
        cols = [-x[:, None] * holes._rating_columns(e, name, scale) for e, (_, x) in zip(evs, yx)]
        A, y = np.vstack(cols), np.concatenate([y for y, _ in yx])
        theta = np.linalg.solve(A.T @ A + 1e-3 * np.eye(A.shape[1]), A.T @ y)
        resid = [y - c @ theta for c, (y, _) in zip(cols, yx)]
    else:
        resid = [y + x * holes.HOLE_SLOPE[e.division] for e, (y, x) in zip(evs, yx)]
    who, num, den = [], [], []
    for e, r in zip(evs, resid):
        a = holes._contrast(holes.standardised(e, name, scale), name, scale)
        if name not in holes.BUILT_IN:
            a = np.where(np.isnan(holes.attribute(e, name)), 0.0, a)
        d = np.bincount(e.h_i, a * a, minlength=e.n)
        k = d > 0
        who.append(e.pdga[k])
        num.append(np.bincount(e.h_i, r * a, minlength=e.n)[k])
        den.append(d[k])
    return np.concatenate(who), np.concatenate(num), np.concatenate(den)


def components(who, num, den, boot: int = 1000, seed: int = 3, course=None) -> dict:
    """The skill's variance per hole and the noise's, from how a player's
    record in one event goes with their record in others. An interval from
    resampling players; `shrink` is noise / skill, infinite with no skill. With
    `course`, only events on different courses are compared, so a player who
    likes one course does not count."""
    _, g = np.unique(who, return_inverse=True)
    cross_n = np.bincount(g, num) ** 2 - np.bincount(g, num ** 2)
    cross_d = np.bincount(g, den) ** 2 - np.bincount(g, den ** 2)
    if course is not None:
        _, gc = np.unique(np.stack([g, course]), axis=1, return_inverse=True)
        gc = gc.ravel()
        owner = np.zeros(gc.max() + 1, int)
        owner[gc] = g
        cross_n, cross_d = (np.bincount(g, v) ** 2 - np.bincount(owner, np.bincount(gc, v) ** 2)
                            for v in (num, den))
    tau2 = cross_n.sum() / cross_d.sum()
    noise = float((num ** 2 - max(tau2, 0) * den ** 2).sum() / den.sum())
    idx = np.random.default_rng(seed).integers(0, len(cross_n), (boot, len(cross_n)))
    draws = cross_n[idx].sum(axis=1) / cross_d[idx].sum(axis=1)

    def per_round(t):
        return float(np.sign(t) * np.sqrt(abs(t)) * 18)
    return {"sd": per_round(tau2), "lo": per_round(np.percentile(draws, 2.5)),
            "hi": per_round(np.percentile(draws, 97.5)), "noise": noise,
            "shrink": noise / tau2 if tau2 > 0 else float("inf")}


def strict_records(evs, name: str, controls=("length", "par4")) -> tuple[np.ndarray, ...]:
    """_records on annotated events, after taking out of each player's event
    their average and their record on the controls: what is left cannot be
    form, length or par. Also the course most of those holes were on."""
    names = (name, *controls)
    scale = holes.scales(evs, names)
    scale["means"] = {n: float(np.mean(np.concatenate(
        [holes.standardised(e, n, scale) for e in evs]))) for n in names}
    yx = [holes.relative(e) for e in evs]
    cols = [-x[:, None] * np.hstack([holes._rating_columns(e, n, scale) for n in names])
            for e, (_, x) in zip(evs, yx)]
    A, y = np.vstack(cols), np.concatenate([y for y, _ in yx])
    theta = np.linalg.solve(A.T @ A + 1e-3 * np.eye(A.shape[1]), A.T @ y)
    out = []
    for e, c, (y, _) in zip(evs, cols, yx):
        if holes.coverage(e, name) < COVERED:
            continue
        a, *ctrl = (holes._contrast(holes.standardised(e, n, scale), n, scale) for n in names)
        a = np.where(np.isnan(holes.attribute(e, name)), 0.0, a)
        M, both = np.stack([*ctrl, np.ones(len(a))], 1), np.stack([a, y - c @ theta], 1)
        for i in range(e.n):
            k = e.h_i == i
            if not k.any():
                continue
            left = both[k] - M[k] @ np.linalg.lstsq(M[k], both[k], rcond=None)[0]
            den = left[:, 0] @ left[:, 0]
            if den > 1e-6:
                ids, count = np.unique(e.h_course[k], return_counts=True)
                out.append((e.pdga[i], left[:, 0] @ left[:, 1], den, ids[count.argmax()]))
    return tuple(np.array(v) for v in zip(*out))


def _strict(job) -> dict:
    div, name, controls = job
    with holes.table(STAGED):
        evs = [e for e in _load() if e.division == div]
        who, num, den, course = strict_records(evs, name, controls)
        differ = between_events([e for e in evs if holes.coverage(e, name) >= COVERED], name)
    each = [components(who[k], num[k], den[k], boot=2)["sd"]
            for k in (course != c for c in np.unique(course))]
    return {**components(who, num, den, course=course), "differ": differ,
            "least": min(each), "most": max(each)}


def _size(job) -> dict:
    div, name, lines = job
    with holes.table(STAGED):
        return components(*_records([e for e in _load() if e.division == div], name, lines))


# ------------------------------------------------------------ backtests

def _skill_candidates(*names: str) -> list[models.Candidate]:
    return [models.Candidate("baseline", "", ("rating",))] + [
        models.Candidate(n, "", ("rating", f"skill_{n}")) for n in names]


def _covered(name: str, prior: int = 0):
    """keep() for backtest.gain: events whose holes are known, and in them the
    players with enough earlier holes of known kind."""
    def keep(e):
        if holes.coverage(e, name) < COVERED:
            return np.zeros(e.n, bool)
        return e.evidence[name][2] >= prior
    return keep


def _sweep(job) -> dict:
    """Every shrinkage for one attribute and residual rule."""
    name, lines, clip = job
    out = {}
    with holes.table(STAGED):
        evs = [copy.copy(e) for e in _load()]
        holes.add_skills(evs, (name,), rating_lines=lines, clip=clip)
        for e in evs:
            num, den, _ = e.evidence[name]
            for k in SHRINKS:
                e.skill[f"{name}@{k}"] = num / (den + k)
                e.exposure[f"{name}@{k}"] = e.exposure[name]
        res = backtest.walk_forward(evs, _skill_candidates(*(f"{name}@{k}" for k in SHRINKS)), sims=0)
        for k in SHRINKS:
            for div in DIVISIONS:
                r, c = res[div], f"{name}@{k}"
                out[k, div] = {
                    "all": backtest.gain(r, c),
                    "events": backtest.gain(r, c, keep=_covered(name)),
                    "players": backtest.gain(r, c, keep=_covered(name, PRIOR_HOLES)),
                    "weight": float(r["final"][c].beta[1])}
    return out


def _slope(name: str) -> dict:
    """Does the rating gap's worth depend on the attribute? On top of par and length."""
    base = ("par4", "par5", "length")
    with holes.table(STAGED):
        evs = [copy.copy(e) for e in _load()]
        for e in evs:
            e.evidence = {name: (None, None, np.zeros(e.n))}
        res = backtest.walk_forward(evs, [
            models.Candidate("baseline", "", ("rating",)),
            models.HoleSlope("par_length", "", (), attrs=base, auto=False),
            models.HoleSlope("plus", "", (), attrs=base + (name,), auto=False)], sims=0)
        out = {}
        for div in DIVISIONS:
            c = res[div]["final"]["plus"]
            out[div] = {"all": backtest.gain(res[div], "plus", "par_length"),
                        "events": backtest.gain(res[div], "plus", "par_length", _covered(name)),
                        "worth": float(c.theta[-1] * c.level * 1800)}
        return out


def _leverage(name: str) -> dict:
    """How a rare flag loads the evidence: per division, over known holes."""
    out = {}
    with holes.table(STAGED):
        for div in DIVISIONS:
            evs = [e for e in _load() if e.division == div]
            raw = np.concatenate([holes.attribute(e, name) for e in evs])
            res = np.concatenate([y + x * holes.HOLE_SLOPE[div]
                                  for y, x in (holes.relative(e) for e in evs)])
            k = ~np.isnan(raw)
            raw, res = raw[k], res[k]
            z2 = ((raw - raw.mean()) / raw.std()) ** 2
            on = raw == raw.max()
            out[div] = {"rate": float(on.mean()), "z": float(np.sqrt(z2[on][0])),
                        "share": float(z2[on].sum() / z2.sum()),
                        "var_on": float(res[on].var()), "var_off": float(res[~on].var())}
    return out


# --------------------------------------------------------------- planted

def between_events(evs, name: str) -> float:
    """How far events differ in an attribute: the SD of their mean hole, in SDs
    of single holes. A skill on it can only separate players by about this
    much of its size, so a course's lefts and rights cancelling out matters."""
    raw = [a[~np.isnan(a)] for a in (holes.attribute(e, name) for e in evs)]
    every = np.concatenate(raw)
    return float(np.std([a.mean() for a in raw]) / every.std())


def plant_table(evs, rng) -> dict[tuple[int, int, int], float]:
    """A made-up 0-3 attribute known on every hole of every layout. Like
    woodedness it is mostly the course's: each has a level, its holes vary."""
    level: dict = {}
    out = {}
    for e in evs:
        for c, lay, h in holes.hole_ids(e)[0]:
            place = (int(c), 0) if c > 0 else (0, int(lay))
            if place not in level:
                level[place] = rng.uniform(0, 3)
            key = (*place, int(h))
            if key not in out:
                out[key] = float(np.clip(round(level[place] + rng.normal(0, 0.8)), 0, 3))
    return out


def planted(evs, values, sd_round: float, rng, only=()) -> list:
    """Copies of the events with a skill added to every score: each player
    gets one draw, worth sd_round strokes a round (one SD) on a course one SD
    up the attribute. With `only`, it is written down for those courses alone."""
    def a(e):
        ids, back = holes.hole_ids(e)
        return np.array([values[(int(c), 0, int(h)) if c > 0 else (0, int(lay), int(h))]
                         for c, lay, h in ids])[back]
    raw = [a(e) for e in evs]
    flat = np.concatenate(raw)
    skill: dict[int, float] = {}
    out = []
    for e, r in zip(evs, raw):
        z = (r - flat.mean()) / flat.std()
        s = np.array([skill.setdefault(int(p), rng.normal(0, sd_round / 18)) for p in e.pdga])
        add = s[e.h_i] * z
        x = copy.copy(e)
        x.h_score = e.h_score + add
        x.score = e.score + np.bincount(e.h_i, add, minlength=e.n)
        x.planted = np.where(np.isin(e.h_course, list(only)), r, np.nan) if only else r
        out.append(x)
    return out


def _plant(job) -> dict:
    sd_round, rep, tagged = job
    rng = np.random.default_rng([rep, 17])
    only = ()
    if tagged:                       # the courses `wooded` was read for
        only = {k[0] for k in holes._table(str(STAGED)) if k[3] == "wooded"}
    evs = planted(_load(), plant_table(_load(), rng), sd_round, rng, only)
    real = holes.attribute
    holes.attribute = lambda e, n: e.planted if n == "planted" else real(e, n)
    try:
        holes.add_skills(evs, ("planted",), shrink=PLANT_SHRINK, rating_lines=True)
        res = backtest.walk_forward(evs, _skill_candidates("planted"), sims=0)
        out = {}
        for div in DIVISIONS:
            size = components(*_records([e for e in evs if e.division == div], "planted", True),
                              boot=2)["sd"]
            out[div] = {**backtest.gain(res[div], "planted", keep=_covered("planted")), "sd": size}
        return out
    finally:
        holes.attribute = real


# ---------------------------------------------------------------- report

def _g(r) -> str:
    return "no events" if r is None else f"{r['gain']:+.4f} [{r['lo']:+.4f}, {r['hi']:+.4f}]"


def report() -> str:
    names = READ + FLAGS
    size_jobs = [(d, n, ln) for d in DIVISIONS for n in ("overall", "par4", "length") + names
                 for ln in ((False,) if n == "overall" else (False, True))]
    sweep_jobs = ([("overall", False, None)]
                  + [(n, ln, None) for n in ("par4", "length") + READ for ln in (False, True)]
                  + [(n, True, c) for n in FLAGS for c in (None, 2.5)])
    plant_jobs = [(s, r, t) for t in (False, True) for s in PLANTS for r in range(REPS)]
    size = dict(zip(size_jobs, _map(_size, size_jobs)))
    plain = ("length", "par4")
    strict_jobs = [(d, n, c) for d in DIVISIONS for n in READ
                   for c in ([plain] if n == "wooded" else [plain, (*plain, "wooded")])]
    strict = dict(zip(strict_jobs, _map(_strict, strict_jobs)))
    sweep = dict(zip(sweep_jobs, _map(_sweep, sweep_jobs)))
    slope = dict(zip(names, _map(_slope, names)))
    lever = dict(zip(FLAGS, _map(_leverage, FLAGS)))
    plant = dict(zip(plant_jobs, _map(_plant, plant_jobs)))

    o = ["# Hole-type skills: can the lab see them?", "",
         "Generated by `python -m dgpt.lab.holeaudit` from `data/archive/` and "
         "`data/hole_meta/staged_attributes.csv`; what each check is for is in the module's "
         "docstring, what it means in MODEL_IDEAS §3. The scales read off maps are one reader's. "
         "Gains are log score per player-event over rating alone, walking forward, with 95% "
         "intervals from resampling events. *Flat* prices a rating point the same on every hole "
         "(as the lab's published candidates do); *by hole* fits its worth by par, length and the "
         "attribute first.", "", "## How big are the skills?", "",
         "Skill SD in strokes a round, for holes one SD up the attribute (`overall`: every hole), "
         "from agreement between different events. Below zero means events agree less than chance. "
         "The right shrinkage is in holes of evidence; the lab uses 60.", "",
         "| | attribute | rating priced | skill SD [95%] | noise per hole | right shrinkage |",
         "|---|---|---|---|---|---|"]
    for (d, n, ln), r in size.items():
        k = "none: no skill seen" if r["shrink"] == float("inf") else f"{r['shrink']:,.0f}"
        o.append(f"| {d} | {n} | {'by hole' if ln else 'flat'} | {r['sd']:+.2f} "
                 f"[{r['lo']:+.2f}, {r['hi']:+.2f}] | {r['noise']:.2f} | {k} |")
    o += ["", "## The scales read off maps, harder to earn", "",
          "Inside each event a player's average and their record on long holes and par 4s are taken "
          "out first (and on wooded holes, in the rows that say so), and only events on different "
          "courses are compared. *Events differ by* is the SD of an event's average hole, in SDs "
          "of single holes: a skill tells players apart at a typical event by about its size "
          "times that. The last column leaves out one course at a time.", "",
          "| | attribute | taken out | skill SD [95%] | events differ by | right shrinkage "
          "| lowest and highest, one course left out |", "|---|---|---|---|---|---|---|"]
    for (d, n, c), r in strict.items():
        k = "none: no skill seen" if r["shrink"] == float("inf") else f"{r['shrink']:,.0f}"
        o.append(f"| {d} | {n} | {'length, par 4, wooded' if 'wooded' in c else 'length, par 4'} | "
                 f"{r['sd']:+.2f} [{r['lo']:+.2f}, {r['hi']:+.2f}] | {r['differ']:.2f} | {k} | "
                 f"{r['least']:+.2f} to {r['most']:+.2f} |")
    for title, part in (("Shrinkage sweep, every event", "all"),
                        ("The same, annotated events only", "events")):
        o += ["", f"## {title}", "",
              "| | attribute | rating priced | " + " | ".join(str(k) for k in SHRINKS)
              + " | fitted weight, 60 → 1200 |", "|---|---|---|" + "---|" * (len(SHRINKS) + 1)]
        for (n, ln, clip), r in sweep.items():
            if clip or n in FLAGS or (part == "events" and n not in READ):
                continue
            for d in DIVISIONS:
                o.append(f"| {d} | {n} | {'by hole' if ln else 'flat'} | "
                         + " | ".join(_g(r[k, d][part]) for k in SHRINKS)
                         + f" | {r[60, d]['weight']:.2f} → {r[1200, d]['weight']:.2f} |")
    o += ["", "## One attribute at a time", "",
          f"Skills at shrinkage 300, rating priced by hole. Annotated events have at least "
          f"{COVERED:.0%} of their holes known; players with history have {PRIOR_HOLES}+ earlier "
          "annotated holes. *Rating slope* is what letting the attribute change a rating point's "
          "worth adds on annotated events, over par and length.", "",
          "| | attribute | every event | annotated events | …players with history | events (players) "
          "| rating slope | strokes per 100 points per SD |", "|---|---|---|---|---|---|---|---|"]
    for n in names:
        for d in DIVISIONS:
            r, s = sweep[n, True, None][300, d], slope[n][d]
            ev = r["events"]
            o.append(f"| {d} | {n} | {_g(r['all'])} | {_g(ev)} | {_g(r['players'])} | "
                     f"{ev['events'] if ev else 0} ({ev['players'] if ev else 0:,}) | "
                     f"{_g(s['events'])} | {s['worth']:+.2f} |")
    o += ["", "## Rare flags", "",
          "| | flag | holes with it | z-score of a 1 | share of the evidence on those holes | "
          "noise there / elsewhere | gain, annotated events | …clipped at 2.5 |",
          "|---|---|---|---|---|---|---|---|"]
    for n in FLAGS:
        for d in DIVISIONS:
            v = lever[n][d]
            o.append(f"| {d} | {n} | {v['rate']:.0%} | {v['z']:.2f} | {v['share']:.0%} | "
                     f"{v['var_on']:.2f} / {v['var_off']:.2f} | "
                     f"{_g(sweep[n, True, None][300, d]['events'])} | "
                     f"{_g(sweep[n, True, 2.5][300, d]['events'])} |")
    o += ["", "## Planted skills", "",
          "A made-up 0-3 attribute, known perfectly on every hole of the archive, with a real "
          f"skill added to the real scores, {REPS} times each; then the same, written down only "
          "for the courses `wooded` was read for. The gain is on annotated events; *noticed* is "
          "how often its 95% interval cleared zero; *measured* is the median skill SD the first "
          "table's method finds, a check on that method.", "",
          "| known for | planted SD, strokes a round | MPO gain | MPO noticed | MPO measured "
          "| FPO gain | FPO noticed | FPO measured |", "|---|---|---|---|---|---|---|---|"]
    for t in (False, True):
        for s in PLANTS:
            cells = []
            for d in DIVISIONS:
                rs = [plant[s, r, t][d] for r in range(REPS)]
                cells += [f"{np.mean([r['gain'] for r in rs]):+.4f}",
                          f"{sum(r['lo'] > 0 for r in rs)} of {REPS}",
                          f"{np.median([r['sd'] for r in rs]):+.2f}"]
            o.append(f"| {'tagged courses' if t else 'every hole'} | {s:.1f} | "
                     + " | ".join(cells) + " |")
    return "\n".join(o)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--report", type=Path, help="write the markdown here (default: print it)")
    args = ap.parse_args()
    text = report()
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
