"""Candidate score models: a set of features and a spread, fitted on earlier events.

Every candidate answers the same question for one event: for each player, the
expected strokes per round relative to the field (`mu`, negative is better) and
the spread of their event total per square-root round (`sd`), so a total over
R rounds is drawn from N(R * mu, R * sd^2). That is exactly the published
model's shape (dgpt/simulate.py), which makes any candidate here a drop-in
replacement for it later.

A candidate is linear in its features. Each feature is a column per player,
centred within the event (only differences from the field matter), and the
weights are fitted by weighted least squares on every earlier event at once:
the per-round relative score is regressed on the columns, weighted by rounds
played. The rating column's weight is -1/k, the published model's rating
points per stroke. The spread is either one number (sigma) or a straight line
in rating, fitted to the absolute residuals.

    published     the live constants (6.0 / 7.3 points per stroke, sigma 4.2),
                  fitted on all of 2026: a reference, not a fair contestant
    baseline      the same model, refitted walking forward: the bar to beat
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .. import scoremodel
from . import holes, lag
from .data import Event

# the constants that published 2026, the lab's fixed reference
# (scoremodel.MODEL_2026; what the forecast runs now is scoremodel.LIVE)
PUBLISHED_K = scoremodel.MODEL_2026.points_per_stroke
PUBLISHED_SIGMA = scoremodel.MODEL_2026.spread_level
RIDGE = 1.0        # a small pull to zero, so a feature with almost no variation fits as ~0

# PDGA's round ratings price a stroke by the course's scratch scoring average
# (SSA): about 21.1 - 0.22 * SSA rating points a stroke in both divisions,
# measured on the 2026 archive (corr -0.99). A harder course makes the same
# rating gap worth more strokes; these columns rescale the gap by that ratio.
PPS_A, PPS_B, PPS_REF = 21.1, 0.22, 7.0


def _centred(x: np.ndarray) -> np.ndarray:
    return x - x.mean()


def _ssa_from_layout(history: list[Event]) -> tuple[float, float, float]:
    """(a, b, c) with SSA ~ a + b * par per hole + c * feet per hole, from
    earlier events: an SSA a forecast could know before the event is played."""
    rows = [(e.par_per_hole, e.feet_per_hole, e.ssa) for e in history
            if e.ssa is not None and e.feet_per_hole]
    if len(rows) < 4:
        return (float(np.mean([r[2] for r in rows])) if rows else 62.0, 0.0, 0.0)
    X = np.array([[1.0, p, f] for p, f, _ in rows])
    y = np.array([s for *_, s in rows])
    return tuple(np.linalg.lstsq(X, y, rcond=None)[0])


# ------------------------------------------------------------------ features
#
# Each takes (event, state) and returns one column per player, before
# centring. `state` carries what a feature fitted on history (the SSA line).

def f_rating(e: Event, state: dict) -> np.ndarray:
    return e.rating


def _course_scale(ssa: float | None) -> float:
    pps = PPS_A - PPS_B * (ssa if ssa is not None else 64.0)
    return PPS_REF / max(pps, 3.0)


def f_rating_course(e: Event, state: dict) -> np.ndarray:
    a, b, c = state["ssa_line"]
    ssa = a + b * e.par_per_hole + c * e.feet_per_hole if e.feet_per_hole else None
    return e.rating * _course_scale(ssa)


def f_rating_course_oracle(e: Event, state: dict) -> np.ndarray:
    return e.rating * _course_scale(e.ssa)


def f_rating_sq(e: Event, state: dict) -> np.ndarray:
    """Curvature: lets the strokes a rating point is worth change along the
    scale (does the top of the field separate faster than the bottom?)."""
    return (e.rating - 1000.0) ** 2 / 100.0


def f_form(e: Event, state: dict) -> np.ndarray:
    return e.form


def f_age(e: Event, state: dict) -> np.ndarray:
    return np.where(np.isnan(e.age), 0.0, e.age - 30.0)


def f_age_unknown(e: Event, state: dict) -> np.ndarray:
    return np.isnan(e.age).astype(float)


def f_back_to_back(e: Event, state: dict) -> np.ndarray:
    return np.where(np.isnan(e.rest), 0.0, (e.rest <= 8).astype(float))


def f_layoff(e: Event, state: dict) -> np.ndarray:
    return np.where(np.isnan(e.rest), 0.0, (e.rest >= 28).astype(float))


def f_travel(e: Event, state: dict) -> np.ndarray:
    return e.travel


def _skill(name):
    """A player's record on one kind of hole times how much of it they meet here."""
    def f(e: Event, state: dict) -> np.ndarray:
        if name not in e.skill:
            return np.zeros(e.n)
        return e.skill[name] * e.exposure[name]
    f.__name__ = f"f_skill_{name}"
    return f


FEATURES = {
    "rating": f_rating, "rating_course": f_rating_course,
    "rating_course_oracle": f_rating_course_oracle, "rating_sq": f_rating_sq, "form": f_form,
    "age": f_age, "age_unknown": f_age_unknown,
    "back_to_back": f_back_to_back, "layoff": f_layoff, "travel": f_travel,
    "skill_overall": _skill("overall"), "skill_par4": _skill("par4"), "skill_length": _skill("length"),
}


def _record(name):
    """A tour premium or rating lag value (lab/lag.py)."""
    def f(e: Event, state: dict) -> np.ndarray:
        return e.record.get(name, np.zeros(e.n))
    f.__name__ = f"f_{name}"
    return f


def feature(name: str):
    """A feature by name; `skill_<attribute>` works for any hole attribute,
    and every lab/lag.py name (premium, lag_<a>_<b>, trend_<d>) is one too."""
    if name in FEATURES:
        return FEATURES[name]
    if name.startswith("skill_"):
        return _skill(name[len("skill_"):])
    if name in lag.NAMES:
        return _record(name)
    raise KeyError(name)
RATING_COLUMNS = ("rating", "rating_course", "rating_course_oracle")


# ------------------------------------------------------------------ model

@dataclass
class Prediction:
    mu: np.ndarray      # (n,) expected strokes per round relative to the field
    sd: np.ndarray      # (n,) spread of the event total per sqrt(round)
    skew: float = 0.0   # how far bad totals run past good ones (scoremodel.leaning); 0 is a normal


@dataclass
class Candidate:
    name: str
    label: str
    features: tuple[str, ...]
    spread: str = "flat"                    # "flat" or "rating"
    fixed: bool = False                     # the published constants: never fitted
    beta: np.ndarray | None = field(default=None, repr=False)
    sigma: float = PUBLISHED_SIGMA
    sd_line: tuple[float, float, float] = (0.0, 0.0, 1000.0)   # a, b, centre
    state: dict = field(default_factory=dict, repr=False)

    def columns(self, e: Event) -> np.ndarray:
        if not self.features:
            return np.zeros((e.n, 0))
        return np.column_stack([_centred(feature(f)(e, self.state)) for f in self.features])

    def fit(self, history: list[Event]) -> None:
        self.state["ssa_line"] = _ssa_from_layout(history)
        if self.fixed:
            div = history[0].division if history else "MPO"
            self.beta = np.array([-1.0 / PUBLISHED_K[div]])
            self.sigma = PUBLISHED_SIGMA
            return
        X = np.vstack([self.columns(e) for e in history])
        y = np.concatenate([_centred(e.score / e.rounds) for e in history])
        w = np.concatenate([np.full(e.n, float(e.rounds)) for e in history])
        XtW = X.T * w
        self.beta = np.linalg.solve(XtW @ X + RIDGE * np.eye(X.shape[1]), XtW @ y)
        resid = (y - X @ self.beta) * np.sqrt(w)          # per sqrt(round)
        self.sigma = float(np.sqrt(np.mean(resid ** 2)))
        if self.spread == "rating":
            r = np.concatenate([e.rating for e in history])
            centre = float(r.mean())
            # E|e| = sqrt(2/pi) * sd(rating), with sd linear in rating
            A = np.column_stack([np.ones_like(r), r - centre])
            a, b = np.linalg.lstsq(A, np.abs(resid) * np.sqrt(np.pi / 2), rcond=None)[0]
            self.sd_line = (float(a), float(b), centre)

    def predict(self, e: Event) -> Prediction:
        mu = self.columns(e) @ self.beta
        if self.spread == "rating":
            a, b, c = self.sd_line
            sd = np.clip(a + b * (e.rating - c), 0.5 * self.sigma, 2.0 * self.sigma)
        else:
            sd = np.full(e.n, self.sigma)
        return Prediction(mu=mu, sd=sd)

    def describe(self) -> str:
        """The fitted weights, in strokes a round, for the report."""
        parts = []
        for f, b in zip(self.features, self.beta):
            if f in RATING_COLUMNS:
                parts.append(f"{-1 / b:.2f} rating points a stroke" if b else "rating: 0")
            elif f == "form":
                parts.append(f"form {b * 10:+.2f} strokes per 10 points")
            elif f == "age":
                parts.append(f"age {b * 10:+.2f} strokes per 10 years")
            elif f == "rating_sq":
                parts.append(f"curvature {b * 100:+.3f} strokes per (100 rating points)^2")
            elif f.startswith("skill_"):
                parts.append(f"{f[6:]} skill x{b:.2f}")
            elif f == "premium" or f.startswith("lag_"):
                parts.append(f"{f.replace('_', ' ', 1).replace('_', '-')} x{b:.2f}")
            elif f.startswith("trend_"):
                parts.append(f"rating's {f[6:]}-day move {b * 100:+.2f} strokes per 100 points")
            else:
                parts.append(f"{f.replace('_', ' ')} {b:+.2f} strokes")
        spread = (f"sigma {self.sigma:.2f}" if self.spread == "flat" else
                  f"sigma {self.sd_line[0]:.2f} {self.sd_line[1] * 100:+.2f} per 100 rating points")
        return "; ".join(parts + [spread])


@dataclass
class HoleSlope(Candidate):
    """The rating gap's worth per hole, as a line in the hole's attributes.

    Fitted on hole scores: on each hole, a player's strokes relative to the
    players who played it are regressed on their rating relative to them,
    times the hole's attributes (an intercept, then each attribute). The
    fitted line says how many strokes a rating point is worth on a par 3 vs a
    par 5, a long hole vs a short one, and on whatever else the attribute
    table describes. A player's mu is the rating gap times the sum of that
    over the holes they play here.

    The hole fit is trusted for the shape (par 5 vs par 3, long vs short) and
    not for the level: hole by hole, noise flattens the slope, so the summed
    line under-states how far an event spreads the field. The level is fitted
    at the event level, as one weight on the summed line, alongside
    `features` (no rating column).
    """
    attrs: tuple[str, ...] = ()
    auto: bool = True          # also take every attribute in the table; False: only `attrs`
    theta: np.ndarray | None = field(default=None, repr=False)
    level: float = 1.0

    def _attrs(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(self.attrs + (holes.known_attributes() if self.auto else ())))

    def _hole_mu(self, e: Event) -> np.ndarray:
        d = holes.hole_columns(e, self._attrs(), self.state["scale"]) @ self.theta
        per_round = np.bincount(e.h_i, d, minlength=e.n) / e.rounds
        return _centred(-(e.rating - e.rating.mean()) * per_round)

    def fit(self, history: list[Event]) -> None:
        self.state["ssa_line"] = _ssa_from_layout(history)
        self.state["scale"] = holes.scales(history, self._attrs())
        A, y = [], []
        for b in history:
            yy, x = holes.relative(b)
            A.append(-x[:, None] * holes.hole_columns(b, self._attrs(), self.state["scale"]))
            y.append(yy)
        A, y = np.vstack(A), np.concatenate(y)
        self.theta = np.linalg.solve(A.T @ A + 1e-3 * np.eye(A.shape[1]), A.T @ y)
        ys = np.concatenate([_centred(b.score / b.rounds) for b in history])
        w = np.concatenate([np.full(b.n, float(b.rounds)) for b in history])
        hole = np.concatenate([self._hole_mu(b) for b in history])
        X = np.column_stack([hole] + ([np.vstack([self.columns(b) for b in history])]
                                      if self.features else []))
        XtW = X.T * w
        coef = np.linalg.solve(XtW @ X + RIDGE * np.eye(X.shape[1]), XtW @ ys)
        self.level, self.beta = float(coef[0]), coef[1:]
        resid = (ys - X @ coef) * np.sqrt(w)
        self.sigma = float(np.sqrt(np.mean(resid ** 2)))
        if self.spread == "rating":
            r = np.concatenate([b.rating for b in history])
            centre = float(r.mean())
            Ar = np.column_stack([np.ones_like(r), r - centre])
            a, bb = np.linalg.lstsq(Ar, np.abs(resid) * np.sqrt(np.pi / 2), rcond=None)[0]
            self.sd_line = (float(a), float(bb), centre)

    def predict(self, e: Event) -> Prediction:
        mu = self.level * self._hole_mu(e) + (self.columns(e) @ self.beta if self.features else 0.0)
        if self.spread == "rating":
            a, b, c = self.sd_line
            sd = np.clip(a + b * (e.rating - c), 0.5 * self.sigma, 2.0 * self.sigma)
        else:
            sd = np.full(e.n, self.sigma)
        return Prediction(mu=mu, sd=sd)

    def describe(self) -> str:
        names = ("every hole",) + self._attrs()
        line = ", ".join(f"{n} {t * self.level * 100 * 18:+.2f}" for n, t in zip(names, self.theta))
        rest = super().describe() if self.features else (
            f"sigma {self.sigma:.2f}" if self.spread == "flat" else
            f"sigma {self.sd_line[0]:.2f} {self.sd_line[1] * 100:+.2f} per 100 rating points")
        return (f"strokes per 100 rating points over 18 holes: {line}"
                + (f"; then {rest}" if rest else ""))


@dataclass
class Shipped(Candidate):
    """A score model the forecast can run (dgpt/scoremodel.py), graded exactly
    as it would run: nothing fitted, its own three answers."""
    model: scoremodel.ScoreModel | None = None

    def fit(self, history: list[Event]) -> None:
        pass

    def predict(self, e: Event) -> Prediction:
        rating = self.model.ratings(e.division, e.pdga, e.rating, components={
            **{name: e.record.get(name, np.zeros(e.n)) for name in lag.RECORD_FEATURES}, **e.signals})
        mu = self.model.expected(e.division, rating, rating.mean(), 1)
        return Prediction(mu=mu, sd=np.broadcast_to(self.model.spread(e.division, rating, 1), (e.n,)),
                          skew=self.model.lean(e.division))

    def describe(self) -> str:
        return self.model.signature()


def candidates() -> list[Candidate]:
    """Every candidate the lab runs, the reference and the bar first."""
    return [
        Candidate("published", "2026's published constants (reference)", ("rating",), fixed=True),
        # everything in scoremodel.MODELS: what the forecast runs, and anything
        # waiting to replace it ("2026" is the reference above)
        *(Shipped(f"model_{name}", "The live forecast's model" if model is scoremodel.LIVE else f"Score model: {name}",
                  (), fixed=True, model=model)
          for name, model in scoremodel.MODELS.items() if name != "2026"),
        Candidate("baseline", "Baseline: rating, refitted", ("rating",)),
        Candidate("hetero", "+ spread by rating", ("rating",), spread="rating"),
        Candidate("form", "+ recent form", ("rating", "form")),
        Candidate("course", "Rating gap scaled by course (SSA from the layout)", ("rating_course",)),
        Candidate("course_oracle", "Rating gap scaled by course (actual SSA, not knowable in advance)",
                  ("rating_course_oracle",)),
        Candidate("age", "+ age", ("rating", "age", "age_unknown")),
        Candidate("listed", "+ on the age list at all (no age)", ("rating", "age_unknown")),
        Candidate("curve", "+ curvature in rating", ("rating", "rating_sq")),
        Candidate("rest", "+ rest and travel", ("rating", "back_to_back", "layoff", "travel")),
        Candidate("combined", "Course + form + spread by rating",
                  ("rating_course", "form"), spread="rating"),
        # hole level: what each hole asks, and what each player brings to it.
        # Every attribute in data/hole_attributes.csv joins these automatically.
        HoleSlope("hole_slope", "Holes: rating gap's worth by par and length", (),
                  attrs=("par4", "par5", "length")),
        Candidate("hole_overall", "+ each player's record against their rating, every hole",
                  ("rating", "skill_overall")),
        # the record taken apart (lab/lag.py): what persists, and what is the
        # rating catching up, at several cutoffs
        Candidate("premium", "+ tour premium: strokes beyond a caught-up rating",
                  ("rating", "premium")),
        Candidate("lag_windows", "+ rating lag: strokes beyond the rating then, by age of event",
                  ("rating",) + tuple(lag.window_name(a, b) for a, b in lag.WINDOWS)),
        Candidate("lag_trend", "+ rating lag: the rating's move over 90 / 180 / 365 days",
                  ("rating",) + tuple(f"trend_{d}" for d in lag.TRENDS)),
        Candidate("premium_lag", "+ premium and lag, apart",
                  ("rating", "premium", "lag_0_60", "lag_60_180")),
        # the lag as dgpt/record.py wires it into the forecast, without the premium beside it there
        Candidate("lag_recent", "+ rating lag, last 180 days (the forecast switch's shape)",
                  ("rating",) + lag.SWITCH_FEATURES),
        Candidate("lag_recent_spread", "Rating lag + spread by rating",
                  ("rating",) + lag.SWITCH_FEATURES, spread="rating"),
        Candidate("hole_type", "+ each player's record on par 4s and on long holes (contrasts)",
                  ("rating", "skill_par4", "skill_length")),
        Candidate("hole_skill", "+ both records", ("rating", "skill_overall", "skill_par4", "skill_length")),
        HoleSlope("hole_all", "Holes: slope + both records + form + spread by rating",
                  ("skill_overall", "skill_par4", "skill_length", "form"), spread="rating",
                  attrs=("par4", "par5", "length")),
    ]
