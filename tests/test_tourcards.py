"""2027 Tour Card status dots (dgpt/tourcards.py).

Every route is a threshold on a final result, so the tests pin each one at
its boundary, the Europe displacement rule (which can only ever err towards
"unknown", never towards a false "guaranteed"), the fallbacks, and the export
hook's promise never to raise.
"""
from __future__ import annotations

import json

import pytest

from dgpt import tourcards
from dgpt.tourcards import GUARANTEED, UNKNOWN, UNLIKELY

RULES = tourcards.load_rules()


def run(players, division="MPO", facts=None, europe=None, prior=None):
    facts = {"world_rank": {}, "finishes": {}, "championship": {}, **(facts or {})}
    return tourcards.classify(players, division, rules=RULES, facts=facts,
                              europe=europe or [], prior_cards=prior or set())


def one(pdga=1, name="Test Player", **kw):
    return run([{"pdga": pdga, "name": name}], **kw)[pdga]


def test_rules_file_names_its_source():
    assert RULES["source"].startswith("https://www.dgpt.com/")
    assert RULES["card_season"] == 2027
    ws = RULES["routes"]["world_standings"]
    assert (ws["MPO"], ws["FPO"]) == (90, 45)


@pytest.mark.parametrize("division,n", [("MPO", 90), ("FPO", 45)])
def test_world_standings_boundary(division, n):
    inside = one(facts={"world_rank": {1: n}}, division=division)
    assert inside["status"] == GUARANTEED and f"Top {n}" in inside["reason"]
    outside = one(facts={"world_rank": {1: n + 1}}, division=division)
    assert outside["status"] == UNKNOWN  # inside the near band
    far = one(facts={"world_rank": {1: n + 200}}, division=division)
    assert far["status"] == UNLIKELY


@pytest.mark.parametrize("cls,division,n", [
    ("major", "MPO", 10), ("major", "FPO", 5),
    ("elite_plus", "MPO", 5), ("playoff", "FPO", 3),
    ("elite", "MPO", 3), ("elite", "FPO", 2),
])
def test_event_finish_boundaries(cls, division, n):
    far = 500
    hit = one(division=division, facts={"world_rank": {1: far}, "finishes": {1: [[cls, "Some Open", n]]}})
    assert hit["status"] == GUARANTEED and "Some Open" in hit["reason"]
    miss = one(division=division, facts={"world_rank": {1: far}, "finishes": {1: [[cls, "Some Open", n + 1]]}})
    assert miss["status"] == UNLIKELY


def test_jomez_and_doubles_finishes_are_not_routes():
    for cls in ("jomez", "doubles"):
        r = one(facts={"world_rank": {1: 500}, "finishes": {1: [[cls, "X", 1]]}})
        assert r["status"] == UNLIKELY


def test_best_finish_is_the_reason():
    r = one(facts={"world_rank": {1: 500}, "finishes": {1: [["major", "Late", 9], ["major", "Early", 2]]}})
    assert "2nd, Early" in r["reason"]


def test_championship_field_two_years():
    for year in ("2025", "2026"):
        r = one(facts={"world_rank": {1: 300}, "championship": {year: [1]}})
        assert r["status"] == GUARANTEED and year in r["reason"]


def europe_rows(pdgas):
    return [{"place": i + 1, "pdga": p, "name": str(p)} for i, p in enumerate(pdgas)]


def test_europe_displacement_passes_cards_down():
    # 1..3 are already in the world top 90; 4..30 are not.
    pdgas = list(range(1, 31))
    facts = {"world_rank": {1: 1, 2: 2, 3: 3, **{p: 300 + p for p in range(4, 31)}}}
    res = run([{"pdga": p, "name": str(p)} for p in pdgas], facts=facts, europe=europe_rows(pdgas))
    full = [p for p in pdgas if "after displacement" in res[p]["reason"]]
    assert full == [4, 5, 6, 7, 8, 9]  # the first six not otherwise qualified
    assert res[10]["status"] == GUARANTEED and "European Tour Card" in res[10]["reason"]
    assert res[24]["status"] == GUARANTEED
    # three of the top 24 hold full cards, so a displaced card could reach 27
    assert res[27]["status"] == UNKNOWN and "displacement" in res[27]["reason"]
    assert res[28]["status"] == UNLIKELY


def test_europe_full_card_fpo_band():
    pdgas = list(range(1, 15))
    res = run([{"pdga": p, "name": str(p)} for p in pdgas], division="FPO",
              facts={"world_rank": {p: 200 for p in pdgas}}, europe=europe_rows(pdgas))
    assert [p for p in pdgas if "after displacement" in res[p]["reason"]] == [1, 2, 3]
    assert res[12]["status"] == GUARANTEED and res[13]["status"] == UNLIKELY


def test_prior_card_holder_is_unknown():
    r = one(name="Fallen Star", facts={"world_rank": {1: 400}}, prior={"fallen star"})
    assert r["status"] == UNKNOWN and "2026 Tour Card" in r["reason"]


def test_player_with_no_data_is_unknown():
    r = one(pdga=999999)
    assert r == {"status": UNKNOWN, "reason": "No 2026 DGPT results on file"}


def test_players_without_pdga_are_skipped():
    assert run([{"pdga": None, "name": "Nobody"}, {"name": "Also nobody"}]) == {}


# ---------------------------------------------------------------- export hook

def bundle_of(*pdgas):
    return {"meta": {"division": "MPO"},
            "players": [{"pdga": p, "name": f"P{p}"} for p in pdgas]}


def test_annotate_adds_fields(monkeypatch):
    monkeypatch.setattr(tourcards, "load_facts", lambda d: {
        "world_rank": {1: 1, 2: 500}, "finishes": {}, "championship": {}})
    monkeypatch.setattr(tourcards, "load_europe", lambda d: [])
    monkeypatch.setattr(tourcards, "load_prior_cards", lambda d: set())
    b = bundle_of(1, 2, 3)
    line = tourcards.annotate(b, "MPO")
    assert "1 guaranteed, 1 unknown, 1 unlikely" in line
    assert [p["tour_card"]["status"] for p in b["players"]] == [GUARANTEED, UNLIKELY, UNKNOWN]
    m = b["meta"]["tour_card"]
    assert m["season"] == 2027 and m["source"] == RULES["source"] and m["as_of"]
    json.dumps(b)  # serialisable


def test_annotate_skips_without_facts(monkeypatch):
    monkeypatch.setattr(tourcards, "load_facts", lambda d: {})
    monkeypatch.setattr(tourcards, "load_europe", lambda d: [])
    b = bundle_of(1, 2)
    assert "skipped" in tourcards.annotate(b, "MPO")
    assert "tour_card" not in b["meta"] and all("tour_card" not in p for p in b["players"])


def test_annotate_never_raises(monkeypatch):
    def boom(*a, **k):
        raise ValueError("bad rules")
    monkeypatch.setattr(tourcards, "classify", boom)
    b = bundle_of(1)
    b["players"][0]["tour_card"] = {"status": "stale"}
    line = tourcards.annotate(b, "MPO")
    assert "skipped" in line and "bad rules" in line
    assert "tour_card" not in b["players"][0] and "tour_card" not in b["meta"]


def test_tracked_facts_classify_the_real_field():
    """The committed facts reproduce the published bands: exactly 90 MPO and
    45 FPO world-standings cards, and everyone in them guaranteed."""
    for div, n in (("MPO", 90), ("FPO", 45)):
        facts = tourcards.load_facts(div)
        if not facts:
            pytest.skip("facts not built")
        top = [p for p, r in facts["world_rank"].items() if r <= n]
        assert len(top) == n
        res = tourcards.classify([{"pdga": p, "name": ""} for p in top], div)
        assert all(v["status"] == GUARANTEED for v in res.values())
