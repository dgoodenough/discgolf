"""dgpt.lab.livetails: the arithmetic, and that it finds a lean only where there is one."""
import numpy as np
import pytest

from dgpt import formreplay, scoremodel
from dgpt.lab import livetails as lt
from tests.test_formreplay import event


def _frame(rounds, rng=None, amount=0.0, rnd=0, at=9):
    rounds = np.asarray(rounds, float)
    mean, sd = np.linspace(-12, 6, len(rounds)), 4.0 * np.sqrt(rounds)
    miss = np.zeros(len(rounds)) if rng is None else scoremodel.leaning(rng, len(rounds), amount) * sd
    return lt.Frame(rnd, at, mean, sd, rounds, miss)


def _events(amount, n=6, players=80):
    out = []
    for i in range(n):
        rng = np.random.default_rng([3, i])
        frames = [_frame(np.full(players, r), rng, amount, rnd, at) for r, rnd, at in ((3, 0, 0), (2.5, 0, 9), (1, 2, 0), (.5, 2, 9))]
        won = np.zeros(players, bool)
        won[int((frames[-1].mean + frames[-1].miss).argmin())] = True
        out.append(lt.Event(i, "MPO", f"2025-0{i + 1}-01", f"2025-0{i + 1}-03", 3, won, frames))
    return out


@pytest.mark.parametrize("amount", [0.0, 0.6])
def test_win_odds_are_what_drawing_it_out_gives(amount):
    f = _frame([0.0, 0.5, 0.5, 1.0, 0.2])
    f.mean = np.array([-20.0, -19.0, -18.5, -15.0, -19.0])
    drawn = f.mean + scoremodel.leaning(np.random.default_rng(1), (200_000, 5), np.where(f.rounds > 0, amount, 0.0)) * f.sd
    assert lt.win_odds(f, amount) == pytest.approx(np.bincount(drawn.argmin(axis=1), minlength=5) / 200_000, abs=0.006)


def test_a_score_has_one_chance_shared_over_every_stroke():
    f = _frame([0.0, 1.0])
    total = 0.0
    for stroke in range(-40, 60):
        f.miss = np.array([0.0, float(stroke)])
        total += np.exp(lt.chance(f, 0.6)).sum()                 # a player who is in is not graded
    assert total == pytest.approx(1.0, abs=1e-3)


def test_adds_up_starts_at_the_event_s_own_lean_and_grows():
    k = lt.growing(0.6, np.array([3.0, 1.5, 0.5, 1 / 18]), 3)
    assert k[0] == 0.6 and (np.diff(k) > 0).all() and k.max() <= scoremodel.MAX_SKEW


@pytest.mark.parametrize("amount", [0.0, 0.6])
def test_the_fit_finds_the_lean_that_is_there_and_none_that_is_not(amount):
    events = _events(amount)
    m = lt.fit([lt.likelihoods(e) for e in events])
    assert m["in play"] == pytest.approx(amount, abs=0.15 if amount else 0.3)
    m["whole"] = 0.6
    graded = [(e, lt.grade((e, m))) for e in events]
    gain = lt.compare(graded, "skewed")[0]
    assert gain[0] > 0 if amount else gain[0] < 0


def test_only_finished_holes_count_and_the_live_model_forecasts_the_rest():
    replay = event(seed=3)                                  # everyone tees off at once, three rounds
    e = lt.frames_of(replay)
    assert [(f.rnd, f.at) for f in e.frames] == [(0, 0), *formreplay.moments(replay)]
    f = e.frames[1]                                         # nine holes in
    assert np.allclose(f.rounds, 2.5)
    left, sd = scoremodel.LIVE.remaining("MPO", replay.ratings, replay.ratings.mean(), f.rounds)
    assert np.allclose(f.sd, sd)
    first = (replay.rnd == 0) & (replay.hole < 9)
    assert np.allclose(f.mean, np.bincount(replay.who[first], (replay.score - replay.par)[first]) + left)
    total = np.bincount(replay.who, replay.score)
    assert np.allclose(f.miss, total - total.mean() - (f.mean - f.mean.mean()))
