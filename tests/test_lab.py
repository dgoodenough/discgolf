"""The model lab (dgpt/lab): fair walk-forward grading of candidate models."""
from __future__ import annotations

import datetime as dt

import numpy as np

from dgpt import archive, config
from dgpt.lab import backtest, data, models


PARS = np.array([3] * 12 + [4] * 5 + [5])
FEET = np.where(PARS == 3, 320.0, np.where(PARS == 4, 480.0, 640.0))


def _season(k=6.0, sigma=4.0, n_events=10, n=60, rounds=3, seed=1):
    """Synthetic events whose scores follow the published model's shape exactly,
    hole by hole: each player's expected strokes a round, -(rating - field)/k,
    spread evenly over 18 holes, with noise that sums to sigma per sqrt(round)."""
    from dgpt.lab import holes
    rng = np.random.default_rng(seed)
    pool = rng.normal(1000, 25, 120).round()
    out = []
    for div in ("MPO", "FPO"):
        for i in range(n_events):
            start = dt.date(2026, 3, 1) + dt.timedelta(days=14 * i)
            idx = rng.choice(len(pool), n, replace=False)
            rating = pool[idx]
            mu = -(rating - rating.mean()) / k
            h = len(PARS)
            pl = np.repeat(np.arange(n), rounds * h)
            seq = np.tile(np.repeat(np.arange(1, rounds + 1), h), n)
            no = np.tile(np.arange(1, h + 1), n * rounds)
            par = np.tile(PARS, n * rounds).astype(float)
            strokes = par + mu[pl] / h + rng.normal(0, sigma / np.sqrt(h), len(pl))
            score = np.bincount(pl, strokes - par, minlength=n)
            place = np.argsort(np.argsort(score)) + 1
            e = data.Event(
                tid=1000 + i, division=div, name=f"E{i}", cls="elite", start=start,
                end=start + dt.timedelta(days=2), continent="America", rounds=rounds,
                ssa=62.0, par_per_hole=3.3, feet_per_hole=500.0, pdga=idx + 1,
                names=[str(p) for p in idx], rating=rating, score=score, place=place,
                round_ratings={int(p) + 1: [float(r)] * rounds for p, r in zip(idx, rating)})
            e.h_i, e.h_seq, e.h_no, e.h_score = pl, seq, no, strokes
            e.h_layout, e.h_course = np.full(len(pl), 50 + i), np.full(len(pl), 5)
            e.h_par, e.h_len = par, np.tile(FEET, n * rounds)
            out.append(e)
    data.add_features(out)
    holes.add_skills(out)
    return out


def test_baseline_and_hole_slope_recover_the_truth_they_are_shown():
    evs = [e for e in _season(k=6.0, sigma=4.0) if e.division == "MPO"]
    c = next(c for c in models.candidates() if c.name == "baseline")
    c.fit(evs)
    assert abs(-1 / c.beta[0] - 6.0) < 0.6
    assert abs(c.sigma - 4.0) < 0.3
    # every hole is worth the same here, so the hole fit finds no par effect
    h = next(c for c in models.candidates() if c.name == "hole_slope")
    h.fit(evs)
    per_rating_point = h.level * h.theta[0] * 18
    assert abs(1 / per_rating_point - 6.0) < 0.8
    assert all(abs(t) < abs(h.theta[0]) for t in h.theta[1:])


def test_walk_forward_grades_only_after_warmup_and_never_refits_the_reference():
    res = backtest.walk_forward(_season())
    for div in ("MPO", "FPO"):
        assert len(res[div]["events"]) == 10 - backtest.WARMUP
        pub = res[div]["final"]["published"]
        assert abs(-1 / pub.beta[0] - models.PUBLISHED_K[div]) < 1e-9
        assert pub.sigma == models.PUBLISHED_SIGMA
    s = backtest.summary(res)
    base = s["MPO"]["baseline"]
    assert 0.7 < base["cover80"] < 0.9          # the spread is right when the model is
    assert s["MPO"]["baseline"]["gain"] == 0.0


def test_features_see_only_events_that_ended_before():
    evs = _season(n_events=3)
    first, second = evs[0], evs[1]
    assert (first.form_n == 0).all() and np.isnan(first.rest).all()
    # the second event's form comes from the first event's rounds alone
    overlap = set(first.pdga) & set(second.pdga)
    assert overlap
    i = list(second.pdga).index(next(iter(overlap)))
    assert second.form_n[i] == first.rounds and not np.isnan(second.rest[i])


def test_report_names_every_candidate_in_both_divisions():
    text = backtest.report(backtest.walk_forward(_season()), 2026)
    for c in models.candidates():
        assert text.count(c.label) >= 2
    assert "## MPO" in text and "## FPO" in text


def test_the_archive_loads_as_graded_events(monkeypatch):
    # the suite sandboxes the archive; this test reads the tracked one on purpose
    monkeypatch.setattr(archive, "ROOT", config.DATA_DIR / "archive")
    evs = data.load(2026)
    assert len(evs) >= 40
    assert all(e.n >= 8 and e.rounds >= 2 for e in evs)
    assert not any(e.cls == "doubles" for e in evs)
