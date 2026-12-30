"""The score model: how a rating becomes a score. The one place it is written.

Every score the forecast simulates, whoever simulates it, is

    expected strokes against the field  +  spread x a standard normal draw
    (or, with `skew`, a draw whose bad weeks run further than its good ones)

and a score model is what answers the three questions in that line:

    ratings(division, pdga_numbers, official)    the rating each player is drawn at
    expected(division, ratings, field, rounds)   strokes against the field (negative is better)
    spread(division, ratings, rounds)            the standard deviation of the total

and one before them, for an event whose course is known:

    at_event(division, pdga_numbers, ratings, event_id)   the ratings, for this course

`simulate` (singles, doubles teams, the play-in, the Cup, live events),
`project` and `sideodds` all ask LIVE, and nothing else. The browser's
what-ifs draw with the same model from the bundle (docs/js/sim.js, one copy of
the same two formulas).

Trying another model
--------------------
1. Make one. A change of numbers is `dataclasses.replace(LIVE, spread_level=4.4)`;
   a different idea is a subclass of ScoreModel that overrides a method, or any
   object with the same methods.
2. Add it to MODELS. `python -m dgpt.lab` grades every model there on the
   archived events, next to the one that is live.
3. To ship it, point LIVE at it. The refresh dates the change
   (dgpt/modelchange.py) and the movers panel says so.

A season asks for one thing a single event cannot show: `season_share`, how much of a
player's spread is the same all year. Ratings update monthly, but a forecast made
in December has only December's, and a player who has moved on from it by July has
still moved on from it in August. `season_levels` draws it once per simulated season and
`scores` shares it between their events, taking as much out of each event's own
noise, so no event's odds move and every season's do.

A live event asks one more question: `remaining`, the two above for the rounds
still to play, given where a player's disc lies on the hole they are on
(dgpt/lies.py). It answers differently only with `lies` or `live_spread` switched on.

One thing a new kind of model must also do is reach the browser: `bundle()` is
all docs/js/sim.js knows about it.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from . import record, signals

DIVISIONS = ("MPO", "FPO")
HOLE = 1 / 18                 # of a round
FORM_ROUNDS = 3               # the event length spread_level was fitted at (_week)


@dataclass(frozen=True)
class Standing:
    """Where each player of a field stands on a hole they have not finished.
    One entry per player; `known` is False for everyone whose lie is unknown."""
    known: np.ndarray
    to_par: np.ndarray        # the hole's expected score from here, against par
    variance: np.ndarray      # of that score
    share: np.ndarray         # of the hole's play still to come, 1 (tee) to 0 (in)

    @classmethod
    def of(cls, n: int, players: dict[int, tuple[float, float, float]]) -> "Standing":
        """From {index: (to_par, variance, share)} in a field of `n`."""
        out = cls(np.zeros(n, dtype=bool), np.zeros(n), np.zeros(n), np.ones(n))
        for i, (to_par, variance, share) in players.items():
            out.known[i], out.to_par[i], out.variance[i], out.share[i] = True, to_par, variance, share
        return out


@dataclass(frozen=True)
class Form:
    """How each player of a live event has played so far. One entry per player."""
    played: np.ndarray        # rounds played, parts of one included
    strokes: np.ndarray       # over those holes, against the players on the same holes
    against: np.ndarray       # those players' average rating (anything where played is 0)


@dataclass(frozen=True)
class ScoreModel:
    """Ratings to strokes by one straight line, with a normal spread.

    points_per_stroke   rating points worth one stroke a round, per division
    spread_level        standard deviation of an event total, per sqrt(round)
    spread_shape        how the spread varies with rating, per division:
                        level x clip(a + b x (rating - center), lo, hi).
                        None: one spread for everyone
    lag                 {division: {component: share that carries}} of each
                        player's record against their rating (dgpt/record.py).
                        None: no part of it carries
    signals             {division: {signal: strokes a round}}: the small things a
                        rating leaves out, about the player and about them at this
                        course (dgpt/signals.py). None: left out
    lies                in a live event, count the throws already made on the
                        hole being played and where they left the disc
    form                {division: strokes a round} the typical size of a good
                        or bad week: how far a player's level at one event sits
                        from their rating. In a live event it is read off the
                        holes they have played. None: rating alone. Only
                        dgpt/formreplay.py passes it: it missed its bar
                        (notes/MODEL_IDEAS.md §5)
    season_share        {division: share} of a player's one-round spread that is
                        the same all season instead of new every event: how
                        far they are from the rating held on the forecast date
                        (dgpt/lab/season.py). None: every event starts afresh
    skew                {division: amount} how far a bad event runs past a good
                        one: the share of an event's spread that is one-sided
                        (`leaning`), same average, same spread. Singles events
                        and the Cup, before they start (notes/LAB_TAILS.md) and
                        over whatever a player has left once they have
                        (notes/LAB_LIVETAILS.md); doubles and the play-in, which
                        nobody has graded, stay normal. None: a normal
    live_spread         {division: share} the variance over the last round of a
                        live event, as a share of what `spread` says: rounds
                        share a week, so what is left of an event varies less
                        than its part of the whole (`easing`,
                        notes/LAB_LIVESPREAD.md). A division left out keeps
                        `spread`, and so does an event with three rounds or more
                        to go, so nothing moves when one starts. `form` splits
                        week from luck itself and does not use it. None: `spread`
    """
    points_per_stroke: dict
    spread_level: float
    spread_shape: dict | None = None
    lag: dict | None = None
    lies: bool = False
    form: dict | None = None
    signals: dict | None = None
    season_share: dict | None = None
    skew: dict | None = None
    live_spread: dict | None = None

    # ------------------------------------------------- the three questions

    def ratings(self, division: str, pdga_numbers, official, components=None) -> np.ndarray:
        """The rating each player is drawn at: the official one, moved by their
        recent record against it. Read wherever a rating is: the field average,
        the spread, teams, the Cup. `components` overrides what record.py reads
        and signals.py read from the archive for today; the lab passes what was
        known at the time, and a signal it leaves out counts for nothing."""
        official = np.asarray(official, dtype=float)
        out = official
        if self.lag is not None:
            out = record.model_ratings(division, pdga_numbers, official, self.lag[division],
                                       self.points_per_stroke[division], known=components)
        if self.signals is not None:
            known = (signals.today(division, pdga_numbers, official) if components is None
                     else {n: components[n] for n in signals.NAMES if n in components})
            out = out - signals.strokes(division, known, self.signals[division]) * self.points_per_stroke[division]
        return out

    def at_event(self, division: str, pdga_numbers, ratings, event_id: int | None) -> np.ndarray:
        """`ratings` (from the method above) for one event's course: the same
        array where the model has nothing to say about it."""
        if self.signals is None or event_id is None:
            return ratings
        known = signals.at_course(division, pdga_numbers, ratings, event_id)
        if known is None:
            return ratings
        return ratings - signals.strokes(division, known, self.signals[division]) * self.points_per_stroke[division]

    def course_shift(self, division: str, event_id: int | None, ratings) -> np.ndarray:
        """Rating points each of `ratings` gains at this event's course, for a
        player with no record on courses like it (an invented one)."""
        r = np.asarray(ratings, dtype=float)
        return self.at_event(division, [0] * r.size, r, event_id) - r

    def expected(self, division: str, ratings, field, rounds):
        """Strokes against a field averaging `field`, over `rounds` rounds
        (or the part of them still to play)."""
        return -(ratings - field) / self.points_per_stroke[division] * rounds

    def spread(self, division: str, ratings, rounds):
        """Standard deviation of each player's total over `rounds` rounds."""
        if self.spread_shape is None:
            return self.spread_level * np.sqrt(rounds)
        s = self.spread_shape[division]
        relative = np.clip(s["a"] + s["b"] * (np.asarray(ratings, dtype=float) - s["center"]),
                           s["lo"], s["hi"])
        return self.spread_level * relative * np.sqrt(rounds)

    def lean(self, division: str, cls: str | None = None) -> float:
        """What to hand `scores` as `skew` for an event of class `cls`, whole or
        in progress. Doubles never lean, paired up yet or not."""
        return 0.0 if self.skew is None or cls == "doubles" else self.skew[division]

    def season_levels(self, rng: np.random.Generator, division: str, ratings, sims: int) -> "Levels | None":
        """How much better or worse than their rating each player is in each of
        `sims` seasons. None when the model has no such thing."""
        if self.season_share is None:
            return None
        sd = np.broadcast_to(self.season_share[division] * self.spread(division, ratings, 1.0), np.shape(ratings))
        return Levels(sd, rng.normal(0.0, 1.0, (sims, sd.size)) * sd)

    def remaining(self, division: str, ratings, field, rounds, standing: Standing | None = None,
                  form: Form | None = None):
        """(expected, spread) over the `rounds` each player has left of a live
        event, to add to their score so far.

        A player whose lie is known has the hole they are on taken out of the
        rounds left and put back as strokes already thrown on it plus what the
        lie is worth, against par, with that lie's own variance. Their edge over
        the field on the hole shrinks with the share of it left to play.

        With `form`, see _week: each player also carries on part of the week
        they are having, and what is left is that much less uncertain.
        """
        if self.form is None or form is None:
            week, spread_over = 0.0, lambda r: self.spread(division, ratings, r) * self._easing(division, r)
        else:
            week, spread_over = self._week(division, ratings, form)
        expected, spread = self.expected(division, ratings, field, rounds) + week * rounds, spread_over(rounds)
        if not self.lies or standing is None:
            return expected, spread
        rest = np.maximum(rounds - HOLE, 0.0)
        left = rest + standing.share * HOLE
        with_lie = standing.to_par + self.expected(division, ratings, field, left) + week * left
        spread_lie = np.sqrt(spread_over(rest) ** 2 + standing.variance)
        return np.where(standing.known, with_lie, expected), np.where(standing.known, spread_lie, spread)

    def _easing(self, division: str, rounds):
        share = (self.live_spread or {}).get(division)
        return 1.0 if share is None else easing(share, rounds)

    def _week(self, division: str, ratings, form: Form):
        """(strokes a round each player's week is worth, their spread over r rounds).

        The spread this model draws an event with is two things at once: a week
        that lasts the event (standard deviation `form`) and luck that starts
        again every round. Over FORM_ROUNDS rounds they add up to spread_level.
        A player's strokes beyond their rating so far are split between the two
        in proportion, so the more they have played the more of it is the week,
        and the less there is left to learn about it.
        """
        week = self.form[division] ** 2
        luck = self.spread_level ** 2 - FORM_ROUNDS * week
        known = form.played * week / (form.played * week + luck)
        beyond = form.strokes - self.expected(division, ratings, form.against, form.played)
        level = np.where(form.played > 0, known * beyond / np.where(form.played > 0, form.played, 1.0), 0.0)

        def spread(rounds):
            scale = self.spread(division, ratings, 1.0) / self.spread_level
            return scale * np.sqrt(rounds ** 2 * week * (1 - known) + rounds * luck)
        return level, spread

    def flat_spread(self, rounds):
        """The spread where rating does not shape it: doubles teams, the Worlds
        play-in, and the pre-event line on a live event. The shape was fitted
        on singles events."""
        return self.spread_level * np.sqrt(rounds)

    # ------------------------------------------------- saying which model it is

    @property
    def moves_ratings(self) -> bool:
        return self.lag is not None or self.signals is not None

    def signature(self) -> str:
        """One line naming the model. dgpt/modelchange.py records it whenever it
        changes, so rewording it reads as a change of model."""
        k = self.points_per_stroke
        parts = [f"rating points a stroke MPO {k['MPO']:g} / FPO {k['FPO']:g}",
                 f"spread {self.spread_level:g}, " + ("by rating" if self.spread_shape else "flat")]
        if self.lag is None:
            parts.append("no rating lag")
        else:
            parts.append("rating lag " + ", ".join(
                f"{d} " + "/".join(f"{w:g}" for w in self.lag[d].values()) for d in DIVISIONS))
        if self.signals is not None:
            parts.append("signals " + ", ".join(
                f"{d} " + "/".join(f"{n} {w:g}" for n, w in self.signals[d].items()) for d in DIVISIONS))
        if self.season_share is not None:
            parts.append("season-long share of the spread " + "/".join(f"{self.season_share[d]:g}" for d in DIVISIONS))
        if self.skew is not None:
            parts.append("skewed " + "/".join(f"{self.skew[d]:g}" for d in DIVISIONS))
        if self.live_spread is not None:
            parts.append("variance of a live event's last round " + ", ".join(
                f"{d} {self.live_spread[d]:g}" for d in DIVISIONS if d in self.live_spread))
        if self.lies:
            parts.append("lies on the hole in play")
        if self.form is not None:
            parts.append("in-event form " + "/".join(f"{self.form[d]:g}" for d in DIVISIONS))
        return "; ".join(parts)

    def bundle(self, division: str) -> dict:
        """What the browser needs to draw with this model (bundle meta)."""
        out = {"rating_pts_per_stroke": self.points_per_stroke[division],
               "round_sd": self.spread_level}
        if self.spread_shape is not None:
            out["sd_shape"] = self.spread_shape[division]
        if self.season_share is not None:
            out["season_share"] = self.season_share[division]
        if self.skew is not None:
            out["skew"] = self.skew[division]
        return out

    def notes(self) -> list[str]:
        """What a reader should know about it, for the projection tabs' notes."""
        out = []
        if self.spread_shape is not None:
            out.append("Round-to-round spread depends on rating: the higher a player's "
                       "rating, the more consistent their scores, as fitted on 2026's rounds.")
        if self.lag is not None:
            out.append("Each player is simulated at a model rating: their rating, moved by part of "
                       "how far they have beaten or trailed it at tour events in the last six months "
                       "(the rating catching up). The rating shown is the official one.")
        if self.signals is not None:
            out.append("The model rating also moves a little for the rating's six-month trend, how new a "
                       "player's PDGA number is, age, and how much of a high rating has been shown on tour; and, at "
                       "events whose course we know, for their record on long holes and how hard the course is.")
        if self.season_share is not None:
            out.append("Today's ratings are all a forecast has for events months away: each simulated season "
                       "makes every player a little better or worse than today's rating throughout.")
        if self.skew is not None:
            out.append("Bad weeks run further from the forecast than good ones, as they have at tour "
                       "events since 2022.")
        return out


OWN_NOISE = 0.25              # of an event's variance, at least, is new at every event


@dataclass(frozen=True)
class Levels:
    """Each player's season in a chunk of sims (ScoreModel.season_levels)."""
    sd: np.ndarray            # (n,) strokes a round
    draw: np.ndarray          # (sims, n) strokes a round, positive is worse


MAX_SKEW = 0.95               # of the noise that is new at an event; 1 would be all one-sided


def easing(share: float, rounds):
    """What the spread over the `rounds` left of a live event is multiplied by: the
    root of `share` for a round or less, up to 1 at three rounds, where spread_level
    was fitted, and past it."""
    return np.sqrt(share + (1 - share) * (np.clip(rounds, 1.0, FORM_ROUNDS) - 1) / (FORM_ROUNDS - 1))


def leaning(rng: np.random.Generator, shape, amount) -> np.ndarray:
    """Draws with mean 0 and standard deviation 1 that lean toward the high, bad
    side: a normal plus an exponential, `amount` the standard deviation of the
    exponential. 0 is a normal."""
    return np.sqrt(1 - np.square(amount)) * rng.normal(0.0, 1.0, shape) + amount * (rng.standard_exponential(shape) - 1.0)


def scores(rng: np.random.Generator, shape: tuple, expected, spread,
           levels: Levels | None = None, rounds=0.0, skew: float = 0.0) -> np.ndarray:
    """Simulated totals: `expected` plus normal noise of `spread`.

    With `levels`, the part of that noise a player carries all season comes
    from there, over the `rounds` being drawn, and the rest is new; `spread`
    stays the standard deviation of the two together.

    With `skew` (ScoreModel.lean), the total leans by that amount. A player's
    season is a normal, so the part new at the event leans enough more for both.
    """
    own = spread
    if levels is not None:
        felt = np.minimum(rounds, np.sqrt(1 - OWN_NOISE) * spread / np.maximum(levels.sd, 1e-9))
        own = np.sqrt(np.square(spread) - np.square(levels.sd * felt))
        expected = expected + levels.draw * felt
    if not skew:
        return expected + rng.normal(0.0, 1.0, shape) * own
    # nothing left to play is no spread, and a score that is simply known
    amount = np.minimum(MAX_SKEW, skew * spread / np.where(own > 0, own, 1.0))
    return expected + leaning(rng, shape, amount) * own


# ------------------------------------------------------------------ the models

# The model that published 2026. Fitted on 94 rounds / 6,667 player-rounds of
# 2026 (dgpt/calibrate.py); 2021 used 6.0 / 6.0 and 6.82. The spread is the
# event-level figure: pure round noise is 3.65, and the rest is form carrying
# from round to round, which counts because an event's total is drawn at once.
MODEL_2026 = ScoreModel(points_per_stroke={"MPO": 6.0, "FPO": 7.3}, spread_level=4.2)

# How the spread narrows as rating rises, around a level of 1: the full-2026
# event-level fit (`python -m dgpt.calibrate --sd-study`) divided by its pooled
# spread. lo / hi are the fit at its 1st / 99th percentile ratings, so nobody is
# extrapolated past the data.
SHAPE_2026 = {
    "MPO": {"center": 1020.0, "a": 0.9663, "b": -0.004882, "lo": 0.771, "hi": 1.284},
    "FPO": {"center": 945.0, "a": 1.0143, "b": -0.003128, "lo": 0.845, "hi": 1.273},
}

# Bad weeks run further than good ones (notes/MODEL_IDEAS.md §15): event and Win Cup
# odds move from longshots to favorites. `python -m dgpt.lab.tails`, on 2022-2026.
SKEW = {"MPO": 0.6, "FPO": 0.5}

# Less luck in the holes left of a live event (§13). MPO only: in FPO it improves
# scores and not winner odds. `python -m dgpt.lab.livespread`, on 2022-2026.
LIVE_SPREAD = {"MPO": 0.74}

# What the forecast runs (notes/MODEL_IDEAS.md §2-§3 and §8 have the grades).
# Changes from 2026's model, each graded on the ratings players held at the time
# and fitted on 2022-2026 but for the spread's shape:
#   since 2026-12-27, the spread by rating
#   since 2026-12-27, the rating's lag, and for 2027 a tour premium (record.WEIGHT)
#   since 2026-12-28, a spread of 4.5: 4.2 was fitted against ratings published
#   after the rounds, which explain them a little too well
#   for 2027, the small signals, at weights pulled toward zero (signals.WEIGHT,
#   notes/LAB_SIGNALS.md)
#   for 2027, a stroke worth 6.2 rating points in MPO (notes/LAB_CORE.md)
#   for 2027, a season-long share of the spread: seasons fitted alone run from 0.15
#   to 0.21 in MPO and 0.23 to 0.30 in FPO (notes/LAB_SEASON.md)
#   for 2027, the skewed draw, and in MPO the narrower spread in live events
LIVE = replace(MODEL_2026, points_per_stroke={"MPO": 6.2, "FPO": 7.3}, spread_level=4.5,
               spread_shape=SHAPE_2026, lag=record.WEIGHT, signals=signals.WEIGHT, season_share={"MPO": 0.19, "FPO": 0.27},
               skew=SKEW, live_spread=LIVE_SPREAD)
#
# Built, graded and switched off: `lies`, the throws made on the hole in play
# (dgpt/lies.py, notes/MODEL_IDEAS.md §4). To turn it on, add lies=True above.

# LIVE with every total drawn from a normal again: what the lean is worth, in the lab.
NORMAL = replace(LIVE, skew=None)

# Every model the lab grades by name. LIVE has to be one of them. (`live_spread`
# moves only events in progress, which `python -m dgpt.lab` does not grade.)
MODELS = {"2026": MODEL_2026, "live": LIVE, "normal": NORMAL}
