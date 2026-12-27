"""Tour premium and rating lag (dgpt/lab/lag.py), on entries written out by hand."""
from __future__ import annotations

import datetime as dt

import pytest

from dgpt.lab import lag

D = dt.date(2026, 1, 1)
SLOPE = 1 / (6.0 * 18)


def _entry(days, rating, resid, holes=54):
    start = D + dt.timedelta(days=days)
    return lag.Entry(start, start + dt.timedelta(days=2), rating, resid, holes)


def test_premium_measures_against_the_rating_that_caught_up():
    # beat a 1000 rating by 6 strokes over 54 holes; 200 days later rated 1012
    entries = [_entry(0, 1000.0, -6.0), _entry(200, 1012.0, 0.0)]
    v = lag.values(entries, D + dt.timedelta(days=300), 1012.0, SLOPE)
    settled = -6.0 + 54 * (1012 - 1000) * SLOPE          # the 12 points explain 6 strokes
    assert v["premium"] == pytest.approx(settled / (54 + lag.SHRINK) * 18)
    assert v["premium"] == pytest.approx(0.0)            # nothing left over: all lag


def test_premium_needs_a_caught_up_rating_known_by_now():
    entries = [_entry(0, 1000.0, -6.0), _entry(200, 1012.0, 0.0)]
    # predicting day 100: the 1012 is in the future, so nothing has settled
    v = lag.values(entries, D + dt.timedelta(days=100), 1003.0, SLOPE)
    assert v["premium"] == 0.0
    # the event being predicted counts as the catch-up when it is late enough
    v = lag.values(entries[:1], D + dt.timedelta(days=190), 1012.0, SLOPE)
    assert v["premium"] == 0.0                          # needs an archived entry, not `rating_now`


def test_lag_windows_sort_events_by_age_and_ignore_the_future():
    entries = [_entry(-400, 990.0, 2.0), _entry(-200, 995.0, 3.0), _entry(-100, 1000.0, -4.0),
               _entry(-30, 1000.0, -5.0), _entry(10, 1000.0, -50.0)]
    v = lag.values(entries, D, 1000.0, SLOPE)
    per = lambda s: s / (54 + lag.SHRINK) * 18
    assert v["lag_0_60"] == pytest.approx(per(-5.0))
    assert v["lag_60_180"] == pytest.approx(per(-4.0))
    assert v["lag_180_365"] == pytest.approx(per(3.0))
    assert v["lag_365_up"] == pytest.approx(per(2.0))   # the day-10 event is after D: unseen


def test_trend_is_the_rating_now_against_the_last_one_d_days_back():
    entries = [_entry(-400, 980.0, 0.0), _entry(-200, 990.0, 0.0), _entry(-100, 995.0, 0.0)]
    v = lag.values(entries, D, 1001.0, SLOPE)
    assert v["trend_90"] == pytest.approx(1001 - 995)
    assert v["trend_180"] == pytest.approx(1001 - 990)
    assert v["trend_365"] == pytest.approx(1001 - 980)
    assert lag.values([], D, 1001.0, SLOPE)["trend_90"] == 0.0


def test_every_lab_event_gets_every_value():
    from tests.test_lab import _season
    evs = _season(n_events=4)
    lag.add_record(evs)
    for e in evs:
        assert set(e.record) == set(lag.NAMES)
        assert all(len(v) == e.n for v in e.record.values())
    first = min(evs, key=lambda e: e.start)
    assert all((v == 0).all() for k, v in first.record.items())   # nothing before it
