"""The months-ahead lab (dgpt/lab/horizon.py) on a synthetic season."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from dgpt.lab import horizon, lag


def _entry(days, rating, resid=0.0, holes=54):
    d = dt.date(2026, 1, 1) + dt.timedelta(days=days)
    return lag.Entry(d, d + dt.timedelta(days=2), rating, resid, holes)


def test_play_is_measured_from_the_origin_rating():
    # played exactly at a later rating 12 points higher: 12 points better than the origin said
    assert horizon._played("MPO", _entry(0, 1000.0), _entry(200, 1012.0, 0.0)) == pytest.approx(12.0)
    # and beating that later rating by 1 stroke a round adds 6 points (MPO: 6 a stroke)
    assert horizon._played("MPO", _entry(0, 1000.0), _entry(200, 1012.0, -3.0)) == pytest.approx(18.0)


def test_wander_is_what_is_left_after_the_events_own_noise():
    rng = np.random.default_rng(1)
    noise_var, wander = 150.0, 8.0
    pairs = [{"y": rng.normal(0, np.sqrt(noise_var + wander ** 2)), "noise": noise_var, "level": 0.0}
             for _ in range(20000)]
    _beta, got = horizon._fit(pairs, ("level",))
    assert got == pytest.approx(wander, abs=1.0)
    # at a wider spread level the event noise explains more, and the wander shrinks
    assert horizon._fit(pairs, ("level",), level=1.2)[1] < got


def test_the_lab_runs_end_to_end_on_a_synthetic_season(monkeypatch):
    from tests.test_lab import _season
    evs = _season(n_events=24)
    monkeypatch.setattr(horizon, "MIN_PAIRS", 20)
    horizon.ORIGIN_MIN, horizon.ORIGIN_MAX = 150, 240
    res = horizon.walk(evs)
    names = {name for name, *_ in horizon.candidates()}
    assert set(res["MPO"]["grades"]) == names
    text = horizon.report(res)
    assert "Stale: the origin rating as it is" in text and "MPO" in text
