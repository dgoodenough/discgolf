"""The postseason ladder, shared by the live forecast and the projection.

One engine for "playoff gates, then the Cup field", which used to exist
twice (simulate._simulate for 2026's GMC -> MVP Open, project._one_chunk for
2027's Ivy Hill -> Kansas City) and was hardwired to two named events in both
(notes/SEASON_ROLLOVER.md §2.6, audit #73). The spec's playoffs are a list;
each one is:

    a standings gate      ranked on the season as it stands after every
                          event before it (2027's rule, and what 2026's live
                          model already did)
    a fill                the size the field grows to if the gate's
                          primary window does not fill (2026 GMC / 2027
                          Ivy Hill)
    a performance path    the top finishers at an earlier playoff who are
                          not in by any other route (2026 MVP / 2027 KC)
    a signup list         live only: a published list is unioned with the
                          gate while it is still growing, and replaces it
                          once final (fields.signed_up)
    a banked result       live only: once a playoff is played it is no
                          longer drawn, and anything that reads its result
                          (the next playoff's performance path, the Cup's)
                          reads the real one

The projection uses the same engine with no lists and no banked results, so
its numbers come out draw for draw what its own loop produced (held by
tests/test_golden_2026.py).

The engine never draws random numbers itself: every draw goes through the
caller's `draw` callback, in the same order the old loops made them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np


def rank_of(totals: np.ndarray, rows_ix: np.ndarray, n: int) -> np.ndarray:
    """Standings rank (1 = most points) for each sim row."""
    order = np.argsort(-totals, axis=1)
    r = np.empty_like(order)
    r[rows_ix, order] = np.arange(1, n + 1)[None, :]
    return r


def rank_sum(ranks: np.ndarray, totals: np.ndarray) -> np.ndarray:
    """Each player's rank summed over the sims, for the average. Everyone who
    scored nothing is one place behind the last who did: `rank_of` spreads them
    over the rest of the table, hundreds of whom may never turn up (dgpt/pool.py),
    and a favorite's few lost seasons would drag their average down with it."""
    return np.minimum(ranks, (totals > 0).sum(axis=1, keepdims=True) + 1).sum(axis=0)


def top_k_by_place(place: np.ndarray, eligible: np.ndarray, k: int, n: int) -> np.ndarray:
    """Mask of the k best finishers among `eligible` — the performance paths.

    Ineligible players are padded to n + 1 so they can never take a slot. When
    fewer than k players are eligible, the k-th smallest value *is* that
    padding, so every eligible player qualifies — which is the intended rule.

    k is clamped to n because np.partition indexes into the array's own width,
    not the eligible count (a division smaller than the qualification constant
    used to raise IndexError from inside numpy).
    """
    padded = np.where(eligible, place, n + 1)
    kth = np.partition(padded, min(k, n) - 1, axis=1)[:, min(k, n) - 1]
    return (padded <= kth[:, None]) & eligible


def playoff_field(reg: np.ndarray | None, final: bool, gate: np.ndarray) -> np.ndarray:
    """Who is in a playoff field: the signup list, the standings gate, or both.

    - no list published        -> the gate alone
    - a list, still growing    -> the union; the windows that would reach an
                                  unsigned contender have not opened yet, so
                                  their absence from it means nothing
    - a final list             -> the list alone; unioning a settled field
                                  with everyone the gate would admit invents
                                  entrants, and playoff points count
    """
    if reg is None:
        return gate
    if final:
        return np.tile(reg, (gate.shape[0], 1))
    return gate | reg[None, :]


@dataclass
class Playoff:
    """One playoff, resolved for a run: its rules and where it stands."""
    role: str
    ei: int | None                  # index into the drawn events; None = not drawn (banked)
    cut: int
    fill: int | None = None         # field grows to this rank if set
    perf_from: int | None = None    # index (in the ladder) of the playoff feeding the perf path
    perf_spots: int = 0
    reg: np.ndarray | None = None   # (n,) published signup list
    final: bool = False             # the list is the field
    banked_place: np.ndarray | None = None   # (n,) order among roster finishers, once banked

    @property
    def gate_size(self) -> int:
        return self.fill if self.fill is not None else self.cut


@dataclass
class Ladder:
    """What one chunk's ladder produced."""
    extra: list[np.ndarray] = field(default_factory=list)       # playoff points, in order
    place: dict[int, np.ndarray] = field(default_factory=dict)  # k -> (c, n) place (drawn or banked)
    plays: dict[int, np.ndarray] = field(default_factory=dict)  # k -> (c, n) in the field
    wins: np.ndarray | None = None                              # (c, n) won a playoff


@dataclass
class Hits:
    """Per-playoff accumulators (counts over sims), for the live forecast."""
    cut: list[np.ndarray]
    field: list[np.ndarray]

    @classmethod
    def zeros(cls, k: int, n: int) -> "Hits":
        return cls([np.zeros(n) for _ in range(k)], [np.zeros(n) for _ in range(k)])


def run_ladder(playoffs: list[Playoff], base_total: np.ndarray,
               draw: Callable[[int, np.ndarray], tuple[np.ndarray, np.ndarray, np.ndarray]],
               rows_ix: np.ndarray, n: int, *, hits: Hits | None = None,
               observer=None) -> Ladder:
    """Play the playoffs in order on top of `base_total` (the season so far).

    `draw(ei, plays)` -> (points, place, plays_used). `observer` (the what-if
    kit's adapter) is told each gate and each performance path:
    observer.gate(k, standings, size) / observer.perf(k, place, elig, chosen).
    """
    c = base_total.shape[0]
    out = Ladder(wins=np.zeros((c, n), dtype=bool))
    for k, po in enumerate(playoffs):
        if po.ei is None:
            if po.banked_place is not None:
                out.place[k] = np.broadcast_to(po.banked_place, (c, n))
                out.plays[k] = out.place[k] > 0
            continue
        standing = base_total + sum(out.extra, np.zeros((c, n)))
        rank_pre = rank_of(standing, rows_ix, n)
        if hits is not None:
            hits.cut[k] += (rank_pre <= po.cut).sum(axis=0)
        if observer is not None:
            observer.gate(k, standing, po.gate_size)
        field_ = playoff_field(po.reg, po.final, rank_pre <= po.gate_size)
        src = po.perf_from
        if src is not None and not po.final and src in out.place:
            # Eligible = played the earlier playoff and is not in this field
            # by any other route — keyed off the field rather than the points
            # cut, so a signed-up player never burns a spot they do not need.
            elig = out.plays[src] & ~field_
            chosen = top_k_by_place(out.place[src], elig, po.perf_spots, n)
            if observer is not None:
                observer.perf(k, out.place[src], elig, chosen)
            field_ = field_ | chosen
        if hits is not None:
            hits.field[k] += field_.sum(axis=0)
        pts, place, plays = draw(po.ei, field_)
        out.wins |= (place == 1) & plays
        out.extra.append(pts)
        out.place[k] = place
        out.plays[k] = plays
    return out


def cup_perf(ladder: Ladder, src: int | None, auto: np.ndarray, spots: int,
             n: int) -> tuple[np.ndarray | None, np.ndarray | None]:
    """(chosen, eligible) for the Cup's performance spots, from playoff `src`.

    The top `spots` finishers there who are outside the standings cut. None
    when that playoff has neither been drawn nor banked.
    """
    if src is None or src not in ladder.place:
        return None, None
    elig = ladder.plays[src] & ~auto
    return top_k_by_place(ladder.place[src], elig, spots, n), elig
