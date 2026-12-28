"""The throw-data test: parts add up to the score, and it finds what is planted."""
import datetime as dt

import numpy as np

from dgpt.lab import data, throwtest as tt
from dgpt.throws import Throw


def world(putting=0.0, driving=0.0, events=16, players=60, seed=3):
    """Events where a player's drives and putts carry their own fixed skill."""
    rng = np.random.default_rng(seed)
    drive, putt = rng.normal(0, driving, players), rng.normal(0, putting, players)
    out, cards = [], {}
    for k in range(events):
        start = dt.date(2026, 1, 1) + dt.timedelta(days=14 * k)
        rows = []
        for p in range(players):
            for s in (1, 2, 3):
                card = []
                for h in range(1, 19):
                    hole = [Throw(3, 20) if rng.random() < 0.5 + drive[p] else Throw(1)]
                    if hole[-1].zone == 1:
                        hole.append(Throw(3, 20) if rng.random() < 0.8 else Throw(6, None, 1, "", 3, 30))
                    while rng.random() > 0.7 + putt[p]:
                        hole.append(Throw(3, 5))
                    hole.append(Throw(5))
                    card.append(hole)
                    rows.append((p, s, 1, 1, h, len(hole) + sum(t.strokes for t in hole), 3.0, 300.0))
                cards[k, "MPO", s, 100 + p] = card
        i, s, lay, course, no, score = (np.array(c, int) for c in list(zip(*rows))[:6])
        total = np.bincount(i, score).astype(float)
        out.append(data.Event(
            tid=k, division="MPO", name="", cls="", start=start, end=start + dt.timedelta(days=2),
            continent="", rounds=3, ssa=None, par_per_hole=3, feet_per_hole=300, pdga=100 + np.arange(players),
            names=[f"P{p}" for p in range(players)], rating=np.full(players, 1000.0) + np.arange(players) % 7,
            score=total, place=total.argsort().argsort() + 1, h_i=i, h_seq=s, h_layout=lay, h_course=course,
            h_no=no, h_score=score, h_par=np.full(len(i), 3.0), h_len=np.full(len(i), 300.0)))
    tt.split(out, cards)
    return out, drive, putt


def test_parts_add_up_to_the_score_against_the_field():
    evs, *_ = world(events=2)
    e = evs[0]
    assert len(e.p_rows) == len(e.h_i)
    field = np.bincount(e.h_seq * 100 + e.h_no, e.h_score) / np.maximum(np.bincount(e.h_seq * 100 + e.h_no), 1)
    np.testing.assert_allclose(e.parts.sum(1), e.h_score - field[e.h_seq * 100 + e.h_no], atol=1e-9)


def test_a_planted_putting_skill_lands_in_putting_and_nowhere_else():
    evs, _, putt = world(putting=0.06)
    got = {r["part"]: r for r in tt.repeats(evs, "MPO", boot=200)}
    assert got["c1"]["lo"] > 0.5 and got["c1"]["share"] > 0.3
    assert got["drive"]["sd"] < 0.4 * got["c1"]["sd"] and got["approach"]["sd"] < 0.4 * got["c1"]["sd"]
    best, worst, *_ = tt.standouts(evs, "MPO", [got["c1"]])["c1"]
    rank = {f"P{p}": r for r, p in enumerate((-putt).argsort())}
    assert np.mean([rank[r[0]] for r in best]) < 10 and np.mean([rank[r[0]] for r in worst]) > 49


def test_history_uses_only_earlier_events():
    evs, *_ = world(putting=0.06, events=5)
    tt.add_history(evs)
    before = evs[2].record["t_putting"].copy()
    assert not evs[0].record["t_whole"].any() and before.any()
    for e in evs[2:]:
        e.parts = e.parts + 5.0
    tt.add_history(evs)
    np.testing.assert_array_equal(evs[2].record["t_putting"], before)
    assert not np.array_equal(evs[3].record["t_putting"], before)


def test_a_card_with_no_throws_is_left_out():
    evs, *_ = world(events=1)
    tt.split(evs, {})
    assert not len(evs[0].p_rows) and not tt.ledger(evs)
