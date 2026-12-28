"""The public scorecard (dgpt/scorecard.py).

What is pinned: that a market is only recorded once it is actually decided;
that snapshots taken after a market was decided are never graded (they would
flatter the score); that the naive "if the season ended today" reference is
what the skill is measured against; that a recorded outcome is never
rewritten; and that a broken input can never fail a publish.
"""
from __future__ import annotations

import json

import pytest

from dgpt import evaluate, liveodds, racecal, scorecard


def snap(date, pdga, rank, **p):
    row = {"snapshot_date": date, "events_completed": "20", "pdga_number": str(pdga),
           "cur_rank": str(rank), "p_champ": "", "p_cut": "", "p_gmc": "", "p_mvp": "",
           "p_cup_win": ""}
    row.update({k: str(v) for k, v in p.items()})
    return row


def bundle(players, completed=True, cup_done=True, cut=1, field=1):
    sched = [
        {"tid": 1, "cls": "elite", "end": "2026-08-01", "completed": completed},
        {"tid": 96418, "cls": "playoff", "end": "2026-09-20", "completed": completed},
        {"tid": 96419, "cls": "playoff", "end": "2026-09-27", "completed": completed},
        {"tid": 96421, "cls": "championship", "end": "2026-10-18", "completed": cup_done},
    ]
    meta = {"season": 2026, "cut": cut, "field_size": field, "gmc_cut": 1, "mvp_cut": 1,
            "gmc_tid": 96418, "mvp_tid": 96419}
    return {"meta": meta, "schedule": sched, "players": players}


def player(pdga, **p):
    base = {"pdga": pdga, "p_cut": 0.0, "p_champ": 0.0, "p_cup_win": 0.0}
    base.update(p)
    return base


# ------------------------------------------------------------- resolution

def test_standings_market_waits_for_the_season():
    b = bundle([player(1, p_champ=1.0), player(2)], completed=False)
    assert "made_cup" not in scorecard.resolve(b, [])
    b = bundle([player(1, p_champ=1.0), player(2)])
    r = scorecard.resolve(b, [])["made_cup"]
    assert r["yes"] == [1]
    # the deciding event is the last non-championship one
    assert r["through"] == "2026-09-27"


def test_standings_market_needs_an_all_binary_column():
    b = bundle([player(1, p_champ=0.97), player(2, p_champ=0.03)])
    assert "made_cup" not in scorecard.resolve(b, [])


def test_cup_win_waits_for_the_cup():
    b = bundle([player(1, p_cup_win=1.0), player(2)], cup_done=False)
    assert "won_cup" not in scorecard.resolve(b, [])
    b = bundle([player(1, p_cup_win=1.0), player(2)])
    assert scorecard.resolve(b, [])["won_cup"]["through"] == "2026-10-18"


def test_playoff_field_read_back_from_history():
    # open forecast, then the field is published (0/1), then zeroed post-event
    hist = [
        snap("2026-09-01", 1, 1, p_gmc=0.6), snap("2026-09-01", 2, 2, p_gmc=0.4),
        snap("2026-09-07", 1, 1, p_gmc=0.0), snap("2026-09-07", 2, 2, p_gmc=1.0),
        snap("2026-09-10", 1, 1, p_gmc=0.0), snap("2026-09-10", 2, 2, p_gmc=1.0),
        snap("2026-09-21", 1, 1, p_gmc=0.0), snap("2026-09-21", 2, 2, p_gmc=0.0),
    ]
    r = scorecard._resolve_field(hist, bundle([]), "p_gmc")
    assert r["yes"] == [2]
    assert r["set"] == "2026-09-07"
    assert r["through"] == "2026-09-01"   # only the snapshot before the field was set


def test_playoff_field_unresolved_before_the_event():
    hist = [snap("2026-09-07", 2, 2, p_gmc=1.0)]
    assert scorecard._resolve_field(hist, bundle([], completed=False), "p_gmc") is None


def test_recorded_outcomes_are_never_rewritten():
    store = {}
    assert scorecard.record_outcomes(store, 2026, "MPO", {"made_cup": {"yes": [1], "through": "x"}})
    assert not scorecard.record_outcomes(store, 2026, "MPO", {"made_cup": {"yes": [2], "through": "y"}})
    assert store["2026"]["mpo"]["made_cup"]["yes"] == [1]


# ---------------------------------------------------------------- grading

def test_post_resolution_snapshots_are_not_graded():
    hist = [
        snap("2026-09-01", 1, 2, p_champ=0.7), snap("2026-09-01", 2, 1, p_champ=0.3),
        # after the cutoff the model "knows" — grading this would be free points
        snap("2026-09-28", 1, 1, p_champ=1.0), snap("2026-09-28", 2, 2, p_champ=0.0),
    ]
    g = scorecard.grade(hist, "p_champ", {"yes": [1], "through": "2026-09-27", "k": 1})
    assert g["n_snapshots"] == 1
    assert g["by_date"]["d"] == ["2026-09-01"]
    # model: (0.7-1)^2 + (0.3-0)^2 over 2 = 0.09
    assert g["brier"] == pytest.approx(0.09)
    # naive: player 2 led the table that day, so it called the wrong one: (0-1)^2 + (1-0)^2 / 2
    assert g["brier_naive"] == pytest.approx(1.0)
    assert g["skill"] == pytest.approx(0.91)


def test_naive_perfect_reports_no_skill_rather_than_dividing_by_zero():
    hist = [snap("2026-09-05", 1, 1, p_cup_win=0.4), snap("2026-09-05", 2, 2, p_cup_win=0.6)]
    g = scorecard.grade(hist, "p_cup_win", {"yes": [1], "through": "2026-10-18", "k": 1})
    assert g["brier_naive"] == 0
    assert g["skill"] is None


def test_blank_predictions_are_skipped():
    # p_cup_win was not kept before September; blank is "no forecast", not 0%
    hist = [snap("2026-07-04", 1, 1), snap("2026-09-05", 1, 1, p_cup_win=0.5)]
    g = scorecard.grade(hist, "p_cup_win", {"yes": [1], "through": "2026-10-18", "k": 1})
    assert g["n_forecasts"] == 1


def test_reliability_excludes_certain_calls_and_counts_players():
    acts = {1: {"made_cup": 1}, 2: {"made_cup": 0}, 3: {"made_cup": 0}}
    hist = [snap("d1", 1, 1, p_champ=0.45), snap("d2", 1, 1, p_champ=0.42),
            snap("d1", 2, 2, p_champ=0.41), snap("d1", 3, 3, p_champ=0.0)]
    (lo, hi, n, mean_p, obs, players, hits), = evaluate.reliability(hist, acts, "p_champ", "made_cup")
    assert (lo, hi, n, players, hits) == (0.4, 0.5, 3, 2, 2)
    assert obs == pytest.approx(2 / 3)


def test_evaluate_brier_by_date_skips_blank_predictions():
    acts = {1: {"won_cup": 1}}
    hist = [snap("d1", 1, 1), snap("d2", 1, 1, p_cup_win=0.5)]
    out = evaluate.brier_by_date(hist, acts, "p_cup_win", "won_cup")
    assert [d for d, *_ in out] == ["d2"]


# ------------------------------------------------------------- fail safe

@pytest.fixture
def paths(monkeypatch, tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    monkeypatch.setattr(scorecard, "APP_DATA", docs)
    monkeypatch.setattr(scorecard, "OUT", docs / "scorecard.json")
    monkeypatch.setattr(scorecard, "OUTCOMES", tmp_path / "outcomes.json")
    monkeypatch.setattr(scorecard, "HISTORY_DIR", tmp_path)
    monkeypatch.setattr(racecal, "LEDGER", tmp_path / "win_calibration.csv")
    monkeypatch.setattr(liveodds, "HISTORY", tmp_path / "live_odds.csv")
    return tmp_path


def test_write_json_end_to_end(paths):
    (paths / "history_mpo.csv").write_text(
        "snapshot_date,events_completed,pdga_number,cur_rank,p_champ,p_cut,p_gmc,p_mvp,p_cup_win\n"
        "2026-09-01,20,1,2,0.7,0.7,,,\n2026-09-01,20,2,1,0.3,0.3,,,\n", encoding="utf-8")
    b = bundle([player(1, p_champ=1.0, p_cut=1.0), player(2)])
    (paths / "docs" / "mpo.json").write_text(json.dumps(b), encoding="utf-8")
    msg = scorecard.write_json()
    assert "new outcomes recorded" in msg
    card = json.loads((paths / "docs" / "scorecard.json").read_text())
    keys = [m["key"] for m in card["mpo"]["markets"]]
    assert keys == ["p_champ", "p_cut"]
    assert "GMC points cut" in card["mpo"]["pending"]
    assert json.loads((paths / "outcomes.json").read_text())["2026"]["mpo"]["made_cup"]["yes"] == [1]
    # second run: nothing new to record, same card
    assert "new outcomes" not in scorecard.write_json()


def test_write_json_never_raises(paths):
    (paths / "docs" / "mpo.json").write_text("{not json", encoding="utf-8")
    assert scorecard.write_json().startswith("scorecard: skipped")


def test_write_json_with_nothing_decided(paths):
    msg = scorecard.write_json()
    assert "0 markets graded" in msg
    card = json.loads((paths / "docs" / "scorecard.json").read_text())
    assert card["mpo"]["markets"] == [] and len(card["mpo"]["pending"]) == 6


def test_markets_cover_everything_evaluate_grades():
    assert {col for col, *_ in scorecard.MARKETS + scorecard.CURVE_MARKETS} == set(evaluate.OUTCOMES)


def test_flagged_days_are_left_out_of_every_grade_and_listed():
    """A day evaluate flags (here: its publish-gate checks could not run) is not
    a forecast of record: build() grades around it and says it did."""
    hist = [
        snap("2026-09-01", 1, 2, p_champ=0.7), snap("2026-09-01", 2, 1, p_champ=0.3),
        {**snap("2026-09-02", 1, 2, p_champ=0.0), "checks": "unchecked"},
        {**snap("2026-09-02", 2, 1, p_champ=1.0), "checks": "unchecked"},
    ]
    store = {"2026": {"mpo": {"made_cup": {"yes": [1], "through": "2026-09-27", "k": 1}}}}
    card = scorecard.build(store, 2026, {"mpo": hist})
    m = next(m for m in card["mpo"]["markets"] if m["key"] == "p_champ")
    assert m["by_date"]["d"] == ["2026-09-01"]
    assert m["brier"] == pytest.approx(0.09)
    # only days the history holds: the hand-kept list's July 2026 days are not in it
    assert card["mpo"]["excluded"] == [{"date": "2026-09-02", "reason": "publish-gate checks could not run"}]


def test_playoff_markets_say_they_grade_the_points_cut():
    labels = {col: label for col, _k, label, _m in scorecard.MARKETS}
    assert labels["p_gmc"].endswith("points cut") and labels["p_mvp"].endswith("points cut")
