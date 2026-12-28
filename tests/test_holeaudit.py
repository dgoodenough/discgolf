"""The hole-skill audit (dgpt/lab/holeaudit.py) and the lab options it needs."""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

import numpy as np
import pytest

from dgpt.lab import backtest, data, holeaudit, holes, models
from tests.test_holes import _attributes, _event
from tests.test_lab import _season


def test_metric_layouts_are_read_in_feet():
    def lengths(units):
        e = _event(1, dt.date(2026, 3, 1), [1000])
        layout = {"units": units, "course_id": "7", "hole_pars": "3,4", "hole_lengths": "100,200"}
        data._add_holes(e, [1], [1], {1: {1: {"layout_id": "70", "hole_scores": "3,4"}}},
                        {(1, 70): layout})
        return list(e.h_len)
    assert lengths("Feet") == [100, 200]
    assert np.allclose(lengths("Meters"), [328.084, 656.168])


def test_a_course_fact_does_not_leak_between_layouts_with_no_course(tmp_path, monkeypatch):
    _attributes(tmp_path, monkeypatch, [(-1, "", 1, "wooded", 3), (-1, 70, 2, "wooded", 2)])
    e = _event(1, dt.date(2026, 3, 1), [1000], course=-1)
    w = holes.attribute(e, "wooded")
    assert np.isnan(w[e.h_no == 1]).all() and set(w[e.h_no == 2]) == {2.0}
    assert holes.coverage(e, "wooded") == 0.25
    holes._table.cache_clear()


def test_a_staged_table_is_read_only_while_asked_for(tmp_path):
    path = tmp_path / "staged.csv"
    path.write_text("course_id,layout_id,hole,attribute,value,source\n7,,1,wooded,3,test\n",
                    encoding="utf-8")
    before = holes.ATTRIBUTES_CSV
    with holes.table(path):
        assert holes.known_attributes() == ("wooded",)
        assert models.HoleSlope("a", "", (), attrs=("par4",))._attrs() == ("par4", "wooded")
        assert models.HoleSlope("b", "", (), attrs=("par4",), auto=False)._attrs() == ("par4",)
    assert holes.ATTRIBUTES_CSV == before


def test_clip_bounds_a_rare_flag(tmp_path):
    path = tmp_path / "flags.csv"
    path.write_text("course_id,layout_id,hole,attribute,value,source\n" + "".join(
        f"7,,{h},island,{int(h == 1)},test\n" for h in range(1, 19)), encoding="utf-8")
    evs = [e for e in _season(n_events=2) if e.division == "MPO"]
    for e in evs:
        e.h_course[:], e.ids = 7, None
    with holes.table(path):
        holes.add_skills(evs, ("island",))
        free = evs[1].evidence["island"][1].max()
        holes.add_skills(evs, ("island",), clip=2.0)
        assert evs[1].evidence["island"][1].max() < free


def test_rating_lines_keep_rating_out_of_a_hole_type_skill():
    evs = [e for e in _season(n_events=6) if e.division == "MPO"]
    for e in evs:                        # a rating point is worth more on par 4s; nobody has a skill
        add = -(e.rating - e.rating.mean())[e.h_i] / 60 * (e.h_par == 4)
        e.h_score = e.h_score + add
    def corr(lines):
        holes.add_skills(evs, ("par4",), rating_lines=lines)
        return np.corrcoef(evs[-1].skill["par4"], evs[-1].rating)[0, 1]
    assert corr(False) < -0.6 and abs(corr(True)) < 0.3


def test_each_division_keeps_its_own_final_fit():
    evs = _season(n_events=6)
    for e in evs:
        if e.division == "FPO":
            e.score = e.score * 2
    res = backtest.walk_forward(evs, [models.Candidate("baseline", "", ("rating",))], sims=0)
    mpo, fpo = (res[d]["final"]["baseline"].beta[0] for d in ("MPO", "FPO"))
    assert 1.5 < fpo / mpo < 2.5          # not both the last division fitted


def test_gain_counts_only_the_players_kept():
    e = _event(1, dt.date(2026, 3, 1), [1000, 990, 980])
    res = {"events": [e], "grades": {"baseline": [{"ll_each": np.zeros(3)}],
                                     "x": [{"ll_each": np.array([1.0, 2.0, 9.0])}]}}
    assert backtest.gain(res, "x")["gain"] == 4
    kept = backtest.gain(res, "x", keep=lambda e: e.rating > 985)
    assert kept["gain"] == 1.5 and kept["players"] == 2
    assert backtest.gain(res, "x", keep=lambda e: np.zeros(e.n, bool)) is None


def test_components_find_the_skill_and_shrinkage_put_in():
    rng = np.random.default_rng(0)
    who = np.repeat(np.arange(1500), 10)
    den = np.full(len(who), 54.0)
    skill = rng.normal(0, 0.05, 1500)[who]                       # 0.9 strokes a round
    num = den * skill + rng.normal(0, np.sqrt(0.5 * 54), len(who))
    r = holeaudit.components(who, num, den)
    assert r["lo"] < 0.9 < r["hi"] and abs(r["shrink"] - 200) < 40


def test_liking_one_course_is_not_a_hole_type_skill():
    rng = np.random.default_rng(1)
    who, course = np.repeat(np.arange(1500), 12), np.tile(np.repeat([1, 2, 3], 4), 1500)
    den = np.full(len(who), 54.0)
    likes = rng.normal(0, 0.05, (1500, 4))[who, course]
    num = den * likes + rng.normal(0, np.sqrt(0.5 * 54), len(who))
    assert holeaudit.components(who, num, den)["lo"] > 0
    r = holeaudit.components(who, num, den, course=course)
    assert r["lo"] < 0 < r["hi"]


def test_strict_records_drop_form_and_length(tmp_path):
    path = tmp_path / "w.csv"
    evs = [e for e in _season(n_events=2) if e.division == "MPO"]
    e = evs[1]
    path.write_text("course_id,layout_id,hole,attribute,value,source\n" + "".join(
        f"7,,{h},wooded,{h * 7 % 4},test\n" for h in range(1, 19)), encoding="utf-8")
    for x in evs:
        x.h_course[:], x.ids = 7, None
    with holes.table(path):
        before = holeaudit.strict_records(evs, "wooded")
        e.h_score = e.h_score + np.where(e.h_i == 0, 0.5, 0.0)      # one player, worse all day
        after = holeaudit.strict_records(evs, "wooded")
    assert len(before[0]) and np.allclose(before[2], after[2])
    first = np.flatnonzero(before[0] == e.pdga[0])
    assert np.allclose(before[1][first], after[1][first], atol=0.05)


def test_an_attribute_that_cancels_out_does_not_tell_events_apart(monkeypatch):
    monkeypatch.setattr(holes, "attribute", lambda e, name: np.array(e[name], dtype=float))
    evs = [{"turn": [-1, 1, -1, 1], "trees": [0, 0, 0, np.nan]}, {"turn": [1, -1, 1, -1], "trees": [3, 3, 3, 3]}]
    assert holeaudit.between_events(evs, "turn") == 0
    assert holeaudit.between_events(evs, "trees") == pytest.approx(1.0, abs=0.02)


def test_staged_rows_are_facts_about_archived_holes():
    with open(holeaudit.STAGED, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    layouts = []                         # the tracked archive: archive.ROOT is re-rooted in tests
    for path in (Path(__file__).resolve().parent.parent / "data" / "archive").glob("*/layouts.csv"):
        with open(path, newline="", encoding="utf-8") as f:
            layouts += csv.DictReader(f)
    known = {(x["course_id"], x["layout_id"]) for x in layouts}
    courses = {c for c, _ in known}
    keys = set()
    for r in rows:
        assert list(r) == holes.ATTRIBUTE_FIELDS and r["attribute"] not in holes.BUILT_IN
        float(r["value"])
        assert 1 <= int(r["hole"]) <= 18 and r["source"].split(":")[0] in ("manual", "caddie")
        assert (r["course_id"], r["layout_id"]) in known if r["layout_id"] else r["course_id"] in courses
        keys.add((r["course_id"], r["layout_id"], r["hole"], r["attribute"]))
    assert len(keys) == len(rows)
