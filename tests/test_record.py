"""dgpt/record.py: the forecast's record against rating is the lab's feature."""
from __future__ import annotations

import numpy as np

from dgpt import record
from tests.test_lab import _season


def test_the_record_is_the_lab_feature_for_the_next_event():
    """For an event after all of them, the lab's `overall` skill (what the lab
    graded) and the forecast's record are the same number."""
    evs = _season()
    last = max((e for e in evs if e.division == "MPO"), key=lambda e: e.start)
    before = [e for e in evs if e.division == "MPO" and e.end < last.start]
    rec = record.records_from(before, "MPO")
    got = np.array([rec.get(int(p), (0.0, 0))[0] for p in last.pdga])
    assert np.allclose(got, last.skill["overall"] * record.HOLES_PER_ROUND)
    assert np.abs(got).max() > 0                    # not trivially zero


def test_holes_are_counted_and_other_divisions_ignored():
    evs = _season(n_events=2)
    rec = record.records_from(evs, "MPO")
    holes_each = {n for _r, n in rec.values()}
    assert holes_each <= {54, 108}                  # 3 rounds x 18 holes, one or two events
    assert record.records_from([e for e in evs if e.division == "FPO"], "MPO") == {}
