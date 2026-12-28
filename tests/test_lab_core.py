"""The live model's own numbers, refitted (dgpt/lab/core.py)."""
from __future__ import annotations

import numpy as np
import pytest

from dgpt import scoremodel, signals
from dgpt.lab import core


def _event(year, rng, truth, n=80, rounds=3):
    import datetime as dt
    from types import SimpleNamespace
    rating = rng.normal(1010, 20, n)
    record = {k: rng.normal(0, 1.5, n) for k in core.NAMES}
    mean = -rating * truth[0] + sum(b * record[k] for b, k in zip(truth[1:], core.NAMES))
    return SimpleNamespace(division="MPO", start=dt.date(year, 5, 1), rounds=rounds, n=n, rating=rating, record=record,
                           signals={k: np.full(n, np.nan) for k in signals.NAMES},
                           score=(mean - mean.mean()) * rounds + rng.normal(0, 4.5 * np.sqrt(rounds), n))


def test_the_fit_finds_the_numbers_the_scores_were_made_with(shipped_model):
    rng = np.random.default_rng(0)
    truth = np.array([1 / 6.5, 0.3, 0.4, 0.1])
    rows = core.rows([_event(2022 + i % 3, rng, truth) for i in range(120)], "MPO")
    assert core.fit(rows) == pytest.approx(truth, abs=0.06)
    g = core.left_out(rows, np.array([1 / 9.0, 0.0, 0.0, 0.0]))
    assert g.shape == (120, 3) and core._per_player(g) > 0                # beats numbers that are wrong
    assert abs(core._per_player(core.left_out(rows, truth))) < 0.01      # and ties the ones that are right


def test_live_numbers_are_the_shipped_ones(shipped_model):
    got = core.live_numbers("FPO")
    assert 1 / got[0] == pytest.approx(scoremodel.LIVE.points_per_stroke["FPO"])
    assert got[1:].tolist() == [scoremodel.LIVE.lag["FPO"][n] for n in core.NAMES]
