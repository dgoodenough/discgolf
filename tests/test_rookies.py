"""Rookie of the Year (dgpt/rookies.py)."""
import csv
import json
from pathlib import Path

import numpy as np
import pytest

from dgpt import config, export, rookies, simulate, tourcards

from .test_rollover_2027 import early, pre  # noqa: F401
from . import world_2027 as w27

REAL = Path(__file__).resolve().parent.parent / "data" / "rookies_2027.csv"


@pytest.mark.parametrize("starts, cards, cups, want", [
    ({2023: 1, 2024: 4, 2025: 1, 2026: 5}, set(), set(), 2026),      # the tenth, over a career
    ({2023: 1, 2026: 6}, set(), set(), 2026),                        # six in a season
    ({2024: 5, 2025: 4}, set(), set(), None),                        # nine, never six
    ({2024: 3, 2026: 6}, {2025}, set(), 2025),                       # a card counts without a start
    ({2024: 2}, set(), {2024}, 2024),
    ({}, set(), set(), None),
])
def test_the_rule(starts, cards, cups, want):
    assert rookies.rookie_year(starts, cards, cups)[0] == want


def test_the_file_agrees_with_the_dgpt():
    """The candidates and winners its awards page names, except those only
    there on a card no list shows (which the file takes from StatMando)."""
    with REAL.open(newline="", encoding="utf-8") as f:
        year = {(r["division"], tourcards._norm(r["name"])): r["rookie_year"] for r in csv.DictReader(f)}
    named = {
        ("MPO", "2026"): "Levi Stout,Rainers Balodis,Wyatt Mahoney,Dallas Garber,Jonathan Borzick,Miles Sayer,"
                         "Elijah Rider Brandt,Arvid Håkansson,Oiva Päivänsalo,Nikola Arkko",
        ("FPO", "2026"): "Addison Woodard,Kylie Kohut,MJ Gager,Peyton Kohut,Elizabete Pēkšena,Therese Cuevas,"
                         "Shelby Cowen,Tailey Rowley,Alecia Hinkson,Netta Leppäaho",
        ("MPO", "2025"): "Rasmus Saukkoriipi,Harry Chace,Teemu Lampainen",
        ("FPO", "2025"): "Rebecca Don,Iida Lehtomäki,Taylor Chocek",
        ("MPO", "2024"): "Jesse Nieminen", ("FPO", "2024"): "Emily Weatherman",
    }
    wrong = {n: year.get((div, tourcards._norm(n))) for (div, y), names in named.items()
             for n in names.split(",") if year.get((div, tourcards._norm(n))) != y}
    assert wrong == {}


def test_who_is_eligible_in_a_season():
    c = rookies.Candidates(np.array([True, True, True, True, False]), np.array([True, False, False, False, False]),
                           np.array([0, 0, 8, 0, 0]))
    played = np.array([[0, 5, 2, 1, 9], [0, 6, 1, 1, 9]])
    cup = np.array([[False, False, False, True, True], [False] * 5])
    assert c.eligible(played, cup).tolist() == [[True, False, True, True, False], [True, True, False, False, False]]


def test_reading_the_pages():
    page = """<h3 class="division" id="MPO">x</h3><table class="results"><td class="pdga-number">11</td>
      <td class="pdga-number">12</td></table><h3 class="division" id="MA1">x</h3><table class="results">
      <td class="pdga-number">13</td></table>"""
    assert rookies.parse_results(page) == {"MPO": [11, 12]}
    assert rookies.parse_rookies('<tr><td>1</td><td><a href="/player/jarod-obrien/profile"> Jarod\n O&#039;Brien</a></tr>') \
        == ["Jarod O'Brien"]


def _history(rows, veterans=()):
    with open(rookies.path(), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(rookies.FIELDS)
        w.writerows([("MPO", p, "", s, y, "") for p, s, y in rows] + [("MPO", p, "", 50, 2020, "") for p in veterans])


def test_no_file_no_forecast(early):
    res = simulate.run("MPO", n_sims=200)
    assert res.p_roy is None and res.p_rookie is None


def test_an_unreadable_file_costs_nothing(early, capsys):
    rookies.path().write_text("nonsense\n1\n", encoding="utf-8")
    assert simulate.run("MPO", n_sims=200).p_roy is None
    assert "rookies: skipped" in capsys.readouterr().out


def test_the_odds_and_nothing_else_moves(early):
    before = simulate.run("MPO", n_sims=600)
    ids = before.pdga_numbers
    new = ids[3:6]
    _history([(new[0], 9, ""), (new[1], 0, ""), (new[2], 0, "")], [p for p in ids if p not in new])
    res = simulate.run("MPO", n_sims=600)
    for k in ("mean_points", "mean_rank", "p_cut", "p_champ", "p_cup_win", "rank_hist", "att_probs"):
        assert (getattr(before, k) == getattr(res, k)).all(), k
    at = [ids.index(p) for p in new]
    assert res.p_roy.sum() == pytest.approx(res.p_roy[at].sum())      # veterans never win it
    assert 0.9 < res.p_roy.sum() <= 1 + 1e-9
    assert (res.p_roy <= res.p_rookie + 1e-9).all()
    # nine before the season, and one banked this one: a rookie in every season
    banked = len(res.banked[at[0]])
    assert banked and res.p_rookie[at[0]] == 1


def test_the_bundle(early):
    ids = simulate.run("MPO", n_sims=100).pdga_numbers
    _history([(ids[0], 9, "")], ids[1:])      # who has a card on the real list
    export.export(simulate.run("MPO", n_sims=300))
    b = json.loads((export.DOCS_DATA / "mpo.json").read_text(encoding="utf-8"))
    assert b["meta"]["roy"] == {"season_starts": 6, "career_starts": 10, "source": rookies.SOURCE}
    assert {p["pdga"]: p["roy"] for p in b["players"] if "roy" in p} == \
        {ids[0]: {"p": 1.0, "rookie": 1.0, "before": 9, "card": 1}}
    core = json.loads((export.DOCS_DATA / "mpo.core.json").read_text(encoding="utf-8"))
    assert any("roy" in p for p in core["players"])
