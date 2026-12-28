"""Long absences: injury, illness, family, a break from touring.

`fields.participation_rates` says how often a player turns up. Drawn on its own
that is a coin flip per event, and coin flips never miss four months: Cadence
Burge missed fourteen stops in a row in 2026 and Paul McBeth all but one between
March and late July, runs the forecast gave no chance to. It also read those
months as choices, so both came out of 2026 looking like part-time players.

Here a player is either *available* or *out*:

    available   turns up at their own rate for that kind of event
    out         turns up at nothing
    going out   one chance in `onset_days` a day; back after `out_days` on average

Nobody publishes who is hurt, so the state is read off attendance alone (a
two-state hidden Markov chain, forward-backward). Three things come of it:

    rates       an absence that reads as "out" stops counting against the rate
    out now     how likely a player is to be out today, given what they have
                missed lately and how often they usually play
    draws       whole absences in the simulated season (`Paths`), playoffs and
                Cup included

The cause is never known, and "out" is only a run of misses that the player's
usual rate does not explain. A published entry list outranks it: a listed player
is taken to be back by then, and misses only if something new happens first.

Fitted on 2025-2026 and graded by `python -m dgpt.lab.season`
(notes/LAB_SEASON.md).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np

from . import fields

CUP = -1              # the Cup's key among a run's events, which it is not one of
PASSES = 6            # rates <-> states, iterated; settled to 0.001 by then
# Missing one of these says nothing about a player's health: they are invited.
INVITED = ("playoff", "championship", "odds_only")


@dataclass(frozen=True)
class Model:
    onset_days: float     # an available player goes out once in this many days
    out_days: float       # and is back after this many, on average

    @property
    def share_out(self) -> float:
        """The share of the time a player spends out, in the long run."""
        return self.out_days / (self.onset_days + self.out_days)

    def step(self, days: float) -> tuple[float, float]:
        """(P(out | was available), P(out | was out)) after `days`."""
        fade = np.exp(-days * (1 / self.onset_days + 1 / self.out_days))
        return self.share_out * (1 - fade), self.share_out + (1 - self.share_out) * fade

    def signature(self) -> str:
        return f"absences once in {self.onset_days:g} days, lasting {self.out_days:g}"


def notes() -> list[str]:
    """What a reader should know about it, for the projection tabs' notes."""
    if LIVE is None:
        return []
    return ["Players can be out for months (injury, family, a break): in any one week about "
            f"{LIVE.share_out:.0%} of players are, for {LIVE.out_days / 30:.0f} months on average. Who is out is "
            "never known, only read from the events they missed, and a spell like that no longer "
            "counts as choosing to play less."]


# What the forecast runs; None is the old coin flip per event.
LIVE: Model | None = Model(onset_days=1000.0, out_days=150.0)


@dataclass
class Reading:
    """What attendance so far says about each player."""
    rates: dict[int, dict[str, float]]                   # P(plays | available) by event group
    out_now: dict[int, float] = field(default_factory=dict)
    since: dt.date | None = None                         # the last event read


def _day(row: dict) -> int:
    return dt.date.fromisoformat(row["start_date"]).toordinal()


def _states(model: Model, came: np.ndarray, rate: np.ndarray, silent: np.ndarray,
            days: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(P(available) at each event, P(out) after the last), both per player.

    came, rate: (players, events). `silent` marks events whose misses say
    nothing. Two states, so each belief is one number: P(out).
    """
    n, m = came.shape
    if_ok = np.where(came, rate, np.where(silent, 1.0, 1 - rate))
    if_out = np.where(came, 0.0, 1.0)
    fwd = np.empty((n, m))
    p = np.full(n, model.share_out)
    for j in range(m):
        if j:
            go, stay = model.step(days[j] - days[j - 1])
            p = (1 - p) * go + p * stay
        a, b = (1 - p) * if_ok[:, j], p * if_out[:, j]
        p = b / np.maximum(a + b, 1e-300)
        fwd[:, j] = p
    # backward: how much likelier what followed is if out than if available
    ok = np.empty((n, m))
    b_ok, b_out = np.ones(n), np.ones(n)
    for j in range(m - 1, -1, -1):
        num = (1 - fwd[:, j]) * b_ok
        ok[:, j] = num / np.maximum(num + fwd[:, j] * b_out, 1e-300)
        if j:
            go, stay = model.step(days[j] - days[j - 1])
            e_ok, e_out = if_ok[:, j] * b_ok, if_out[:, j] * b_out
            b_ok, b_out = (1 - go) * e_ok + go * e_out, (1 - stay) * e_ok + stay * e_out
            top = np.maximum(np.maximum(b_ok, b_out), 1e-300)
            b_ok, b_out = b_ok / top, b_out / top
    return ok, fwd[:, -1]


def read(sched: list[dict], player_events: dict[int, set[int]], division: str,
         player_names: dict[int, str] | None = None, model: Model | None = None) -> Reading:
    """Each player's rate while available, and how likely they are out by the
    last completed event. Same inputs as fields.participation_rates, which it
    is when the model is off."""
    model = model or LIVE
    rates = fields.participation_rates(sched, player_events, division, player_names)
    rows = sorted((r for r in sched if r["completed"] and r[division.lower()]
                   and r["cls"] != "championship"), key=_day)
    if model is None or not rows or not player_events:
        return Reading(rates)
    pdga = list(player_events)
    came = np.array([[r["tournament_id"] in player_events[p] for r in rows] for p in pdga])
    silent = np.array([r["cls"] in INVITED for r in rows])
    groups = [fields._event_group(r) for r in rows]
    days = np.array([_day(r) for r in rows])
    ok = last = None
    for _ in range(PASSES):
        rate = np.clip([[rates[p][g] for g in groups] for p in pdga], 0.001, 0.98)
        ok, last = _states(model, came, rate, silent, days)
        weight = {p: {r["tournament_id"]: w for r, w in zip(rows, ok[i])} for i, p in enumerate(pdga)}
        rates = fields.participation_rates(sched, player_events, division, player_names, weight)
    return Reading(rates, dict(zip(pdga, last.tolist())), dt.date.fromordinal(int(days[-1])))


@dataclass
class Paths:
    """Draws who is out at each remaining event, a whole season at a time.

    `listed[j]` marks the players on event j's published list (or playing it
    now): an absence that began before today is over by then.
    """
    model: Model
    order: list[int]                # event keys, in date order
    days: np.ndarray                # their dates
    start: float                    # the date of the last event read
    today: float
    out_now: np.ndarray             # (n,) P(out) at `start`
    listed: dict[int, np.ndarray]

    def draw(self, rng: np.random.Generator, c: int) -> dict[int, np.ndarray]:
        """{event key: (c, n) bool, out at that event}."""
        n = self.out_now.size
        # `old`: still in the absence they are in today, which a list they are
        # on ends. One that starts later in the season does keep them off it.
        go, stay = self.model.step(max(self.today - self.start, 0.0))
        p = (1 - self.out_now) * go + self.out_now * stay
        out = rng.random((c, n)) < p
        old = out.copy()
        at, result = self.today, {}
        for k, day in zip(self.order, self.days):
            go, stay = self.model.step(max(day - at, 0.0))
            out = rng.random((c, n)) < np.where(out, stay, go)
            old &= out
            if (mark := self.listed.get(k)) is not None:
                back = old & mark
                out &= ~back
                old &= ~back
            result[k] = out
            at = max(day, at)
        return result


def paths(reading: Reading, pdga: list[int], events: list[tuple[int, str]],
          listed: dict[int, np.ndarray] | None = None, today: dt.date | None = None,
          model: Model | None = None) -> Paths | None:
    """`events`: (key, start date) of everything still to play. None when the
    model is off."""
    model = model or LIVE
    if model is None or not events:
        return None
    today = (today or dt.date.today()).toordinal()
    events = sorted(((dt.date.fromisoformat(d).toordinal(), k) for k, d in events))
    out_now = np.array([reading.out_now.get(p, model.share_out) for p in pdga])
    start = reading.since.toordinal() if reading.since else today
    return Paths(model, [k for _, k in events], np.array([d for d, _ in events], dtype=float),
                 float(start), float(max(today, start)), out_now, listed or {})
