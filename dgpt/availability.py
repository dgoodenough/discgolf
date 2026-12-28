"""Long absences: injury, illness, family, a break from touring.

`fields.participation_rates` says how often a player turns up. Drawn on its own
that is a coin flip per event, and coin flips never miss four months: Cadence
Burge missed fourteen stops in a row in 2026 and Paul McBeth all but one between
March and late July, runs the forecast gave no chance to. It also read those
months as choices, so both came out of 2026 looking like part-time players.

Here a player is *available*, *out* or *gone*:

    available   turns up at their own rate for that kind of event
    out         turns up at nothing
    going out   one chance in `onset_days` a day; back after `out_days` on average
    gone        on tour last season and not this one: retired, back to part time,
                a year off. Decided once, at the turn of the year; likelier for
                players who were not there much, and in MPO for lower ratings.
                Of 28 regulars who vanished for a season, 2 came back

Nobody publishes who is hurt or done, so the state is read off attendance alone
(a hidden Markov chain, forward-backward): one start in the new season and a
player is not gone, and every one they miss makes it likelier. Three things come
of it:

    rates       an absence that reads as "out" stops counting against the rate
    out now     how likely a player is to be out today, given what they have
                missed lately and how often they usually play
    draws       whole absences in the simulated season (`Paths`), playoffs and
                Cup included

The cause is never known, and "out" is only a run of misses that the player's
usual rate does not explain. A published entry list outranks it: a listed player
is taken to be back by then, and misses only if something new happens first.

Fitted on 2022-2026 and graded by `python -m dgpt.lab.season`
(notes/LAB_SEASON.md).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np

from . import fields

CUP = -1              # the Cup's key among a run's events, which it is not one of
AWAY_RATING = {"MPO": 1020.0, "FPO": 945.0}     # a middling regular: where `level` is read
AWAY_RATE = 0.6
PASSES = 6            # rates <-> states, iterated; settled to 0.001 by then
# Missing one of these says nothing about a player's health: they are invited.
INVITED = ("playoff", "championship", "odds_only")


@dataclass(frozen=True)
class Model:
    onset_days: float     # an available player goes out once in this many days
    out_days: float       # and is back after this many, on average
    # {division: (level, per 10 rating points, per unit of attendance rate)}: the
    # log odds that a player who was on tour last season is not on it this one.
    # None: everybody comes back
    away: dict | None = None

    @property
    def share_out(self) -> float:
        """The share of the time a player spends out, in the long run."""
        return self.out_days / (self.onset_days + self.out_days)

    def step(self, days: float) -> tuple[float, float]:
        """(P(out | was available), P(out | was out)) after `days`."""
        fade = np.exp(-days * (1 / self.onset_days + 1 / self.out_days))
        return self.share_out * (1 - fade), self.share_out + (1 - self.share_out) * fade

    def leaves(self, division: str, rating: np.ndarray, usual: np.ndarray) -> np.ndarray:
        """P(gone all season), per player, at the turn of the year. `usual`: how
        often they turn up where they turn up most."""
        if self.away is None:
            return np.zeros(np.shape(rating))
        level, per_rating, per_rate = self.away[division]
        x = level + per_rating * (rating - AWAY_RATING[division]) / 10 + per_rate * (usual - AWAY_RATE)
        return 1 / (1 + np.exp(-x))

    def signature(self) -> str:
        out = f"absences once in {self.onset_days:g} days, lasting {self.out_days:g}"
        if self.away is not None:
            out += ", gone next season " + ", ".join(f"{d} " + "/".join(f"{x:g}" for x in w) for d, w in self.away.items())
        return out


def notes() -> list[str]:
    """What a reader should know about it, for the projection tabs' notes."""
    if LIVE is None:
        return []
    return ["Players can be out for months (injury, family, a break): in any one week about "
            f"{LIVE.share_out:.0%} of players are, for {LIVE.out_days / 30:.0f} months on average. Who is out is "
            "never known, only read from the events they missed, and a spell like that no longer "
            "counts as choosing to play less."
            + (" Some of last season's players won't be back at all, mostly those who were there less."
               if LIVE.away else "")]


# What the forecast runs; None is the old coin flip per event.
LIVE: Model | None = Model(onset_days=1000.0, out_days=150.0,
                           away={"MPO": (-3.30, -0.43, -3.29), "FPO": (-2.77, -0.02, -2.62)})


@dataclass
class Reading:
    """What attendance so far says about each player."""
    rates: dict[int, dict[str, float]]                   # P(plays | available) by event group
    out_now: dict[int, float] = field(default_factory=dict)
    since: dt.date | None = None                         # the last event read
    gone_now: dict[int, float] = field(default_factory=dict)     # not on tour this season
    leaves: dict[int, float] = field(default_factory=dict)       # P(not back next season)


def _day(row: dict) -> int:
    return dt.date.fromisoformat(row["start_date"]).toordinal()


def _year(row: dict) -> int:
    return int(row["start_date"][:4])


def _states(model: Model, came: np.ndarray, rate: np.ndarray, silent: np.ndarray, days: np.ndarray,
            new_year: np.ndarray, leaves: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(P(available) at each event, P(out), P(gone) after the last) per player.

    came, rate: (players, events). `silent` marks events whose misses say
    nothing; `new_year` those that open a season, where a player leaves with
    chance `leaves`. Three states: available, out, gone for the season.
    """
    n, m = came.shape
    if_ok = np.where(came, rate, np.where(silent, 1.0, 1 - rate))
    if_not = np.where(came, 0.0, 1.0)
    seen = np.stack([if_ok, if_not, if_not])                       # (state, player, event)

    def moves(j):
        """(from, to, player) before event j."""
        go, stay = model.step(days[j] - days[j - 1])
        q = leaves if new_year[j] else np.zeros(n)
        one = np.ones(n)
        return np.array([[(1 - q) * (1 - go), (1 - q) * go, q],
                         [(1 - q) * (1 - stay), (1 - q) * stay, q],
                         [0 * one, 0 * one, one]])

    fwd = np.empty((3, n, m))
    p = np.stack([np.full(n, 1 - model.share_out), np.full(n, model.share_out), np.zeros(n)])
    for j in range(m):
        if j:
            p = np.einsum("fp,ftp->tp", p, moves(j))
        p = p * seen[:, :, j]
        p = p / np.maximum(p.sum(axis=0), 1e-300)
        fwd[:, :, j] = p
    ok = np.empty((n, m))
    after = np.ones((3, n))         # how much likelier what followed is, by state
    for j in range(m - 1, -1, -1):
        both = fwd[:, :, j] * after
        ok[:, j] = both[0] / np.maximum(both.sum(axis=0), 1e-300)
        if j:
            after = np.einsum("ftp,tp->fp", moves(j), seen[:, :, j] * after)
            after = after / np.maximum(after.max(axis=0), 1e-300)
    return ok, fwd[1:, :, -1]


def _usual(rates: dict[str, float], groups) -> float:
    return max((rates[g] for g in groups if g != "jomez"), default=0.0)


def read(sched: list[dict], player_events: dict[int, set[int]], division: str,
         player_names: dict[int, str] | None = None, model: Model | None = None,
         ratings: dict[int, float] | None = None, cards: set[str] | None = None) -> Reading:
    """Each player's rate while available, and how likely they are out or gone
    by the last completed event. Same inputs as fields.participation_rates,
    which it is when the model is off (and `ratings` is then unused)."""
    model = model or LIVE
    rows = sorted((r for r in sched if r["completed"] and r[division.lower()]
                   and r["cls"] != "championship"), key=_day)
    if model is None or not rows or not player_events:
        return Reading(fields.participation_rates(sched, player_events, division, player_names, cards=cards))
    rates = fields.participation_rates(sched, player_events, division, player_names, ratings=ratings, cards=cards)
    pdga = list(player_events)
    held = np.array([float((ratings or {}).get(p) or AWAY_RATING[division]) for p in pdga])
    came = np.array([[r["tournament_id"] in player_events[p] for r in rows] for p in pdga])
    silent = np.array([r["cls"] in INVITED for r in rows])
    groups = [fields._event_group(r) for r in rows]
    days = np.array([_day(r) for r in rows])
    years = np.array([_year(r) for r in rows])
    new_year = np.concatenate([[False], years[1:] != years[:-1]])
    kinds = sorted(set(groups))

    def leaving():
        return model.leaves(division, held, np.array([_usual(rates[p], kinds) for p in pdga]))
    ok = last = None
    for _ in range(PASSES):
        rate = np.clip([[rates[p][g] for g in groups] for p in pdga], 0.001, 0.98)
        ok, last = _states(model, came, rate, silent, days, new_year, leaving())
        weight = {p: {r["tournament_id"]: w for r, w in zip(rows, ok[i])} for i, p in enumerate(pdga)}
        rates = fields.participation_rates(sched, player_events, division, player_names, weight, ratings, cards)
    return Reading(rates, dict(zip(pdga, last[0].tolist())), dt.date.fromordinal(int(days[-1])),
                   dict(zip(pdga, last[1].tolist())), dict(zip(pdga, leaving().tolist())))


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
    gone: np.ndarray                # (n,) P(gone for the season being drawn)

    def draw(self, rng: np.random.Generator, c: int) -> dict[int, np.ndarray]:
        """{event key: (c, n) bool, out at that event}."""
        n = self.out_now.size
        # `old`: still in the absence they are in today, which a list they are
        # on ends. One that starts later in the season does keep them off it.
        go, stay = self.model.step(max(self.today - self.start, 0.0))
        p = (1 - self.out_now) * go + self.out_now * stay
        out = rng.random((c, n)) < p
        old = out.copy()
        gone = rng.random((c, n)) < self.gone if self.gone.any() else None
        at, result = self.today, {}
        for k, day in zip(self.order, self.days):
            go, stay = self.model.step(max(day - at, 0.0))
            out = rng.random((c, n)) < np.where(out, stay, go)
            old &= out
            if (mark := self.listed.get(k)) is not None:
                back = old & mark
                out &= ~back
                old &= ~back
            result[k] = out if gone is None else out | gone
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
    listed = listed or {}
    start = reading.since.toordinal() if reading.since else today
    gone = np.array([reading.gone_now.get(p, 0.0) for p in pdga])
    if reading.since and dt.date.fromordinal(events[0][0]).year != reading.since.year:
        left = np.array([reading.leaves.get(p, 0.0) for p in pdga])
        gone = gone + (1 - gone) * left
    for mark in listed.values():      # on any list: on tour after all
        gone = np.where(mark, 0.0, gone)
    return Paths(model, [k for _, k in events], np.array([d for d, _ in events], dtype=float),
                 float(start), float(max(today, start)), out_now, listed, gone)
