"""Every event's race, kept for the Event odds dropdown (dgpt/pastodds.py)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from dgpt import liveodds, oddslog, pastodds

ROW = {"cls": "elite", "start_date": "2026-05-01", "end_date": "2026-05-03", "completed": True}
POINTS = [{**ROW, "tournament_id": 7, "name": "Seven Open"},
          {**ROW, "tournament_id": 8, "name": "Eight Open", "start_date": "2026-06-01", "end_date": "2026-06-03"}]
SIDE = [{**ROW, "tournament_id": 9, "name": "No Points Classic", "cls": "odds_only"}]


def stat(win, place, thru=18, rem=2.0):
    return {"thru": thru, "rem": rem, "place": place, "cur": -1.0, "win": win, "mean_place": 2.0, "place_q": [1, 1, 2, 3, 4]}


@pytest.fixture
def play(monkeypatch, tmp_path):
    """play(tid, hhmm, {pdga: stat}) logs one block; play.build() draws them."""
    monkeypatch.setattr(oddslog, "LOG_DIR", tmp_path / "log")
    monkeypatch.setattr(liveodds, "OUT", tmp_path / "data" / "liveodds.json")

    def block(tid, hhmm, stats, division="MPO"):
        monkeypatch.setattr(liveodds, "_now", lambda: f"2026-05-02T{hhmm}:00.000+00:00")
        res = SimpleNamespace(live_stats={tid: stats}, pdga_numbers=[1, 2, 3], names=["Ann Á", "Bo", "Cy"])
        oddslog.record(res, division)
    block.build = lambda: pastodds.build(2026, POINTS, SIDE, pastodds.out_dir())
    block.read = lambda name: json.loads((pastodds.out_dir() / name).read_text(encoding="utf-8"))
    return block


def test_an_event_outlives_the_ones_after_it(play):
    for tid in (7, 8, 9):
        play(tid, "10:00", {1: stat(0.6, 1), 2: stat(0.4, 2), 3: stat(0.0, 90)})
        play(tid, "10:20", {1: stat(1.0, 1, 54, 0.0), 2: stat(0.0, 2, 54, 0.0), 3: stat(0.0, 90, 54, 0.0)})
    play.build()
    events = play.read("index.json")["events"]
    assert [(e["tid"], e.get("side", False), e["divs"], e["live"]) for e in events] == [
        (7, False, ["mpo"], False), (9, True, ["mpo"], False), (8, False, ["mpo"], False)]
    race = play.read("7-mpo.json")
    assert race["series"][0]["name"] == "Ann Á" and race["series"][0]["y"] == [0.6, 1.0]
    # the chart is about the players in the picture; the table is the whole field
    assert "3" not in race["prev"] and [r["name"] for r in race["table"]] == ["Ann Á", "Bo", "Cy"]


def test_a_finished_race_is_drawn_once_and_a_new_block_redraws_it(play):
    play(7, "10:00", {1: stat(0.6, 1), 2: stat(0.4, 2)})
    assert "1 race(s) drawn" in play.build()
    assert "0 race(s) drawn" in play.build()
    play(7, "10:20", {1: stat(0.7, 1), 2: stat(0.3, 2)})
    assert "1 race(s) drawn" in play.build()
    assert len(play.read("7-mpo.json")["x"]) == 2
    (pastodds.out_dir() / "7-mpo.json").write_text("{", encoding="utf-8")      # cut off mid-write
    assert "1 race(s) drawn" in play.build()


def test_another_seasons_files_are_cleared_out(play):
    play(7, "10:00", {1: stat(0.6, 1)})
    pastodds.out_dir().mkdir(parents=True)
    (pastodds.out_dir() / "96417-mpo.json").write_text("{}", encoding="utf-8")
    play.build()
    assert sorted(p.name for p in pastodds.out_dir().iterdir()) == ["7-mpo.json", "index.json"]


def test_before_a_season_starts_there_are_none_and_a_failure_is_only_a_warning(play, capsys):
    play.build()
    assert play.read("index.json") == {"events": []}
    assert pastodds.write(SimpleNamespace(schedule=[{}], side=[])) == "past event odds skipped"
    assert "::warning::" in capsys.readouterr().out
