"""The Am planner's bundle (the pull itself needs PDGA credentials)."""
import datetime as dt
import json

import pytest

from dgpt import amplan, config, repeats, womens


def ev(**kw):
    base = {"tournament_id": "1", "tournament_name": "Test Open", "tier": "C", "class": "Pro-Am",
            "status": "sanctioned", "country": "United States", "city": "Emporia", "state_prov": "KS",
            "latitude": "38.4", "longitude": "-96.18", "start_date": "2026-06-27", "end_date": "2026-06-28",
            "registration_url": "https://example.test/reg"}
    return {**base, **kw}


@pytest.mark.parametrize("tier,groups", [
    ("C", ["C"]), ("C/B", ["C", "B"]), ("XC", ["X"]), ("XC/XB", ["X"]), ("M", ["M"]), ("ES", []), ("L", []),
])
def test_tier_groups(tier, groups):
    assert amplan.tier_groups(tier) == groups


def test_keep():
    assert amplan.keep(ev())
    assert amplan.keep(ev(**{"class": "Am"}))
    assert not amplan.keep(ev(**{"class": "Pro"}))
    assert not amplan.keep(ev(status="cancelled"))
    assert not amplan.keep(ev(tier="L"))
    assert not amplan.keep(ev(country="Finland"))
    assert not amplan.keep(ev(latitude="0", longitude="0"))


def test_bundle_rows():
    b = amplan.bundle([ev(), ev(tournament_id="2", **{"class": "Am"}, start_date="2027-03-06",
                               end_date="2027-03-07", city="Tulsa", state_prov="OK"),
                       ev(tournament_id="3", start_date="2025-12-01", end_date="2025-12-01")], [2026, 2027])
    F = {f: i for i, f in enumerate(b["meta"]["fields"])}
    assert [r[F["id"]] for r in b["events"]] == [1, 2]          # 2025 dropped, sorted by start
    r = b["events"][0]
    assert dt.date(1970, 1, 1) + dt.timedelta(days=r[F["start"]]) == dt.date(2026, 6, 27)
    assert r[F["am_only"]] == 0 and b["events"][1][F["am_only"]] == 1
    assert b["places"][r[F["place"]]] == "Emporia, KS"
    # weekend index: the Sunday nearest the last day, in weeks since the epoch
    sunday = dt.date(2026, 6, 28)
    assert r[F["wk"]] == (sunday - dt.date(1970, 1, 1)).days // 7
    assert b["meta"]["drive"]["b"] > 0


def test_the_rest_of_the_world_and_the_pros_ride_apart():
    """`events` is as it was before `more`, for pages cached from then."""
    b = amplan.bundle([
        ev(),
        ev(tournament_id="2", country="Finland", city="Turku", state_prov="", latitude="60.45", longitude="22.27"),
        ev(tournament_id="3", **{"class": "Pro"}, tier="ES"),
        ev(tournament_id="4", country="Estonia", city="Tallinn", latitude="59.4", longitude="24.8", tier="L"),
        ev(tournament_id="5", country="Estonia", city="Tallinn", latitude="59.4", longitude="24.8", status="cancelled"),
        ev(tournament_id="6", city="Hilo", state_prov="HI", latitude="19.7", longitude="-155.1"),
        ev(tournament_id="7", **{"class": "Am"}, country="Norway", city="Oslo", latitude="59.9", longitude="10.7"),
    ], [2026, 2027])
    F = {f: i for i, f in enumerate(b["meta"]["fields"])}

    def got(rows):
        return {r[F["id"]]: (b["places"][r[F["place"]]], b["lands"].get(r[F["place"]], "NA"), r[F["am_only"]]) for r in rows}
    assert got(b["events"]) == {1: ("Emporia, KS", "NA", 0), 6: ("Hilo, HI", "HI", 0)}
    assert got(b["more"]) == {2: ("Turku, Finland", "FI", 0), 3: ("Emporia, KS", "NA", -1), 7: ("Oslo, Norway", "EU", 1)}


def test_an_unknown_country_is_said(paths):
    msg = amplan.build([2026, 2027], [ev(), ev(tournament_id="2", country="Atlantis")], [], today=dt.date(2026, 12, 27))
    assert "1 events + 1 overseas" in msg and "not in lands.ISO: Atlantis" in msg


@pytest.fixture
def paths(monkeypatch, tmp_path):
    monkeypatch.setattr(amplan, "CACHE", tmp_path / "cache.json")
    monkeypatch.setattr(amplan, "BUNDLE", tmp_path / "amplan.json")
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(repeats, "CURRENT_CACHE", tmp_path / "cache.json")
    return tmp_path


def test_build_falls_back_to_cache(paths, monkeypatch):
    tmp_path = paths
    (tmp_path / "cache.json").write_text('[{"tournament_id": "9", "tournament_name": "Cached", "tier": "B", '
                                         '"class": "Am", "status": "sanctioned", "country": "Canada", "city": "X", '
                                         '"state_prov": "ON", "latitude": "44", "longitude": "-79", '
                                         '"start_date": "2026-05-02", "end_date": "2026-05-03"}]')

    def boom(years):
        raise OSError("no network")
    monkeypatch.setattr(amplan, "pull", boom)
    msg = amplan.build([2026, 2027], today=dt.date(2026, 12, 27))
    assert "1 events" in msg and "cached" in msg
    assert "no history for 2025" in msg and "0 likely" in msg   # the history pull failed too


def test_build_with_likely_repeats(paths):
    """Held 2025 and 2026, not on 2027's calendar: in `likely`, packed like events."""
    events = [ev(tournament_id="2", tournament_name="2026 Prairie Fire Open", start_date="2026-04-11",
                 end_date="2026-04-12"),
              ev(tournament_id="3", tournament_name="Tallgrass Classic", start_date="2026-08-01",
                 end_date="2026-08-01"),
              ev(tournament_id="4", tournament_name="Tallgrass Classic", start_date="2027-08-07",
                 end_date="2027-08-07"),
              ev(tournament_id="5", tournament_name="Pro Shootout", **{"class": "Pro"},
                 start_date="2026-06-06", end_date="2026-06-06")]
    history = [ev(tournament_id="1", tournament_name="2025 Prairie Fire Open", start_date="2025-04-12",
                  end_date="2025-04-13"),
               ev(tournament_id="6", tournament_name="Tallgrass Classic", start_date="2025-08-02",
                  end_date="2025-08-02"),
               ev(tournament_id="7", tournament_name="Pro Shootout", **{"class": "Pro"},
                  start_date="2025-06-07", end_date="2025-06-07")]
    msg = amplan.build([2026, 2027], events, history, today=dt.date(2026, 12, 27))
    assert "1 + 1 likely repeats" in msg
    b = json.loads((paths / "amplan.json").read_text())
    F = {f: i for i, f in enumerate(b["meta"]["likely_fields"])}
    (r,) = b["likely"]          # Tallgrass is sanctioned for 2027; Pro Shootout isn't open to ams
    assert [x[F["name"]] for x in b["more_likely"]] == ["Pro Shootout"]
    assert r[F["id"]] == 2 and r[F["name"]] == "2027 Prairie Fire Open" and r[F["held"]] == [2025, 2026]
    assert dt.date(1970, 1, 1) + dt.timedelta(days=r[F["start"]]) == dt.date(2027, 4, 10)
    assert b["places"][r[F["place"]]] == "Emporia, KS"
    assert b["meta"]["likely"]["n"] == 1 and b["meta"]["likely"]["years"] == [2027]


def test_build_pulls_missing_history_once(paths, monkeypatch):
    calls = []

    def pull(years):
        calls.append(years)
        return [ev(start_date=f"{years[0]}-04-12", end_date=f"{years[0]}-04-12")]
    monkeypatch.setattr(amplan, "pull", pull)
    amplan.build([2026, 2027], today=dt.date(2026, 12, 27))
    amplan.build([2026, 2027], today=dt.date(2026, 12, 28))
    assert calls == [[2026, 2027], [2025], [2026, 2027]]   # 2025 cached after the first run
    assert (paths / "events_2025.json").exists()


@pytest.mark.parametrize("name,want", [
    ("8th Annual Emporia Ladies Open presented by Dynamic Discs", True),
    ("Oregon Women’s Series #3- Heyday at Hornings presented by All Day Disc Golf", True),
    ("WGE - The Dogwood Open", True), ("Bucks and Does (WGE)", True), ("2026 Crocus Crush CWE & WGE", True),
    ("CDGC + WGE Queens of the Chains (CEP Charity - Rated)", True), ("Femme Flex", True),
    ("Buffalo Mountain Throw Pink Takeover - Women's Singles", True),
    ("2026 PDGA United States Women's Disc Golf Championships", True),
    # open events run beside a women's one, for it, or with women's as one division
    ("Grandview Classic +WGE", False), ("Vivian Arend presents Crush the Kootenays, Series 2: Creston +CWE", False),
    ("The Maine State Championships - USDGC & Throw Pink Q", False),
    ("Wayne County Open - MA1, MA3, Am Women", False), ("The Sanford Open - MA2, MA4, MPO, FPO", False),
    ("Dayton Disc Golf Women’s Global Fundraiser Flex", False), ("Kings and Queens Classic Vol.III", False),
    ("MX Disc Golf presents: Throw Together in support of International Women’s Day 2026", False),
    # and names that only look like it
    ("Queen City Classic Flex - Kilborne", False), ("Clash At The Dam", False), ("Five Sisters Fall Open 2026", False),
    ("Luke I am your Father's Day Flex presented by Chicks Chasing Chains", False),
    ("Prodigy Star Series VI Sponsored by Chick-fil-A - #2 Westside", False),
    ("Spring Open presented by Lady Luck Discs", False), ("Another Round Dallas Open", False),
])
def test_womens_only_by_name(name, want):
    assert womens.only(name) is want


def test_bundle_lists_the_womens_events():
    b = amplan.bundle([ev(), ev(tournament_id="2", tournament_name="Emporia Ladies Open"),
                       ev(tournament_id="3", tournament_name="WGE Oslo", country="Norway")], [2026, 2027])
    assert b["women"] == [2, 3] and len(b["events"]) == 2      # listed, not dropped: the page asks
