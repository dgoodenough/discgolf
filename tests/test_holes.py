"""Hole-level lab pieces (dgpt/lab/holes.py) and the pluggable attribute table."""
from __future__ import annotations

import datetime as dt

import numpy as np

from dgpt.lab import data, holes, models


def _event(tid, start, ratings, holes_per_round=4, rounds=2, course=7, layout=70, scores=None):
    """A tiny event whose hole rows are written out by hand."""
    n = len(ratings)
    pars = [3, 4, 3, 5][:holes_per_round]
    lengths = [300.0, 450.0, 320.0, 600.0][:holes_per_round]
    rows = []
    for i in range(n):
        for s in range(1, rounds + 1):
            for h, (par, ln) in enumerate(zip(pars, lengths), 1):
                strokes = scores[i][h - 1] if scores else par
                rows.append((i, s, layout, course, h, strokes, par, ln))
    i, seq, lay, crs, no, sc, par, ln = (np.array(c) for c in zip(*rows))
    e = data.Event(tid=tid, division="MPO", name=str(tid), cls="elite", start=start,
                   end=start + dt.timedelta(days=2), continent="America", rounds=rounds,
                   ssa=60.0, par_per_hole=3.5, feet_per_hole=420.0,
                   pdga=np.arange(1, n + 1), names=[str(k) for k in range(n)],
                   rating=np.array(ratings, float),
                   score=np.zeros(n), place=np.arange(1, n + 1))
    e.h_i, e.h_seq, e.h_layout, e.h_course, e.h_no, e.h_score = i, seq, lay, crs, no, sc
    e.h_par, e.h_len = par.astype(float), ln.astype(float)
    e.score = np.bincount(e.h_i, e.h_score - e.h_par, minlength=n).astype(float)
    return e


def _attributes(tmp_path, monkeypatch, rows):
    path = tmp_path / "hole_attributes.csv"
    path.write_text("course_id,layout_id,hole,attribute,value,source\n"
                    + "".join(",".join(map(str, r)) + ",test\n" for r in rows), encoding="utf-8")
    monkeypatch.setattr(holes, "ATTRIBUTES_CSV", path)
    holes._table.cache_clear()


def test_a_new_attribute_is_a_row_not_a_schema_change(tmp_path, monkeypatch):
    _attributes(tmp_path, monkeypatch, [
        (7, "", 2, "wooded", 3),          # every layout of the course
        (7, 70, 2, "wooded", 1),          # this layout overrides it
        (7, "", 4, "elevation_ft", -40),
    ])
    e = _event(1, dt.date(2026, 3, 1), [1000, 990])
    assert holes.known_attributes() == ("elevation_ft", "wooded")
    wooded = holes.attribute(e, "wooded")
    assert set(wooded[e.h_no == 2]) == {1.0}            # the layout row wins
    assert np.isnan(wooded[e.h_no == 1]).all()           # unknown stays unknown
    # standardised, an unknown hole reads as the average one
    z = holes.standardised(e, "elevation_ft", holes.scales([e], ["elevation_ft"]))
    assert (z[e.h_no != 4] == 0).all()
    holes._table.cache_clear()


def test_hole_candidates_pick_up_every_attribute_in_the_table(tmp_path, monkeypatch):
    _attributes(tmp_path, monkeypatch, [(7, "", 1, "elevation_ft", 30)])
    c = next(c for c in models.candidates() if c.name == "hole_slope")
    assert "elevation_ft" in c._attrs()
    holes._table.cache_clear()


def test_an_absent_table_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(holes, "ATTRIBUTES_CSV", tmp_path / "missing.csv")
    holes._table.cache_clear()
    assert holes.known_attributes() == ()
    holes._table.cache_clear()


def test_relative_scores_each_hole_against_the_players_who_played_it():
    e = _event(1, dt.date(2026, 3, 1), [1000, 980],
               scores=[[3, 4, 3, 5], [4, 5, 3, 6]])
    y, x = holes.relative(e)
    h1 = (e.h_no == 1) & (e.h_seq == 1)
    assert list(y[h1]) == [-0.5, 0.5] and list(x[h1]) == [10.0, -10.0]


def test_skills_come_only_from_events_that_ended_before(monkeypatch):
    early = _event(1, dt.date(2026, 3, 1), [1000, 1000], scores=[[2, 4, 3, 5], [4, 4, 3, 5]])
    late = _event(2, dt.date(2026, 4, 1), [1000, 1000])
    data.add_features([early, late])
    holes.add_skills([early, late], names=("overall", "par4"))
    assert (early.skill["overall"] == 0).all()           # nothing before the first event
    # player 1 beat the field on hole 1 (a par 3) in the first event: better overall,
    # and so by contrast relatively worse on par 4s, where they only matched it
    assert late.skill["overall"][0] < 0 < late.skill["overall"][1]
    assert late.skill["par4"][0] > 0


def test_running_means_match_going_back_over_every_hole(tmp_path, monkeypatch):
    _attributes(tmp_path, monkeypatch, [(7, "", h, "wooded", v) for h, v in ((1, 0.2), (2, 0.9), (3, 0.4))])
    rng = np.random.default_rng(3)
    evs = [_event(i, dt.date(2026, 3, 1) + dt.timedelta(days=7 * i), rng.normal(1000, 15, 12), course=7 if i % 2 else 8)
           for i in range(5)]
    for e in evs:
        e.h_len = np.where(rng.random(len(e.h_no)) < 0.2, np.nan, rng.normal(400, 90, len(e.h_no)))
        e.h_par = rng.integers(3, 6, len(e.h_no))
    names = ("overall", "par4", "length", "wooded")
    running = holes._Means(names)
    for k, e in enumerate(evs):
        running.add(e)
        scale = holes.scales(evs[:k + 1], names)
        want = [np.concatenate([holes.standardised(x, n, scale) for x in evs[:k + 1]]).mean() for n in names]
        assert np.allclose([running.on(scale)[n] for n in names], want, atol=1e-12)
    holes._table.cache_clear()
