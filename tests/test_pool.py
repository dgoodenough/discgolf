"""Players who weren't on tour last season (dgpt/pool.py, dgpt/guests.py)."""
import csv
import sys
import types

import numpy as np
import pytest

from dgpt import countries, eurofield, export, fields, guests, pool, poolnames, postseason, project, ratings, refresh, scoremodel, season2027, simulate, snapshot

from .test_rollover_2027 import pre  # noqa: F401
from . import world_2027 as w27


def _profiles(monkeypatch, tmp_path, rows):
    path = tmp_path / "pool" / "player_pool.csv"
    path.parent.mkdir(exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(poolnames.FIELDS)
        w.writerows(rows)
    monkeypatch.setattr(poolnames, "PATH", path)


# --------------------------------------------------- the fast way of drawing them

def _field(seed=3, c=60, n0=40, k=25):
    rng = np.random.default_rng(seed)
    n = n0 + k
    plays = np.concatenate([rng.random((c, n0)) < 0.7, rng.random((c, k)) < 0.1], axis=1)
    return rng, c, n0, n, plays, np.arange(c)[:, None]


def test_places_are_the_full_table_sort():
    rng, c, n0, n, plays, rows_ix = _field()
    scores = np.where(plays, rng.normal(size=(c, n)), np.inf)
    got, want = guests.places(scores, plays, rows_ix, n0), guests.places(scores, plays, rows_ix, n)
    assert (got[plays] == want[plays]).all()
    assert (got > plays.sum(axis=1)[:, None])[~plays].all()


def test_scores_have_the_same_mean_and_spread_as_the_full_draw():
    model, c, n0, n = scoremodel.LIVE, 40_000, 3, 5
    rtg = np.array([1040.0, 1010.0, 990.0, 1000.0, 1020.0])
    plays, avg = np.ones((c, n), dtype=bool), np.full(c, 1012.0)

    def draw(split):
        rng = np.random.default_rng(1)
        return guests.scores(model, rng, "MPO", rtg, plays, avg, 3, model.season_levels(rng, "MPO", rtg, c), split)
    a, b = draw(n0), draw(n)
    assert a.mean(axis=0) == pytest.approx(b.mean(axis=0), abs=0.15)
    assert a.std(axis=0) == pytest.approx(b.std(axis=0), rel=0.03)


def test_best_results_are_the_full_table_sort():
    rng, c, n0, n, _, _ = _field()
    stack = rng.random((c, n, 9)) * (rng.random((c, n, 9)) < 0.6)
    assert guests.best(stack, 4, n0) == pytest.approx(guests.best(stack, 4, n))


# --------------------------------------------------------------- how often

ROWS = [{"pdga_number": 1, "rating": 1005, "country": "US"}, {"pdga_number": 2, "rating": 1005, "country": "FI"},
        {"pdga_number": 3, "rating": 1030, "country": ""}]


def test_europeans_play_in_europe_and_now_and_then_a_us_major():
    events = [(0, "elite", ""), (1, "elite", "SE"), (2, "major", ""), (3, "elite", "FI")]
    g = pool.guests(ROWS, "MPO", events, 2026)
    came = sum(np.stack([d[k].sum(axis=0) for k in range(4)]) for d in
               (g.draw(np.random.default_rng(s), 20_000) for s in range(5))) / 100_000
    assert came[3, 1] > 3 * came[1, 1]               # their own country's stop most of all
    assert came[1, 1] > 5 * came[2, 1] > 0           # at home far more, but not only
    assert came[2, 1] > came[0, 1] > 0
    assert came[0, 0] > came[1, 0] > 0
    assert came[2, 0] > 2 * came[0, 0]               # a major's field is open wider
    assert came[0, 2] > came[0, 0]                   # better, so likelier; no country reads as American


def test_an_event_missed_makes_the_next_less_likely():
    events = [(0, "elite", "")]
    before, after = pool.guests(ROWS, "MPO", events, 2026), pool.guests(ROWS, "MPO", events, 2026, [("major", "")] * 6)
    assert (after.a / (after.a + after.b))[0] < (before.a / (before.a + before.b))[0]
    assert (after.joins < before.joins).all()


def test_the_old_turn_up_less_than_the_young(monkeypatch):
    from dgpt import ageest
    mids = {ROWS[0]["pdga_number"]: 55.0, ROWS[1]["pdga_number"]: 21.0}
    plain = pool.guests(ROWS, "MPO", [(0, "elite", "")], 2026)
    monkeypatch.setattr(ageest, "model_age", lambda n, *_: mids.get(n))
    aged = pool.guests(ROWS, "MPO", [(0, "elite", "")], 2026)
    share = [g.a / (g.a + g.b) for g in (plain, aged)]
    assert share[1][0] < share[0][0] and share[1][1] > share[0][1]
    assert aged.joins[0] < plain.joins[0] and aged.joins[1] > plain.joins[1]
    assert np.allclose(aged.a[2:], plain.a[2:])             # no age on file: nothing changes


def test_a_published_list_has_nobody_from_the_pool_on_it():
    g = pool.guests(ROWS, "MPO", [(0, "major", "")], 2026, closed=(0,))
    assert not g.draw(np.random.default_rng(0), 5000)[0].any()


# ------------------------------------------------------- names, off the ratings

def test_a_blank_never_wipes_a_name_or_country(tmp_path, monkeypatch):
    _profiles(monkeypatch, tmp_path, [(7, "Ann Li", "FI")])
    line = poolnames.save({7: ("", ""), 8: poolnames.profile({"first_name": " Bo", "last_name": "Ek ", "country": "Sweden"}),
                               9: poolnames.profile({"first_name": "Cy", "last_name": None, "country": None})})
    assert poolnames.load() == {7: ("Ann Li", "FI"), 8: ("Bo Ek", "SE"), 9: ("Cy", "")}
    assert line == "player pool: 3 profiles, 3 with a name, 2 with a country"


class Client:
    def player_statistics(self, *, year, division_code):
        return [{"pdga_number": i, "rating": 1000, "first_name": "P", "last_name": str(i), "country": "US"} for i in range(1, 61)]


def test_a_fresh_ratings_file_is_still_swept_once_for_the_names(tmp_path, monkeypatch):
    import dgpt.pdga_api as api
    calls = []
    monkeypatch.setattr(api, "PDGAClient", lambda: calls.append(1) or Client())
    monkeypatch.setattr(ratings, "RATINGS_FILE", tmp_path / "r" / "current_ratings.json")
    monkeypatch.setattr(ratings, "FETCH_STAMP", tmp_path / "r" / "stamp")
    monkeypatch.setattr(poolnames, "PATH", tmp_path / "r" / "player_pool.csv")
    for _ in range(3):
        monkeypatch.setattr(ratings, "_memo", None)
        ratings.refresh_if_stale()
    assert len(calls) == 1 and pool.people()[5] == ("P 5", "US")


# ------------------------------------------------------------ in the forecasts

@pytest.fixture
def pooled(pre, monkeypatch, tmp_path):  # noqa: F811
    """The 2027 preseason world plus three players who weren't in 2026."""
    real = ratings.current("MPO")
    extra = {900001: 1035, 900002: 1000, 900003: 940}
    monkeypatch.setattr(ratings, "current", lambda d: {**real, **extra} if d == "MPO" else {})
    _profiles(monkeypatch, tmp_path, [(900001, "New One", "US"), (900002, "New Two", "FI"), (900003, "Too Low", "US")])
    return pre


def test_they_are_rows_at_the_end_with_a_small_chance_of_playing(pooled):
    res = simulate.run("MPO", n_sims=2000, chunk=500)
    n0 = len(w27.MPO_PLAYERS)
    assert res.pdga_numbers[n0:] == [900001, 900002] and res.n0 == n0
    regular = [i for i, e in enumerate(res.events_meta) if e["cls"] not in ("playoff", "championship")]
    starts = res.att_probs[regular].sum(axis=0)
    assert 0 < starts[n0] < 0.5 * starts[:n0].min()
    assert res.p_first.sum() == pytest.approx(1.0)
    export.export(res)
    import json
    core, detail, full = (json.loads((export.DOCS_DATA / f).read_text(encoding="utf-8"))
                          for f in ("mpo.core.json", "mpo.detail.json", "mpo.json"))
    extra = [p for p in core["players"] if p.get("pool")]
    assert [(p["pdga"], p["country"]) for p in extra] == [(900001, "US"), (900002, "FI")]
    # their per-event numbers are in the second file, everyone else's in the first
    whole = {p["pdga"]: p for p in full["players"]}
    assert "att" in detail
    for k in set(export.DETAIL_POOL_FIELDS) & set(detail):      # no course shifts in this world
        assert detail[k] == {str(p["pdga"]): whole[p["pdga"]][k] for p in extra}
        assert not any(k in p for p in extra) and all(k in p for p in core["players"] if not p.get("pool"))


def test_the_record_keeps_only_those_with_a_chance():
    keep = types.SimpleNamespace(
        n0=1, in_pool=lambda i: i >= 1, names=["a", "b", "c"], pdga_numbers=[1, 2, 3], ratings=[1000] * 3,
        current_rank=[1, 2, 3], current_points=[0.0] * 3, events_meta=[], registered=np.zeros((0, 3), dtype=bool),
        **{k: np.array([0.0, 0.0, 0.01]) for k in ("p_champ", "p_cut", "p_gmc", "p_mvp", "p_mvp_qual", "p_first",
                                                  "p_cup_win", "mean_points", "mean_rank")})
    assert [r["pdga_number"] for r in snapshot._rows(keep, "MPO", 0, "2027-01-01", "t")] == [1, 3]


# ---------------------------------------------------------------- the EuroTour

def test_new_faces_are_a_set_number_however_many_there_are(monkeypatch):
    monkeypatch.setattr(eurofield, "seen", lambda s, d: {})
    known = 50

    def expected(new, cls):
        n = known + new
        f = eurofield.Field(2026, "MPO", list(range(n)), [980.0] * n, ["FI"] * n, new=np.arange(n) >= known)
        p = f.chance(cls, "FI")
        return p[:known].sum(), p[known:].sum(), p[known:].max()
    for cls in ("et_a", "et_nat"):
        ratio = eurofield.NEW_FACES["MPO"][cls]
        old, few, _ = expected(100, cls)
        old2, many, each = expected(1000, cls)
        assert old == pytest.approx(old2)
        assert few == pytest.approx(many) == pytest.approx(ratio * old)
        # with hardly any to choose from, none is likelier than if they had been there
        assert expected(2, cls)[2] <= old / known + 1e-9


def test_a_new_face_takes_nobodys_place_in_the_european_championships(monkeypatch):
    monkeypatch.setattr(eurofield, "seen", lambda s, d: {})
    alone = eurofield.Field(2026, "MPO", [1, 2], [1000, 990], ["FI", "FI"]).chance("et_champs")
    joined = eurofield.Field(2026, "MPO", [1, 2, 3], [1000, 990, 1010], ["FI"] * 3, new=[False, False, True]).chance("et_champs")
    assert joined[:2] == pytest.approx(alone)


def test_a_season_without_points_is_one_place_behind_the_last_who_scored():
    totals = np.array([[50.0, 0.0, 10.0, 0.0, 0.0], [0.0, 30.0, 0.0, 0.0, 0.0]])
    ranks = postseason.rank_of(totals, np.arange(2)[:, None], 5)
    assert postseason.rank_sum(ranks, totals).tolist() == [1 + 2, 3 + 1, 2 + 2, 3 + 2, 3 + 2]


def test_the_refresh_asks_nobody_elses_country(pooled, monkeypatch):
    asked = []
    monkeypatch.setattr(countries, "backfill", lambda pdgas: asked.extend(pdgas) or "")
    monkeypatch.setattr(sys, "argv", ["refresh", "--sims", "500", "--project-sims", "200"])
    refresh.main()
    assert len(asked) > 20 and not {900001, 900002} & set(asked)
