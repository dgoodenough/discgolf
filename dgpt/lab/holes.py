"""Holes: what the archive knows about each hole, and room for what it doesn't.

Every archived card has a score on every hole, and every layout its par and
length per hole. Anything else about a hole (elevation change, the direction
it plays, how wooded it is, OB, water) is in no feed, so it comes from a
hand-kept table, data/hole_attributes.csv, one fact per row:

    course_id,layout_id,hole,attribute,value,source
    303395,,7,elevation_ft,-40,course map
    303395,768352,7,wooded,2,walked it (0 open .. 3 tunnel)

A new attribute is a new word in the `attribute` column, never a schema or
code change. `layout_id` may be blank: the fact then holds for that hole of
the course on every layout, as trees do; a row with a layout overrides it for
that layout, as a moved tee or basket would. `hole` is the hole's number on
the layout (its ordinal). Values are numbers.

A hole-level candidate names the attributes it uses. `par4`, `par5` and
`length` are built in, from the archive; any other name is read from the
table and standardised (0 is the average hole, and a hole with no value is
treated as average). Naming an attribute nobody has filled in yet is not an
error: it is a column of zeros, so it fits to zero and changes nothing.

Two things are built from holes for the candidates in models.py:

    discrimination   how many strokes a rating point is worth on a hole, as a
                     line in the hole's attributes, fitted on hole scores
    skills           each player's own record on a kind of hole (long vs
                     short, or any attribute), from earlier events, shrunk
"""
from __future__ import annotations

import csv
from collections import defaultdict
from contextlib import contextmanager
from functools import lru_cache

import numpy as np

from .. import config

ATTRIBUTES_CSV = config.DATA_DIR / "hole_attributes.csv"
ATTRIBUTE_FIELDS = ["course_id", "layout_id", "hole", "attribute", "value", "source"]
BUILT_IN = ("par4", "par5", "length", "overall")
# Holes of evidence a player's skill needs to count half. The shipped forecast
# reads this too (lab/lag.py SHRINK -> dgpt/record.py), so it is not a knob for
# hole-type experiments: pass add_skills(shrink=...) instead.
SKILL_SHRINK = 60.0
# Strokes a rating point is worth on one hole, for skill residuals: the
# published model's (1 / (points per stroke * 18)).
HOLE_SLOPE = {"MPO": 1 / (6.0 * 18), "FPO": 1 / (7.3 * 18)}


@lru_cache(maxsize=None)
def _table(path: str) -> dict[tuple, float]:
    """{(course_id, layout_id or None, hole, attribute): value} from the CSV."""
    out: dict[tuple, float] = {}
    try:
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                try:
                    key = (int(r["course_id"]), int(r["layout_id"]) if r["layout_id"] else None,
                           int(r["hole"]), r["attribute"].strip())
                    out[key] = float(r["value"])
                except (KeyError, ValueError):
                    continue
    except FileNotFoundError:
        pass
    return out


@contextmanager
def table(path):
    """Read attributes from another file for a while: a staged table that is
    not (yet) in data/hole_attributes.csv, where every candidate would see it."""
    global ATTRIBUTES_CSV
    before, ATTRIBUTES_CSV = ATTRIBUTES_CSV, path
    try:
        yield
    finally:
        ATTRIBUTES_CSV = before


def known_attributes() -> tuple[str, ...]:
    """Every attribute data/hole_attributes.csv has at least one value for."""
    return tuple(sorted({k[3] for k in _table(str(ATTRIBUTES_CSV))}))


def hole_ids(e) -> tuple[np.ndarray, np.ndarray]:
    """The event's distinct (course, layout, hole) rows, and each hole row's
    index into them. Kept on the event: it is asked for at every fit."""
    if e.ids is None:
        ids, back = np.unique(np.column_stack([e.h_course, e.h_layout, e.h_no]), axis=0,
                              return_inverse=True)
        e.ids = ids, back.ravel()
    return e.ids


def attribute(e, name: str) -> np.ndarray:
    """(m,) raw value of `name` on each of the event's hole rows; NaN where unknown."""
    if name == "overall":
        return np.ones(len(e.h_no))
    if name == "par4":
        return (e.h_par == 4).astype(float)
    if name == "par5":
        return (e.h_par >= 5).astype(float)
    if name == "length":
        return e.h_len.astype(float)
    facts = _table(str(ATTRIBUTES_CSV))
    # each distinct hole is looked up once, then spread over the cards
    ids, back = hole_ids(e)
    vals = np.full(len(ids), np.nan)
    for j, (c, lay, h) in enumerate(ids):
        v = facts.get((int(c), int(lay), int(h), name))
        # PDGA gives course -1 (and the loader 0) to layouts with no course: not one place
        if v is None and c > 0:
            v = facts.get((int(c), None, int(h), name))
        if v is not None:
            vals[j] = v
    return vals[back]


def coverage(e, name: str) -> float:
    """The share of the event's hole rows that have a value for an attribute."""
    return float(np.mean(~np.isnan(attribute(e, name)))) if len(e.h_no) else 0.0


def standardised(e, name: str, scale: dict) -> np.ndarray:
    """An attribute on a common scale, 0 where unknown. Length is feet past
    the typical hole of that par, per 100 ft; other attributes are z-scores
    with the mean and spread in `scale` (from the history the model was fit on)."""
    raw = attribute(e, name)
    if name in ("par4", "par5", "overall"):
        return raw
    if name == "length":
        typical = scale.get("length_by_par", {})
        base = np.array([typical.get(int(p), np.nan) for p in e.h_par])
        z = (raw - base) / 100.0
    else:
        mean, sd = scale.get(name, (np.nan, np.nan))
        z = (raw - mean) / sd if sd and sd > 0 else np.zeros_like(raw)
    return np.where(np.isnan(z), 0.0, z)


def scales(history, names) -> dict:
    """The typical length per par and each attribute's mean and spread, from history."""
    out: dict = {}
    par = np.concatenate([e.h_par for e in history]) if history else np.array([])
    feet = np.concatenate([e.h_len for e in history]) if history else np.array([])
    par, feet = par[~np.isnan(feet)], feet[~np.isnan(feet)]
    out["length_by_par"] = {int(p): float(np.median(feet[par == p])) for p in np.unique(par)}
    for name in names:
        if name in BUILT_IN:
            continue
        vals = np.concatenate([attribute(e, name) for e in history]) if history else np.array([])
        vals = vals[~np.isnan(vals)]
        out[name] = (float(vals.mean()), float(vals.std())) if len(vals) > 1 else (0.0, 0.0)
    return out


class _Means:
    """Each attribute's mean on its common scale over the events added so far:
    np.mean(standardised(...)) over all of them, from running sums. Going back
    over every earlier hole for each new event was most of the live refresh's
    time in here once it read five seasons."""

    def __init__(self, names):
        self.rows = 0
        self.names = names
        self.raw = {n: [0.0, 0] for n in names}                      # sum and count where known
        self.feet = defaultdict(lambda: [0.0, 0])                    # the same for length, by par

    def add(self, e) -> None:
        self.rows += len(e.h_no)
        for n in self.names:
            v = attribute(e, n)
            known = ~np.isnan(v)
            if n == "length":
                for p in np.unique(e.h_par[known]):
                    at = known & (e.h_par == p)
                    self.feet[int(p)][0] += float(v[at].sum())
                    self.feet[int(p)][1] += int(at.sum())
            else:
                self.raw[n][0] += float(v[known].sum())
                self.raw[n][1] += int(known.sum())

    def on(self, scale: dict) -> dict[str, float]:
        out = {}
        for n in self.names:
            total, count = self.raw[n]
            if n == "length":
                typical = scale["length_by_par"]
                total = sum(s - c * typical[p] for p, (s, c) in self.feet.items()) / 100.0
            elif n not in BUILT_IN:
                mean, sd = scale[n]
                total = (total - count * mean) / sd if sd > 0 else 0.0
            out[n] = total / self.rows if self.rows else float("nan")
        return out


def hole_columns(e, names, scale) -> np.ndarray:
    """(m, 1 + len(names)): an intercept, then each named attribute, per hole row."""
    cols = [np.ones(len(e.h_no))] + [standardised(e, n, scale) for n in names]
    return np.column_stack(cols)


def relative(e) -> tuple[np.ndarray, np.ndarray]:
    """(score, rating) on each hole row, each relative to the players who played
    that same hole of that same round: what the hole asked of the field."""
    key = e.h_seq * 10_000_000 + (e.h_layout % 100_000) * 100 + e.h_no
    _, grp = np.unique(key, return_inverse=True)
    rating = e.rating[e.h_i]
    n = np.bincount(grp)
    s_mean = np.bincount(grp, e.h_score) / n
    r_mean = np.bincount(grp, rating) / n
    return e.h_score - s_mean[grp], rating - r_mean[grp]


# ------------------------------------------------------------------ skills

def _contrast(a: np.ndarray, name: str, scale: dict) -> np.ndarray:
    """An attribute centred on its mean over earlier holes; `overall` is left whole."""
    if name == "overall":
        return a
    return a - scale.get("means", {}).get(name, 0.0)


def _rating_columns(e, name: str, scale: dict) -> np.ndarray:
    """What a rating point's worth may vary with, when a skill is measured by
    `rating_lines`: par, length and the skill's own attribute."""
    names = ["par4", "par5", "length"] + ([name] if name not in BUILT_IN else [])
    return hole_columns(e, names, scale)


def add_skills(events, names=None, shrink: float = SKILL_SHRINK, clip: float | None = None,
               rating_lines: bool = False) -> None:
    """Each player's record on each named kind of hole, from earlier events.

    For a hole row, the residual is the score relative to the hole's field
    less what the rating gap predicts (HOLE_SLOPE). `overall` is a player's
    mean residual on every hole: how far they beat their rating anywhere.
    Every other skill is a contrast: the attribute is centred on its mean over
    earlier holes, so a player who beats their rating everywhere does not look
    skilled on par 4s for it. Each is shrunk toward zero by SKILL_SHRINK holes
    of evidence (negative is good: fewer strokes where the attribute is high). On event e, e.skill[name] is that skill from events
    that ended before e started, and e.exposure[name] how much of the
    attribute the player meets this event, per round; their product, in
    strokes a round, is the candidate's feature.

    The rest are for the audit (lab/holeaudit.py); the defaults are the
    published behaviour. `clip` bounds a standardised table attribute, so a
    rare flag's z-score cannot dominate. `rating_lines` prices the rating gap by the
    kind of hole (a line fitted on the same earlier events) instead of flat:
    a par 4 is worth more per rating point than a par 3, so against a flat
    slope every high-rated player looks like a par-4 specialist. `overall`
    stays on the flat slope. e.evidence[name] keeps the sums behind each skill:
    (strokes x attribute, attribute squared, holes with a known value).
    """
    names = tuple(names) if names is not None else ("overall", "par4", "length") + known_attributes()

    def contrast(e, n, scale):
        a = standardised(e, n, scale)
        if clip is not None and n not in BUILT_IN:
            a = np.clip(a, -clip, clip)
        return _contrast(a, n, scale)

    by_div = defaultdict(list)
    for e in events:
        by_div[e.division].append(e)
    for div, evs in by_div.items():
        order = sorted(evs, key=lambda e: e.end)
        hist_scale = {}
        sums = {n: (defaultdict(float), defaultdict(float), defaultdict(float)) for n in names}
        normal = {n: [0.0, 0.0] for n in names}
        added, means = 0, _Means(names)
        for e in sorted(evs, key=lambda e: e.start):
            while added < len(order) and order[added].end < e.start:
                b = order[added]
                added += 1
                hist_scale = scales(order[:added], names)
                means.add(b)
                hist_scale["means"] = means.on(hist_scale)
                y, x = relative(b)
                resid = y + x * HOLE_SLOPE[div]
                for n in names:
                    a = contrast(b, n, hist_scale)
                    res = resid
                    if rating_lines and n != "overall":
                        A = -x[:, None] * _rating_columns(b, n, hist_scale)
                        normal[n][0] = normal[n][0] + A.T @ A
                        normal[n][1] = normal[n][1] + A.T @ y
                        lhs = normal[n][0]
                        res = y - A @ np.linalg.solve(lhs + 1e-3 * np.eye(len(lhs)), normal[n][1])
                    known = ~np.isnan(attribute(b, n))
                    for total, row in zip(sums[n], (res * a, a * a, known.astype(float))):
                        for p, v in zip(b.pdga, np.bincount(b.h_i, row, minlength=b.n)):
                            total[int(p)] += v
            e.skill, e.exposure, e.evidence = {}, {}, {}
            for n in names:
                num, den, known = (np.array([s.get(int(p), 0.0) for p in e.pdga]) for s in sums[n])
                e.evidence[n] = (num, den, known)
                e.skill[n] = num / (den + shrink)
                a = contrast(e, n, hist_scale)
                e.exposure[n] = np.bincount(e.h_i, a, minlength=e.n) / e.rounds
