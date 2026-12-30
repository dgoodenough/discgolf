"""The score model's small signals (dgpt/signals.py) and their fit (dgpt/lab/signals.py)."""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from dgpt import config, scoremodel, season, signals
from dgpt.lab import lag, signals as lab

MODEL = replace(scoremodel.MODEL_2026, signals=signals.WEIGHT)


def _middling(div, n=2):
    return {k: np.full(n, signals.RANGE[div][k][0]) for k in signals.NAMES}


@pytest.fixture
def season_2027():
    was = config.SEASON
    config.use_season(2027)
    yield
    config.use_season(was)


@pytest.mark.parametrize("div", scoremodel.DIVISIONS)
def test_an_average_player_is_not_moved(div):
    got = MODEL.ratings(div, [1, 2], [1000.0, 950.0], components=_middling(div))
    np.testing.assert_allclose(got, [1000.0, 950.0])


def test_a_signal_moves_the_rating_by_its_weight():
    values = _middling("MPO")
    values["age"][0] += 0.5                      # five years older than the average
    got = MODEL.ratings("MPO", [1, 2], [1000.0, 1000.0], components=values)
    assert got[1] - got[0] == pytest.approx(0.5 * signals.WEIGHT["MPO"]["age"] * 6.0)


def test_unknown_counts_as_average_and_extremes_are_held():
    centre, lo, hi = signals.RANGE["MPO"]["number"]
    got = signals.strokes("MPO", {"number": np.array([np.nan, hi, hi + 50])}, signals.WEIGHT["MPO"])
    assert got[0] == 0.0 and got[1] == got[2] != 0.0


def test_a_model_without_them_is_untouched():
    rtg = np.array([1000.0, 990.0])
    assert scoremodel.MODEL_2026.at_event("MPO", [1, 2], rtg, 270022) is rtg
    assert "signals" not in scoremodel.MODEL_2026.signature() and "signals" in MODEL.signature()


def test_every_venue_is_an_archived_event_on_the_calendar():
    venues = {k: v for k, v in season.load(2027).raw["venues"].items() if k.isdigit()}
    import csv
    with open(config.DATA_DIR / "schedule_2027.csv", newline="", encoding="utf-8") as f:
        calendar = {r["event_id"] for r in csv.DictReader(f)}
    archived = set()
    for y in (2025, 2026):
        with open(config.DATA_DIR / "archive" / str(y) / "events.csv", newline="", encoding="utf-8") as f:
            archived |= {int(r["tournament_id"]) for r in csv.DictReader(f)}
    assert set(venues) <= calendar and set(venues.values()) <= archived


def test_todays_values_match_what_the_lab_would_say(season_2027, monkeypatch):
    """The forecast's own path against the lab's, for an event starting that day."""
    from dgpt import archive
    from dgpt.lab import data
    # the suite sandboxes the archive; this test reads the tracked one on purpose
    monkeypatch.setattr(archive, "ROOT", config.DATA_DIR / "archive")
    years = [2025, 2026]                 # two seasons say it as well as five, sooner
    events = data.load(years)
    e = next(x for x in events if x.tid == 96419 and x.division == "MPO")
    signals._today.cache_clear()
    # only what the archive held then: the lab's own view of the day
    before = [x for x in data.load(years, features=False) if x.end < e.start]
    monkeypatch.setattr(data, "load", lambda *a, **k: before)
    got = signals.today("MPO", e.pdga, e.rating, e.start)
    skill = signals._today(e.start)["MPO"].skill
    signals._today.cache_clear()
    for n in signals.PLAYER:
        # the lab prices a throw from each zone on the whole archive, the forecast on what it has so far
        np.testing.assert_allclose(got[n], e.signals[n], atol=0.02 if n == "style" else 1e-9, err_msg=n)
    for n in ("par4", "length"):
        np.testing.assert_allclose([skill[n].get(int(p), 0.0) for p in e.pdga] * e.exposure[n], e.signals[n], atol=1e-9)


def test_a_high_rating_with_little_tour_golf_behind_it_is_marked_down():
    day = dt.date(2026, 7, 1)
    book = [lag.Entry(day - dt.timedelta(d + 3), day - dt.timedelta(d), 1030.0, 0.0, 54) for d in (500, 200, 100)]
    of = lambda entries, rating, div="MPO": signals.untested(entries, day, rating, div)
    assert of([], 1030.0) == pytest.approx(3.0)
    assert of(book, 1030.0) == pytest.approx(1.5)        # six rounds inside a year, and three outside it
    assert of(book + [lag.Entry(day, day, 1030.0, 0.0, 72)], 1030.0) == pytest.approx(1.5)       # not this one
    assert of([], 990.0) == 0.0
    assert of([], 960.0, "FPO") == pytest.approx(3.0)     # from its own middling rating
    # worth strokes, and more of them the higher the rating
    for div in scoremodel.DIVISIONS:
        cost = signals.strokes(div, {"untested": np.array([0.0, 1.0, 3.0])}, {"untested": signals.WEIGHT[div]["untested"]})
        assert np.all(np.diff(cost) > 0)


def test_a_course_is_found_by_calendar_or_tournament_id(season_2027, monkeypatch):
    monkeypatch.setattr(signals, "_calendar_ids", lambda year: {555001: 270022})
    know = SimpleNamespace(skill={"par4": {1: 0.1}, "length": {1: -0.5}},
                           venues={270022: {"par4": 1.0, "length": 2.0, "course": 0.1}})
    monkeypatch.setattr(signals, "_today", lambda when: {"MPO": know})
    a = signals.at_course("MPO", [1, 2], [1010.0, 1000.0], 270022)
    b = signals.at_course("MPO", [1, 2], [1010.0, 1000.0], 555001)
    assert list(a["length"]) == [-1.0, 0.0] and a["course"][0] == pytest.approx(0.1)
    assert all(np.array_equal(a[n], b[n]) for n in signals.EVENT)
    assert signals.at_course("MPO", [1, 2], [1010.0, 1000.0], 270001) is None      # somewhere new
    got = MODEL.at_event("MPO", [1, 2], np.array([1010.0, 1000.0]), 270022)
    assert got[0] - 1010.0 > got[1] - 1000.0        # good on long holes, at a long course


def test_the_course_reaches_the_draw_and_the_bundle(tiny_world, monkeypatch):
    from dgpt import export
    from tests.test_scoremodel import _sim, _sim_digest
    base = _sim(tiny_world)
    mid = int(np.argsort(base.mean_rank)[len(base.mean_rank) // 2])
    star = base.pdga_numbers[mid]
    first = base.events_meta[0]["tid"]

    class Knows(scoremodel.ScoreModel):
        def ratings(self, division, pdga, official, components=None):
            return np.asarray(official, dtype=float)

        def at_event(self, division, pdga, ratings, event_id):
            return ratings + 40.0 * (np.array(pdga) == star) * (event_id == first)

    m = scoremodel.MODEL_2026
    monkeypatch.setattr(scoremodel, "LIVE", Knows(m.points_per_stroke, m.spread_level, signals=signals.WEIGHT))
    on = _sim(tiny_world)
    assert _sim_digest(on) != _sim_digest(base) and on.mean_points[mid] > base.mean_points[mid]
    export.export(on)
    rows = json.loads((export.DOCS_DATA / "mpo.json").read_text(encoding="utf-8"))["players"]
    shifted = [p for p in rows if "course_shift" in p]
    assert [p["pdga"] for p in shifted] == [star]
    assert shifted[0]["course_shift"][0] == 40.0 and not any(shifted[0]["course_shift"][1:])


def _rows(effect, n_events=30, players=60, seed=1):
    rng = np.random.default_rng(seed)
    out = []
    for k in range(n_events):
        start = dt.date(2026, 1, 1) + dt.timedelta(days=7 * k)
        values = rng.normal(0, 1, (players, len(signals.NAMES)))
        beyond = effect * values[:, 0] + rng.normal(0, 2.5, players)
        rating = np.full(players, 1000.0)
        out.append(lab.Row(SimpleNamespace(tid=k, division="MPO", rounds=3, start=start, end=start + dt.timedelta(days=2)),
                           0, values, rating, beyond - beyond.mean(), beyond - beyond.mean(), beyond == beyond.min()))
    return out


def test_the_fit_finds_a_real_signal_and_holds_noise_near_zero():
    w, _ = lab.fit(_rows(0.5))
    assert 0.1 < w[0] < 0.5 and np.abs(w[1:]).max() < 0.05
    free, _ = lab.fit(_rows(0.5), pull=None)
    assert np.abs(w).sum() < np.abs(free).sum()


def test_the_walk_learns_from_earlier_events_only():
    rows = _rows(0.5)
    monkey = [r for r in rows]
    first = lab.walk(monkey[:6])[lab.SETS[0][0], 0]
    monkey[5].beyond[:] = 99.0                    # the last event's own result cannot reach its weights
    again = lab.walk(monkey[:6])[lab.SETS[0][0], 0]
    np.testing.assert_allclose(first, again)
