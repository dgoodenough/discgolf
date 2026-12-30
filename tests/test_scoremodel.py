"""The score model (dgpt/scoremodel.py): the one the pipeline ships, the 2026
one the suite runs, and that a different one can be plugged in.

The suite runs MODEL_2026 unless a test asks for the shipped model
(tests/conftest.py). GOLDEN_* were computed by running these digests against
the code that published 2026 (commit 6b5bbb23). If one of them moves, the 2026
model itself changed, not just which model ships.
"""
from __future__ import annotations

import hashlib
import sys
from dataclasses import replace

import numpy as np
import pytest

from dgpt import guests, project, scoremodel, season2027, simulate, standings
from tests.test_project_2027 import N_SIMS as PROJ_SIMS
from tests.test_project_2027 import world  # noqa: F401  (fixture)

SIM_N = 400

GOLDEN_SIM = "23bdb6de733b1fe2"   # simulate.run on the tiny world, pre-lever code (means summed by chunk: 1e-12 off)
GOLDEN_PROJ = "59644eae0eb549c9"  # project.run on the 40-player world, pre-lever code


def _digest(arrays) -> str:
    h = hashlib.sha256()
    for a in arrays:
        h.update(np.ascontiguousarray(np.asarray(a, dtype=float)).tobytes())
    return h.hexdigest()[:16]


def _sim_digest(res) -> str:
    return _digest([res.mean_points, res.mean_rank, res.p_cut, res.p_field, res.p_first,
                    res.p_gmc, res.p_mvp, res.p_champ, res.p_cup_win, res.rank_hist,
                    res.strokes_hist, res.cutline])


def _proj_digest(res) -> str:
    return _digest([res.mean_points, res.mean_rank, res.p_first, res.p_cut, res.p_champ,
                    res.p_cup_win, res.rank_hist, res.strokes_hist, res.att_probs])


def _sim(tiny_world):
    standings.compute("MPO")
    return simulate.run("MPO", n_sims=SIM_N, chunk=200)


def _proj(world, division="MPO"):
    table, sched, _c, _o = world
    return project.run(season2027.DGPT, division, table, sched, n_sims=PROJ_SIMS, chunk=100)


FLAT = {d: {"center": 1000.0, "a": 1.0, "b": 0.0, "lo": 1.0, "hi": 1.0} for d in ("MPO", "FPO")}


def _use(monkeypatch, **changes):
    """Run the 2026 model with `changes` to it."""
    monkeypatch.setattr(scoremodel, "LIVE", replace(scoremodel.MODEL_2026, **changes))


def test_the_pipeline_ships_spread_by_rating_the_rating_lag_the_signals_and_4_5():
    from dgpt import record, signals
    from tests.conftest import SHIPPED_MODEL
    assert SHIPPED_MODEL.spread_shape is scoremodel.SHAPE_2026
    assert SHIPPED_MODEL.lag is record.WEIGHT
    assert SHIPPED_MODEL.signals is signals.WEIGHT
    assert SHIPPED_MODEL.spread_level == 4.5
    assert SHIPPED_MODEL is scoremodel.MODELS["live"]       # so the lab grades it


def test_the_skewed_draw_ships_switched_off():
    from tests.conftest import SHIPPED_MODEL
    assert SHIPPED_MODEL.skew is None and SHIPPED_MODEL.lean("MPO") == 0
    assert "skew" not in SHIPPED_MODEL.signature() and "skew" not in SHIPPED_MODEL.bundle("MPO")
    on = scoremodel.MODELS["skewed"]                        # what turning it on would run
    assert on == replace(SHIPPED_MODEL, skew=scoremodel.SKEW)
    assert on.signature() != SHIPPED_MODEL.signature() and on.bundle("FPO")["skew"] == scoremodel.SKEW["FPO"]
    assert len(on.notes()) == len(SHIPPED_MODEL.notes()) + 1


@pytest.mark.parametrize("share", [None, 0.27])
def test_a_skewed_total_keeps_its_average_and_spread_and_leans(share):
    m = replace(scoremodel.MODEL_2026, season_share=share and {"MPO": share, "FPO": share}, skew={"MPO": 0.6, "FPO": 0.5})
    rng, rated = np.random.default_rng(3), np.array([1000.0, 1040.0])
    spread = np.broadcast_to(m.spread("MPO", rated, 3), (2,))
    levels = m.season_levels(rng, "MPO", rated, 400_000)
    t = scoremodel.scores(rng, (400_000, 2), 5.0, spread, levels, 3, m.lean("MPO"))
    assert t.mean() == pytest.approx(5.0, abs=0.05)
    assert t.std() == pytest.approx(spread[0], rel=0.01)
    lean = (((t - t.mean()) / t.std()) ** 3).mean()
    assert lean == pytest.approx(2 * 0.6 ** 3, abs=0.03)     # the whole total's, however it is shared out


def test_a_player_with_nothing_left_keeps_the_score_they_have():
    m = replace(scoremodel.MODEL_2026, season_share={"MPO": 0.2, "FPO": 0.2}, skew={"MPO": 0.6, "FPO": 0.5})
    rng, rated, left = np.random.default_rng(1), np.array([1000.0, 1040.0, 1020.0]), np.array([0.0, 0.5, 0.0])
    for levels in (None, m.season_levels(rng, "MPO", rated, 500)):
        with np.errstate(all="raise"):
            t = scoremodel.scores(rng, (500, 3), np.array([-9.0, -8.0, -7.0]), m.spread("MPO", rated, left), levels, left, 0.6)
        assert (t[:, 0] == -9).all() and (t[:, 2] == -7).all() and t[:, 1].std() > 1


def test_odds_do_not_step_when_the_event_starts():
    """Drawn as an event to come, and as one in progress with nobody off the tee."""
    on = replace(scoremodel.MODEL_2026, skew={"MPO": 0.6, "FPO": 0.5})
    rated = np.linspace(1045, 985, 30)

    def favorite(model, started):
        rng, n = np.random.default_rng(2), 60_000
        if started:
            left, sd = model.remaining("MPO", rated, rated.mean(), np.full(30, 3.0))
            t = scoremodel.scores(rng, (n, 30), left, sd, skew=model.lean("MPO", "elite"))
        else:
            t = guests.scores(model, rng, "MPO", rated, np.ones((n, 30), bool), np.full(n, rated.mean()), 3, None, 30, "elite")
        return (t.argmin(axis=1) == 0).mean()
    assert favorite(on, True) == pytest.approx(favorite(on, False), abs=0.008)
    assert favorite(on, True) > favorite(scoremodel.MODEL_2026, True) + 0.02


def test_singles_and_the_cup_lean_started_or_not_and_doubles_never(tiny_world, world, monkeypatch):  # noqa: F811
    """The tiny world has all of them: an event in progress, one to come, doubles and the Cup."""
    seen, real = set(), scoremodel.scores

    def watched(rng, shape, expected, spread, levels=None, rounds=0.0, skew=0.0):
        by = sys._getframe(1)
        seen.add((by.f_code.co_name, skew))
        return real(rng, shape, expected, spread, levels, rounds, skew)
    monkeypatch.setattr(scoremodel, "scores", watched)
    _use(monkeypatch, skew={"MPO": 0.6, "FPO": 0.5})
    res = _sim(tiny_world)
    assert res.p_cup_win.sum() == pytest.approx(1.0)
    assert sum(p["win"] for p in res.live_stats[tiny_world.live_tid].values()) == pytest.approx(1.0, abs=0.01)
    # in progress, what was expected of them there, to come, and the Cup
    assert {f for f, k in seen if k == 0.6} == {"_draw_singles", "_live_projections", "scores", "_simulate"}
    assert {f for f, k in seen if not k} == {"_draw_doubles"}
    seen.clear()
    assert _proj(world, "FPO").p_cup_win.sum() == pytest.approx(1.0)
    assert {k for _, k in seen} == {0.0, 0.5}                 # its doubles has no teams yet


def test_a_doubles_event_nobody_has_paired_does_not_lean():
    on = replace(scoremodel.MODEL_2026, skew={"MPO": 0.6, "FPO": 0.5})
    rated, plays = np.linspace(1040, 990, 12), np.ones((50, 12), bool)
    draw = lambda m, cls: guests.scores(m, np.random.default_rng(4), "MPO", rated, plays, np.full(50, 1015.0), 3, None, 8, cls)
    assert (draw(on, "doubles") == draw(scoremodel.MODEL_2026, "doubles")).all()
    assert (draw(on, "elite") != draw(scoremodel.MODEL_2026, "elite")).all()


def test_the_narrower_live_spread_ships_switched_off():
    from tests.conftest import SHIPPED_MODEL
    assert SHIPPED_MODEL.live_spread is None and "live event" not in SHIPPED_MODEL.signature()
    on = replace(SHIPPED_MODEL, live_spread=scoremodel.LIVE_SPREAD)
    assert "live event's last round MPO 0.74" in on.signature()
    assert on.bundle("MPO") == SHIPPED_MODEL.bundle("MPO")      # the browser draws nothing live


def test_the_narrower_live_spread_is_only_what_is_left_of_an_mpo_event():
    off = scoremodel.MODEL_2026
    on = replace(off, live_spread={"MPO": 0.74})
    rated, left = np.full(7, 1010.0), np.array([4.0, 3.0, 2.0, 1.0, 0.5, 1 / 18, 0.0])
    ask = lambda m, div: m.remaining(div, rated, 1000.0, left)
    (mean, sd), (was_mean, was) = ask(on, "MPO"), ask(off, "MPO")
    assert (mean == was_mean).all() and sd[-1] == 0
    np.testing.assert_allclose((sd[:-1] / was[:-1]) ** 2, [1, 1, 0.87, 0.74, 0.74, 0.74])
    np.testing.assert_array_equal(ask(on, "FPO"), ask(off, "FPO"))
    np.testing.assert_array_equal(on.spread("MPO", rated, 1.0), off.spread("MPO", rated, 1.0))   # not started


def test_the_narrower_live_spread_moves_only_the_event_in_progress(tiny_world, monkeypatch):
    seen, real = {}, scoremodel.scores

    def watched(rng, shape, expected, spread, *a, **k):
        seen.setdefault(sys._getframe(1).f_code.co_name, []).append(np.array(spread, float))
        return real(rng, shape, expected, spread, *a, **k)
    monkeypatch.setattr(scoremodel, "scores", watched)
    _use(monkeypatch)
    off, was = _sim(tiny_world), seen.copy()
    seen.clear()
    _use(monkeypatch, live_spread={"MPO": 0.74})
    on = _sim(tiny_world)
    assert was.keys() == seen.keys()
    for name in was:
        same = all((a == b).all() for a, b in zip(was[name], seen[name]))
        assert same == (name != "_draw_singles"), name
    leader = lambda res: max(p["win"] for p in res.live_stats[tiny_world.live_tid].values())
    assert leader(on) > leader(off)


def test_with_a_lie_known_the_rest_of_the_round_is_narrower_too():
    standing = scoremodel.Standing.of(1, {0: (0.4, 0.3, 0.5)})
    ask = lambda **k: replace(scoremodel.MODEL_2026, lies=True, **k).remaining("MPO", np.array([1000.0]), 1000.0, np.array([0.5]), standing)[1][0] ** 2
    assert (ask(live_spread={"MPO": 0.74}) - 0.3) / (ask() - 0.3) == pytest.approx(0.74)


def test_a_skew_of_nothing_changes_nothing(tiny_world, world, monkeypatch):  # noqa: F811
    _use(monkeypatch, skew={"MPO": 0.0, "FPO": 0.0})
    assert _sim_digest(_sim(tiny_world)) == GOLDEN_SIM
    assert _proj_digest(_proj(world)) == GOLDEN_PROJ


def test_the_lab_grades_a_skewed_model_as_skewed():
    from dgpt.lab import backtest, models, tails
    from tests.test_lab import _season
    e = _season(n_events=3)[-1]
    p = models.Shipped("x", "x", (), model=replace(scoremodel.MODEL_2026, skew={"MPO": 0.6, "FPO": 0.5})).predict(e)
    plain = models.Prediction(p.mu, p.sd)
    lean, normal = (backtest._grade(e, q, np.random.default_rng(1)) for q in (p, plain))
    z = (e.score - e.score.mean() - e.rounds * p.mu) / (p.sd * np.sqrt(e.rounds))
    assert np.allclose(lean["ll_each"] - normal["ll_each"],
                       tails.loglik(z, "skewed", p.skew) - tails.loglik(z, "normal", 0.0), atol=1e-4)
    assert lean["winner"] != normal["winner"]


def test_the_suite_runs_the_2026_model_unless_asked():
    model = scoremodel.LIVE
    assert model is scoremodel.MODEL_2026
    assert model.spread_level == 4.2 and model.spread("MPO", [1000.0, 1060.0], 1) == 4.2
    assert list(model.ratings("MPO", [1, 2], [1000, 990])) == [1000.0, 990.0]


def test_expected_strokes_and_spread():
    m = scoremodel.MODEL_2026
    assert m.expected("MPO", 1012.0, 1000.0, 3) == pytest.approx(-6.0)   # 12 points, 6 a stroke, 3 rounds
    assert m.spread("FPO", 950.0, 4) == pytest.approx(8.4)                # grows with sqrt(rounds)


def test_another_model_can_be_plugged_in(tiny_world, world, monkeypatch):  # noqa: F811
    """A different idea of a score model needs no change outside itself: here
    ratings count for nothing, so everyone is as likely to win as anyone."""
    class RatingsDoNotMatter(scoremodel.ScoreModel):
        def expected(self, division, ratings, field, rounds):
            return 0.0 * super().expected(division, ratings, field, rounds)

    base_sim, base_proj = _sim(tiny_world), _proj(world)
    m = scoremodel.MODEL_2026
    monkeypatch.setattr(scoremodel, "LIVE", RatingsDoNotMatter(m.points_per_stroke, m.spread_level))
    sim, proj = _sim(tiny_world), _proj(world)
    top = int(np.argmax(base_proj.ratings))
    assert proj.p_cup_win[top] < base_proj.p_cup_win[top]
    assert _sim_digest(sim) != _sim_digest(base_sim)
    assert sim.p_cup_win.sum() == pytest.approx(1.0)


def test_the_lab_grades_every_model_as_it_would_run(monkeypatch):
    from dgpt.lab import models
    from tests.test_lab import _season
    e = _season(n_events=3)[-1]
    trial = replace(scoremodel.MODEL_2026, spread_level=5.0)
    monkeypatch.setitem(scoremodel.MODELS, "trial", trial)
    cands = {c.name: c for c in models.candidates()}
    assert {"model_live", "model_trial"} <= set(cands)
    published = cands["published"]; published.fit([e])
    as_run = models.Shipped("x", "x", (), model=scoremodel.MODEL_2026).predict(e)
    assert np.allclose(as_run.mu, published.predict(e).mu)      # the lab's 2026 reference is that model
    assert np.allclose(as_run.sd, published.predict(e).sd)
    assert np.allclose(cands["model_trial"].predict(e).sd, 5.0)


def test_the_shipped_model_runs_end_to_end(tiny_world, shipped_model):
    from dgpt import export, record
    import json
    res = _sim(tiny_world)
    assert np.all(np.isfinite(res.p_cup_win)) and res.p_cup_win.sum() == pytest.approx(1.0)
    export.export(res)
    b = json.loads((export.DOCS_DATA / "mpo.json").read_text(encoding="utf-8"))
    assert b["meta"]["rating_record"] == record.WEIGHT["MPO"]
    assert b["meta"]["sd_shape"] == scoremodel.SHAPE_2026["MPO"]
    assert b["meta"]["round_sd"] == 4.5
    assert all("model_rating" in p for p in b["players"])


def test_default_simulation_is_byte_identical(tiny_world):
    assert _sim_digest(_sim(tiny_world)) == GOLDEN_SIM


def test_default_projection_is_byte_identical(world):  # noqa: F811
    assert _proj_digest(_proj(world)) == GOLDEN_PROJ


def test_a_flat_shape_reproduces_the_flat_spread(tiny_world, world, monkeypatch):  # noqa: F811
    base_sim, base_proj = _sim_digest(_sim(tiny_world)), _proj_digest(_proj(world))
    _use(monkeypatch, spread_shape=FLAT)
    assert _sim_digest(_sim(tiny_world)) == base_sim
    assert _proj_digest(_proj(world)) == base_proj


def test_spread_by_rating_narrows_the_top_and_still_sums(world, monkeypatch):  # noqa: F811
    base = _proj(world)
    _use(monkeypatch, spread_shape=scoremodel.SHAPE_2026)
    on = _proj(world)
    sd = scoremodel.LIVE.spread("MPO", [960.0, 1000.0, 1040.0, 1060.0], 1)
    assert np.all(np.diff(sd) < 0) and sd[-1] < scoremodel.LIVE.spread_level < sd[0]
    assert _proj_digest(on) != _proj_digest(base)
    assert on.p_cup_win.sum() == pytest.approx(1.0)


# ------------------------------------------------- record against rating

def _records(monkeypatch, by_div):
    """Stand in for the archive: {division: {pdga: {component: strokes a round}}}."""
    from dgpt import record
    from dgpt.lab import lag

    def components(division, pdga_numbers, ratings, when=None):
        d = by_div.get(division, {})
        return {n: np.array([d.get(int(p), {}).get(n, 0.0) for p in pdga_numbers])
                for n in lag.RECORD_FEATURES}

    monkeypatch.setattr(record, "components", components)
    _use(monkeypatch, lag=record.WEIGHT)


def test_record_shifts_the_drawn_rating_by_the_lab_weights(monkeypatch):
    from dgpt import record
    _records(monkeypatch, {"MPO": {1: {"lag_0_60": -2.0}, 2: {"premium": 1.0, "lag_60_180": 1.0}}})
    got = scoremodel.LIVE.ratings("MPO", [1, 2, 3], [1000.0, 1000.0, 1000.0])
    w, k = record.WEIGHT["MPO"], scoremodel.LIVE.points_per_stroke["MPO"]
    assert got[0] == pytest.approx(1000 + 2.0 * w["lag_0_60"] * k)   # beat the rating lately
    assert got[1] == pytest.approx(1000 - (w["premium"] + w["lag_60_180"]) * k)
    assert got[2] == 1000.0                                            # no archived holes


def test_record_with_no_history_reproduces_the_default_draw(tiny_world, world, monkeypatch):  # noqa: F811
    """On, with nobody in the archive, every model rating is the rating: same
    numbers, same random draws."""
    base_sim, base_proj = _sim_digest(_sim(tiny_world)), _proj_digest(_proj(world))
    _records(monkeypatch, {"MPO": {}, "FPO": {}})
    assert _sim_digest(_sim(tiny_world)) == base_sim
    assert _proj_digest(_proj(world)) == base_proj


def test_record_on_lifts_a_player_who_beats_their_rating(tiny_world, monkeypatch):
    from dgpt import export
    import json
    base = _sim(tiny_world)
    mid = int(np.argsort(base.mean_rank)[len(base.mean_rank) // 2])
    pdga = base.pdga_numbers[mid]
    _records(monkeypatch, {"MPO": {pdga: {"lag_0_60": -12.0}}, "FPO": {}})
    on = _sim(tiny_world)
    assert on.mean_rank[mid] < base.mean_rank[mid]
    assert on.ratings == base.ratings                      # the shown rating is untouched
    export.export(on)
    b = json.loads((export.DOCS_DATA / "mpo.json").read_text(encoding="utf-8"))
    from dgpt import record
    assert b["meta"]["rating_record"] == record.WEIGHT["MPO"]
    row = next(p for p in b["players"] if p["pdga"] == pdga)
    assert row["model_rating"] > row["rating"]


def test_record_off_adds_nothing_to_the_bundle(tiny_world):
    from dgpt import export
    import json
    export.export(_sim(tiny_world))
    b = json.loads((export.DOCS_DATA / "mpo.json").read_text(encoding="utf-8"))
    assert "rating_record" not in b["meta"]
    assert not any("model_rating" in p for p in b["players"])


def test_record_on_reaches_the_projection_and_notes_itself(world, monkeypatch):  # noqa: F811
    table = world[0]
    top = max(table, key=lambda r: r["rating"])["pdga_number"]
    _records(monkeypatch, {"MPO": {top: {"lag_0_60": 3.0}}, "FPO": {}})
    res = _proj(world)
    i = res.pdga_numbers.index(top)
    assert res.model_ratings[i] < res.ratings[i]
    assert any("model rating" in n for n in scoremodel.LIVE.notes())
    assert scoremodel.MODEL_2026.notes() == []


def test_record_on_reaches_side_event_odds(monkeypatch):
    from dgpt import sideodds
    state = {p: {"cur": 0.0, "rem": 1.0, "place": 1, "rating": 1000, "name": str(p)} for p in (1, 2)}
    stats, _n, _u = sideodds._event_stats(1, "MPO", 4000, np.random.default_rng(3), state=state)
    assert abs(stats[1]["win"] - stats[2]["win"]) < 0.05
    _records(monkeypatch, {"MPO": {1: {"lag_0_60": -10.0}}, "FPO": {}})
    stats, _n, _u = sideodds._event_stats(1, "MPO", 4000, np.random.default_rng(3), state=state)
    assert stats[1]["win"] > stats[2]["win"] + 0.1
