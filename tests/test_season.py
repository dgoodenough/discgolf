"""The season spec (data/seasons/<year>.json, dgpt/season.py).

The 2026 file must reproduce, value for value, the rulebook dgpt/config.py
hardcoded through the 2026 season. The literals below are copied from that
config (commit 78a6e27a) on purpose: they are the record the spec is checked
against, and must not be "simplified" into reads of the spec itself.
"""
from __future__ import annotations

import pytest

from dgpt import config, season


def test_the_2026_spec_reproduces_the_2026_constants():
    config.use_season(2026)
    assert config.SEASON == 2026
    assert config.BASE_CURVES_CSV == config.DATA_DIR / "pointslogic" / "base_curves_2025.csv"
    assert config.MULTIPLIERS == {
        "elite": 1.0, "doubles": 1.0, "elite_plus": 4.0 / 3.0, "playoff": 5.0 / 3.0,
        "major": 2.0, "jomez": 0.0, "championship": 0.0}
    assert (config.COUNT_DGPT, config.COUNT_PLAYOFF, config.COUNT_MAJOR) == (10, 2, 2)
    assert config.MAJORS_COUNTED == 2 and config.TOP_N_FINISHES == 14
    assert config.JOMEZ_BANDS == ((1, 20.0), (5, 10.0), (10, 5.0))
    assert (config.TID_HEINOLA, config.TID_DOUBLES, config.TID_GMC, config.TID_MVP,
            config.TID_CHAMPIONSHIP, config.TID_USWDGC, config.TID_USDGC, config.TID_WORLDS) == (
        96413, 96416, 96418, 96419, 96421, 97341, 97346, 97344)
    assert config.DOUBLES_REG_URL == (
        "https://www.discgolfscene.com/tournaments/"
        "DGPT_Doubles_Championship_at_The_Preserve_2026/registration")
    assert config.END_DATE_EXTENSIONS == {96419: "2026-09-28"}
    assert config.TID_WORLDS_PLAYIN == 106696
    assert config.WORLDS_PLAYIN_SPOTS == {"MPO": 6, "FPO": 2} and config.PLAYIN_ROUNDS == 1
    assert config.SIDE_EVENTS == (
        {"key": "usdgc", "tid": 97346, "divisions": ("MPO",)},
        {"key": "throw-pink", "tid": 102613, "name": "Throw Pink", "divisions": ("FPO",)},
    )
    assert config.SIDE_SEARCH_TIERS == ("XA", "XM", "NT")
    assert config.PLAYOFF_QUAL["gmc"] == {"cut": {"MPO": 100, "FPO": 50}, "fill": {"MPO": 120, "FPO": 60}}
    assert config.PLAYOFF_QUAL["mvp"] == {"cut": {"MPO": 72, "FPO": 36}, "perf": {"MPO": 8, "FPO": 4}}
    assert config.PLAYOFF_QUAL["playoff1"] is config.PLAYOFF_QUAL["gmc"]
    assert config.PLAYOFF_QUAL["playoff2"] is config.PLAYOFF_QUAL["mvp"]
    assert config.CUP_ROUNDS == 4
    assert config.CUP_START_STROKES == {
        "MPO": [(1, -7), (2, -6), (4, -5), (8, -4), (12, -3), (16, -2), (24, -1), (28, 0)],
        "FPO": [(1, -6), (2, -5), (4, -4), (8, -3), (12, -2), (16, -1), (18, 0)],
    }
    gmc, mvp = config.REG_PHASES["gmc"], config.REG_PHASES["mvp"]
    assert [(p["opens"], p["label"]) for p in gmc] == [
        ("2026-03-23T18:00:00Z", "Full Tour Card holders"),
        ("2026-08-13T16:00:00Z", "DGPT standings wave 1"),
        ("2026-09-01T16:00:00Z", "DGPT standings wave 2")]
    assert gmc[0]["min_rating"] == {"MPO": 1010, "FPO": 930}
    assert [p.get("top") for p in gmc[1:]] == [{"MPO": 60, "FPO": 30}, {"MPO": 100, "FPO": 50}]
    assert [(p["opens"], p["label"]) for p in mvp] == [
        ("2026-08-13T22:00:00Z", "Tier 1 invites (post-Ledgestone)"),
        ("2026-09-01T16:00:00Z", "Tier 2 invites (post-Worlds)"),
        ("2026-09-21T00:00:00Z", "GMC performance qualifiers")]
    assert [p.get("top") for p in mvp[:2]] == [{"MPO": 50, "FPO": 25}, {"MPO": 72, "FPO": 36}]
    assert mvp[2]["perf"] == {"MPO": 8, "FPO": 4} and mvp[2]["after_role"] == "playoff1"
    assert config.MAJOR_TIDS_MPO == {97336, 97339, 97344}
    assert config.MAJOR_TIDS_FPO == {97336, 97339, 97344, 97341}
    assert config.JOMEZ_TIDS == {102001}
    assert config.cup_start_strokes("MPO")[:4] == [-7, -6, -5, -5]
    spec = season.load(2026)
    assert spec.cut("MPO") == 28 and spec.cut("FPO") == 18
    assert spec.field_size("MPO") == 32 and spec.field_size("FPO") == 20


def test_an_unknown_season_is_a_loud_error():
    with pytest.raises(season.SeasonError):
        season.load(1999)


def _row(tid, cls, start, **kw):
    return {"tournament_id": tid, "name": f"E{tid}", "cls": cls, "start_date": start,
            "end_date": start, "mpo": True, "fpo": True, "fpo_points": True,
            "completed": False, **kw}


def test_roles_are_found_by_class_and_date_not_by_id():
    config.use_season(2026)
    sched = [_row(2, "playoff", "2026-09-24"), _row(1, "playoff", "2026-09-17"),
             _row(3, "championship", "2026-10-15"), _row(4, "doubles", "2026-08-13")]
    r = season.roles(sched)
    assert [p["tournament_id"] for p in r.playoffs] == [1, 2]
    assert r.role_of(1) == "playoff1" and r.role_of(2) == "playoff2" and r.role_of(3) is None
    assert r.championship["tournament_id"] == 3
    assert r.events["doubles"]["tournament_id"] == 4


@pytest.mark.parametrize("sched", [
    [_row(1, "playoff", "2026-09-17"), _row(3, "championship", "2026-10-15")],
    [_row(1, "playoff", "2026-09-17"), _row(2, "playoff", "2026-09-24"),
     _row(5, "playoff", "2026-10-01"), _row(3, "championship", "2026-10-15")],
    [_row(1, "playoff", "2026-09-17"), _row(2, "playoff", "2026-09-24")],
])
def test_a_schedule_that_does_not_fit_the_postseason_raises(sched):
    """The 2026 failure mode was a silent None; a misfit is now an error."""
    config.use_season(2026)
    with pytest.raises(season.SeasonError):
        season.roles(sched)


def test_2027_carries_2026s_rules_forward_by_role():
    """Owner, 2026-12-19 (notes/SEASON_ROLLOVER.md §5a/§5b): every 2027 rule
    is 2026's by role until the DGPT publishes — and is marked assumed."""
    s26, s27 = season.load(2026), season.load(2027)
    assert s27.points["multipliers"] == s26.points["multipliers"]
    assert s27.points["count"] == s26.points["count"]
    assert s27.points["jomez_bands"] == s26.points["jomez_bands"]
    for p26, p27 in zip(s26.playoffs, s27.playoffs):
        assert p27["role"] == p26["role"] and p27["legacy"] == p26["legacy"]
        assert p27["cut"] == p26["cut"] and p27.get("fill") == p26.get("fill")
        assert p27.get("perf") == p26.get("perf")
        assert p27["reg_phases"] == []          # early-invite waves not modelled
        assert p27["final_after"] == "previous_event"
    for k in ("standings_cut", "field_size", "perf_from", "rounds", "start_strokes"):
        assert s27.championship[k] == s26.championship[k]
    assert [p["short_name"] for p in s27.playoffs] == ["Ivy Hill", "Kansas City Wide Open"]
    assert s27.status == "assumed"
    assumed = {a["what"].split(".")[0] for a in s27.assumptions()}
    assert {"points", "postseason", "invitationals", "participation"} <= assumed


def test_2027_has_no_hardcoded_2026_ids():
    config.use_season(2027)
    assert config.TID_GMC is None and config.TID_MVP is None
    assert config.TID_CHAMPIONSHIP is None and config.TID_DOUBLES is None
    assert config.MAJOR_TIDS_MPO == set() and config.END_DATE_EXTENSIONS == {}
    assert config.is_placeholder(270031) and not config.is_placeholder(109873)
    config.use_season(2026)
    assert not config.is_placeholder(270031)


def test_the_live_season_is_2027_and_its_schedule_is_on_file():
    """The rollover itself: the pipeline runs 2027, and the tracked live
    schedule the daily gate reads before the first build exists and fits the
    2027 spec (the gate fails closed on a missing file)."""
    from tests.conftest import LIVE_SEASON
    from dgpt import schedule
    assert LIVE_SEASON == 2027
    config.use_season(2027)
    try:
        assert schedule.SCHEDULE_CSV.name == "schedule_live_2027.csv"
        assert schedule.SCHEDULE_CSV.exists()
        rows = schedule.load()
        r = season.roles(rows)
        assert [p["short_name"] for p in r.playoffs] == ["Ivy Hill", "Kansas City Wide Open"]
        assert {x["tournament_id"] for x in rows if not x["placeholder"]} >= {109873, 109368, 109619}
        assert not any(x["completed"] for x in rows)
    finally:
        config.use_season(2026)


def test_default_rounds_by_season():
    """Before the PDGA stages an event, its round count comes from the season
    spec: 2026 assumed four only for majors; 2027 assumes four for every
    major, DGPT+ and playoff event (owner, 2026-12-20). Anything else is 3."""
    config.use_season(2026)
    try:
        assert config.DEFAULT_ROUNDS == {"major": 4}
        config.use_season(2027)
        r = config.DEFAULT_ROUNDS
        assert r == {"major": 4, "elite_plus": 4, "playoff": 4}
        assert r.get("elite", 3) == 3 and r.get("jomez", 3) == 3
    finally:
        config.use_season(2026)
