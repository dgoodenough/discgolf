"""The 15-minute permanent log of the in-play odds (dgpt/oddslog.py)."""
from __future__ import annotations

import csv

import pytest

from dgpt import liveodds, oddslog


def block(hhmm, win=0.5, tid=7, division="MPO"):
    return [{"taken_at": f"2026-09-04T{hhmm}:00.000+00:00", "tid": str(tid), "division": division,
             "pdga_number": str(p), "name": "x", "thru": "1", "rem": "2.0", "place": "",
             "cur": "-1.0", "win": str(win)} for p in (20, 3)]


@pytest.fixture
def log(monkeypatch, tmp_path):
    monkeypatch.setattr(oddslog, "LOG_DIR", tmp_path / "log")
    monkeypatch.setattr(liveodds, "HISTORY", tmp_path / "live_odds.csv")
    return tmp_path / "log" / "2026" / "7-mpo.csv"


def times(path):
    return sorted({r["taken_at"][11:16] for r in csv.DictReader(open(path, encoding="utf-8"))})


def test_first_block_of_each_quarter_hour_plus_the_newest(log):
    oddslog.update(sum(map(block, ("12:01", "12:07", "12:14", "12:15", "12:50", "12:55")), []))
    assert times(log) == ["12:01", "12:15", "12:50", "12:55"]


def test_growing_live_history_matches_one_pass(log):
    hist = []
    for t in ("12:01", "12:07", "12:16", "12:20", "12:40"):
        hist += block(t)
        oddslog.update(hist)
    assert times(log) == ["12:01", "12:16", "12:40"]   # earlier "newest" blocks gave way
    assert oddslog.update(hist) == 0                   # and a quiet refresh writes nothing


def test_a_pruned_or_truncated_history_never_shortens_the_log(log):
    oddslog.update(block("12:01") + block("12:16"))
    assert oddslog.update([]) == 0
    oddslog.update(block("12:31"))
    assert times(log) == ["12:01", "12:16", "12:31"]


def test_events_and_divisions_get_their_own_file(log):
    assert oddslog.update(block("12:01") + block("12:01", division="FPO") + block("12:01", tid=8)) == 3


def test_write_never_raises(log, capsys):
    liveodds.HISTORY.write_text("nonsense\n1\n", encoding="utf-8")
    assert oddslog.write() == "live odds log: skipped"
    assert "::warning::" in capsys.readouterr().out
