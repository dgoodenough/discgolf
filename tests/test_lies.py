"""The lie on the hole being played (dgpt/lies.py) and its use in the live
projection (ScoreModel.lies, off as shipped).

What PDGA's PlayerThrowStatus holds was read off finished cards, where
ThrowCount equals the hole's score on every one. None was captured mid-hole, so
the tests that matter most are the ones that hold everything unfamiliar to
exactly today's forecast.
"""
from __future__ import annotations

import json
from dataclasses import replace

import numpy as np
import pytest

from dgpt import lies, live_api, liereplay, scoremodel, sideodds, simulate
from dgpt.throws import Throw
from tests.conftest import SHIPPED_MODEL, event_payload, load_payload, row

TID = 900003
PARS = [3, 4, 3, 4, 5, 3, 3, 4, 3, 3, 4, 3, 4, 5, 3, 3, 4, 3]
WITH_LIES = replace(scoremodel.MODEL_2026, lies=True)


def status(hole=10, count=1, throws=1, zone=3, **over) -> dict:
    return {"ThrowCount": count, "ThrowOrdinal": throws, "ZoneID": zone, "Distance": None,
            "DistanceToTarget": None, "DropZoneID": None, "DropDistanceToTarget": None,
            "HoleOrdinal": hole, "HolePar": PARS[hole - 1], "HoleLabel": str(hole),
            "HoleLength": 350, **over}


def card(pdga: int, scores: list[int], throw_status=None, **over) -> dict:
    """A round-sheet row with hole scores, as PDGA serves one mid-round."""
    r = row(pdga, f"P{pdga}", 1000, round_to_par=sum(s - p for s, p in zip(scores, PARS)),
            played=len(scores), running_place=1)
    r.update(Holes=18, Pars=",".join(map(str, PARS + [3] * 18)), Completed=int(len(scores) == 18),
             HoleScores=[str(s) for s in scores] + [""] * (18 - len(scores)),
             PlayerThrowStatus=throw_status, **over)
    return r


NINE = PARS[:9]                        # even par through nine: hole 10 (par 3) is next
SHEET = {"layouts": [{"Units": "Feet"}]}


def read(throw_status, scores=NINE, **over):
    return lies.read(card(1, scores, throw_status, **over), SHEET)


# ----------------------------------------------------------- reading a status

def test_reads_the_lie_on_the_hole_in_play():
    assert read(status(zone=3, DistanceToTarget=5)) == lies.Lie(1, 3, 5.0, 3, 350.0, 1)


def test_metric_layouts_are_read_in_feet():
    got = lies.read(card(1, NINE, status(HoleLength=100)), {"layouts": [{"Units": "Meters"}]})
    assert got.length == pytest.approx(328.084)
    assert lies.read(card(1, NINE, status()), {}).length is None      # unit unknown


def test_a_scored_hole_is_old_news():
    """The status goes on showing the last throw after the hole is scored."""
    assert read(status(hole=9, zone=5, count=3, throws=3)) is None
    assert read(status(hole=9, zone=3, count=2, throws=2)) is None
    assert read(status(hole=18, zone=5, count=3, throws=3), PARS) is None


def test_every_captured_status_is_old_news():
    """All 200-odd in the captured sheets sit on finished cards."""
    seen = 0
    for name in ("round_100195_MPO_1", "round_100195_MPO_3", "round_97341_FPO_1"):
        sheet = load_payload(name)
        for s in sheet["scores"]:
            if s.get("PlayerThrowStatus"):
                seen += 1
                t = s["PlayerThrowStatus"]
                assert str(t["ThrowCount"]) == s["HoleScores"][t["HoleOrdinal"] - 1]
                assert lies.read(s, sheet) is None
    assert seen > 100


def test_a_throw_that_went_in_before_the_score_is_posted():
    lie = read(status(zone=5, count=2, throws=2))
    assert lie.zone == lies.TARGET and lies.worth("MPO", lie) == (0.0, 0.0, 0.0)


def test_penalties_are_in_the_count_and_never_added_again():
    ob = status(zone=6, count=2, throws=1, DropZoneID=1)
    assert read(ob)[:2] == (2, 1)                          # two strokes, played from the fairway
    assert read({**ob, "DropZoneID": 10})[:2] == (2, 10)
    assert read({**ob, "DropZoneID": None})[:2] == (2, 6)  # drop not reported yet
    # an out-of-bounds whose penalty is not in the count: not a state we know
    assert read({**ob, "ThrowCount": 1}) is None


@pytest.mark.parametrize("bad", [
    None, [], {}, "3", {"ZoneID": 3},
    status(zone=99), status(zone=None), status(zone=0), status(zone=9),
    status(count=0), status(count=None), status(throws=2, count=1), status(count=40, throws=40),
    status(hole=11), {**status(), "HoleOrdinal": 0},
    {**status(), "HoleOrdinal": 40}, {**status(), "HolePar": 5}, {**status(), "HolePar": "x"},
    status(DistanceToTarget=400), status(DistanceToTarget="near"), status(DistanceToTarget=-3),
    status(DropZoneID=5), status(DropZoneID="?"), status(count=1.5),
    status(count=float("nan")), status(count=float("inf")),
])
def test_anything_unrecognised_is_no_lie(bad):
    assert read(bad) is None


def test_a_row_that_disagrees_with_itself_is_no_lie():
    good = card(1, NINE, status())
    assert lies.read(good, SHEET)
    for change in ({"Played": 10}, {"RoundtoPar": 1}, {"HoleScores": None}, {"Pars": ""},
                   {"HoleScores": good["HoleScores"][:9]}, {"Completed": 1}, {"Holes": None}):
        assert lies.read({**good, **change}, SHEET) is None, change


def test_a_shotgun_start_wraps_round_to_hole_one():
    r = card(1, [], status(hole=1))
    r.update(HoleScores=[""] * 17 + ["3"], Played=1, RoundtoPar=0)
    assert lies.read(r, SHEET) is not None


# ------------------------------------------------------------ what it is worth

def test_five_feet_beats_the_woods():
    near, c2, fair, woods = (lies.worth("MPO", lies.Lie(1, zone, feet, 3, 350, 1))
                             for zone, feet in ((3, 5), (4, None), (1, None), (2, None)))
    assert 1.0 <= near.strokes < c2.strokes < fair.strokes < woods.strokes
    assert near.variance < woods.variance and near.share < woods.share <= 1


def test_every_lie_the_archive_knows_has_a_worth():
    for division in scoremodel.DIVISIONS:
        for zone in lies.LIES - {7, 11, 12}:          # hazards, penalties, lost discs: rare
            for par in (3, 4, 5, 6):
                w = lies.worth(division, lies.Lie(1, zone, None, par, None, 1))
                assert w.strokes >= 1 and w.variance >= 0 and 0 <= w.share <= 1


def test_the_table_is_fitted_from_throws():
    """Two holes a card: parked then in, or off the fairway, back and in."""
    a, b = [Throw(3), Throw(5)], [Throw(6, strokes=1, drop_zone=2), Throw(3), Throw(5)]
    card_row = ({"division": "MPO"}, [a, b], [3, 3], [350.0, 350.0], [2, 4])
    table = lies.tally([card_row] * 40).table()
    assert table["MPO", "3", "", "", "", ""] == (80, 1.0, 0.0)
    assert table["MPO", "9", "", "", "", ""][1] == pytest.approx(3.0)       # 2 and 4
    assert table["MPO", "2", "", "", "", ""][1] == pytest.approx(2.0)       # the drop
    assert table["MPO", "6", "", "", "", ""][1] == pytest.approx(2.0)       # drop not known


def test_distances_are_learned_only_from_cards_that_give_them_for_misses():
    made, missed = [Throw(3, 25), Throw(5)], [Throw(3), Throw(3), Throw(5)]
    logged = [Throw(3, 25), Throw(3, 4), Throw(5)]
    hush = lies.tally([({"division": "MPO"}, [made, missed, missed], [3] * 3, [350.0] * 3, [2, 3, 3])] * 40)
    assert ("MPO", "3", "21-33", "", "", "") not in hush.sums
    full = lies.tally([({"division": "MPO"}, [made, logged, logged], [3] * 3, [350.0] * 3, [2, 3, 3])] * 40)
    assert full.sums["MPO", "3", "21-33", "", "", ""][0] == 40     # judged on the other holes


# ------------------------------------------------------------- the score model

def test_off_or_without_a_lie_the_model_answers_as_before():
    rtg, rem = np.array([1040.0, 1000.0, 960.0]), np.array([1.0, 0.5, 1 / 18])
    standing = scoremodel.Standing.of(3, {1: (-1.0, 0.1, 0.0)})
    for model in (scoremodel.MODEL_2026, SHIPPED_MODEL):
        want = model.remaining("MPO", rtg, 1000.0, rem)
        if model.live_spread is None:
            np.testing.assert_array_equal(want, (model.expected("MPO", rtg, 1000.0, rem), model.spread("MPO", rtg, rem)))
        on = replace(model, lies=True)
        for got in (model.remaining("MPO", rtg, 1000.0, rem, standing),
                    on.remaining("MPO", rtg, 1000.0, rem, None)):
            assert all(np.array_equal(g, w) for g, w in zip(got, want))
        got = on.remaining("MPO", rtg, 1000.0, rem, standing)
        for g, w in zip(got, want):
            assert g[1] != w[1] and np.array_equal(g[[0, 2]], w[[0, 2]])


def test_a_tee_lie_moves_nothing_and_a_holed_one_finishes_the_hole():
    rtg, rem = np.array([1030.0, 1030.0]), np.array([1 / 18, 1 / 18])
    s = scoremodel.Standing.of(2, {0: (0.0, 1.0, 1.0), 1: (-1.0, 0.0, 0.0)})
    mu, sd = WITH_LIES.remaining("MPO", rtg, 1000.0, rem, s)
    assert mu[0] == pytest.approx(WITH_LIES.expected("MPO", 1030.0, 1000.0, 1 / 18))
    assert mu[1] == -1.0 and sd[1] == 0.0


def test_the_switch_ships_off_and_names_itself_when_on():
    assert SHIPPED_MODEL.lies is False
    assert "lies" not in SHIPPED_MODEL.signature()
    assert replace(SHIPPED_MODEL, lies=True).signature() == SHIPPED_MODEL.signature() + "; lies on the hole in play"


# --------------------------------------------------------------- end to end

def _serve(fake_api, rows: list[dict]) -> None:
    fake_api.event(TID, event_payload("Test Live Open", 1, [("MPO", 1)]))
    fake_api.round(TID, "MPO", 1, {"scores": rows, **SHEET})


def _field(first) -> list[dict]:
    """Ten players level through nine, the first with a throw status."""
    return [card(5001 + i, NINE, first if i == 0 else None) for i in range(10)]


def _odds(fake_api, monkeypatch, rows, model):
    monkeypatch.setattr(scoremodel, "LIVE", model)
    _serve(fake_api, rows)
    stats, _, _ = sideodds._event_stats(TID, "MPO", 4000, np.random.default_rng(3))
    return stats


def test_live_field_carries_the_lie_and_changes_nothing_else(fake_api):
    _serve(fake_api, _field(status()))
    with_lie = live_api.live_field(TID, "MPO")
    _serve(fake_api, _field(None))
    without = live_api.live_field(TID, "MPO")
    assert with_lie[5001].pop("lie").zone == 3
    assert with_lie == without and "lie" not in without[5001]


def test_odds_move_with_the_lie_only_when_switched_on(fake_api, monkeypatch):
    today = _odds(fake_api, monkeypatch, _field(None), scoremodel.MODEL_2026)
    parked = _field(status(zone=3, DistanceToTarget=5))
    assert _odds(fake_api, monkeypatch, parked, scoremodel.MODEL_2026) == today
    near = _odds(fake_api, monkeypatch, parked, WITH_LIES)[5001]
    woods = _odds(fake_api, monkeypatch, _field(status(zone=6, count=2, DropZoneID=2)), WITH_LIES)[5001]
    assert near["win"] > today[5001]["win"] > woods["win"]
    for key in ("cur", "thru", "rem", "place"):            # what the site shows
        assert near[key] == woods[key] == today[5001][key]


@pytest.mark.parametrize("junk", [{"ZoneID": 3}, status(zone=99), status(hole=9, zone=5, count=3, throws=3)])
def test_unrecognised_throws_give_exactly_todays_odds(fake_api, monkeypatch, junk):
    today = _odds(fake_api, monkeypatch, _field(None), scoremodel.MODEL_2026)
    assert _odds(fake_api, monkeypatch, _field(junk), WITH_LIES) == today


def test_a_broken_table_gives_exactly_todays_odds(fake_api, monkeypatch, capsys):
    today = _odds(fake_api, monkeypatch, _field(None), scoremodel.MODEL_2026)

    def broken():
        raise FileNotFoundError("lie_strokes.csv")
    monkeypatch.setattr(lies, "table", broken)
    assert _odds(fake_api, monkeypatch, _field(status()), WITH_LIES) == today
    assert "lies left out" in capsys.readouterr().out


def test_the_season_simulation_uses_it_too(tiny_world, fake_api, monkeypatch):
    """Round 2 of the tiny world's live event, its leader with a throw to go."""
    url = next(u for u in fake_api.envelopes if f"TournID={tiny_world.live_tid}" in u and "Round=2" in u)

    def run(throw_status, model):
        monkeypatch.setattr(scoremodel, "LIVE", model)
        live_api._memo.clear()
        rows = fake_api.envelopes[url]["data"]["scores"]
        r = next(r for r in rows if r["PDGANum"] == tiny_world.star)
        scores = list(NINE)
        scores[1] += int(r["RoundtoPar"])                  # the holes that make their score
        r.update({k: v for k, v in card(tiny_world.star, scores, throw_status).items()
                  if k in ("Holes", "Pars", "Completed", "HoleScores", "PlayerThrowStatus")})
        return simulate.run("MPO", n_sims=1500, seed=4).live_stats[tiny_world.live_tid]

    today = run(None, WITH_LIES)
    assert run(status(), scoremodel.MODEL_2026) == today == run({"ZoneID": "?"}, WITH_LIES)
    near, woods = run(status(zone=3), WITH_LIES), run(status(zone=2, count=3, throws=3), WITH_LIES)
    star = tiny_world.star
    assert near[star]["mean_place"] < woods[star]["mean_place"]
    assert near[star]["cur"] == woods[star]["cur"] and near[star]["thru"] == woods[star]["thru"]


# ---------------------------------------------------------------- the replay

def test_the_replay_stops_a_card_where_the_clock_does():
    hole = [Throw(6, strokes=1, drop_zone=1), Throw(3, 12), Throw(5)]
    f = liereplay.Final("1", "MPO", "2026-01-01", "2026-01-02", np.array([1000.0, 1000.0]),
                        np.array([-2.0, 0.0]), np.array([-liereplay.PACE, 0.0]), [[3] * 18] * 2,
                        [[350.0] * 18] * 2, [[4] * 18] * 2, [[hole] * 18, [[]] * 18], np.array([True, False]))
    cur, rem, where = liereplay.freeze(f, 4.4)
    assert cur.tolist() == [-2 + 5, 4] and rem.tolist() == [13 / 18, 14 / 18]
    assert where == [lies.Lie(2, 1, None, 3, 350.0, 1), None]     # no distance: a live putt has none
    # two throws in on the clock is still only two, however many they went on to need
    assert liereplay.freeze(f, 4.7)[2][0] == lies.Lie(3, 3, None, 3, 350.0, 2)
    cur, rem, where = liereplay.freeze(f, 4.9)                    # and after three they are in
    assert where[0] is None and rem[0] == 12 / 18
    cur, rem, where = liereplay.freeze(f, 30)
    assert cur.tolist() == f.total.tolist() and not rem.any() and where == [None, None]


def test_win_odds_by_integration():
    p = liereplay.win_odds(np.array([0.0, 0.0, 1.0]), np.array([1.0, 1.0, 2.0]))
    draws = np.random.default_rng(0).normal([0, 0, 1], [1, 1, 2], (200_000, 3)).argmin(axis=1)
    assert p == pytest.approx(np.bincount(draws) / 200_000, abs=0.005)


# ------------------------------------------------------ checking saved sheets

def test_the_check_reads_saved_sheets_in_order(tmp_path):
    def save(stamp, *rows):
        (tmp_path / f"round_1_MPO_1.{stamp}.json").write_text(json.dumps({"data": {"scores": rows, **SHEET}}))
    save("20270301T100000Z", card(1, NINE, status(zone=2)), card(2, NINE, status(zone=99)),
         card(3, NINE, status(count=4, throws=4)))
    save("20270301T100500Z", card(1, NINE + [3], status(count=3, throws=3, zone=5)), card(3, NINE + [2], None))
    text = "\n".join(lies.check(tmp_path))
    assert "5 readings of a player mid-round, 3 with a throw" in text
    assert "holes later scored: 2, at odds with the lie: 1" in text
    assert "player 3 hole 10: scored 2" in text and "not read, zone 99" in text
