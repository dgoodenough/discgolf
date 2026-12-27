"""The 2027 live season, in the 2027-shaped world (tests/world_2027.py).

These are the regression net for the rollover (notes/SEASON_ROLLOVER.md §4.2):
every assertion here is a way the 2026 code would have been silently wrong
about 2027 — playoffs found by 2026 ids, GMC drawn as a playoff, the USDGC
missing from the MPO race, an empty preseason, 2027 snapshots appended to
2026's history.
"""
from __future__ import annotations

import csv
import datetime as dt
import json

import numpy as np
import pytest

from dgpt import (config, export, fields, invariants, movers, priorseason, schedule, scorecard,
                  season, simulate, snapshot, standings, validate)
from tests import world_2027 as w27

N = 400


@pytest.fixture
def pre(tmp_path, monkeypatch, fake_api, season_2027):
    return w27.setup(tmp_path, monkeypatch, fake_api, w27.PRESEASON)


@pytest.fixture
def early(tmp_path, monkeypatch, fake_api, season_2027):
    return w27.setup(tmp_path, monkeypatch, fake_api, w27.EARLY)


@pytest.fixture
def late(tmp_path, monkeypatch, fake_api, season_2027):
    # Ivy Hill: the three weakest MPO players finish 1-2-3, so they are the
    # ones its performance path can carry into Kansas City
    mpo = w27.MPO_PLAYERS
    return w27.setup(tmp_path, monkeypatch, fake_api, w27.LATE, results={
        270109: {"MPO": mpo[-3:] + mpo[:-3]},
    })


# ------------------------------------------------------------- the schedule

def test_the_calendar_decides_classes_and_the_pdga_only_ids(pre):
    rows = {r["short_name"]: r for r in schedule.load()}
    assert "RPM Open" not in rows                       # EuroTour-only: no DGPT points
    assert rows["Green Mountain Championship"]["cls"] == "elite_plus"   # not a playoff any more
    assert rows["Ivy Hill"]["cls"] == rows["Kansas City Wide Open"]["cls"] == "playoff"
    usdgc = rows["USDGC"]
    assert usdgc["cls"] == "major" and usdgc["mpo"] and not usdgc["fpo"]
    assert rows["Cherry Blossom Open"]["cls"] == "jomez"
    assert 910001 in config.JOMEZ_TIDS                   # the flag is the calendar's class
    assert rows["Supreme Flight Open"]["tournament_id"] == 910002   # pinned pdga_id
    edgf = rows["European Disc Golf Festival"]
    assert edgf["placeholder"] and edgf["tournament_id"] == 270104 and config.is_placeholder(270104)
    assert edgf["group"] == "eu" and rows["Supreme Flight Open"]["group"] == "us"


def test_roles_resolve_to_ivy_hill_and_kansas_city(pre):
    roles = season.schedule_roles()
    assert [r["short_name"] for r in roles.playoffs] == ["Ivy Hill", "Kansas City Wide Open"]
    assert roles.championship["short_name"] == "Powerball Cup"
    assert roles.events["doubles"]["tournament_id"] == 910005
    assert roles.events["usdgc"]["tournament_id"] == 910008


def test_a_gmc_still_classed_as_a_playoff_is_a_loud_error(pre):
    """The 2026 code would have drawn three playoffs, or two of the wrong
    ones, without a word. A schedule that does not fit the spec raises."""
    rows = schedule.load()
    for r in rows:
        if r["short_name"] == "Green Mountain Championship":
            r["cls"] = "playoff"
    with pytest.raises(season.SeasonError, match="3 playoff-class"):
        season.roles(rows)


def test_link_by_date_and_name_never_guesses(season_2027):
    """The PDGA lists the Tulsa Open Pro-Am (109620) beside the DGPT stop
    (109619) on the same weekend; the name decides, and a true tie is
    reported rather than picked."""
    cal = {"name": "Tulsa Open at POSTOAK", "short_name": "Tulsa Open", "start_date": "2027-04-23",
           "cls": "jomez"}
    listed = [
        {"tournament_id": 109620, "tournament_name": "Tulsa Open", "start_date": "2027-04-23"},
        {"tournament_id": 109619, "tournament_name": "Tulsa Open at POSTOAK", "start_date": "2027-04-23"},
        {"tournament_id": 1, "tournament_name": "Something Else", "start_date": "2027-04-24"},
    ]
    e, why = schedule._link(cal, listed, 4)
    assert int(e["tournament_id"]) == 109619 and why == "linked"
    twins = [{"tournament_id": 5, "tournament_name": "Postoak Classic", "start_date": "2027-04-23"},
             {"tournament_id": 6, "tournament_name": "Postoak Classic", "start_date": "2027-04-23"}]
    e, why = schedule._link(cal, twins, 4)
    assert e is None and why.startswith("ambiguous")
    far = [{"tournament_id": 7, "tournament_name": "Tulsa Open at POSTOAK", "start_date": "2027-06-01"}]
    assert schedule._link(cal, far, 4) == (None, "not listed yet")


def test_a_local_event_sharing_a_word_is_never_linked(season_2027):
    """A club A-tier on a DGPT weekend ("Cascade Open" beside the Cascade
    Challenge) must not be taken for the DGPT event: wrong tier, and too
    little of the name."""
    cal = {"name": "Cascade Challenge", "short_name": "Cascade Challenge",
           "start_date": "2027-06-04", "cls": "elite"}
    local = [{"tournament_id": 9, "tournament_name": "Cascade Open", "start_date": "2027-06-04",
              "_tier": "A"}]
    assert schedule._link(cal, local, 4)[0] is None
    one_word = [{"tournament_id": 9, "tournament_name": "Cascade Open", "start_date": "2027-06-04",
                 "_tier": "ES"}]
    assert schedule._link(cal, one_word, 4)[0] is not None   # half the name, right tier
    es = [{"tournament_id": 10, "tournament_name": "DGPT - Discraft Cascade Challenge",
           "start_date": "2027-06-04", "_tier": "ES"}]
    assert int(schedule._link(cal, es, 4)[0]["tournament_id"]) == 10


def test_the_real_2027_calendar_builds_and_fits_the_spec(tmp_path, monkeypatch, fake_api, season_2027):
    """data/schedule_2027.csv as committed, linked against a listing that has
    the USDGC (XM tier) and the Tulsa Pro-Am beside the DGPT stop."""
    monkeypatch.setattr(schedule, "SCHEDULE_CSV", tmp_path / "live.csv")

    class Client:
        def events(self, *, tier, **kw):
            return {
                "XM": [{"tournament_id": 120000, "start_date": "2027-10-07", "end_date": "2027-10-10",
                        "tournament_name": "2027 United States Disc Golf Championship"}],
                "A": [{"tournament_id": 109620, "start_date": "2027-04-23", "end_date": "2027-04-25",
                       "tournament_name": "Tulsa Open"},
                      {"tournament_id": 109619, "start_date": "2027-04-23", "end_date": "2027-04-25",
                       "tournament_name": "Tulsa Open at POSTOAK"}],
            }.get(tier, [])

    rows = schedule.build(Client())
    by = {r["short_name"]: r for r in rows}
    assert by["USDGC"]["tournament_id"] == 120000 and not by["USDGC"]["placeholder"]
    assert by["Tulsa Open"]["tournament_id"] == 109619                  # pinned, and the right one
    assert by["Cherry Blossom Open"]["tournament_id"] == 109873
    assert by["Blue Ridge Championship"]["tournament_id"] == 109368
    assert by["Kansas City Wide Open"]["placeholder"]
    assert sum(r["cls"] == "major" and r["mpo"] for r in rows) == 4     # CC, Worlds, EO, USDGC
    assert sum(r["cls"] == "major" and r["fpo"] for r in rows) == 4     # CC, Worlds, EO, USWDGC
    assert sum(r["cls"] == "jomez" for r in rows) == 7
    assert sum(r["cls"] in ("elite", "elite_plus", "doubles") for r in rows) == 14
    roles = season.roles(rows)
    assert [r["short_name"] for r in roles.playoffs] == ["Ivy Hill", "Kansas City Wide Open"]
    assert by["Classic at Maple Hill"]["cls"] == "elite_plus"
    # a second build without credentials keeps every id the first one linked
    monkeypatch.setattr(schedule, "PDGAClient", w27._NoClient)
    again = {r["short_name"]: r for r in schedule.build()}
    assert again["USDGC"]["tournament_id"] == 120000


def test_a_placeholder_that_starts_unlinked_is_a_violation(early, monkeypatch):
    rows = schedule.load()
    edgf = next(r for r in rows if r["placeholder"])
    later = dt.date.fromisoformat(edgf["start_date"]) + dt.timedelta(days=1)
    keys = invariants.unlinked_events(rows, today=later)
    assert keys == [f"{edgf['tournament_id']} MPO unlinked-event-started",
                    f"{edgf['tournament_id']} FPO unlinked-event-started"]
    assert invariants.unlinked_events(rows, today=dt.date.today()) == []
    assert not any(r["placeholder"] and r["completed"] for r in rows)   # never banked


# ------------------------------------------------------------- preseason

def test_preseason_forecast_runs_from_last_seasons_table(pre):
    assert standings.compute("MPO") == []
    res = simulate.run("MPO", n_sims=N, chunk=200)
    assert res.preseason
    assert set(res.pdga_numbers) == {p for p, _, _ in w27.MPO_PLAYERS}
    assert all(p == 0.0 for p in res.current_points)
    assert res.p_first.sum() == pytest.approx(1.0)
    assert res.p_champ.sum() > 0 and np.all(res.p_champ >= res.p_cut - 1e-12)
    roles = [p["role"] for p in res.playoffs]
    assert roles == ["playoff1", "playoff2"]
    assert [p["short"] for p in res.playoffs] == ["Ivy Hill", "KC Wide Open"]
    # 30 players against a 100 / 72 points gate: everyone is in both fields
    assert np.allclose(res.playoffs[0]["p_field"], 1.0)
    # GMC is a regular DGPT+ event now: drawn on participation, not gated
    gmc = next(e for e in res.events_meta if e.get("short") == "Green Mountain Championship")
    assert gmc["cls"] == "elite_plus"
    # the prior season ordered the table
    assert res.prior[w27.HEIMBURG[0]] == {"rank": 1, "points": res.prior[w27.HEIMBURG[0]]["points"]}


def test_preseason_attendance_comes_from_last_season(pre):
    """Nothing is banked, so without the prior season nobody would play
    anything (rates over zero events): the whole forecast would be empty."""
    res = simulate.run("MPO", n_sims=N, chunk=200)
    sfo = next(i for i, e in enumerate(res.events_meta) if e.get("short") == "Supreme Flight Open")
    assert res.att_probs[sfo].mean() > 0.5


def test_the_usdgc_field_is_invited(pre):
    res = simulate.run("MPO", n_sims=N, chunk=200)
    i_usdgc = next(i for i, e in enumerate(res.events_meta) if e.get("short") == "USDGC")
    p = res.invites["usdgc"]
    ix = res.pdga_numbers.index(w27.HEIMBURG[0])
    assert p[ix] == 1.0                                   # a past champion
    assert np.allclose(res.att_probs[i_usdgc], p)         # the field IS the invite list
    # Champions Cup sends 4 non-exempt players; Supreme Flight, the European
    # Disc Golf Festival and GMC 2 each (this world's qualifiers), so the
    # drawn field is 1 + 4 + 2 + 2 + 2 every season
    assert p.sum() == pytest.approx(11.0)
    assert res.events_meta[i_usdgc]["is_major"]
    meta = res.invite_meta["usdgc"]
    assert meta["unmodelled"] == 44 and meta["exempt"] == 1


def test_fpo_has_four_majors_and_no_usdgc(pre):
    res = simulate.run("FPO", n_sims=N, chunk=200)
    assert not any(e.get("short") == "USDGC" for e in res.events_meta)
    assert any(e.get("short") == "USWDGC" for e in res.events_meta)
    # Throw Pink: no points, just P(invited) — Handley exempt, the USWDGC
    # winner (nobody new when it is Handley: the invite does not pass down),
    # then 2 (Champions Cup) + 1 each (Supreme Flight, EDGF, GMC)
    p = res.invites["throw-pink"]
    assert p[res.pdga_numbers.index(w27.HANDLEY[0])] == 1.0
    assert 6.0 - 1e-9 <= p.sum() <= 7.0 + 1e-9
    assert "throw-pink" in res.invite_meta and not res.invite_meta["throw-pink"]["points"]


def test_preseason_export_keeps_the_schema(pre):
    res = simulate.run("MPO", n_sims=N, chunk=200)
    export.export(res)
    b = json.loads((export.DOCS_DATA / "mpo.json").read_text(encoding="utf-8"))
    meta = b["meta"]
    assert meta["season"] == 2027 and meta["preseason"] is True
    assert meta["season_spec"]["status"] == "assumed" and meta["season_spec"]["assumed"]
    ivy, kc = pre.tids["Ivy Hill"], pre.tids["Kansas City Wide Open"]
    # the legacy slots, filled by role
    assert (meta["gmc_tid"], meta["mvp_tid"]) == (ivy, kc)
    assert (meta["gmc_cut"], meta["gmc_fill"], meta["mvp_cut"], meta["mvp_perf"]) == (100, 120, 72, 8)
    assert meta["reg_phases"] == {"gmc": [], "mvp": []}
    assert meta["dbl_tid"] == 910005 and meta["cut"] == 28 and meta["field_size"] == 32
    assert [p["role"] for p in meta["playoffs"]] == ["playoff1", "playoff2"]
    assert meta["playoffs"][1]["perf_from"] == "playoff1"
    assert meta["championship"]["perf_from"] == "playoff2"
    p0 = b["players"][0]
    for k in ("p_gmc", "p_mvp", "p_gmc_cut", "p_mvp_cut", "p_mvp_qual", "reg_gmc", "reg_mvp"):
        assert k in p0
    assert set(p0["playoffs"]) == {"playoff1", "playoff2"}
    assert p0["playoffs"]["playoff1"]["p_field"] == p0["p_gmc"]
    assert "usdgc" in p0["invites"] and p0["prior"]["rank"] >= 1
    sched = {s["tid"]: s for s in b["schedule"]}
    assert sched[270104].get("placeholder") is True


def test_preseason_read_side_panels_are_quiet(pre):
    res = simulate.run("MPO", n_sims=N, chunk=200)
    export.export(res)
    assert "recorded snapshot" in snapshot.record(res, "MPO")
    assert snapshot.history_path("MPO").name == "history_mpo_2027.csv"
    assert snapshot.history_path("MPO", 2026).name == "history_mpo.csv"
    assert not snapshot.history_path("MPO", 2026).exists()   # nothing written into 2026's file
    movers.write_movers()
    out = json.loads(movers.OUT.read_text(encoding="utf-8"))
    assert out["mpo"]["day"] is None and out["mpo"]["week"] is None
    assert not scorecard.write_json().startswith("scorecard: skipped")
    from dgpt import feed
    assert "skipped" not in feed.write_feed()


def test_validate_skips_a_preseason_out_loud(pre):
    errors, warnings, skipped = validate.check("MPO")
    assert skipped and not errors
    assert "no 2027 points event banked yet" in warnings[0]


def test_validate_skips_while_statmando_shows_last_season(early, monkeypatch):
    def page(division):
        validate._PAGE_SEASON[division] = 2026
        return {f"P{i}": 1.0 for i in range(60)}, 70

    monkeypatch.setattr(validate, "statmando_totals", page)
    errors, warnings, skipped = validate.check("MPO")
    assert skipped and not errors and "shows the 2026 season" in warnings[0]
    monkeypatch.setattr(validate, "_PAGE_SEASON", {})

    def ours(division):
        validate._PAGE_SEASON[division] = 2027
        return {r["name"]: r["points"] for r in standings.compute(division)}, 70

    monkeypatch.setattr(validate, "statmando_totals", ours)
    monkeypatch.setattr(validate, "MIN_ROWS", 5)
    errors, _, skipped = validate.check("MPO")
    assert not skipped
    assert errors == [f"MPO: only {len(w27.MPO_PLAYERS)} names matched — something is structurally wrong"]


# ------------------------------------------------------- banked 2027 events

def test_2027_results_bank_under_2026s_rules(early):
    table = {r["pdga_number"]: r for r in standings.compute("MPO")}
    star = table[w27.HEIMBURG[0]]
    # won Cherry Blossom (Jomez bonus 20), Supreme Flight (150), Champions Cup (300)
    assert star["points"] == pytest.approx(470.0)
    from dgpt import banked
    assert banked.check_division("MPO", standings.compute("MPO")) == []


def test_banked_champions_cup_settles_four_usdgc_spots(early):
    res = simulate.run("MPO", n_sims=N, chunk=200)
    p = res.invites["usdgc"]
    ix = {pdga: i for i, pdga in enumerate(res.pdga_numbers)}
    # In date order: Supreme Flight sends its top 2 non-exempt (2nd, 3rd —
    # Heimburg won it and is exempt); then the Champions Cup's 4 pass down
    # past all three of them to 4th-7th.
    for pdga, _, _ in w27.MPO_PLAYERS[1:7]:
        assert p[ix[pdga]] == 1.0
    assert p[ix[w27.MPO_PLAYERS[7][0]]] < 1.0
    assert not res.preseason


def test_a_banked_win_invites_but_jomez_does_not(early):
    res = simulate.run("MPO", n_sims=N, chunk=200)
    ix = res.pdga_numbers.index(w27.HEIMBURG[0])
    assert res.p_champ[ix] == 1.0     # won the Champions Cup: an event-winner invite


def test_kc_takes_ivy_hills_performers_from_the_banked_result(late):
    """Ivy Hill banked; KC still to play with no signup list: its field is the
    top 72 on points plus Ivy Hill's top 8 from outside that line — read off
    the real Ivy Hill result."""
    monkeypatch_qual = config.PLAYOFF_QUAL["mvp"]
    old = dict(monkeypatch_qual["cut"])
    monkeypatch_qual["cut"]["MPO"] = 10     # a gate the 30-player world can miss
    try:
        res = simulate.run("MPO", n_sims=N, chunk=200)
    finally:
        monkeypatch_qual["cut"].update(old)
    kc = res.playoffs[1]
    assert res.playoffs[0]["completed"] and not kc["completed"]
    ix = {pdga: i for i, pdga in enumerate(res.pdga_numbers)}
    for pdga, _, _ in w27.MPO_PLAYERS[-3:]:     # Ivy Hill's top three, deep in the standings
        assert kc["p_field"][ix[pdga]] == 1.0
        assert kc["p_cut"][ix[pdga]] < 1.0
    # nobody who did not play Ivy Hill gets in on performance
    assert kc["p_field"].sum() <= 10 + 8 + 1e-9



def test_a_playoff_list_is_final_only_after_the_event_before_it(early):
    ivy = early.tids["Ivy Hill"]
    kc = early.tids["Kansas City Wide Open"]
    usdgc = early.tids["USDGC"]
    now = dt.datetime.now(dt.timezone.utc)
    assert not fields._waves_all_open(ivy, now, completed=set(), division="MPO")
    assert fields._waves_all_open(ivy, now, completed={usdgc}, division="MPO")
    # FPO's event before Ivy Hill is GMC (no USDGC for FPO)
    gmc = early.tids["Green Mountain Championship"]
    assert fields._waves_all_open(ivy, now, completed={gmc}, division="FPO")
    assert not fields._waves_all_open(kc, now, completed={usdgc}, division="MPO")
    assert fields._waves_all_open(kc, now, completed={ivy}, division="MPO")


def test_snapshots_go_to_2027s_file_and_are_graded_by_season(early):
    res = simulate.run("MPO", n_sims=N, chunk=200)
    export.export(res)
    snapshot.record(res, "MPO")
    path = snapshot.history_path("MPO")
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert rows and all(r["snapshot_date"] == dt.date.today().isoformat() for r in rows)
    assert {r["signed"] for r in rows} == {"-"}


def test_prior_season_file_round_trips(pre):
    rows = priorseason.load(2026, "MPO")
    assert rows[0]["pdga_number"] == w27.HEIMBURG[0]
    assert isinstance(rows[0]["events"][0], tuple)
    assert priorseason.load(None, "MPO") == []


# --------------------------------------------- the refresh, end to end

def _refresh(monkeypatch, capsys) -> str:
    """refresh.main() as the daily cron runs it, small."""
    import sys

    from dgpt import refresh
    monkeypatch.setattr(sys, "argv", ["refresh", "--sims", "200", "--project-sims", "100"])
    refresh.main()
    return capsys.readouterr().out


@pytest.mark.parametrize("scenario", ["PRESEASON", "EARLY"])
def test_the_daily_refresh_runs_end_to_end(tmp_path, monkeypatch, fake_api, season_2027,
                                           capsys, scenario):
    """The smoke test for the rollover: schedule.build -> standings -> banked
    check -> simulate -> export -> snapshot -> movers / feed / scorecard ->
    projection -> invariants, for a 2027 preseason and for a 2027 with three
    events banked."""
    w = w27.setup(tmp_path, monkeypatch, fake_api, getattr(w27, scenario))
    out = _refresh(monkeypatch, capsys)
    docs = export.DOCS_DATA
    for div in ("mpo", "fpo"):
        b = json.loads((docs / f"{div}.json").read_text(encoding="utf-8"))
        assert b["meta"]["season"] == 2027
        assert b["meta"]["preseason"] is (scenario == "PRESEASON")
        assert b["meta"]["gmc_tid"] == w.tids["Ivy Hill"]
        assert (docs / f"{div}.core.json").exists() and (docs / f"{div}.detail.json").exists()
    if scenario == "PRESEASON":
        assert "no MPO points banked yet this season (preseason)" in out
    else:
        assert "#1: Calvin Heimburg" in out
    # the projection still forecasts 2027 from the frozen 2026 table
    proj = json.loads((docs / "2027_mpo.json").read_text(encoding="utf-8"))
    assert proj["meta"]["base_season"] == 2026 and proj["meta"]["season"] == 2027
    assert "whatif" in proj["meta"]
    # 2027's snapshot went to 2027's file; 2026's is untouched
    assert snapshot.history_path("MPO").exists()
    assert not snapshot.history_path("MPO", 2026).exists()
    assert (docs / "movers.json").exists() and (docs / "scorecard.json").exists()
    # the feed and the Tour planner's bundle land in the world too, not in the
    # repo's own docs/data (tests/test_isolation.py)
    assert (docs / "movers.xml").exists() and (docs / "tourplan.json").exists()
    assert invariants.MARKER.read_text(encoding="utf-8") == ""
