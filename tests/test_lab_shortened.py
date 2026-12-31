"""Events cut short (dgpt/lab/shortened.py), on made-up weeks where the answer is known."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import numpy as np
import pytest

from dgpt import archive, config
from dgpt.lab import shortened as S

pytestmark = pytest.mark.usefixtures("shipped_model")


def _week(k=0, scheduled=3, played=3, last=False, cause="", division="MPO", cards=None, n=20):
    rng = np.random.default_rng(k)
    mu = np.linspace(-3, 3, n)
    if cards is None:
        cards = mu[:, None] + rng.normal(0, 3, (n, int(np.ceil(played))))
    total = np.nansum(cards, axis=1)
    day = dt.date(2022, 1, 1) + dt.timedelta(days=7 * k)
    return S.Week(2022, k, division, "", day, day + dt.timedelta(days=2), scheduled, played, last, cause, True, mu,
                  np.full(n, 4.0), 1000 - 6 * mu, total.argsort().argsort() + 1, cards)


PAGE = """<li class="tournament-date">Date: 30-Aug to 01-Sep-2019</li>
<h3 class="division" id="MPO">MPO</h3><table class="results sticky"><tbody>
<tr class="odd"><td rowspan="1" class="place">1</td><td title="propagator" class="player-rating propagator">1012</td>
<td class="round" rowspan="1">57</td><td class="round-rating">1041</td><td class="round" rowspan="1">51</td><td class="round" rowspan="1"></td></tr>
<tr class="even"><td class="place">2</td><td class="player-rating">990</td><td class="round">60</td><td class="round">999</td><td class="round"></td></tr>
<tr class="odd"><td class="place">3</td><td class="player-rating"></td><td class="round">60</td><td class="round">60</td><td class="round"></td></tr>
</tbody></table><h3 class="division" id="MA1">MA1</h3><table class="results"><tbody></tbody></table>"""


def test_a_results_page_is_read():
    got = S.parse(PAGE)
    assert set(got) == {"MPO"}
    # the third round nobody played is gone, 999 is a round not finished, no rating is nobody to forecast
    assert got["MPO"] == {"rounds": 2, "places": [1, 2], "ratings": [1012, 990], "scores": [[57, 51], [60, None]]}
    assert S.dates(PAGE) == (dt.date(2019, 8, 30), dt.date(2019, 9, 1))


def test_the_list_of_cuts_agrees_with_what_was_played_and_misses_none(monkeypatch):
    monkeypatch.setattr(archive, "ROOT", config.REPO_ROOT / "data" / "archive")      # read only
    cut = S.cuts()
    for w in S.old_weeks(cut):
        assert w.cards.shape[1] == w.played                  # a listed event did stop there
    for c in cut.values():
        assert float(c["scheduled"]) - float(c["played"]) in {k for k, _ in S.KINDS}
    for year in range(2022, 2027):                           # 2027's are for the report to point out
        assert S.unlisted(year) == []
    monkeypatch.setattr(S, "cuts", dict)
    found = [x.rsplit(", ", 1)[1] for year in range(2022, 2027) for x in S.unlisted(year)]
    assert sorted(found) == sorted(d for (_, d), c in cut.items() if int(c["season"]) >= 2022)


def test_fewer_rounds_is_more_luck():
    w = _week()
    full, less = S.chances(w, 3), S.chances(w, 2)
    assert less[0] < full[0] and less[-1] > full[-1]
    assert full.sum() == pytest.approx(1) and less.sum() == pytest.approx(1)


def test_a_rate_leans_on_both_divisions_and_skips_the_pandemic():
    weeks = [_week(k, division=d) for k in range(50) for d in ("MPO", "FPO")]
    none = S.rates(weeks, "MPO")
    weeks += [_week(60, 3, 2, True, S.PANDEMIC)]
    assert S.rates(weeks, "MPO")[0] <= none[0]
    weeks += [_week(61 + k, 3, 2, k == 0) for k in range(4)]
    mpo, fpo = S.rates(weeks, "MPO"), S.rates(weeks, "FPO")
    assert mpo[0] > fpo[0] > none[0] and mpo[1] < 0.01
    assert S.rates(weeks, "MPO", last=True)[0] < mpo[0]


def test_with_nothing_left_the_leader_has_won():
    cards = np.full((20, 3), 60.0)
    cards[4, 0] = cards[7, 1] = 55
    cards[9, 2] = 40                                        # the last round is not looked at
    ix, p = S.last_round(_week(cards=cards), 0.0)
    assert p[4] == p[7] == 0.5 and p.sum() == 1
    _, live = S.last_round(_week(cards=cards))
    assert 0 < live[4] < 0.5
    short = _week(played=2, last=True, cards=cards[:, :2])  # one that did stop there looks the same
    np.testing.assert_allclose(S.last_round(short)[1], live)


def test_the_grade_never_sees_the_event_it_grades():
    weeks = [_week(k) for k in range(S.WARMUP + 5)]
    before = S.walk(weeks, "MPO", False)
    assert len(before) == 5
    weeks[-1] = _week(S.WARMUP + 4, 3, 2, True)
    after = S.walk(weeks, "MPO", False)
    assert [g.rate.tolist() for g in after] == [g.rate.tolist() for g in before]


def test_a_cut_season_changes_only_what_was_cut(monkeypatch):
    from dgpt import guests, scoremodel, simulate
    c, n = 4000, 6
    seen = []

    def run(division, n_sims):
        rng = np.random.default_rng(1)
        rtg = np.linspace(960, 1040, n)
        event = simulate.guests.scores(scoremodel.LIVE, rng, division, rtg, np.ones((c, n), bool), np.full(c, 1000.0), 3, None, n)
        levels = scoremodel.LIVE.season_levels(np.random.default_rng(2), division, rtg, c)
        cup = simulate.scoremodel.scores(rng, (c, n), np.zeros((c, n)), np.full(n, 8.0), levels, 4)
        seen.append((event, cup))
        z = np.zeros(n)
        return SimpleNamespace(names=["a"] * n, p_cup_win=z, p_first=z, p_champ=z, mean_points=z)
    monkeypatch.setattr(simulate, "run", run)
    held = guests.scores, simulate.scoremodel
    S.season_odds(("MPO", (0.0, 0.0), c))
    S.season_odds(("MPO", (0.25, 0.0), c))
    S.season_odds(("MPO", (1.0, 0.0), c))
    assert (guests.scores, simulate.scoremodel) == held
    plain, some, every = seen
    for k, rounds in ((0, 3), (1, 4)):
        moved = (plain[k] != some[k]).any(axis=1)
        assert moved.mean() == pytest.approx(0.25, abs=0.03)
        assert (plain[k] != every[k]).any(axis=1).all()
        assert every[k][:, 0].std() / plain[k][:, 0].std() == pytest.approx(np.sqrt((rounds - 1) / rounds), abs=0.03)
