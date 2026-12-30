"""The home-field study (dgpt/lab/home.py), on made-up homes where the answer is known."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import numpy as np
import pytest

from dgpt.lab import home as H

VENUE = {k: (40.0, -100.0 + 6 * (k % 8), f"S{k % 8}") for k in range(80)}
# a home beside one of the eight venues for half the players, nowhere near one for the rest
HOME = {p: (40.2, -100.0 + 6 * (p % 8), f"S{p % 8}") if p % 2 else (30.0, -97.0 + 6 * (p % 8), "X") for p in range(120)}


def _rows(near=0.0, locals_worse=0.0, events=80, n=60, seed=0):
    rng, out = np.random.default_rng(seed), []
    for k in range(events):
        who = np.sort(rng.choice(120, n, replace=False))
        X = np.array([[*H.measure(HOME[p], VENUE[k]), 0.0, 0.0] for p in who.tolist()])
        y = rng.normal(0, 2.6, n) + near * X[:, 0] + locals_worse * (who % 2)
        start = dt.date(2022 + k // 16, 3, 1) + dt.timedelta(days=7 * (k % 16))
        e = SimpleNamespace(tid=k, division="MPO", cls="elite", rounds=3, start=start, end=start + dt.timedelta(days=2))
        out.append(H.Row(e, who, X, np.zeros(n), y - y.mean(), np.full(n, 1000.0), y == y.min()))
    return out


def test_distances_and_what_counts_as_near():
    dallas, austin, helsinki = (32.78, -96.80, "TX"), (30.27, -97.74, "TX"), (60.17, 24.94, "FI")
    assert H.miles(dallas, austin) == pytest.approx(182, abs=4)
    near, _, state, abroad, _ = H.measure(dallas, austin)
    assert (near, state, abroad) == (0, 1, 0)
    assert H.measure(helsinki, austin)[3] == 1 and H.measure(austin, austin)[0] == 1
    assert np.isnan(H.measure(None, austin)).all()


def test_a_home_advantage_is_found_at_its_size():
    rows = _rows(near=-0.8)
    y, w, ev, who = H._stack(rows)
    x = np.concatenate([r.X[:, 0] for r in rows])
    assert H.slope(x, y, w, ev) == pytest.approx(-0.8, abs=0.3)
    assert H.slope(x, y, w, ev, who) == pytest.approx(-0.8, abs=0.35)
    null = H.shuffled(rows, HOME, VENUE, 0, same=False)
    assert abs(null.mean()) < 0.15 and H.slope(x, y, w, ev) < np.percentile(null, 1)
    g = H.grade(rows, ("near",))
    assert g[:, 0].sum() / g[:, 1].sum() > H.BAR


def test_locals_who_are_just_worse_do_not_look_like_a_home_effect_within_players():
    rows = _rows(locals_worse=1.0)
    y, w, ev, who = H._stack(rows)
    x = np.concatenate([r.X[:, 0] for r in rows])
    assert H.slope(x, y, w, ev) > 0.3 and abs(H.slope(x, y, w, ev, who)) < 0.3


def test_the_grade_never_sees_the_event_it_grades():
    rows = _rows(near=-0.5, events=12)
    before = H.grade(rows, ("near",))
    rows[-1].beyond = rows[-1].beyond * 50
    np.testing.assert_allclose(H.grade(rows, ("near",))[:-1], before[:-1])


def test_a_town_two_places_share_goes_to_neither():
    c = lambda name, lat, lng, state: {"name": name, "lat": lat, "lng": lng, "country": "US", "admin1": state}
    t = H.Towns([c("Fort Worth", 32.7, -97.3, "TX"), c("Oak", 30, -95, "TX"), c("Oak", 35, -101, "TX")])
    assert t.find("Ft. Worth", "TX", "US") == (32.7, -97.3)
    assert t.find("Oak", "TX", "US") is None and t.find("Fort Worth", "OK", "US") is None


def test_turnout_finds_players_who_stay_near_home_and_nothing_when_they_do_not():
    rng = np.random.default_rng(1)

    def season(pull):
        rows = []
        for k in range(80):
            near = np.array([H.miles(HOME[p], VENUE[k]) <= H.NEAR for p in range(120)])
            who = np.flatnonzero(rng.random(120) < 0.5 + pull * near)
            e = SimpleNamespace(tid=k, cls="elite", start=dt.date(2022 + k // 16, 3, 1))
            rows.append(SimpleNamespace(event=e, who=who))
        return H.turnout_grade(rows, HOME, VENUE)["saved"]
    assert season(0.45)[1] > 0 and season(0.0)[0] < 0.001


def test_distance_moves_a_chance_the_right_way_and_leaves_the_rest_alone():
    rate, tilt = np.array([[0.5, 0.5, 0.5, 0.0]]), np.array([[-1.0, 0.0, 1.0, -1.0]])
    got = H.tilted(rate, tilt, -0.7)[0]
    assert got[0] == pytest.approx(0.668, abs=0.001) and got[1] == 0.5 and got[2] == pytest.approx(0.332, abs=0.001)
    assert got[3] == 0.0                       # never plays, near or far
