"""The shape of the draw, graded (dgpt/lab/tails.py)."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import numpy as np
import pytest

from dgpt.lab import tails

SHAPES = [("normal", 0.0), ("skewed", 0.05), ("skewed", 0.6), ("skewed", 0.95), ("fat", 0.08), ("fat", 0.24)]


@pytest.mark.parametrize("shape, amount", SHAPES)
def test_every_shape_has_mean_0_and_spread_1(shape, amount):
    p = np.exp(tails.table(shape, amount)[0])
    x, dx = tails.GRID, tails.STEP
    assert (p * dx).sum() == pytest.approx(1, abs=2e-3)
    assert (x * p * dx).sum() == pytest.approx(0, abs=2e-3)
    if amount < 0.2:                      # a t this heavy has variance beyond the grid
        assert (x * x * p * dx).sum() == pytest.approx(1, abs=0.02)


@pytest.mark.parametrize("shape, amount", [("normal", 0.0), ("skewed", 0.6), ("fat", 0.08)])
def test_win_chances_match_the_simulated_ones(shape, amount):
    rng = np.random.default_rng(0)
    mean, sd = np.array([-6.0, -3.0, 0.0, 0.0, 4.0]), np.array([6.0, 7.0, 8.0, 7.0, 9.0])
    t = mean + sd * tails.draw(rng, (200_000, 5), shape, amount)
    won = np.bincount(t.argmin(axis=1), minlength=5) / len(t)
    assert tails.win_chances(mean, sd, shape, amount) == pytest.approx(won, abs=0.005)


def _rows(shape, amount, events=40, n=80):
    rng = np.random.default_rng(1)
    out = []
    for i in range(events):
        mean, sd = rng.normal(0, 6, n), np.full(n, 7.8)
        z = tails.draw(rng, n, shape, amount)
        day = dt.date(2022, 1, 1) + dt.timedelta(days=7 * i)
        e = SimpleNamespace(tid=i, n=n, start=day, end=day + dt.timedelta(days=2),
                            place=(mean + sd * z).argsort().argsort() + 1)
        out.append(tails.Row(e, mean, sd, z))
    return out


def test_a_lean_is_found_when_there_and_not_when_absent():
    leaning, plain = tails.walk(_rows("skewed", 0.6)), tails.walk(_rows("normal", 0.0))
    assert leaning["skewed"]["all"][0] == pytest.approx(0.6, abs=0.1)
    assert tails.against(leaning, "skewed")["ll"][1] > 0
    assert tails.against(leaning, "skewed", "fat")["ll"][1] > 0
    assert plain["skewed"]["all"][0] <= 0.4                    # an amount that small is nearly a normal
    assert abs(tails.against(plain, "skewed")["ll"][0]) < 0.002


def test_each_event_is_graded_on_a_fit_that_has_not_seen_it():
    rows = _rows("normal", 0.0, events=8)
    before = tails.walk(rows)["skewed"]["pick"][:-1]
    rows[-1].z[:] = 6.0                                         # the last event goes mad
    assert tails.walk(rows)["skewed"]["pick"][:-1] == before
    assert len(before) + 1 == 8 - tails.WARMUP
