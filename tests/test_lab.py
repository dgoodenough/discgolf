"""The model lab (dgpt/lab): fair walk-forward grading of candidate models."""
from __future__ import annotations

import datetime as dt

import numpy as np

from dgpt import archive, config
from dgpt.lab import backtest, data, models


def _season(k=6.0, sigma=4.0, n_events=10, n=60, rounds=3, seed=1):
    """Synthetic events whose scores follow the published model's shape exactly."""
    rng = np.random.default_rng(seed)
    pool = rng.normal(1000, 25, 120).round()
    out = []
    for div in ("MPO", "FPO"):
        for i in range(n_events):
            start = dt.date(2026, 3, 1) + dt.timedelta(days=14 * i)
            idx = rng.choice(len(pool), n, replace=False)
            rating = pool[idx]
            score = (-(rating - rating.mean()) / k * rounds
                     + rng.normal(0, sigma * np.sqrt(rounds), n)).round()
            place = np.argsort(np.argsort(score)) + 1
            out.append(data.Event(
                tid=1000 + i, division=div, name=f"E{i}", cls="elite", start=start,
                end=start + dt.timedelta(days=2), continent="America", rounds=rounds,
                ssa=62.0, par_per_hole=3.3, feet_per_hole=500.0, pdga=idx + 1,
                names=[str(p) for p in idx], rating=rating, score=score, place=place,
                round_ratings={int(p) + 1: [float(r)] * rounds for p, r in zip(idx, rating)}))
    data.add_features(out)
    return out


def test_baseline_recovers_the_truth_it_is_shown():
    evs = [e for e in _season(k=6.0, sigma=4.0) if e.division == "MPO"]
    c = next(c for c in models.candidates() if c.name == "baseline")
    c.fit(evs)
    assert abs(-1 / c.beta[0] - 6.0) < 0.6
    assert abs(c.sigma - 4.0) < 0.3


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
