"""The model lab: candidate score models, graded on the round archive.

The forecast's score model says a player's event total, relative to the field,
is centred on -(rating - field average) / k strokes a round, with a spread of
sigma * sqrt(rounds). Every number on the site rests on that sentence. The lab
is where a different sentence is tried before anyone trusts it.

    python -m dgpt.lab                     # every archived season, every candidate
    python -m dgpt.lab --report notes/LAB.md

Six parts:

    data.py      the archive (data/archive/<season>/) as Events: who played,
                 the rating they held, what they scored, and every feature a
                 candidate may use, each known before the event began
    holes.py     every hole of every card, and data/hole_attributes.csv for
                 what the feeds do not say about a hole
    horizon.py   forecasting an event months ahead (the rating drift question),
                 graded from what was known 3, 6 or 9-12 months before
    lag.py       a player's record against their rating, taken apart: a tour
                 premium (against a rating that caught up) and the rating's
                 lag (against the rating then, by the event's age)
    models.py    the candidates: a set of features and a spread model, fitted
                 by least squares on earlier events only
    backtest.py  the walk forward through the season, the scores, the report

The walk forward is the fairness rule. Each event is predicted by a model
fitted only on the events that finished before it started, the published
constants included as a reference, so nothing is graded on data it has seen.
"""
