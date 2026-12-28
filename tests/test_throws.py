"""The throw feed: reading a card, its compact form, and what never gets written."""
import csv

import pytest

from dgpt import archive, throws
from dgpt.throws import Throw


def raw(n, zone, feet=None, pen=0, kind=None, drop=None, drop_feet=None):
    return {"scoreOrdinal": n, "penaltyCount": pen, "liveScoreThrow": {
        "throwId": 1, "zoneId": zone, "distanceToTarget": feet, "penaltyType": kind,
        "dropZoneId": drop, "dropDistanceToTarget": drop_feet}}


def hole(n, score, *got):
    return {"liveLayoutDetail": {"holeOrdinal": n, "par": 3, "length": 300},
            "liveHoleScore": {"score": score} if score else None, "holeThrows": list(got)}


BIRDIE = hole(1, 2, raw(1, 3, 12), raw(2, 5))
OB = hole(2, 4, raw(1, 6, pen=1, drop=3, drop_feet=30), raw(3, 3, 5), raw(4, 5))


def test_a_card_adds_up_and_survives_its_compact_form():
    state, got = throws.card({"scoreThrows": [OB, BIRDIE]})      # hole order comes from the ordinal
    assert state == "full"
    assert got[1][0] == Throw(6, None, 1, "", 3, 30) and got[1][0].lie == (3, 30)
    assert throws.encode(got) == "3:12 5|6+1>3:30 3:5 5"
    assert throws.decode(throws.encode(got)) == got
    odd = [[Throw(1, 200, 1, "ABANDONED", 9), Throw(5)], [], [Throw(5)]]
    assert throws.decode(throws.encode(odd)) == odd


def test_a_hole_that_does_not_add_up_is_left_empty():
    wrong = hole(3, 5, raw(1, 3, 12), raw(2, 5))
    unfinished = hole(4, 3, raw(1, 1))
    state, got = throws.card({"scoreThrows": [BIRDIE, wrong, unfinished]})
    assert state == "part" and [len(h) for h in got] == [2, 0, 0]
    assert throws.card({"scoreThrows": [hole(1, 3)]}) == ("none", [])


def test_a_failed_card_writes_nothing_for_the_event(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "ROOT", tmp_path)
    folder = tmp_path / "2026"
    archive._append(folder / "rounds.csv", ["tournament_id", "division", "round", "pdga_number", "status"], [
        {"tournament_id": t, "division": "MPO", "round": 1, "pdga_number": p, "status": s}
        for t, p, s in ((1, 10, "scored"), (1, 11, "scored"), (2, 12, "scored"), (2, 13, "wd"))])
    monkeypatch.setattr(throws.live_api, "fetch_round", lambda t, d, r: {
        "scores": [{"PDGANum": p, "ScoreID": p} for p in (10, 11, 12, 13)]})
    down = {11}

    def fetch(i):
        if i in down:
            raise RuntimeError("down")
        return {"scoreThrows": [BIRDIE]}
    monkeypatch.setattr(throws, "fetch", fetch)
    assert throws.collect(2026) == {"full": 1, "failed events": 1}
    down.clear()
    assert throws.collect(2026) == {"full": 2}
    with open(folder / "throws.csv", newline="") as f:
        assert [(r["tournament_id"], r["pdga_number"]) for r in csv.DictReader(f)] == [
            ("2", "12"), ("1", "10"), ("1", "11")]
    assert throws.collect(2026) == {}


@pytest.mark.parametrize("text", ["", "|"])
def test_empty_cards(text):
    assert all(not h for h in throws.decode(text))
