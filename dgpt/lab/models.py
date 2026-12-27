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

from .data import Event

PUBLISHED_K = {"MPO": 6.0, "FPO": 7.3}
PUBLISHED_SIGMA = 4.2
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


FEATURES = {
    "rating": f_rating, "rating_course": f_rating_course,
    "rating_course_oracle": f_rating_course_oracle, "rating_sq": f_rating_sq, "form": f_form,
    "age": f_age, "age_unknown": f_age_unknown,
    "back_to_back": f_back_to_back, "layoff": f_layoff, "travel": f_travel,
}
RATING_COLUMNS = ("rating", "rating_course", "rating_course_oracle")


# ------------------------------------------------------------------ model

@dataclass
class Prediction:
    mu: np.ndarray      # (n,) expected strokes per round relative to the field
    sd: np.ndarray      # (n,) spread of the event total per sqrt(round)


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
        return np.column_stack([_centred(FEATURES[f](e, self.state)) for f in self.features])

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
            else:
                parts.append(f"{f.replace('_', ' ')} {b:+.2f} strokes")
        spread = (f"sigma {self.sigma:.2f}" if self.spread == "flat" else
                  f"sigma {self.sd_line[0]:.2f} {self.sd_line[1] * 100:+.2f} per 100 rating points")
        return "; ".join(parts + [spread])


def candidates() -> list[Candidate]:
    """Every candidate the lab runs, the reference and the bar first."""
    return [
        Candidate("published", "Published constants (reference)", ("rating",), fixed=True),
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
    ]
