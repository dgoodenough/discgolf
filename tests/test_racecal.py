"""Calibration of the in-play event-win odds (dgpt/racecal.py)."""
from __future__ import annotations

import pytest

from dgpt import racecal


def row(t, pdga, thru, win, tid=7, division="MPO"):
    return {"taken_at": f"2026-09-0{t}T00:00:00", "tid": str(tid), "division": division,
            "pdga_number": str(pdga), "name": str(pdga), "thru": str(thru), "rem": "0",
            "place": "1", "cur": "0", "win": str(win)}


ROWS = [row(1, 1, 0, 0.35), row(1, 2, 0, 0.65), row(1, 3, 0, 0.0),
        row(2, 1, 9, 0.0), row(2, 2, 9, 1.0),            # 3 is no longer written: at 0%
        row(3, 1, 18, 1.0), row(3, 2, 18, 0.0)]          # the result, not a forecast


def bundle(completed=True, places=((1, 1), (2, 2))):
    return {"schedule": [{"tid": 7, "name": "Open", "completed": completed}],
            "players": [{"pdga": p, "banked": [{"tid": 7, "place": k}]} for p, k in places]}


def by_band(ledger):
    return {r["band"]: (int(r["n"]), int(r["yes"]), int(r["players"])) for r in ledger}


def test_exact_calls_get_their_own_bands_and_the_result_is_not_graded():
    led = racecal.merge([], ROWS, {"mpo": bundle()})
    # winner 1 was called exactly 0% at block 2, and loser 2 exactly 100%
    assert by_band(led) == {"zero": (3, 1, 2), "3": (1, 1, 1), "6": (1, 0, 1), "one": (1, 0, 1)}


def test_an_unresolved_final_block_is_still_a_forecast():
    tied = [row(1, 1, 18, 0.5), row(1, 2, 18, 0.5)]   # all holes played, playoff to come
    assert by_band(racecal.merge([], tied, {"mpo": bundle()})) == {"5": (2, 1, 2)}


def test_the_result_beats_the_last_recorded_odds():
    # the recorder stopped before the finish, with the eventual loser ahead
    led = racecal.merge([], ROWS[:5], {"mpo": bundle()})
    assert {r["winner"] for r in led} == {"1"}


@pytest.mark.parametrize("b", [bundle(completed=False), bundle(places=((1, 1), (2, 1))), {}])
def test_undecided_events_are_not_graded(b):
    assert racecal.merge([], ROWS, {"mpo": b}) == []


def test_side_event_takes_its_winner_from_the_final_block():
    side = [{"tournament_id": 7, "name": "Side", "completed": True}]
    led = racecal.merge([], ROWS, {}, side)
    assert {(r["event"], r["winner"]) for r in led} == {("Side", "1")}


def test_a_pruned_event_keeps_its_rows_and_a_regrade_is_idempotent():
    led = racecal.merge([], ROWS, {"mpo": bundle()})
    assert racecal.merge(led, [], {"mpo": bundle()}) == led
    assert racecal.merge(led, ROWS, {"mpo": bundle()}) == led


def test_curve_sums_the_season_and_nothing_else():
    led = racecal.merge([], ROWS, {"mpo": bundle()})
    c = racecal.curve(led, 2026, "mpo")
    assert (c["outcome_players"], c["n_snapshots"], c["n_forecasts"]) == (1, 2, 6)
    assert c["zero"] == {"n": 3, "players": 2, "yes": 1, "yes_players": 1}
    assert [(b["lo"], b["p"], b["obs"]) for b in c["bins"]] == [(0.3, 0.35, 1.0), (0.6, 0.65, 0.0)]
    assert racecal.curve(led, 2027, "mpo") is None and racecal.curve(led, 2026, "fpo") is None
