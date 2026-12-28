"""The offseason model levers (notes/MODEL_IDEAS.md items 1 and 2, and the
record against rating from §3). Since 2026-12-27 the pipeline ships with the
rating-dependent spread and the rating lag ON; the suite runs the 2026 model
(both off, tests/conftest.py _reference_model), and off means byte-identical
to the model that published 2026.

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


def test_the_pipeline_ships_spread_by_rating_and_the_rating_lag():
    from dgpt import record
    from tests.conftest import SHIPPED_LEVERS
    assert SHIPPED_LEVERS["SD_BY_RATING"] is simulate.SD_SHAPE_2026
    assert SHIPPED_LEVERS["RATING_RECORD"] is record.WEIGHT
    assert SHIPPED_LEVERS["ROUND_SD"] == 4.5
    assert season2027.RATING_DRIFT is None


def test_the_suite_runs_the_2026_model_unless_asked():
    assert simulate.SD_BY_RATING is None and simulate.RATING_RECORD is None
    assert simulate.ROUND_SD == 4.2
    assert simulate.player_sd("MPO", [1000.0]) is None
    assert list(simulate.draw_ratings("MPO", [1, 2], [1000, 990])) == [1000.0, 990.0]


def test_the_shipped_model_runs_end_to_end(tiny_world, shipped_model):
    from dgpt import export, record
    import json
    res = _sim(tiny_world)
    assert np.all(np.isfinite(res.p_cup_win)) and res.p_cup_win.sum() == pytest.approx(1.0)
    export.export(res)
    b = json.loads((export.DOCS_DATA / "mpo.json").read_text(encoding="utf-8"))
    assert b["meta"]["rating_record"] == record.WEIGHT["MPO"]
    assert b["meta"]["sd_shape"] == simulate.SD_SHAPE_2026["MPO"]
    assert b["meta"]["round_sd"] == 4.5
    assert all("model_rating" in p for p in b["players"])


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
    monkeypatch.setattr(simulate, "RATING_RECORD", record.WEIGHT)


def test_record_shifts_the_drawn_rating_by_the_lab_weights(monkeypatch):
    from dgpt import record
    _records(monkeypatch, {"MPO": {1: {"lag_0_60": -2.0}, 2: {"premium": 1.0, "lag_60_180": 1.0}}})
    got = simulate.draw_ratings("MPO", [1, 2, 3], [1000.0, 1000.0, 1000.0])
    w, k = record.WEIGHT["MPO"], simulate.RATING_PTS_PER_STROKE["MPO"]
    assert got[0] == pytest.approx(1000 + 2.0 * w["lag_0_60"] * k)   # beat the rating lately
    assert got[1] == pytest.approx(1000 - w["lag_60_180"] * k)        # premium carries 0
    assert w["premium"] == 0.0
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
    assert project.RECORD_NOTE in project._experimental_notes()


def test_record_on_reaches_side_event_odds(monkeypatch):
    from dgpt import sideodds
    state = {p: {"cur": 0.0, "rem": 1.0, "place": 1, "rating": 1000, "name": str(p)} for p in (1, 2)}
    stats, _n, _u = sideodds._event_stats(1, "MPO", 4000, np.random.default_rng(3), state=state)
    assert abs(stats[1]["win"] - stats[2]["win"]) < 0.05
    _records(monkeypatch, {"MPO": {1: {"lag_0_60": -10.0}}, "FPO": {}})
    stats, _n, _u = sideodds._event_stats(1, "MPO", 4000, np.random.default_rng(3), state=state)
    assert stats[1]["win"] > stats[2]["win"] + 0.1
