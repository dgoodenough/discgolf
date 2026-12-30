"""Players who will hardly ever be there, without paying for them every time.

The pool (dgpt/pool.py) puts a thousand players in the table who each enter one
event in two hundred. Drawing a score for all of them at every event would make
the forecast three times as slow, so they sit at the end of the table (`n0` is
where they start) and only the ones who turn up are drawn. Without any, every
function here does exactly what the full-width code did, draw for draw.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import scoremodel


@dataclass
class Guests:
    """How often each player at the end of the table plays. A few of them join
    the tour; for the rest, the share of events they enter is Beta(a, b), drawn
    once a season."""
    a: np.ndarray                       # (k,)
    b: np.ndarray
    joins: np.ndarray                   # (k,) P(they play the tour all season)
    odds: dict[int, np.ndarray]         # event -> (k,) times that share, how likely they are at this one
    odds_joined: dict[int, np.ndarray]  # ... and P(plays) for someone on tour

    @property
    def k(self) -> int:
        return self.a.size

    def draw(self, rng: np.random.Generator, c: int) -> dict[int, np.ndarray]:
        """{event: (c, k) bool, plays}."""
        share = rng.beta(self.a, self.b, (c, self.k))
        joined = rng.random((c, self.k)) < self.joins
        r, j = np.nonzero((share > 1e-4) | joined)      # the rest won't be seen anywhere
        share, joined = share[r, j], joined[r, j]
        out = {}
        for key, odds in self.odds.items():
            came = rng.random(r.size) < np.where(joined, self.odds_joined[key][j], share * odds[j])
            plays = np.zeros((c, self.k), dtype=bool)
            plays[r[came], j[came]] = True
            out[key] = plays
        return out


def widen(head: np.ndarray, tail: np.ndarray | None, k: int) -> np.ndarray:
    """(c, n0) for the table proper and (c, k) for the guests, side by side."""
    if not k:
        return head
    return np.concatenate([head, np.zeros((len(head), k), dtype=head.dtype) if tail is None else tail], axis=1)


def scores(model: "scoremodel.ScoreModel", rng: np.random.Generator, division: str, rtg: np.ndarray,
           plays: np.ndarray, field_avg: np.ndarray, rounds: int, levels, n0: int, cls: str | None = None) -> np.ndarray:
    """(c, n) totals of an event of class `cls`, inf for whoever isn't playing."""
    lean = model.lean(division, cls)
    c, n = plays.shape
    sd = np.broadcast_to(model.spread(division, rtg, rounds), rtg.shape)

    def part(ix):
        return None if levels is None else scoremodel.Levels(levels.sd[ix], levels.draw[:, ix])
    head = slice(0, n0)
    if n0 == n:
        head, own = slice(None), levels
    else:
        own = part(head)
    out = scoremodel.scores(rng, (c, n0), model.expected(division, rtg[None, head], field_avg[:, None], rounds),
                            sd[head], own, rounds, lean)
    if n0 < n:
        full = np.full((c, n), np.inf)
        full[:, :n0] = out
        r, j = np.nonzero(plays[:, n0:])
        j = j + n0
        own = None if levels is None else scoremodel.Levels(levels.sd[j], levels.draw[r, j])
        full[r, j] = scoremodel.scores(rng, (r.size,), model.expected(division, rtg[j], field_avg[r], rounds), sd[j], own, rounds, lean)
        out = full
    out[~plays] = np.inf
    return out


def places(scores: np.ndarray, plays: np.ndarray, rows_ix: np.ndarray, n0: int) -> np.ndarray:
    """(c, n) finishing place; meaningless, and past the field, for non-players."""
    c, n = scores.shape
    if n0 == n:
        order = np.argsort(scores, axis=1)
        place = np.empty_like(order)
        place[rows_ix, order] = np.arange(1, n + 1)[None, :]
        return place
    r, j = np.nonzero(plays[:, n0:])
    nth = np.arange(r.size) - np.searchsorted(r, r)          # 0, 1, 2 ... within each row
    width = n0 + (int(nth.max()) + 1 if r.size else 0)
    tight = np.full((c, width), np.inf)
    tight[:, :n0] = scores[:, :n0]
    tight[r, n0 + nth] = scores[r, n0 + j]
    order = np.argsort(tight, axis=1)
    spot = np.empty_like(order)
    spot[rows_ix, order] = np.arange(1, width + 1)[None, :]
    place = np.full((c, n), n + 1, dtype=order.dtype)
    place[:, :n0] = spot[:, :n0]
    place[r, n0 + j] = spot[r, n0 + nth]
    return place


def best(stack: np.ndarray, keep: int, n0: int) -> np.ndarray:
    """(c, n) the sum of each player's best `keep` of the results along axis 2."""
    head = (-np.sort(-stack[:, :n0], axis=2))[:, :, :keep].sum(axis=2)
    if n0 == stack.shape[1]:
        return head
    tail = stack[:, n0:]
    total = tail.sum(axis=2)
    r, j = np.nonzero((tail > 0).sum(axis=2) > keep)
    if r.size:
        total[r, j] = (-np.sort(-tail[r, j], axis=1))[:, :keep].sum(axis=1)
    return np.concatenate([head, total], axis=1)
