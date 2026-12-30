"""Every part of the score model beside the others (dgpt/lab/factors.py)."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import numpy as np
import pytest

from dgpt import scoremodel, signals
from dgpt.lab import factors as F


def _rows(events=45, n=50, rounds=3, twin=False, seed=0, **truth):
    """Seasons whose scores a rating and `truth` ({column: strokes a round}) made. `twin`:
    age is nearly the PDGA number again."""
    rng, out = np.random.default_rng(seed), []
    b = np.zeros(len(F.COLUMNS))
    b[0] = 1 / 6.0
    for c, w in truth.items():
        b[F.COLUMNS.index(c)] = w
    for i in range(events):
        X = rng.normal(0.0, 1.0, (n, len(F.COLUMNS)))
        X[:, 0] = -rng.normal(1010, 20, n)
        if twin:
            X[:, F.COLUMNS.index("age")] = X[:, F.COLUMNS.index("number")] + rng.normal(0, 0.1, n)
        y = (X - X.mean(axis=0)) @ b + rng.normal(0, 4.5 / np.sqrt(rounds), n)
        e = SimpleNamespace(tid=i, rounds=rounds, start=dt.date(2022 + i % 3, 5, 1), pdga=np.arange(n))
        out.append(F.Row(e, i % 2, X, y - y.mean(), y == y.min(), list(range(n))))
    return out


def test_the_fit_finds_what_made_the_scores():
    f = F.fit(F.stack(_rows(events=200, n=80, premium=0.3, age=0.5)), F.PARTS, "MPO")
    got = dict(zip(F.COLUMNS, f.b))
    assert 1 / got["rating"] == pytest.approx(6.0, abs=0.2)
    assert got["premium"] == pytest.approx(0.3, abs=0.08) and got["age"] == pytest.approx(0.5, abs=0.12)
    assert abs(got["style"]) < 0.08 and f.skew <= 0.4 and f.line[0] == pytest.approx(4.5, abs=0.1)


def test_a_part_left_out_is_worth_nothing():
    f = F.fit(F.stack(_rows(age=0.5)), ("shape",), "MPO")
    assert 1 / f.b[0] == pytest.approx(F.STROKE["MPO"]) and not f.b[1:].any() and f.skew == 0


def test_a_duplicate_gains_alone_and_not_last_in():
    rows = _rows(events=90, twin=True, number=0.7)
    res = F.run(rows, "MPO", winner=False)
    alone = F.gain(res, "left out", "only age", "bare", True)["score"]
    last = F.gain(res, "left out", "full", "less age", True)["score"]
    assert alone[1] > 0.005 and abs(last[0]) < alone[0] / 4   # two of them are pulled toward zero half as hard
    assert F.gain(res, "left out", *F.last_in("style"), True)["score"][0] < 0.001
    _, inflation = F.overlap(rows)
    assert inflation[F.COLUMNS.index("age")] > 5 > inflation[F.COLUMNS.index("style")]


def test_a_retired_part_is_still_measured_and_can_earn_its_way_back():
    assert not set(signals.RETIRED) & set(F.FACTORS) and set(signals.RETIRED) < set(F.PARTS)
    got = {}
    for div, truth in (("MPO", {"style": 0.6}), ("FPO", {})):          # one division is enough
        got[div] = {"res": F.run(_rows(events=30, **truth), div, winner=False)}
    lines = F.verdict(got)
    assert "long game against putting (retired)" in lines[-1] and "par-4 record (retired)" in lines[-2]


def test_a_season_is_graded_by_fits_that_never_saw_it():
    for how, plan in F.folds([2022, 2023, 2024]).items():
        for y, use in plan:
            assert (y in use) == (how == "seen")
            assert how != "forward" or max(use) < y


def test_the_trimmed_model_keeps_what_works():
    rows = _rows(events=90, premium=0.6)
    res = {"years": [2022, 2023, 2024], "fits": {}, "graded": {}}
    F.trim(rows, res, "MPO")
    assert all("premium" in kept and "style" not in kept for kept in res["kept"].values())


def test_a_lifelong_random_trait_adds_nothing():
    got = F.placebos(_rows(), "MPO", 3)
    assert got.shape == (3, 2) and np.abs(got).max() < 0.004 and (got[:, 1] >= got[:, 0] - 1e-3).all()


def test_live_fit_answers_as_the_live_model(shipped_model):
    """The study's own arithmetic, with the shipped numbers, is the score model's."""
    m, rng, n = scoremodel.LIVE, np.random.default_rng(3), 30
    X = np.column_stack([-rng.uniform(960, 1045, n), rng.normal(0, 1, (n, len(F.COLUMNS) - 1))])
    e = SimpleNamespace(rounds=3)
    f = F.live_fit([], "MPO")
    known = {c: X[:, i] for i, c in enumerate(F.COLUMNS) if i}
    drawn = m.ratings("MPO", np.arange(n), -X[:, 0], components=known)
    want = m.expected("MPO", drawn, drawn.mean(), e.rounds)
    mu = f.use(X) @ f.b
    np.testing.assert_allclose((mu - mu.mean()) * e.rounds, want, atol=1e-9)
    np.testing.assert_allclose(f.spread(X), m.spread("MPO", -X[:, 0], 1.0))
    assert f.skew == m.lean("MPO") and set(signals.NAMES) < set(F.COLUMNS)
