"""The season lab (dgpt/lab/season.py) and the season-long share it fits."""
from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from dgpt import scoremodel
from dgpt.lab import season

PLAIN = scoremodel.ScoreModel(points_per_stroke={"MPO": 6.0, "FPO": 6.0}, spread_level=4.0)


def _model(share):
    return dataclasses.replace(PLAIN, season_share={"MPO": share, "FPO": share})


def _totals(model, sims=40000, rounds=4):
    """Two events in each of `sims` seasons, for two players."""
    rng = np.random.default_rng(0)
    r = np.array([1000.0, 1030.0])
    levels = model.season_levels(rng, "MPO", r, sims)
    return [scoremodel.scores(rng, (sims, 2), 0.0, model.spread("MPO", r, rounds), levels, rounds) for _ in range(2)]


def test_the_share_ties_a_players_events_together_and_leaves_each_alone():
    a, b = _totals(_model(0.2))
    assert a.std(axis=0) == pytest.approx([8.0, 8.0], rel=0.02)          # 4 strokes x sqrt(4), as without it
    # share² x rounds of an event's variance repeats
    assert np.corrcoef(a[:, 0], b[:, 0])[0, 1] == pytest.approx(0.2 ** 2 * 4, abs=0.02)
    assert abs(np.corrcoef(a[:, 0], b[:, 1])[0, 1]) < 0.02               # nobody else's season


def test_some_of_every_event_is_always_new():
    a, b = _totals(_model(0.9))
    assert a.std(axis=0) == pytest.approx([8.0, 8.0], rel=0.02)
    assert np.corrcoef(a[:, 0], b[:, 0])[0, 1] == pytest.approx(1 - scoremodel.OWN_NOISE, abs=0.02)


def test_rounds_left_can_differ_by_player():
    model, rng = _model(0.2), np.random.default_rng(0)
    r, left = np.array([1000.0, 1000.0]), np.array([0.0, 2.0])           # one is in the clubhouse
    levels = model.season_levels(rng, "MPO", r, 20000)
    s = scoremodel.scores(rng, (20000, 2), np.array([-5.0, 0.0]), model.spread("MPO", r, left), levels, left)
    assert (s[:, 0] == -5.0).all()
    assert s[:, 1].std() == pytest.approx(4 * np.sqrt(2), rel=0.03)


def test_the_model_says_so():
    assert PLAIN.season_levels(np.random.default_rng(0), "MPO", np.ones(3), 2) is None
    assert "season" not in PLAIN.signature() and "season_share" not in PLAIN.bundle("MPO")
    on = _model(0.2)
    assert on.signature() != PLAIN.signature() and on.bundle("FPO")["season_share"] == 0.2
    assert len(on.notes()) == len(PLAIN.notes()) + 1


def _season(share, n_events=16, n=60, seed=3):
    """Synthetic events with `share` of the spread lasting the season."""
    from tests.test_lab import _season as base
    evs = [e for e in base(n_events=n_events, n=n) if e.division == "MPO"]
    rng = np.random.default_rng(seed)
    level = rng.normal(0, 1, 200) * share * 4.0
    for e in evs:
        own = 4.0 * np.sqrt(e.rounds * (1 - share ** 2 * e.rounds))
        e.score = -(e.rating - e.rating.mean()) / 6 * e.rounds + level[e.pdga] * e.rounds + rng.normal(0, own, e.n)
        e.place = np.argsort(np.argsort(e.score)) + 1
    return evs


@pytest.mark.parametrize("share", [0.0, 0.3])
def test_the_lab_recovers_the_share(share):
    got = season.share(season.misses(_season(share), PLAIN), boot=20)[0]
    assert got == pytest.approx(share, abs=0.09)


def test_a_replayed_season_covers_what_it_should():
    evs = _season(0.3)
    afresh = season.replay(evs, PLAIN, "MPO", 2026)
    whole = season.replay(evs, _model(0.3), "MPO", 2026)
    assert whole["cover80"] > afresh["cover80"]
    assert 0.65 <= whole["cover80"] <= 0.95


def test_shipped_model_carries_a_share(shipped_model):
    assert set(scoremodel.LIVE.season_share) == {"MPO", "FPO"}
    assert "season-long share" in scoremodel.LIVE.signature()


def test_who_does_not_come_back_is_recovered():
    from dgpt import availability
    rng = np.random.default_rng(4)
    n, truth = 6000, (-2.5, -0.4, -3.0)
    rating, usual = rng.normal(1020, 15, n), rng.uniform(0.1, 1.0, n)
    q = availability.Model(1000.0, 150.0, away={"MPO": truth}).leaves("MPO", rating, usual)
    gone, missed_all = rng.random(n) < q, (1 - usual) ** 8
    came = ~gone & (rng.random(n) > missed_all)
    like = np.log(np.where(came, 1 - missed_all, np.maximum(missed_all, 1e-12)))
    got = season.fit_gone([(rating, usual, like, came)], "MPO")
    assert got == pytest.approx(truth, abs=0.4)


def test_the_card_list_only_speaks_for_the_seasons_it_names():
    assert season._cards([{"season": 2025}]) == set()
    assert season._cards([{"season": season.CARDS_FROM}]) is None
