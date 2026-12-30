"""How the EuroTour projection is played (dgpt/eurotour.py) and who is in it
(dgpt/eurofield.py). The shape of its bundle is tests/test_project_2027.py's.
"""
from __future__ import annotations

import csv
import dataclasses
import json

import numpy as np
import pytest

from dgpt import eurofield, eurotour, fields, project, scoremodel, season2027, tourcards
from tests.test_project_2027 import _table, seen_in_europe, world  # noqa: F401 - the fixture

SHARED = ("European Disc Golf Festival", "Krokhol Open", "European Open")


@pytest.fixture
def carried(shipped_model, monkeypatch):
    """The shipped model without what it reads from the archive (lag, signals):
    these players have none."""
    monkeypatch.setattr(scoremodel, "LIVE", dataclasses.replace(scoremodel.LIVE, lag=None, signals=None))


def _both(world, sims=400):  # noqa: F811
    table, sched, *_ = world
    dgpt = project.run(season2027.DGPT, "MPO", table, sched, n_sims=sims, chunk=200)
    return dgpt, project.run(season2027.EUROTOUR, "MPO", table, sched, n_sims=sims, chunk=200, feed=dgpt.feed)


# ------------------------------------------------------------- who is in it

def test_the_table_is_european_and_includes_those_who_only_play_at_home(world, monkeypatch):  # noqa: F811
    seen_in_europe(monkeypatch, [
        (1, "Home Player", "FI", 1010, "national", "FI"), (2, "Too Low", "FI", 900, "national", "FI"),
        (3, "Visitor", "US", 1030, "a_tier", "EE"), (900_100, "Player 000", "FI", 1030, "open", "SE")])
    _dgpt, res = _both(world)
    assert len(res.names) == 17 and res.names[-1] == "Home Player"
    assert len(set(res.pdga_numbers)) == 17, "nobody is in it twice"
    assert res.rank_2026[-1] is None and res.points_2026[-1] == 0.0
    assert all(cc in fields.EU_COUNTRIES for cc in res.countries)
    assert res.p_first.sum() == pytest.approx(1.0)
    # their home championship and Turku, more than an A-Tier abroad
    by = dict(zip((e["short"] for e in res.events_meta), res.att_probs[:, -1]))
    assert by["Turku Open"] > 3 * by["RPM Open"] and by["National Championships"] > 0.4


def test_nobody_european_is_an_error_not_an_empty_page(monkeypatch, tmp_path):
    monkeypatch.setattr(fields, "load_countries", lambda: {})
    monkeypatch.setattr(project, "DOCS_DATA", tmp_path / "data")
    seen_in_europe(monkeypatch, [])
    sched = [{"tournament_id": 900001, "name": "A", "cls": "elite", "start_date": "2026-03-01", "end_date": "2026-03-03",
              "mpo": True, "fpo": True, "fpo_points": True, "completed": True}]
    with pytest.raises(ValueError, match="nobody eligible"):
        project.run(season2027.EUROTOUR, "MPO", _table("MPO", 5, {}, euro=0), sched, n_sims=10)


def test_the_starts_on_file_are_the_events_listed():
    rows = eurofield.starts()
    assert {(r["season"], r["tournament_id"], r["kind"], r["host"]) for r in rows} == set(eurofield.EVENTS)
    keys = [(r["tournament_id"], r["division"], r["pdga_number"]) for r in rows]
    assert len(keys) == len(set(keys))
    with open(eurofield.PATH, newline="", encoding="utf-8") as f:
        assert next(csv.reader(f)) == eurofield.FIELDS
    assert {e.country for e in season2027.load() if e.cls == "et_a"} == {"NO", "FI", "LV", "EE"}


def test_the_attendance_numbers_are_the_fit(capsys):
    eurofield.fit()
    out = capsys.readouterr().out
    for div in ("MPO", "FPO"):
        for name, now in (("A-Tiers", eurofield.A_TIER), ("Champs", eurofield.CHAMPS)):
            line = next(x for x in out.splitlines() if x.startswith(f"{div} {name}"))
            got = [float(x) for x in line.split("(")[1].rstrip(")").split(",")]
            assert got == pytest.approx(now[div], abs=0.011), line
        assert f"{div} Nationals  {eurofield.NATIONAL[div]:.2f} of" in out


def test_national_championships_need_a_field():
    """A country with one known player does not hand them a title: the small
    ones share a regional championship."""
    groups = eurotour.national_fields(["FI", "FI", "FI", "FI", "SE", "NO", "DK", ""])
    assert sorted(len(g) for g in groups) == [3, 4], "Finland runs its own; SE/NO/DK are pooled"
    assert eurotour.national_fields(["IS"]) == []


# ------------------------------------------------------- one season, two tours

def test_a_shared_event_is_the_same_event_on_both_tours(world, carried):  # noqa: F811
    """Not alike: the same. Whoever was there for the DGPT is, and their place too."""
    dgpt, res = _both(world)
    names = [e["short"] for e in dgpt.events_meta]
    for ei, e in enumerate(res.events_meta):
        if e["short"] in SHARED:
            other = dgpt.att_probs[names.index(e["short"])]
            assert np.array_equal(res.att_probs[ei], other[:16])
            assert e["field_size"] == pytest.approx(other.sum(), abs=0.06)
            rtg, there = res.outside[ei]
            assert there[:16].sum() == 0 and there.sum() == pytest.approx(other[16:].sum())


def test_a_good_season_and_an_absence_carry_over(world, carried, monkeypatch):  # noqa: F811
    drawn = []
    real = project._pool_total

    def keep(cols, spec, c, n, *a):
        out = real(cols, spec, c, n, *a)
        if spec.cards:
            drawn.append(out)
        return out
    monkeypatch.setattr(project, "_pool_total", keep)
    dgpt, res = _both(world, sims=3000)
    totals = np.concatenate(drawn)
    level = np.concatenate([c.level for c in dgpt.feed.chunks])
    # positive is worse
    r = [np.corrcoef(level[:, i], totals[:, i])[0, 1] for i in range(16)]
    assert np.mean(r) < -0.1
    card = np.concatenate([c.card for c in dgpt.feed.chunks])
    assert np.array_equal(res.p_dgpt[:16], card.mean(axis=0))


def test_nobody_is_in_two_places_at_once(world):  # noqa: F811
    """Everyone here plays every US stop, so nobody can be at the EuroTour
    events on those weekends. Nothing clashes with the European Championships."""
    dgpt, res = _both(world)
    by = dict(zip((e["short"] for e in res.events_meta), res.att_probs[:, :16].sum(axis=1)))
    here = {e.short_name: e.event_id for e in season2027.load()}
    chunk = dgpt.feed.chunks[0]
    assert chunk.away[here["Latvian Open"]].mean() > 0.6 > chunk.away[here["European Championships"]].mean()
    assert by["European Championships"] > 2 * by["Latvian Open"]


# ------------------------------------------------------------------ the cards

def _bands(totals, eligible=None, full=None, **sizes):
    totals = np.atleast_2d(np.array(totals, dtype=float))
    n = totals.shape[1]
    b = eurotour.Bands(n, **{"full_n": 1, "card_n": 2, **sizes})
    ranks = (-totals).argsort(axis=1, kind="stable").argsort(axis=1) + 1
    yes, no = np.ones(totals.shape, dtype=bool), np.zeros(totals.shape, dtype=bool)
    full = no if full is None else np.atleast_2d(full).astype(bool)
    b.add(totals, ranks, yes if eligible is None else np.atleast_2d(eligible).astype(bool), full)
    return b


def test_cards_go_down_the_standings():
    b = _bands([90, 80, 70, 60, 50])
    assert b.full.tolist() == [1, 0, 0, 0, 0] and b.card.tolist() == [0, 1, 1, 0, 0]
    assert b.depth.tolist() == [1, 3]


def test_a_full_card_from_the_dgpt_passes_the_place_down():
    b = _bands([90, 80, 70, 60, 50], full=[1, 0, 1, 0, 0])
    assert b.full.tolist() == [1, 1, 1, 0, 0]
    assert b.card.tolist() == [0, 0, 0, 1, 1]
    assert b.depth.tolist() == [2, 5]


def test_no_a_tier_no_card_and_no_points_no_card():
    b = _bands([90, 80, 70, 0, 0], eligible=[0, 1, 1, 1, 1])
    assert b.full.tolist() == [0, 1, 0, 0, 0] and b.card.tolist() == [0, 0, 1, 0, 0]


def test_the_lines_are_the_last_card_and_the_place_below():
    lines = _bands([90, 80, 70, 60, 50], full=[1, 0, 0, 0, 0]).lines()
    assert {k: (v[0][0], v[1][0]) for k, v in lines.items()} == {
        "first": (90, 80), "full": (80, 70), "any": (60, 50)}


@pytest.mark.parametrize("division", ["MPO", "FPO"])
def test_this_years_cards_come_out_of_this_years_standings(division):
    """The rule, played on the final 2026 standings with the official list of
    everyone who qualified another way, deals the six and three cards the DGPT did."""
    official = tourcards.load_official(division)
    rows = tourcards.load_europe(division)
    known = eurofield.seen(2026, division)
    method = [(official.get(tourcards._norm(r["name"])) or {}).get("method", "") for r in rows]
    european = [known.get(r["pdga"]) is not None and known[r["pdga"]].country in fields.EU_COUNTRIES for r in rows]
    b = _bands([1000.0 - i for i in range(len(rows))], eligible=european,
               full=[bool(m) and "EuroTour" not in m for m in method],
               full_n=season2027.ET_CARDS[division]["full"], card_n=season2027.ET_CARDS[division]["card"])
    won = {r["name"] for r, f, m in zip(rows, b.full, method) if f and (not m or "EuroTour" in m)}
    assert won == {r["name"] for r, m in zip(rows, method) if "EuroTour" in m}


def test_every_season_deals_every_card(world, monkeypatch):  # noqa: F811
    """As long as there are enough players who started an A-Tier."""
    seen_in_europe(monkeypatch, [(i, f"Home {i:03d}", ("FI", "EE", "NO")[i % 3], 1015 - i // 4, "national", "FI")
                                 for i in range(1, 241)])
    _dgpt, res = _both(world)
    assert (res.p_full - res.p_dgpt).sum() == pytest.approx(6)
    assert res.p_card.sum() == pytest.approx(24)
    assert np.all(res.p_full + res.p_card <= 1 + 1e-9) and np.all(res.p_dgpt_apart <= res.p_dgpt_else + 1e-9)
    assert np.all(res.p_dgpt_else <= res.p_dgpt)
    assert 6 <= res.card_depth[0] < res.card_depth[1] and res.card_depth[1] >= 30


def test_no_points_is_no_place_in_the_world_standings():
    """When fewer than 90 players score, that doesn't make the 90th place theirs."""
    feed = object.__new__(eurotour.Feed)
    feed.division, feed.eu, feed.chunks, feed._near = "MPO", np.arange(3), [], {}
    feed._rules, feed._held = season2027.CARD_RULES, np.zeros(3, dtype=bool)
    feed._start()
    nobody = np.zeros((1, 3), dtype=bool)
    feed._card, feed._shared = nobody, nobody
    # the second scored only at the shared events
    feed.season(np.array([[1, 2, 3]]), nobody, {}, None, np.array([[50.0, 20.0, 0.0]]), np.array([[50.0, 0.0, 0.0]]))
    assert feed.chunks[0].card.tolist() == [[True, True, False]]
    assert feed.chunks[0].card_apart.tolist() == [[True, False, False]]


def test_playing_the_last_cup_is_a_card(world, monkeypatch):  # noqa: F811
    """Two years of one: the 2026 field holds a 2028 card before a point is scored."""
    monkeypatch.setattr(tourcards, "load_facts", lambda division: {"championship": {"2026": [900_115]}})
    _dgpt, res = _both(world, sims=200)
    assert res.p_dgpt[15] == 1.0 and res.p_card[15] == 0.0
    assert res.p_dgpt_else[15] == 1.0


def test_the_card_rules_are_the_published_ones():
    assert season2027.ET_CARDS == {"MPO": {"full": 6, "card": 24}, "FPO": {"full": 3, "card": 12}}
    rules = season2027.CARD_RULES
    assert rules["world_standings"] == {"MPO": 90, "FPO": 45}
    assert rules["finish"]["major"] == {"MPO": 10, "FPO": 5}
    # the same bands as this year's
    was = json.loads((tourcards.DIR / "rules.json").read_text(encoding="utf-8"))["routes"]
    for route, classes in (("major", ["major"]), ("plus_playoff", ["elite_plus", "playoff"]), ("elite", ["elite"])):
        for cls in classes:
            assert rules["finish"][cls] == {d: was[route][d] for d in ("MPO", "FPO")}


def test_unlisted_opponents_reach_the_browser(world, monkeypatch, tmp_path):  # noqa: F811
    """The page gets the top of the table; the row what-if still has to play everyone."""
    seen_in_europe(monkeypatch, [(i, f"Home {i:03d}", "FI", 990, "national", "FI") for i in range(1, 60)])
    monkeypatch.setattr(project, "EXPORT_LIMIT", 20)
    monkeypatch.setattr(project, "EXPORT_MIN", 2.0)
    _dgpt, res = _both(world, sims=200)
    project.export(res)
    out = json.loads((project.DOCS_DATA / "et_mpo.json").read_text())
    assert len(out["players"]) == 20 and out["meta"]["roster_size"] == 75
    for e in out["schedule"]:
        shown = [p for p in out["players"] if p["att"][e["ei"]] > 0]
        if e["cls"] == "et_nat":
            n = sum(x["n"] for x in e["outside_nat"].values())
        else:
            n = e.get("outside", {"n": 0.0})["n"]
        assert sum(p["att"][e["ei"]] for p in shown) + n == pytest.approx(e["field_size"], abs=0.3), e["short"]
