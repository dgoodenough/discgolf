"""The offseason model levers (notes/MODEL_IDEAS.md items 1 and 2) are OFF by
default, and off means byte-identical to the model that published 2026.

GOLDEN_* were computed by running these digests against the code as it was
before the levers existed (commit 6b5bbb23). If one of them moves, a default
changed the published odds — that is the owner's call, not a refactor's.
"""
from __future__ import annotations

import hashlib

import numpy as np
import pytest

from dgpt import project, season2027, simulate, standings
from tests.test_project_2027 import N_SIMS as PROJ_SIMS
from tests.test_project_2027 import world  # noqa: F401  (fixture)

SIM_N = 400

GOLDEN_SIM = "e86388b6d0afa91d"   # simulate.run on the tiny world, pre-lever code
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
STILL = {"asof": "2026-11-10", **{d: {"k": 0.0, "mu": None, "sigma_a": 0.0, "sigma_b": 0.0,
                                      "center": 1000.0, "sigma_lo": 0.0, "sigma_hi": 0.0}
                                  for d in ("MPO", "FPO")}}


def test_levers_default_off():
    assert simulate.SD_BY_RATING is None
    assert season2027.RATING_DRIFT is None
    assert simulate.player_sd("MPO", [1000.0]) is None


def test_default_simulation_is_byte_identical(tiny_world):
    assert _sim_digest(_sim(tiny_world)) == GOLDEN_SIM


def test_default_projection_is_byte_identical(world):  # noqa: F811
    assert _proj_digest(_proj(world)) == GOLDEN_PROJ


def test_flat_sd_lever_reproduces_the_default_draw(tiny_world, world, monkeypatch):  # noqa: F811
    """The experimental branches consume the same random numbers in the same
    order: switched on with a flat shape they must land on the default."""
    base_sim, base_proj = _sim_digest(_sim(tiny_world)), _proj_digest(_proj(world))
    monkeypatch.setattr(simulate, "SD_BY_RATING", FLAT)
    assert _sim_digest(_sim(tiny_world)) == base_sim
    assert _proj_digest(_proj(world)) == base_proj


def test_still_drift_lever_reproduces_the_default_draw(world, monkeypatch):  # noqa: F811
    base = _proj_digest(_proj(world))
    monkeypatch.setattr(season2027, "RATING_DRIFT", STILL)
    assert _proj_digest(_proj(world)) == base


def test_sd_lever_on_narrows_the_top_and_still_sums(world, monkeypatch):  # noqa: F811
    base = _proj(world)
    monkeypatch.setattr(simulate, "SD_BY_RATING", simulate.SD_SHAPE_2026)
    on = _proj(world)
    sd = simulate.player_sd("MPO", [960.0, 1000.0, 1040.0, 1060.0])
    assert np.all(np.diff(sd) < 0) and sd[-1] < simulate.ROUND_SD < sd[0]
    assert _proj_digest(on) != _proj_digest(base)
    assert on.p_cup_win.sum() == pytest.approx(1.0)


def test_drift_lever_on_runs_and_notes_itself(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(season2027, "RATING_DRIFT", season2027.DRIFT_FIT_2026)
    res = _proj(world)
    assert np.all(np.isfinite(res.p_cup_win)) and res.p_cup_win.sum() == pytest.approx(1.0)
    assert season2027.DRIFT_NOTE in project._experimental_notes()


def test_sample_paths_shape_and_reversion():
    from dgpt import ratingdrift
    p = season2027.DRIFT_FIT_2026["MPO"]
    rng = np.random.default_rng(1)
    paths = ratingdrift.sample_paths(np.array([1060.0, 1000.0]), [0.5, 1.0], p, 20000, rng)
    assert [x.shape for x in paths] == [(20000, 2), (20000, 2)]
    m = paths[1].mean(axis=0)
    expect = p["mu"] + (np.array([1060.0, 1000.0]) - p["mu"]) * np.exp(-p["k"])
    assert np.allclose(m, expect, atol=0.3)
    # the top player's spread is the narrower one
    assert paths[1][:, 0].std() < paths[1][:, 1].std()
