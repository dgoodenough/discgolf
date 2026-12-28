"""In-event form: the formula, and that the replay sees only finished holes."""
from dataclasses import replace

import numpy as np

from dgpt import formreplay as fr
from dgpt import scoremodel as sm

RATINGS = np.array([1040.0, 1000.0, 980.0])
SHIPPED = sm.LIVE          # taken at import: the suite pins sm.LIVE to an older model
MODEL = replace(SHIPPED, form={"MPO": 1.6, "FPO": 1.6})


def form(played, strokes):
    return sm.Form(np.asarray(played, float), np.asarray(strokes, float), np.full(3, RATINGS.mean()))


def ask(model, rounds, f=None):
    return model.remaining("MPO", RATINGS, RATINGS.mean(), np.asarray(rounds, float), form=f)


def test_off_or_nothing_known_is_todays_answer():
    f = form([1, 1, 1], [-9, 0, 9])
    for a, b in ((ask(SHIPPED, [2, 2, 2]), ask(SHIPPED, [2, 2, 2], f)), (ask(SHIPPED, [2, 2, 2]), ask(MODEL, [2, 2, 2]))):
        np.testing.assert_array_equal(a, b)
    assert SHIPPED.form is None and "form" not in SHIPPED.signature() and "form" in MODEL.signature()


def test_before_a_three_round_event_it_is_the_same_forecast():
    np.testing.assert_allclose(ask(SHIPPED, [3, 3, 3]), ask(MODEL, [3, 3, 3], form([0, 0, 0], [0, 0, 0])))


def test_a_good_week_carries_in_part_and_more_of_it_the_longer_it_lasts():
    level = lambda n, a_round: (ask(MODEL, [1, 1, 1], form([n] * 3, [n * a_round] * 3))[0]
                                - ask(MODEL, [1, 1, 1], form([n] * 3, [0] * 3))[0])[1]
    assert -3 < level(2, -3.0) < level(1, -3.0) < 0
    spread = [ask(MODEL, [1, 1, 1], form([n] * 3, [0] * 3))[1][1] for n in (0, 1, 2)]
    assert spread[0] > spread[1] > spread[2]


def test_playing_to_your_rating_is_no_form():
    f = form([2, 2, 2], SHIPPED.expected("MPO", RATINGS, RATINGS.mean(), 2.0))
    np.testing.assert_allclose(ask(MODEL, [1, 1, 1], f)[0], ask(SHIPPED, [1, 1, 1])[0])


def event(week=0.0, players=60, rounds=3, seed=0):
    rng = np.random.default_rng(seed)
    who, rnd, hole = (a.ravel() for a in np.meshgrid(np.arange(players), np.arange(rounds), np.arange(18), indexing="ij"))
    level = rng.normal(0, week, players)
    score = 3 + level[who] / 18 + rng.normal(0, 0.8, len(who))
    total = np.bincount(who, score)
    return fr.Replay(seed, "MPO", f"2026-01-{seed + 1:02d}", f"2026-01-{seed + 1:02d}", np.full(players, 1000.0),
                     np.ones(players, bool), total == total.min(), who, rnd, rnd * 18 + hole, score,
                     np.full(len(who), 3.0), (hole + 1) * fr.PACE, rounds)


def test_the_size_of_a_week_is_recovered():
    assert abs(fr.fitted([event(2.0, seed=k) for k in range(20)] + [replace(event(), division="FPO")])["MPO"] - 2.0) < 0.25


def test_holes_not_finished_yet_are_not_seen():
    e = event(seed=3)
    seen = (e.rnd == 0) & (e.minute <= 9 * fr.PACE)
    before = fr.so_far(e, seen)
    np.testing.assert_allclose(before.played, 0.5)
    e.score[~seen] += 100
    np.testing.assert_array_equal(fr.so_far(e, seen).strokes, before.strokes)


def test_sizes_come_from_earlier_events_only():
    got = fr.sizes([event(2.0, seed=k) for k in range(6)])
    assert got[: fr.WARMUP] == [None] * fr.WARMUP and all(got[fr.WARMUP:])
    changed = [event(2.0, seed=k) for k in range(6)]
    changed[4].score[changed[4].who < 5] += 1
    assert fr.sizes(changed)[4] == got[4] and fr.sizes(changed)[5] != got[5]


def test_expected_place():
    np.testing.assert_allclose(fr.expected_place(np.array([0.0, 5.0, 5.0]), np.zeros(3)), [1, 2.5, 2.5], atol=1e-3)
