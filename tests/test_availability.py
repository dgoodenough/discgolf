"""Long absences (dgpt/availability.py): read off attendance, drawn whole."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from dgpt import availability, simulate

MODEL = availability.Model(onset_days=1000.0, out_days=150.0)
DAY0 = dt.date(2027, 3, 1)


def _sched(n=24, every=14, cls="elite"):
    return [{"tournament_id": 100 + i, "cls": cls, "group": "us", "completed": True, "mpo": True, "fpo": True,
             "start_date": (DAY0 + dt.timedelta(days=every * i)).isoformat()} for i in range(n)]


def _tour(n=24, **who):
    """Twenty players who play nearly everything, plus `who`: name -> events missed."""
    every = {100 + i for i in range(n)}
    came = {1000 + k: every - {100 + (7 * k) % n} for k in range(20)}
    ids = {}
    for j, (name, missed) in enumerate(who.items()):
        ids[name] = 2000 + j
        came[2000 + j] = every - {100 + i for i in missed}
    return came, ids


def test_months_out_do_not_read_as_choosing_to_stay_home():
    came, ids = _tour(hurt=range(6, 15), scattered=range(0, 18, 2))      # nine misses each
    plain = availability.read(_sched(), came, "MPO", model=None)
    got = availability.read(_sched(), came, "MPO", model=MODEL)
    assert plain.rates[ids["hurt"]] == plain.rates[ids["scattered"]] and plain.out_now == {}
    assert got.rates[ids["hurt"]]["us"] > 0.85 > plain.rates[ids["hurt"]]["us"]
    assert got.rates[ids["scattered"]]["us"] < 0.75
    assert got.out_now[ids["hurt"]] < 0.05                               # back since event 15


def test_out_now_is_who_has_vanished():
    came, ids = _tour(gone=range(17, 24), missed_one=[23])
    got = availability.read(_sched(), came, "MPO", model=MODEL)
    assert got.out_now[ids["gone"]] > 0.95
    assert got.out_now[ids["missed_one"]] < 0.6
    assert got.since == dt.date.fromisoformat(_sched()[-1]["start_date"])


def test_missing_a_playoff_says_nothing_about_being_hurt():
    sched = _sched(20) + [{**r, "tournament_id": 200 + i, "cls": "playoff",
                           "start_date": (DAY0 + dt.timedelta(days=280 + 7 * i)).isoformat()}
                          for i, r in enumerate(_sched(3))]
    came, ids = _tour(20, uninvited=[])
    got = availability.read(sched, came, "MPO", model=MODEL)
    assert got.out_now[ids["uninvited"]] < 0.2


def _paths(out_now, listed=None, n_events=20, every=14):
    today = DAY0
    events = [(k, (today + dt.timedelta(days=7 + every * k)).isoformat()) for k in range(n_events)]
    reading = availability.Reading({}, dict(enumerate(out_now)), today)
    return availability.paths(reading, list(range(len(out_now))), events, listed, today=today, model=MODEL)


def test_drawn_absences_come_in_runs_at_the_models_rate():
    share = MODEL.share_out
    out = _paths([share, 0.0, 1.0]).draw(np.random.default_rng(0), 20000)
    x = np.stack([out[k] for k in range(20)], axis=2)
    assert x[:, 0].mean() == pytest.approx(share, abs=0.01)              # steady state stays put
    both = (x[:, 0, 4] & x[:, 0, 5]).mean()
    assert both > 0.85 * x[:, 0, 4].mean()                               # out one week, out the next
    assert x[:, 1, 0].mean() < 0.02 < x[:, 1, -1].mean()                 # healthy today: the chance builds
    assert x[:, 2, 0].mean() > 0.9 and x[:, 2, -1].mean() < 0.35         # out today: they come back


def test_a_published_list_says_they_will_be_back():
    listed = {5: np.array([True, False])}
    out = _paths([1.0, 1.0], listed).draw(np.random.default_rng(0), 5000)
    assert out[4][:, 0].mean() > 0.5                                     # until then, still out
    assert out[5][:, 0].mean() < 0.05                                    # a new absence is all that is left
    assert out[5][:, 1].mean() > 0.5


def test_switched_off_there_is_nothing_to_draw():
    assert availability.LIVE is None                                     # the suite's reference
    assert availability.paths(availability.Reading({}), [1], [(0, "2027-03-01")]) is None


def test_the_live_forecast_draws_them(tiny_world, monkeypatch):
    base = simulate.run("MPO", n_sims=1500, seed=5)
    monkeypatch.setattr(availability, "LIVE", MODEL)
    res = simulate.run("MPO", n_sims=1500, seed=5)
    tids = [e["tid"] for e in res.events_meta]
    live, major = tids.index(tiny_world.live_tid), tids.index(900004)
    assert np.array_equal(res.att_probs[live], base.att_probs[live])     # a live field is a fact
    listed = base.att_probs[major] >= 0.999
    assert listed.any()
    assert (res.att_probs[major][listed] > 0.95).all() and (res.att_probs[major][listed] < 1).any()
    assert np.array_equal(res.registered[major], listed)                 # and still reads as registered
    # a place in the Cup stays earned; who tees off is another matter
    assert (res.p_champ >= res.p_cut - 1e-9).all()
    assert res.p_cup_win.sum() == pytest.approx(1.0)
    assert res.strokes_hist.sum(axis=1).tolist() == [1500] * len(res.names)


def test_registered_reaches_the_bundle_and_the_snapshot(tiny_world, monkeypatch):
    import json
    from dgpt import export, movers, snapshot
    monkeypatch.setattr(availability, "LIVE", MODEL)
    res = simulate.run("MPO", n_sims=300, seed=5)
    export.export(res)
    b = json.loads((export.DOCS_DATA / "mpo.json").read_text(encoding="utf-8"))
    entered = {p["pdga"] for p in b["players"] if 900004 in p["reg"]}
    assert entered
    rows = {r["pdga_number"]: r["registered"] for r in snapshot._rows(res, "MPO", 2, "2026-08-01", "x")}
    now = movers._live_endpoint(b)
    assert all(rows[p] == now[p]["registered"] for p in rows)
    assert all("900004" in rows[p] for p in entered)
    for p in b["players"]:                                               # a bundle from before the field
        del p["reg"]
    assert set(movers._live_endpoint(b)) == set(now)


AWAY = availability.Model(1000.0, 150.0, away={"MPO": (-2.0, -0.5, -3.0), "FPO": (-2.0, 0.0, -3.0)})


def _two_seasons(played):
    """18 events in 2027, then `played` more from March 2028."""
    second = [{**r, "tournament_id": 300 + i, "start_date": (dt.date(2028, 3, 1) + dt.timedelta(days=14 * i)).isoformat()}
              for i, r in enumerate(_sched(played))]
    return _sched(18) + second


def test_not_coming_back_is_likelier_for_part_timers_and_lower_ratings():
    q = AWAY.leaves("MPO", np.array([1040.0, 1000.0, 1000.0]), np.array([0.9, 0.9, 0.3]))
    assert q[0] < q[1] < q[2]
    assert not MODEL.leaves("MPO", np.array([1000.0]), np.array([0.3])).any()        # not modelled: nobody


def test_a_silent_start_to_the_year_reads_as_gone_and_one_start_settles_it():
    sched = _two_seasons(6)
    came, ids = _tour(18, quiet=[], back=[])
    for p in came:
        came[p] = came[p] | {300 + i for i in range(6)}
    came[ids["quiet"]] -= {300 + i for i in range(6)}
    came[ids["back"]] -= {300 + i for i in range(1, 6)}
    got = availability.read(sched, came, "MPO", model=AWAY)
    assert got.gone_now[ids["quiet"]] > 0.2 and got.gone_now[ids["back"]] == 0.0
    assert got.out_now[ids["back"]] > 0.9                                # came once, then vanished: hurt
    assert availability.read(sched, came, "MPO", model=MODEL).gone_now[ids["quiet"]] == 0.0


def test_gone_is_for_the_whole_season_and_a_list_rules_it_out():
    today = dt.date(2027, 12, 28)
    events = [(k, (dt.date(2028, 3, 1) + dt.timedelta(days=14 * k)).isoformat()) for k in range(10)]
    reading = availability.Reading({}, {1: 0.0, 2: 0.0}, dt.date(2027, 11, 1), {1: 0.0, 2: 0.0}, {1: 0.5, 2: 0.5})
    rare = availability.Model(1e9, 1.0, away=AWAY.away)                  # no ordinary absences to speak of
    def draw(day0=events, listed=None):
        p = availability.paths(reading, [1, 2], day0, listed, today=today, model=rare)
        return np.stack([x for x in p.draw(np.random.default_rng(0), 4000).values()])
    x = draw()
    assert x[:, :, 0].mean() == pytest.approx(0.5, abs=0.03)
    assert (x.all(axis=0) | ~x.any(axis=0)).all()                        # every event or none
    x = draw(listed={9: np.array([True, False])})
    assert not x[:, :, 0].any() and x[:, :, 1].mean() == pytest.approx(0.5, abs=0.03)
    assert not draw([(0, "2027-12-30")]).any()                           # the same season: nobody leaves mid-year


def test_little_history_leans_on_players_rated_like_them():
    sched = _sched()
    every = {100 + i for i in range(24)}
    came = {k: set(every) for k in range(1, 21)} | {k: {100, 101} for k in range(21, 41)}
    ratings = {k: 1040.0 if k <= 20 else 990.0 for k in came}
    came[50], ratings[50] = {100 + i for i in range(0, 24, 2)}, 1040.0
    came[51], ratings[51] = set(came[50]), 990.0
    flat = availability.fields.participation_rates(sched, came, "MPO")
    near = availability.fields.participation_rates(sched, came, "MPO", ratings=ratings)
    assert flat[50] == flat[51]
    assert near[50]["us"] > flat[50]["us"] > near[51]["us"]
