"""dgpt.lab.livespread: it grades what the forecast would draw, and finds the spread that is there."""
from dataclasses import replace

import numpy as np
import pytest

from dgpt import scoremodel
from dgpt.lab import livespread as ls
from dgpt.lab import livetails as lt
from tests.test_formreplay import event
from tests.test_lab_livetails import _events


def test_steady_is_the_spread_the_model_would_use():
    f = lt.frames_of(event(seed=3)).frames[-2]
    on = replace(scoremodel.LIVE, live_spread={"MPO": 0.7})
    want = on.remaining("MPO", np.full(len(f.sd), 1000.0), 1000.0, f.rounds)[1]
    assert np.allclose(f.sd * ls.scale("steady", 0.7, f.rounds), want)


def test_both_shapes_meet_the_live_spread_at_three_rounds_and_part_below_one():
    r = np.array([5.0, 3.0, 2.0, 1.0, 0.25])
    a, b = (ls.scale(s, 0.7, r) ** 2 for s in ls.SHAPES)
    assert a[:4] == pytest.approx([1, 1, 0.85, 0.7]) and b[:4] == pytest.approx(a[:4])
    assert a[4] < b[4] == pytest.approx(0.7)


@pytest.mark.parametrize("share", [1.0, 0.7])
def test_the_fit_finds_the_spread_that_is_there(share):
    events = _events(0.0, n=8)
    for e in events:
        for f in e.frames[1:]:
            f.miss = f.miss * ls.scale("steady", share, f.rounds)
    m = ls.fit([ls.likelihoods(e) for e in events])
    assert m[1, 0] == pytest.approx(share, abs=0.12)
