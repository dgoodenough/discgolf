"""dgpt.evaluate: the end-of-season scorecard."""
import pytest

from dgpt import evaluate


def _row(date, n, ev, **p):
    base = {"snapshot_date": date, "events_completed": str(ev), "pdga_number": str(n),
            "p_champ": "0", "p_cut": "0", "p_gmc": "0", "p_mvp": "0", "p_cup_win": ""}
    base.update({k: str(v) for k, v in p.items()})
    return base


HIST = [
    # open: gmc gate uncertain, cup-win column not yet recorded (blank)
    _row("2026-07-01", 1, 13, p_gmc=0.9, p_cut=0.6),
    _row("2026-07-01", 2, 13, p_gmc=0.2, p_cut=0.1),
    # gate locked: 0/1
    _row("2026-09-10", 1, 21, p_gmc=1, p_cut=0.8, p_cup_win=0.3),
    _row("2026-09-10", 2, 21, p_gmc=0, p_cut=0.05, p_cup_win=0.01),
    # playoff played: column retired to all-zero
    _row("2026-09-25", 1, 22, p_gmc=0, p_cut=1, p_cup_win=0.3),
    _row("2026-09-25", 2, 22, p_gmc=0, p_cut=0, p_cup_win=0.01),
    # a player who later fell off the roster
    _row("2026-07-01", 3, 13, p_gmc=0.01),
]

BUNDLE = {"players": [
    {"pdga": 1, "name": "A", "p_cut": 1.0, "p_champ": 1.0, "p_cup_win": 1.0},
    {"pdga": 2, "name": "B", "p_cut": 0.0, "p_champ": 0.0, "p_cup_win": 0.0},
]}


def test_actuals_from_bundle_reads_locked_gate_and_zero_fills():
    a = evaluate.actuals_from_bundle(BUNDLE, HIST)
    assert a[1] == {"pdga_number": 1, "auto_bid": 1, "made_cup": 1, "made_gmc": 1,
                    "made_mvp": 0, "won_cup": 1, "finished_first": 0, "mvp_bid": 0}
    assert a[2]["made_gmc"] == 0
    assert a[3] == {"pdga_number": 3, "auto_bid": 0, "made_cup": 0, "made_gmc": 0,
                    "made_mvp": 0, "won_cup": 0, "finished_first": 0, "mvp_bid": 0}


def test_actuals_from_bundle_refuses_a_live_bundle():
    live = {"players": [{"pdga": 1, "name": "A", "p_cut": 0.5, "p_champ": 1.0, "p_cup_win": 0.0}]}
    with pytest.raises(ValueError):
        evaluate.actuals_from_bundle(live, HIST)


def test_blank_and_retired_snapshots_are_not_graded():
    a = evaluate.actuals_from_bundle(BUNDLE, HIST)
    gmc = evaluate.scores_by_date(HIST, a, "p_gmc", "made_gmc")
    assert [s["date"] for s in gmc] == ["2026-07-01", "2026-09-10"]   # 09-25 retired
    assert gmc[1]["brier"] == 0.0
    cup = evaluate.scores_by_date(HIST, a, "p_cup_win", "won_cup")
    assert [s["date"] for s in cup] == ["2026-09-10", "2026-09-25"]   # blank 07-01 skipped
    # the legacy entry point no longer crashes on a blank column
    assert len(evaluate.brier_by_date(HIST, a, "p_cup_win", "won_cup")) == 2


def test_calibration_by_player_counts_each_player_once():
    a = evaluate.actuals_from_bundle(BUNDLE, HIST)
    rows = evaluate.calibration_by_player(HIST, a, "p_cut", "auto_bid")
    assert sum(n for _, n, _, _ in rows) == 2
