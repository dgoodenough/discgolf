"""dgpt/record.py: the forecast's premium and lag are the lab's, number for number."""
from __future__ import annotations

import numpy as np

from dgpt import record
from dgpt.lab import lag
from tests.test_lab import _season


def test_the_components_are_the_lab_features_for_the_next_event(monkeypatch):
    """For an event after all the others, the forecast's components (with that
    event's ratings as today's) are what the lab graded it on."""
    evs = _season(n_events=20)              # 266 days: long enough for ratings to catch up
    lag.add_record(evs)
    last = max((e for e in evs if e.division == "MPO"), key=lambda e: e.start)
    before = [e for e in evs if e.division == "MPO" and e is not last]
    book = {p: v for (d, p), v in lag.ledger(before).items() if d == "MPO"}
    monkeypatch.setattr(record, "_ledgers", lambda: {"MPO": book, "FPO": {}})
    got = record.components("MPO", last.pdga, last.rating, when=last.start)
    for name in lag.RECORD_FEATURES:
        assert np.allclose(got[name], last.record[name]), name
        assert np.abs(got[name]).max() > 0, name         # not trivially zero


def test_a_player_with_no_archive_keeps_their_rating(monkeypatch):
    monkeypatch.setattr(record, "_ledgers", lambda: {"MPO": {}, "FPO": {}})
    out = record.model_ratings("MPO", [1], [1000.0], record.WEIGHT["MPO"], 6.0)
    assert list(out) == [1000.0]
