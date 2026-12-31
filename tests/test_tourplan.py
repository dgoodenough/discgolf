"""The tour planner's offline half: schedule parsing, eligibility, the bundle."""
import datetime as dt
import json

import pytest

from dgpt import tourplan


def _row(start, end, tier, cls, name, loc):
    return (f"<tr><td>{start}</td><td>{end}</td><td>{tier}</td><td>{cls}</td>"
            f"<td><a href='#'>{name}</a></td><td>{loc}</td></tr>")


def _page(n_filler=60):
    rows = [
        _row("12-Mar", "14-Mar", "ES", "MPO/FPO Only", "Supreme Flight Open", "Brooksville, FL&nbsp;&nbsp;USA"),
        _row("7-Oct", "10-Oct", "XM", "MPO Only", "United States Disc Golf Championships", "Rock Hill, SC&nbsp;&nbsp;USA"),
        _row("19-Aug", "22-Aug", "M", "Pro/Am", "United States Womens Disc Golf Championships", "Columbia, MO&nbsp;&nbsp;USA"),
        _row("28-Sep", "2-Oct", "M", "Pro/Am", "PDGA Masters Disc Golf World Championships", "Tulsa, OK&nbsp;&nbsp;USA"),
        _row("20-Feb", "21-Feb", "B/A", "Pro/Am", "DGPT Companion: Cherry Blossom Open (Non-MPO/FPO)", "Conyers, GA&nbsp;&nbsp;USA"),
        _row("20-Aug", "22-Aug", "A", "Pro/Am", "Eastern Canadian Amateur National", "Bourget, ON&nbsp;&nbsp;Canada"),
        _row("9-Jul", "11-Jul", "ES", "MPO/FPO Only", "European Disc Golf Festival", "Tallinn, Estonia"),
        _row("16-Jul", "18-Jul", "ES", "MPO/FPO Only", "TBA", "Krokhol,&nbsp;&nbsp;Norway"),
        _row("16-Oct", "17-Oct", "A", "Pro/Am", "Norcal Series Championships", "TBD, CA&nbsp;&nbsp;USA"),
        _row("10-Sep", "12-Sep", "A", "Pro/Am", "Greater Toronto Open", "Milton, ON&nbsp;&nbsp;Canada"),
    ]
    rows += [_row("9-Jan", "10-Jan", "A", "Am only", f"Filler {i}", "Estero, FL&nbsp;&nbsp;USA")
             for i in range(n_filler)]
    head = "<tr><th>Start</th><th>End</th><th>Tier</th><th>Class</th><th>Name</th><th>Location</th></tr>"
    return f"<html><table>{head}{''.join(rows)}</table></html>"


@pytest.fixture
def rows(monkeypatch, tmp_path):
    monkeypatch.setattr(tourplan, "OVERRIDES_CSV", tmp_path / "none.csv")
    return {r["name"]: r for r in tourplan.parse_schedule(_page())}


def test_parse_dates_and_location(rows):
    r = rows["Supreme Flight Open"]
    assert (r["start"], r["end"]) == ("2027-03-12", "2027-03-14")
    assert (r["city"], r["region"], r["country"]) == ("Brooksville", "FL", "USA")
    assert rows["European Disc Golf Festival"]["country"] == "Estonia"
    assert rows["TBA"]["country"] == "Norway"


def test_eligibility(rows):
    sfo = rows["Supreme Flight Open"]
    assert (sfo["cat"], sfo["mpo"], sfo["fpo"]) == ("elite", True, True)  # "MPO/FPO Only"
    usdgc = rows["United States Disc Golf Championships"]
    assert (usdgc["cat"], usdgc["mpo"], usdgc["fpo"]) == ("major", True, False)
    womens = rows["United States Womens Disc Golf Championships"]
    assert (womens["mpo"], womens["fpo"]) == (False, True)
    for excluded in ("PDGA Masters Disc Golf World Championships",
                     "DGPT Companion: Cherry Blossom Open (Non-MPO/FPO)",
                     "Eastern Canadian Amateur National", "Filler 0"):
        assert rows[excluded]["cat"] == "", excluded


def test_plannable_drops_overseas_and_unplaced(rows):
    names = {r["name"] for r in tourplan.plannable(list(rows.values()))}
    assert "Greater Toronto Open" in names                 # Canada drives
    assert "European Disc Golf Festival" not in names
    assert "Norcal Series Championships" not in names      # venue TBD


def test_overrides(monkeypatch, tmp_path):
    f = tmp_path / "ov.csv"
    f.write_text("name,restrict,note\nGreater Toronto Open,fpo,\nSupreme Flight Open,juniors,\n")
    monkeypatch.setattr(tourplan, "OVERRIDES_CSV", f)
    rows = {r["name"]: r for r in tourplan.parse_schedule(_page())}
    assert (rows["Greater Toronto Open"]["mpo"], rows["Greater Toronto Open"]["fpo"]) == (False, True)
    assert rows["Supreme Flight Open"]["cat"] == ""


def test_layout_change_is_loud():
    with pytest.raises(ValueError):
        tourplan.parse_schedule("<html><p>nothing here</p></html>")


@pytest.mark.parametrize("end,wk", [
    (dt.date(2027, 1, 3), 0),    # a Sunday
    (dt.date(2027, 1, 9), 1),    # Saturday -> the next day's Sunday
    (dt.date(2027, 1, 11), 1),   # holiday Monday -> the Sunday before
    (dt.date(2027, 10, 2), 39),  # Tue-Sat Masters Worlds
])
def test_weekend_index(end, wk):
    assert tourplan.weekend_index(end) == wk


def test_bundle(rows):
    plan = tourplan.plannable(list(rows.values()))
    keys = sorted({tourplan.venue_key(r) for r in plan})
    venues = {k: {"lat": 1.0, "lon": 2.0} for k in keys}
    n = len(keys)
    drive = {"keys": keys, "minutes": [[0 if i == j else 60 for j in range(n)] for i in range(n)]}
    b = tourplan.bundle(list(rows.values()), venues, drive)
    assert len(b["minutes"]) == n * n
    assert len(b["events"]) == len(plan)
    assert all(0 <= e["v"] < n for e in b["events"])
    assert [e["start"] for e in b["events"]] == sorted(e["start"] for e in b["events"])
    drive["keys"] = keys[1:]
    with pytest.raises(ValueError):
        tourplan.bundle(list(rows.values()), venues, drive)


def test_tracked_data_exports():
    """The committed data/tourplan files are consistent with each other."""
    b = tourplan.bundle(tourplan.load_events(), tourplan.load_venues(),
                        __import__("json").loads(tourplan.DRIVE_JSON.read_text()))
    assert b["meta"]["n_venues"] > 100
    assert {e["cat"] for e in b["events"]} == {"elite", "major", "a"}
    assert all(m >= 0 for m in b["minutes"])
    assert b["likely"] == [] and not any(v.get("est") for v in b["venues"])
    # the page's custom-home estimate: a short-leg fit cheaper to start than the long one
    assert b["meta"]["near"]["a"] < b["meta"]["drive"]["a"] and 0.5 < b["meta"]["near"]["b"] < 1.5


@pytest.mark.parametrize("loc,want", [
    ("Conyers, GA", ("Conyers", "GA", "USA")),
    ("Milton, ON, Canada", ("Milton", "ON", "Canada")),
    ("Lynchburg / Bedford County, VA", ("Lynchburg/Bedford County", "VA", "USA")),
    ("Nol, Sweden", ("Nol", "", "Sweden")),
    ("Various", ("Various", "", "")),
])
def test_split_calendar_location(loc, want):
    assert tourplan.split_calendar_location(loc) == want


def test_calendar_is_the_source_for_dgpt_events():
    """The tracked 2027 calendar replaces the scrape's Elite stops, majors and
    JomezPro A-tiers, and nothing else (regressions: Throw Pink shares the
    USDGC's week at Rock Hill; the Carolina Clash is 37 km from it)."""
    venues = tourplan.load_venues()
    cal = tourplan.plannable(tourplan.load_calendar())
    assert all(tourplan.venue_key(r) in venues for r in cal)       # every calendar town is routed
    by_name = {r["name"]: r for r in cal}
    assert (by_name["United States Disc Golf Championship"]["mpo"],
            by_name["United States Disc Golf Championship"]["fpo"]) == (True, False)
    assert by_name["U.S. Women's Disc Golf Championship"]["mpo"] is False
    assert by_name["Cherry Blossom Open"]["cat"] == "a" and by_name["Cherry Blossom Open"]["pdga_id"] == 109873
    assert by_name["Powerball Cup"]["cat"] == "elite"
    assert "European Open" not in by_name                          # Sweden: not drivable

    rows = tourplan.plannable(tourplan.load_events(venues))
    names = {r["name"] for r in rows}
    assert "The Classic at Maple Hill" in names and "MVP Open x OTB" not in names
    assert "Greater Atlanta Open" not in names                     # PDGA 109873's old name
    assert {"Throw Pink Women's Disc Golf Championship", "Carolina Clash Pro Weekend"} <= names
    scraped = tourplan.load_scraped()
    kept = {id(r) for r in tourplan.merge(scraped, tourplan.load_calendar(), venues)}
    dropped = sorted(r["city"] for r in tourplan.plannable(scraped) if r["cat"] == "a" and id(r) not in kept)
    assert dropped == ["Conyers", "Hawk Point", "Marion", "Milton", "San Diego", "Tulsa", "Willits"]  # JomezPro
    assert len([r for r in rows if r["cat"] in ("elite", "major")]) == 19


class _Hist:
    """A history event the way repeats.Ev carries one."""
    def __init__(self, name, lat, lon, tier="A", cls="Pro-Am", country="United States", city="Town", region="KS"):
        self.name, self.lat, self.lon, self.tier, self.cls = name, lat, lon, tier, cls
        self.country, self.city, self.region, self.id = country, city, region, 99
        self.start = __import__("datetime").date(2026, 4, 11)


@pytest.mark.parametrize("tier,cls,name,country,want", [
    ("A", "Pro-Am", "Prairie Fire Open", "United States", ("a", True, True)),
    ("A", "Pro", "Prairie Fire Open", "Canada", ("a", True, True)),
    ("A", "Pro-Am", "Prairie Women's Open", "United States", ("a", False, True)),
    ("A", "Am", "Prairie Fire Am", "United States", None),
    ("B", "Pro-Am", "Prairie Fire Open", "United States", None),
    ("ES", "Pro", "Prairie Fire Open", "United States", None),        # the calendar has every Elite stop
    ("A", "Pro-Am", "Prairie Fire Open", "Finland", None),
])
def test_likely_eligible(monkeypatch, tmp_path, tier, cls, name, country, want):
    monkeypatch.setattr(tourplan, "OVERRIDES_CSV", tmp_path / "none.csv")
    got = tourplan.likely_eligible(_Hist(name, 0, 0, tier=tier, cls=cls, country=country))
    assert (None if got is None else (got["cat"], got["mpo"], got["fpo"])) == want


def test_no_likely_a_tiers_once_the_schedule_is_out(monkeypatch, tmp_path):
    import datetime as dt
    from dgpt import repeats
    monkeypatch.setattr(tourplan, "OVERRIDES_CSV", tmp_path / "none.csv")

    def held(tid, day):
        return repeats.from_api({"tournament_id": tid, "tournament_name": "Prairie Fire Open", "tier": "A",
                                 "class": "Pro-Am", "status": "sanctioned", "country": "United States",
                                 "city": "Emporia", "state_prov": "KS", "latitude": 38.4, "longitude": -96.18,
                                 "start_date": day, "end_date": day})
    monkeypatch.setattr(repeats, "load_cached", lambda years: {2025: [held(1, "2025-04-12")],
                                                               2026: [held(2, "2026-04-11")]})
    assert [x.last.id for x in tourplan.likely_events([], {}, dt.date(2026, 11, 1))] == [2]
    assert tourplan.likely_events([], {}, dt.date(2026, 12, 31)) == []


def test_likely_venues_and_estimated_minutes(monkeypatch, tmp_path):
    """A likely event near a routed town takes it; one far from any gets an
    `est` venue, and the matrix grows with straight-line estimates while the
    routed block stays exactly as routed."""
    import datetime as dt
    from dgpt import repeats, tourscan
    monkeypatch.setattr(tourplan, "OVERRIDES_CSV", tmp_path / "none.csv")
    monkeypatch.setattr(tourscan, "calibrate", lambda: (10.0, 1.0, {}))
    keys = ["Emporia, KS, USA", "Tulsa, OK, USA"]
    venues = {keys[0]: {"lat": 38.40, "lon": -96.18}, keys[1]: {"lat": 36.15, "lon": -95.99}}
    drive = {"keys": keys, "minutes": [[0, 200], [210, 0]]}

    def likely(name, lat, lon, city):
        e = _Hist(name, lat, lon, city=city)
        return repeats.Likely(last=e, first=e, start=dt.date(2027, 4, 10), end=dt.date(2027, 4, 11),
                              held=[2025, 2026])
    lk = [likely("Near Emporia Open", 38.45, -96.20, "Emporia"),
          likely("Far Away Open", 40.0, -100.0, "Faraway"),
          likely("Also Far Open", 40.01, -100.0, "Faraway")]
    b = tourplan.bundle([], venues, drive, lk)
    assert [v.get("est") for v in b["venues"]] == [None, None, 1]
    assert [e["v"] for e in b["likely"]] == [2, 2, 0]                # sorted by name: Also, Far, Near
    assert all(e["likely"] == 1 and e["held"] == [2025, 2026] and e["id"] == 99 for e in b["likely"])
    n = 3
    m = b["minutes"]
    assert (m[0 * n + 1], m[1 * n + 0]) == (200, 210)                 # routed, untouched
    assert m[2 * n + 2] == 0 and m[0 * n + 2] == m[2 * n + 0] > 10    # estimated, symmetric
    assert b["meta"]["n_routed"] == 2 and b["meta"]["n_venues"] == 3 and b["meta"]["likely"]["n"] == 3


def test_europe_rides_apart():
    """The DGPT's and the EuroTour's stops over there are in their own list, at
    venues after all the drivable ones, with no road to the rest."""
    venues = tourplan.load_venues()
    b = tourplan.bundle(tourplan.load_events(venues), venues, json.loads(tourplan.DRIVE_JSON.read_text()), [],
                        json.loads(tourplan.DRIVE_EU_JSON.read_text()))
    names = {e["name"]: e for e in b["europe"]}
    assert {"European Open", "Krokhol Open", "European Disc Golf Festival", "Turku Open"} <= set(names)
    assert not any("Championships" in n for n in names)          # for European players
    assert not {e["name"] for e in b["events"]} & set(names)
    nv, sea = len(b["venues"]), [i for i, v in enumerate(b["venues"]) if v.get("sea")]
    assert sea == list(range(nv - len(sea), nv)) and {e["v"] for e in b["europe"]} == set(sea)
    assert all(e["v"] not in sea for e in b["events"])
    assert {b["venues"][i]["land"] for i in sea} == {"EU", "FI", "BALTIC"}
    for i in sea:
        assert b["minutes"][i * nv] == tourplan.NO_ROAD == b["minutes"][i]
    at = {b["venues"][i]["name"]: i for i in sea}
    oslo_goteborg = b["minutes"][at["Siggerud, Norway"] * nv + at["Nol, Sweden"]]
    assert 120 < oslo_goteborg < 300
