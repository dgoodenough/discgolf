"""The 15-minute permanent log of the live projections (dgpt/oddslog.py)."""
from __future__ import annotations

import csv
from types import SimpleNamespace

import numpy as np
import pytest

from dgpt import liveodds, oddslog, simulate


def res(win=0.5, tid=7):
    st = {"thru": 3, "rem": 2.8, "place": None, "cur": -1.0, "win": win, "mean_place": 4.2,
          "place_q": [1, 2, 4, 6, 9]}
    return SimpleNamespace(live_stats={tid: {20: st, 3: {**st, "win": 0.0, "place": 80}}})


@pytest.fixture
def log(monkeypatch, tmp_path):
    """record(hhmm, ...) at a pinned clock; `log.path` is event 7's MPO file."""
    monkeypatch.setattr(oddslog, "LOG_DIR", tmp_path / "log")

    def record(hhmm, r, division="MPO"):
        monkeypatch.setattr(liveodds, "_now", lambda: f"2026-09-04T{hhmm}:00.000+00:00")
        return oddslog.record(r, division)
    record.path = tmp_path / "log" / "2026" / "7-mpo.csv"
    return record


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def times(path):
    return sorted({r["taken_at"][11:16] for r in rows(path)})


def test_the_whole_field_is_kept_with_its_places(log):
    log("12:01", res())
    a, b = rows(log.path)
    assert (a["pdga_number"], a["win"], a["place"]) == ("3", "0.0", "80")   # out of it, still logged
    assert (b["pdga_number"], b["place"], b["mean_place"]) == ("20", "", "4.2")
    assert [b[q] for q in oddslog.QUANTILES] == ["1", "2", "4", "6", "9"]


def test_first_block_of_each_quarter_hour_plus_the_newest(log):
    for i, t in enumerate(("12:01", "12:07", "12:14", "12:15", "12:50", "12:55")):
        log(t, res(win=i / 10))
    assert times(log.path) == ["12:01", "12:15", "12:50", "12:55"]


def test_an_unchanged_projection_writes_nothing(log):
    log("12:01", res())
    assert "0 event(s)" in log("12:31", res())
    assert times(log.path) == ["12:01"]


def test_events_and_divisions_get_their_own_file(log):
    log("12:01", res())
    log("12:01", res(), "FPO")
    log("12:01", res(tid=8))
    assert sorted(p.name for p in log.path.parent.iterdir()) == ["7-fpo.csv", "7-mpo.csv", "8-mpo.csv"]


def test_record_never_raises(log, capsys):
    bad = SimpleNamespace(live_stats={7: {1: {"rem": 1.0}}})
    assert log("12:01", bad).endswith("skipped")
    assert "::warning::" in capsys.readouterr().out
    assert not log.path.exists()


def test_place_quantiles_and_their_column_names():
    assert [f"q{round(100 * f)}" for f in simulate.PLACE_Q] == oddslog.QUANTILES
    # 10 sims: 1st once, 2nd four times, 5th five times
    assert simulate.place_quantiles(np.array([1, 4, 0, 0, 5])) == [1, 2, 2, 5, 5]
