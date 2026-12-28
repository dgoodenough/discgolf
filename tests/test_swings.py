"""Single-hole win-probability swings (dgpt/swings.py)."""
from __future__ import annotations

import json

import pytest

from dgpt import liveodds, swings


def row(t, pdga, thru, win, tid=1, div="MPO", name=None):
    return {"taken_at": f"2026-09-0{t[0]}T{t[1:]}", "tid": str(tid), "division": div,
            "pdga_number": str(pdga), "name": name or f"P{pdga}", "thru": str(thru),
            "rem": "1", "place": "1", "cur": "0", "win": str(win)}


def test_swing_is_the_move_across_one_of_the_players_own_holes():
    rows = [row("110:00", 7, 13, 0.20), row("110:05", 7, 13, 0.22),   # last at 13 is 0.22
            row("110:10", 7, 14, 0.61)]
    (s,) = swings.event_swings(rows)
    assert (s["hole"], s["from"], s["to"]) == (14, 0.22, 0.61)
    assert s["delta"] == pytest.approx(0.39)


def test_multi_hole_steps_are_skipped():
    rows = [row("110:00", 7, 13, 0.20), row("110:10", 7, 15, 0.70)]
    assert swings.event_swings(rows) == []


def test_small_moves_are_not_stories():
    rows = [row("110:00", 7, 13, 0.20), row("110:10", 7, 14, 0.21)]
    assert swings.event_swings(rows) == []


def test_ordered_by_size_both_directions():
    rows = [row("110:00", 1, 3, 0.5), row("110:10", 1, 4, 0.1),
            row("110:00", 2, 3, 0.2), row("110:10", 2, 4, 0.3)]
    out = swings.event_swings(rows)
    assert [s["pdga"] for s in out] == [1, 2]
    assert out[0]["delta"] < 0


def test_waits_for_the_whole_field():
    # the 2026 Cup feed listed players only once they teed off: the early wave
    # was priced against itself until the top seed appeared at 10:20
    rows = [row("110:00", 1, 1, 0.60), row("110:10", 1, 2, 0.20),
            row("110:20", 1, 2, 0.20), row("110:20", 2, 1, 0.70),
            row("110:30", 1, 3, 0.10), row("110:30", 2, 2, 0.80)]
    out = swings.event_swings(rows)
    assert all(s["hole"] != 2 or s["pdga"] != 1 for s in out)   # the phantom 60 -> 20
    assert {(s["pdga"], s["hole"]) for s in out} == {(1, 3), (2, 2)}


def test_hole_label():
    assert swings.hole_label(14) == "R1 · hole 14"
    assert swings.hole_label(19) == "R2 · hole 1"
    assert swings.hole_label(72) == "R4 · hole 18"


def test_merge_keeps_pruned_events_and_recomputes_live_ones():
    old = swings._ledger_rows("9", "MPO", "Old Event",
                              [{"pdga": 5, "name": "P5", "hole": 3, "from": .1, "to": .5,
                                "delta": .4, "at": "2026-08-01T00:00"}])
    stale = swings._ledger_rows("1", "MPO", "Live Event",
                                [{"pdga": 7, "name": "P7", "hole": 2, "from": .1, "to": .9,
                                  "delta": .8, "at": "2026-09-01T09:00"}])
    live = [row("110:00", 7, 13, 0.20), row("110:10", 7, 14, 0.61)]
    out = swings.merge(old + stale, live, {"1": "Live Event"})
    assert [(str(r["tid"]), r["hole"]) for r in out] == [("9", 3), ("1", 14)]


def test_payload_season_board_and_side_flag():
    led = swings._ledger_rows("1", "MPO", "A", [{"pdga": 7, "name": "P7", "hole": 14, "from": .2,
                                                 "to": .6, "delta": .4, "at": "2026-09-01T10:00"}])
    led += swings._ledger_rows("2", "MPO", "USDGC", [{"pdga": 8, "name": "P8", "hole": 72, "from": .2,
                                                      "to": 1.0, "delta": .8, "at": "2026-10-11T20:00"}])
    led += swings._ledger_rows("3", "MPO", "Last year", [{"pdga": 9, "name": "P9", "hole": 1, "from": 0,
                                                          "to": .9, "delta": .9, "at": "2025-10-11T20:00"}])
    p = swings.payload(led, 2026, side={2})
    assert [e["tid"] for e in p["mpo"]["events"]] == [2, 1]          # newest first
    assert [s["pdga"] for s in p["mpo"]["leaders"]] == [8, 7]        # 2025 is out
    assert p["mpo"]["leaders"][0]["side"] is True
    assert p["mpo"]["leaders"][0]["label"] == "R4 · hole 18"
    assert p["fpo"] == {"events": [], "leaders": []}


@pytest.fixture
def paths(monkeypatch, tmp_path):
    monkeypatch.setattr(swings, "LEDGER", tmp_path / "hole_swings.csv")
    monkeypatch.setattr(swings, "OUT", tmp_path / "swings.json")
    monkeypatch.setattr(liveodds, "HISTORY", tmp_path / "live_odds.csv")
    monkeypatch.setattr(swings, "_event_names", lambda ctx=None: {"1": "Test Open"})
    monkeypatch.setattr(swings, "_side_tids", lambda ctx=None: set())
    return tmp_path


def test_write_end_to_end_and_ledger_survives_pruning(paths):
    rows = [row("110:00", 7, 13, 0.20), row("110:10", 7, 14, 0.61)]
    with open(paths / "live_odds.csv", "w", newline="", encoding="utf-8") as f:
        import csv
        w = csv.DictWriter(f, fieldnames=liveodds.FIELDS)
        w.writeheader()
        w.writerows(rows)
    assert "1 in ledger" in swings.write()
    data = json.loads((paths / "swings.json").read_text())
    assert data["mpo"]["events"][0]["event"] == "Test Open"
    # the live history prunes the event; the ledger keeps it
    (paths / "live_odds.csv").write_text(",".join(liveodds.FIELDS) + "\n", encoding="utf-8")
    assert "1 in ledger" in swings.write()
    assert json.loads((paths / "swings.json").read_text())["mpo"]["leaders"][0]["hole"] == 14


def test_write_never_raises(paths, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("bad ledger")
    monkeypatch.setattr(swings, "merge", boom)
    assert swings.write().startswith("hole swings: skipped")
