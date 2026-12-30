"""Estimated ages (dgpt/ageest.py): the division rules, the combiner, the
override file, the fetch-and-build path over fake pages, and the export hook."""
from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import json

import pytest

from dgpt import ageest, config, export, simulate, standings

DEC = dt.date(2026, 12, 27)      # the bundle date the site was built on
AUG = dt.date(2026, 8, 25)       # the published list's date


def record(pdga=1, seasons=(), divisions=()):
    rec = ageest.Record(pdga, seasons=set(seasons), divisions=list(divisions))
    rec.first = min(rec.seasons)
    return rec


def flat_calibration(**kw) -> ageest.Calibration:
    """A calibration with no opinions: every start age and gap equally likely,
    absence of a division saying nothing."""
    even = {a: 1 / len(ageest.START_AGES) for a in ageest.START_AGES}
    gaps = {g: 1 / (ageest.MAX_GAP + 1) for g in range(ageest.MAX_GAP + 1)}
    return ageest.Calibration(**{"start_age": even, "junior_gap": gaps, "masters_gap": gaps,
                                 "junior_rate": 0.0, "masters_rate": 0.0, **kw})


def mass(born, test):
    return sum(p for b, p in born.items() if test(b))


# ---------------------------------------------------------------- the rules

@pytest.mark.parametrize("code, year, expected", [
    ("MJ18", 2019, ("after", 2001)),     # <= 18 on birthday in 2019
    ("FJ15", 2023, ("after", 2008)),
    ("MJ06", 2024, ("after", 2018)),
    ("MP40", 2024, ("before", 1984)),    # 40+ on birthday in 2024
    ("FA50", 2020, ("before", 1970)),
    ("MP55", 2026, ("before", 1971)),
    ("MJ1", 2016, ("after", 1997)),      # old code: one year past the limit
    ("MJ2", 2014, ("after", 1998)),
    ("FJ4", 2006, ("after", 1995)),
    ("MPM", 2015, ("before", 1975)),     # old masters codes: no extra year
    ("MM1", 2000, ("before", 1960)),
    ("FPG", 2010, ("before", 1960)),
    ("mj18", 2019, ("after", 2001)),     # case is not a different division
])
def test_bound_reads_each_division_as_the_pdga_rule(code, year, expected):
    assert ageest.bound(code, year) == expected


@pytest.mark.parametrize("code", ["MPO", "FPO", "MA1", "FA2", "RPA", "MC1", "MSV", ""])
def test_open_divisions_say_nothing(code):
    assert ageest.rule(code) is None and ageest.bound(code, 2020) is None


def test_a_season_counts_once_at_its_tightest():
    rec = record(seasons=[2019], divisions=[(2019, "MJ18"), (2019, "MJ15"), (2019, "MJ18"),
                                            (2019, "MPO")])
    assert ageest.season_bounds(rec) == {("after", 2019): 2004}


def test_the_anchors_are_the_last_junior_and_tightest_masters_season():
    rec = record(seasons=range(2014, 2027),
                 divisions=[(2016, "MJ3"), (2019, "MJ15"), (2019, "MJ18"), (2020, "MPO")])
    assert ageest.junior_anchor(rec) == (2019, 2004, "MJ15")
    assert ageest.aged_out(rec, ageest.junior_anchor(rec))
    old = record(seasons=range(2010, 2027),
                 divisions=[(2019, "MP40"), (2020, "MP40"), (2026, "MP50")])
    assert ageest.masters_anchor(old) == (2026, 1976, "MP50")
    assert ageest.aged_in(old, ageest.masters_anchor(old))
    # a last junior season in the latest season played says nothing yet
    still = record(seasons=[2025, 2026], divisions=[(2026, "FJ15")])
    assert not ageest.aged_out(still, ageest.junior_anchor(still))


# ---------------------------------------------------------------- the combiner

def test_a_junior_season_rules_out_older_birth_years_bar_the_error_rate():
    rec = record(seasons=range(2015, 2027), divisions=[(2019, "MJ18")])
    born = ageest.birth_years(rec, flat_calibration())
    assert abs(sum(born.values()) - 1) < 1e-9
    older = mass(born, lambda b: b < 2001)
    assert 0 < older < 0.5      # possible (a record error), not likely


def test_a_masters_season_rules_out_younger_birth_years():
    rec = record(seasons=range(2000, 2027), divisions=[(2024, "MP40")])
    born = ageest.birth_years(rec, flat_calibration())
    assert mass(born, lambda b: b > 1984) < 0.05


def test_aging_out_pulls_the_estimate_to_the_bound():
    """A junior who played on after their last junior season most likely aged
    out: with a gap table that says so, the range closes on the bound."""
    rec = record(seasons=range(2012, 2027), divisions=[(2019, "MJ18"), (2020, "MPO")])
    teens = {a: (1 / 16 if 5 <= a <= 20 else 0.0) for a in ageest.START_AGES}
    out = flat_calibration(start_age=teens,
                           junior_gap={g: (0.9 if g == 0 else 0.1 / ageest.MAX_GAP)
                                       for g in range(ageest.MAX_GAP + 1)})
    lo, hi, mid = ageest.age_range(ageest.birth_years(rec, out), DEC)
    assert (lo, hi) == (25, 25) and 24.5 < mid < 26
    lo2, hi2, _ = ageest.age_range(ageest.birth_years(rec, flat_calibration(start_age=teens)), DEC)
    assert hi2 - lo2 > 5      # without the gap table, only the bound


def test_one_contradicting_season_is_outvoted():
    """Three seasons agree on born 2001-or-later; one masters season (a card
    filed under the wrong number) disagrees. The estimate follows the three."""
    rec = record(seasons=range(2012, 2027),
                 divisions=[(2017, "MJ1"), (2018, "MJ18"), (2019, "MJ18"), (2020, "MM1")])
    born = ageest.birth_years(rec, flat_calibration())
    assert mass(born, lambda b: b >= 2001) > 0.9


def test_a_masters_season_no_junior_season_disputes_is_taken_as_fact():
    """A player who first plays at 40 is just who the start-age prior finds
    unlikely; the season wins. Disputed by a junior season, it is a record
    error like any other."""
    late = record(seasons=[2020, 2026], divisions=[(2026, "MP40")])
    cal = ageest.calibrate([(record(2, range(2010, 2027)), {1995: 1.0})])     # a 15-year-old starter
    cal = dataclasses.replace(cal, error_rate=0.016)
    costs = ageest.contradiction_costs(late, cal)
    assert costs == {("before", 2026): ageest.UNCONTESTED_MASTERS}
    assert mass(ageest.birth_years(late, cal), lambda b: b > 1986) < 1e-3
    kid = record(seasons=range(1996, 2003), divisions=[(1999, "MJ3"), (2000, "MM1"), (2002, "MJ1")])
    assert set(ageest.contradiction_costs(kid, cal).values()) == {cal.error_rate}
    assert mass(ageest.birth_years(kid, cal), lambda b: b >= 1986) > 0.9


def test_never_entering_juniors_shifts_the_estimate_older():
    rec = record(seasons=range(2015, 2027), divisions=[(y, "MPO") for y in range(2015, 2027)])
    plain = ageest.birth_years(rec, flat_calibration())
    keen = ageest.birth_years(rec, flat_calibration(junior_rate=0.6))
    young = lambda b: b >= 2000   # noqa: E731 - junior-aged for most of the record
    assert mass(keen, young) < mass(plain, young)
    # but never below the NEVER_ENTERS floor's worth: absence is weak evidence
    assert mass(keen, young) > 0.2 * mass(plain, young)


def test_a_childhood_start_is_possible():
    """Some players were entered by their parents before they were ten: the
    prior must allow it, so a seven-year-old's junior record is believed."""
    rec = record(seasons=range(2005, 2027), divisions=[(2005, "FJ4"), (2013, "FJ2"), (2016, "FJ1")])
    cal = ageest.calibrate([(record(2, range(2010, 2027)), {1994: 1.0})])   # one 16-year-old starter
    cal = dataclasses.replace(cal, error_rate=0.016)
    assert cal.start_age[7] > 0
    born = ageest.birth_years(rec, cal)
    assert mass(born, lambda b: b >= 1997) > 0.5


def test_calibrate_measures_start_ages_gaps_and_rates():
    known = [
        (record(1, range(2010, 2027), [(2015, "MJ1"), (2016, "MPO")]), {1997: 1.0}),
        (record(2, range(2012, 2027), [(2018, "MJ18"), (2019, "MPO")]), {2000: 1.0}),
        (record(3, range(2000, 2027), [(2018, "MP40"), (2017, "MPO")]), {1978: 1.0}),
    ]
    cal = ageest.calibrate(known)
    assert cal.n_players == 3
    assert max(cal.start_age, key=cal.start_age.get) in (12, 13, 22)
    assert cal.junior_gap[0] > cal.junior_gap[5]          # 1997 vs bound 1996: gap 1; 2000: 0
    assert cal.masters_gap[0] > cal.masters_gap[5]
    assert abs(sum(cal.start_age.values()) - 1) < 1e-9


def test_calibrate_measures_the_error_rate():
    clean = [(record(p, range(2012, 2027), [(2018, "MJ18")]), {2001: 1.0}) for p in range(1, 9)]
    wrong = (record(9, range(2005, 2027), [(2012, "FJ3")]), {1998: 1.0})   # FJ3 at 14
    cal = ageest.calibrate(clean + [wrong])
    assert cal.error_rate == pytest.approx((1 + 1) / (9 + 2))


def test_true_birth_years_keep_what_the_record_allows():
    rec = record(seasons=[2026], divisions=[(2026, "FP65")])   # born 1961 or earlier
    assert ageest.true_birth_years(rec, 64, AUG) == {1961: 1.0}
    both = ageest.true_birth_years(record(seasons=[2026]), 64, AUG)
    assert set(both) == {1961, 1962} and both[1962] > both[1961]


# ---------------------------------------------------------------- ages on a date

def test_age_range_on_a_date():
    assert ageest.age_range({2000: 1.0}, DEC) == (26, 26, 26.5)
    lo, hi, mid = ageest.age_range({2000: 1.0}, dt.date(2026, 7, 2))
    assert (lo, hi) == (25, 26) and mid == 26.0
    # a year later, a year older
    assert ageest.age_range({2000: 0.5, 2001: 0.5}, DEC.replace(year=2027))[:2] == (26, 27)


def test_age_range_drops_unlikely_tails():
    born = {1990: 0.02, 1995: 0.96, 2005: 0.02}
    assert ageest.age_range(born, DEC)[:2] == (31, 31)


def test_from_the_number_alone_less_is_cut_off_the_young_end():
    born = {b: 1 / 30 for b in range(1980, 2010)}
    lo, hi, _ = ageest.age_range(born, DEC, "history")
    nlo, nhi, _ = ageest.age_range(born, DEC, "number")
    assert nhi == hi and nlo < lo


def test_a_partial_record_uses_only_its_bounds():
    """Scanned results pages hold some seasons, not all: no aging-out gap, no
    'never entered', and the start comes from the number."""
    full = {p: record(p, [y]) for p, y in ((100, 2014), (110, 2015), (120, 2016))}
    scanned = {115: record(115, [2019], [(2019, "MJ18")])}
    rec = ageest.scanned_record(115, scanned, full)
    assert not rec.complete and rec.first == 2015 and rec.entries == [(2019, "MJ18")]
    assert ageest.rests_on(rec) == "scan"
    sharp = flat_calibration(junior_gap={g: (1.0 if g == 0 else 0.0) for g in range(ageest.MAX_GAP + 1)},
                             junior_rate=0.9)
    assert ageest.birth_years(rec, sharp) == ageest.birth_years(rec, flat_calibration())
    assert ageest.basis(rec, {2003: 1.0}) == (
        "played MJ18 in 2019 (PDGA results); career start from the PDGA number, about 2015")
    alone = ageest.scanned_record(999, scanned, full)
    assert alone.from_number and ageest.rests_on(alone) == "number"


def test_start_from_number_is_the_neighbours_median():
    records = {p: record(p, [y]) for p, y in ((100, 2010), (110, 2011), (120, 2012),
                                              (5000, 2020), (5100, 2021))}
    assert ageest.start_from_number(111, {p: r for p, r in list(records.items())[:3]}) == 2011
    alone = ageest.number_only(130, records)
    assert alone.from_number and alone.first is not None
    assert "PDGA number alone" in ageest.basis(alone, {2000: 1.0})


def test_basis_names_the_seasons_it_rests_on():
    rec = record(seasons=range(2015, 2027), divisions=[(2019, "MJ18"), (2020, "MPO")])
    assert ageest.basis(rec, {2002: 1.0}) == "last played MJ18 in 2019; first PDGA event 2015"
    old = record(seasons=range(1991, 2027), divisions=[(1991, "MJ1"), (2022, "MP40")])
    assert ageest.basis(old, {1982: 1.0}) == (
        "last played MJ1 in 1991 and first played MP40 in 2022; first PDGA event 1991")
    none = record(seasons=range(2016, 2027))
    assert "career start alone" in ageest.basis(none, {1990: 1.0})


# ---------------------------------------------------------------- the override file

def write_overrides(rows):
    ageest.OVERRIDES.parent.mkdir(parents=True, exist_ok=True)
    with open(ageest.OVERRIDES, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ageest.OVERRIDE_FIELDS)
        w.writeheader()
        w.writerows(rows)


def test_overrides_hide_and_set():
    write_overrides([
        {"pdga_number": 1, "action": "hide", "note": "asked to be removed"},
        {"pdga_number": 2, "action": "set", "lo": 30, "hi": 32, "as_of": "2026-01-15", "note": "per player"},
        {"pdga_number": 3, "action": "set", "lo": 40, "hi": 40, "note": "confirmed"},
    ])
    o = ageest.load_overrides()
    known = {1: {"age": 30, "as_of": AUG, "world_titles": 0}}
    assert ageest.player_age(1, DEC, {}, o, known) is None          # hidden beats published
    two = ageest.player_age(2, dt.date(2027, 2, 1), {}, o, {})
    assert two == {"lo": 31, "hi": 33, "mid": 32.5, "known": False, "basis": "per player"}
    three = ageest.player_age(3, DEC, {}, o, {})
    assert three["known"] is True and three["lo"] == three["hi"] == 40


def test_an_unknown_override_action_is_an_error():
    write_overrides([{"pdga_number": 1, "action": "delete"}])
    with pytest.raises(ValueError, match="unknown action"):
        ageest.load_overrides()


def test_the_tracked_override_file_is_well_formed():
    path = config.DATA_DIR / "player_age_overrides.csv"
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    assert reader.fieldnames == ageest.OVERRIDE_FIELDS
    assert len(ageest.load_overrides(path)) == len({r["pdga_number"] for r in rows})


# ---------------------------------------------------------------- fetching and building

def profile_page(events):
    """A StatMando profile's event table, in its real row shape."""
    rows = []
    for tid, year, div, date in events:
        rows.append(
            f'<tr class="hover:bg-neutral-100"><td class="name text-left max-w-xs pr-4">'
            f'<div><a href="https://www.pdga.com/tour/event/{tid}" class="text-sm" title="Event {tid}">'
            f'Event {tid}</a></div></td><td class="month text-center">Jul</td>'
            f'<td class="year text-center whitespace-nowrap text-sm">\n  {year}\n</td>'
            f'<td class="evt_rating text-center text-sm">1000</td>'
            f'<td class="division text-center text-sm">\n  {div}\n</td>'
            f'<td class="tier text-center text-sm">A</td>'
            f'<td class="text-left text-sm" style="visibility: hidden;">{date}</td></tr>')
    return "<table><thead><tr><th>Event Name</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"


@pytest.fixture
def statmando(fake_pages, monkeypatch):
    monkeypatch.setattr(ageest, "PAUSE", 0.0)

    def add(pdga, slug, events):
        hits = [{"n": slug, "p": pdga, "u": slug}] if slug else []
        fake_pages.pages[ageest.STATMANDO_SEARCH.format(pdga=pdga)] = json.dumps(hits)
        if slug:
            fake_pages.pages[ageest.STATMANDO_PROFILE.format(slug=slug)] = profile_page(events)
    return add


def test_parse_profile_reads_every_event_row():
    page = profile_page([(38701, 2019, "MJ15", "2019-07-09"), (40000, 2019, "MA1", "2019-04-01")])
    assert ageest.parse_profile(page) == [
        {"tournament_id": 38701, "year": 2019, "division": "MJ15", "date": "2019-07-09"},
        {"tournament_id": 40000, "year": 2019, "division": "MA1", "date": "2019-04-01"}]


def test_evidence_rows_are_one_per_season_and_division_with_their_first_event():
    events = [{"tournament_id": t, "year": 2019, "division": d, "date": day}
              for t, d, day in ((5, "MJ18", "2019-06-01"), (4, "MJ18", "2019-03-01"), (6, "MPO", "2019-08-01"))]
    assert ageest.evidence_rows(7, events) == [
        {"pdga_number": 7, "year": 2019, "division": "MJ18", "events": 2, "tournament_id": 4,
         "source_url": "https://www.pdga.com/tour/event/4", "via": "statmando"},
        {"pdga_number": 7, "year": 2019, "division": "MPO", "events": 1, "tournament_id": 6,
         "source_url": "https://www.pdga.com/tour/event/6", "via": "statmando"}]


def search_page(tids, more=False):
    rows = "".join(f'<tr class="odd"><td class="views-field"><a href="/tour/event/{t}">Event {t}</a></td>'
                   f'<td>Am</td><td>M</td></tr>' for t in tids)
    pager = '<li class="pager-next"><a href="?page=1">next</a></li>' if more else ""
    return f"<table><tbody>{rows}</tbody></table>{pager}"


def results_page(divisions):
    """A PDGA results page in its real shape: a heading per division, then its table."""
    out = ['<div class="leaderboard singles mode-normal">']
    for code, nums in divisions.items():
        out.append(f'<details open><summary><h3 class="division" id="{code}">{code} &middot; Name '
                   f'<span class="players"> ({len(nums)})</span></h3></summary><table class="results">')
        out += [f'<tr><td class="place">1</td><td class="player"><a href="/player/{n}">P</a></td>'
                f'<td class="pdga-number">{n}</td></tr>' for n in nums]
        out.append("</table></details>")
    return "".join(out)


def test_results_divisions_reads_every_division():
    page = results_page({"MJ18": [1, 2], "FJ15": [3], "MPO": []})
    assert ageest.results_divisions(page) == {"MJ18": [1, 2], "FJ15": [3], "MPO": []}


def test_the_scan_follows_the_search_and_reads_each_event_once(fake_pages, monkeypatch):
    monkeypatch.setattr(ageest, "PAUSE", 0.0)
    monkeypatch.setattr(ageest, "SCAN_FILTERS", ("Tier%5B%5D=M", "EventType%5B%5D=J"))
    url = lambda f, page: ageest.PDGA_SEARCH.format(year=2019, filter=f, page=page)   # noqa: E731
    fake_pages.pages[url("Tier%5B%5D=M", 0)] = search_page([501, 502], more=True)
    fake_pages.pages[url("Tier%5B%5D=M", 1)] = search_page([503])
    fake_pages.pages[url("EventType%5B%5D=J", 0)] = search_page([501])        # listed twice
    assert ageest.search_events(2019, "Tier%5B%5D=M") == [501, 502, 503]
    fake_pages.pages[ageest.PDGA_EVENT.format(tid=501)] = results_page({"MJ18": [7, 8], "MA1": [9]})
    fake_pages.pages[ageest.PDGA_EVENT.format(tid=503)] = results_page({"MJ15": [7]})
    rows = ageest.scan({7, 9}, 2019, 2019)
    assert [(r["pdga_number"], r["year"], r["division"], r["via"]) for r in rows] == [
        (7, 2019, "MJ15", "pdga"), (7, 2019, "MJ18", "pdga"), (9, 2019, "MA1", "pdga")]
    assert rows[0]["source_url"] == "https://www.pdga.com/tour/event/503"


def test_load_records_adds_what_the_scan_found_to_a_history():
    rows = (ageest.evidence_rows(5, [{"tournament_id": 1, "year": 2018, "division": "MA1", "date": ""}])
            + ageest.evidence_rows(5, [{"tournament_id": 2, "year": 2021, "division": "MJ18", "date": ""}],
                                   ageest.VIA_SCAN)
            + ageest.evidence_rows(6, [{"tournament_id": 2, "year": 2021, "division": "MJ18", "date": ""}],
                                   ageest.VIA_SCAN))
    ageest._write(ageest.EVIDENCE, ageest.EVIDENCE_FIELDS, rows)
    full, scanned = ageest.load_records()
    assert full[5].complete and full[5].seasons == {2018, 2021} and (2021, "MJ18") in full[5].divisions
    assert set(full) == {5} and set(scanned) == {5, 6} and not scanned[6].complete


def test_api_rows_read_the_season_statistics():
    class Client:
        def player_history(self, pdga):
            return [{"year": "2019", "division_code": "MJ18", "tournaments": 4},
                    {"year": 2018, "division_code": "ma2"}, {"division_code": "MPO"}]
    rows = ageest.api_rows(Client(), 7)
    assert [(r["year"], r["division"], r["via"]) for r in rows] == [(2018, "MA2", "pdga-api"),
                                                                     (2019, "MJ18", "pdga-api")]
    assert rows[1]["source_url"] == "https://www.pdga.com/player/7/stats/2019"


def test_build_takes_histories_from_the_api_for_players_statmando_lacks(statmando, tmp_path):
    class Client:
        def player_history(self, pdga):
            return [{"year": 2016, "division_code": "MA3"}, {"year": 2019, "division_code": "MJ18"},
                    {"year": 2020, "division_code": "MPO"}]
    statmando(40, None, [])
    ageest.build(write_bundles(tmp_path, [40]), today=DEC, client=Client())
    with open(ageest.ESTIMATES, newline="", encoding="utf-8") as f:
        row = next(csv.DictReader(f))
    assert row["rests_on"] == "history" and "last played MJ18 in 2019" in row["basis"]


def test_redirects_off_site_read_as_no_page():
    import urllib.error
    import urllib.request
    handler = ageest._StayOnSite()
    req = urllib.request.Request("https://www.pdga.com/tour/event/43619")
    with pytest.raises(urllib.error.HTTPError) as e:
        handler.redirect_request(req, None, 301, "Moved", {}, "https://elsewhere.example/news")
    assert e.value.code == 404
    same = handler.redirect_request(req, None, 301, "Moved", {}, "https://www.pdga.com/tour/event/1")
    assert same.full_url == "https://www.pdga.com/tour/event/1"


def test_pages_are_cached(statmando, fake_pages):
    statmando(9, "nine", [(1, 2020, "MPO", "2020-05-01")])
    assert ageest.statmando_slug(9) == "nine"
    assert ageest.history("nine")[0]["tournament_id"] == 1
    fake_pages.pages.clear()                       # the site goes away; the cache answers
    assert ageest.statmando_slug(9) == "nine"
    assert ageest.history("nine")[0]["tournament_id"] == 1


def test_a_challenge_page_stops_the_build(fake_pages, tmp_path, monkeypatch):
    monkeypatch.setattr(ageest, "PAUSE", 0.0)
    fake_pages.pages[ageest.STATMANDO_SEARCH.format(pdga=1)] = "<html>Just a moment...</html>"
    bundles = write_bundles(tmp_path, [1])
    with pytest.raises(ageest.Refused):
        ageest.build(bundles, today=DEC)
    assert not ageest.EVIDENCE.exists() and not ageest.ESTIMATES.exists()


def test_a_site_saying_slow_down_stops_the_build(monkeypatch):
    import urllib.error

    def busy(url):
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", None, None)
    monkeypatch.setattr(ageest, "PAUSE", 0.0)
    monkeypatch.setattr(ageest, "_fetch_page", busy)
    with pytest.raises(ageest.Refused, match="429"):
        ageest.statmando_slug(1)
    assert not list(ageest.CACHE.glob("**/*.gz"))          # a refusal is not cached


def write_bundles(tmp_path, mpo, fpo=()):
    folder = tmp_path / "bundles"
    folder.mkdir(exist_ok=True)
    for div, nums in (("mpo", mpo), ("fpo", fpo)):
        players = [{"pdga": n, "name": f"Player {n}"} for n in nums] + [{"pdga": None, "name": "No number"}]
        (folder / f"{div}.json").write_text(json.dumps({"players": players}), encoding="utf-8")
    return folder


def write_known(rows):
    ageest.KNOWN.parent.mkdir(parents=True, exist_ok=True)
    with open(ageest.KNOWN, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["pdga_number", "name", "age", "as_of", "world_titles",
                                          "source", "note"])
        w.writeheader()
        w.writerows({"pdga_number": p, "name": f"Player {p}", "age": a, "as_of": AUG.isoformat(),
                     "world_titles": 0, "source": "test", "note": ""} for p, a in rows)


def test_build_writes_evidence_and_an_estimate_per_player(statmando, tmp_path):
    write_known([(10, 21)])
    statmando(10, "ten", [(1, 2015, "MA3", "2015-05-01"), (2, 2019, "MJ18", "2019-07-01"),
                          (3, 2020, "MPO", "2020-03-01")])
    statmando(20, "twenty", [(4, 2016, "MA2", "2016-05-01"), (5, 2018, "MJ18", "2018-06-01"),
                             (6, 2019, "MPO", "2019-06-01")])
    statmando(30, None, [])                                   # not on StatMando
    line = ageest.build(write_bundles(tmp_path, [10, 20], [30]), today=DEC)
    assert "3 of 3 players" in line and "1 published" in line and "1 from the number alone" in line
    with open(ageest.EVIDENCE, newline="", encoding="utf-8") as f:
        ev = list(csv.DictReader(f))
    assert len(ev) == 6 and all(r["source_url"].startswith("https://www.pdga.com/tour/event/") for r in ev)
    with open(ageest.ESTIMATES, newline="", encoding="utf-8") as f:
        est = {int(r["pdga_number"]): r for r in csv.DictReader(f)}
    assert est[10]["known"] == "true" and est[10]["lo"] == est[10]["hi"] == "21"
    assert [est[p]["rests_on"] for p in (10, 20, 30)] == ["published", "history", "number"]
    assert est[20]["known"] == "false" and "MJ18 in 2018" in est[20]["basis"]
    assert int(est[20]["lo"]) <= int(est[20]["hi"]) <= 26     # born 2000 or later: 26 at most
    assert "PDGA number alone" in est[30]["basis"]
    assert est[20]["profile"] == "https://www.statmando.com/player/twenty/profile"
    assert ageest.load_estimates().keys() == {20, 30}         # published ages are read fresh


def test_add_gives_the_pool_ages_and_leaves_the_rest_alone(statmando, tmp_path):
    write_known([(10, 21)])
    statmando(10, "ten", [(1, 2015, "MA3", "2015-05-01"), (2, 2019, "MJ18", "2019-07-01")])
    statmando(20, "twenty", [(4, 2016, "MA2", "2016-05-01"), (5, 2018, "MJ18", "2018-06-01")])
    ageest.build(write_bundles(tmp_path, [10, 20], []), today=DEC)
    before = ageest.ESTIMATES.read_text(encoding="utf-8").splitlines()
    # one with a chance, one with none, and a child who is as good
    statmando(40, "forty", [(7, 2011, "MPM", "2011-05-01"), (8, 1992, "MPO", "1992-05-01")])
    statmando(60, "sixty", [(9, 2026, "MJ10", "2026-05-01")])
    rows = [{"pdga": 20, "name": "Player 20", "p_champ": 0.5}] + [
        {"pdga": n, "name": f"Player {n}", "p_champ": c, "pool": 1} for n, c in ((40, 0.01), (50, 0.0), (60, 0.01))]
    folder = tmp_path / "bundles"
    (folder / "mpo.json").write_text(json.dumps({"players": rows}), encoding="utf-8")
    pool = ageest.in_the_pool(folder, 0.0001)
    assert set(pool) == {40, 60}
    ageest.add(pool, today=DEC)
    after = ageest.ESTIMATES.read_text(encoding="utf-8").splitlines()
    assert [line for line in after if line in before] == before
    got = {int(r["pdga_number"]): r for r in csv.DictReader(after)}
    assert set(got) == {10, 20, 40}                          # nothing on file about the child
    assert got[40]["rests_on"] == "history" and int(got[40]["lo"]) >= 54
    assert "60" not in {r["pdga_number"] for r in csv.DictReader(ageest.EVIDENCE.read_text(encoding="utf-8").splitlines())}
    ageest.add(pool, today=DEC)
    assert ageest.ESTIMATES.read_text(encoding="utf-8").splitlines() == after


def test_the_forecast_knows_a_withheld_player_is_young_and_the_site_says_nothing(statmando, tmp_path):
    write_known([(10, 21)])
    statmando(10, "ten", [(1, 2015, "MA3", "2015-05-01"), (2, 2019, "MJ18", "2019-07-01")])
    statmando(60, "sixty", [(9, 2026, "MJ10", "2026-05-01")])
    ageest.build(write_bundles(tmp_path, [10, 60], []), today=DEC)
    assert ageest.WITHHELD.read_text(encoding="utf-8").split() == ["pdga_number", "60"]     # a number, no age
    held = ageest.load_estimates(), ageest.load_overrides(), ageest.ages.load(ageest.KNOWN)
    assert ageest.player_age(60, DEC, *held) is None
    assert ageest.model_age(60, DEC, *held, ageest.load_withheld()) == ageest.ADULT
    assert ageest.model_age(70, DEC, *held, ageest.load_withheld()) is None                  # nobody we know


def test_validate_leaves_each_player_out():
    records = {p: record(p, range(s, 2027), [(j, "MJ18"), (j + 1, "MPO")])
               for p, s, j in ((1, 2012, 2018), (2, 2013, 2019), (3, 2014, 2020), (4, 2011, 2017))}
    known = {p: {"age": 2026 - (j - 18) - 1, "as_of": AUG, "world_titles": 0}
             for p, s, j in ((1, 2012, 2018), (2, 2013, 2019), (3, 2014, 2020), (4, 2011, 2017))}
    results = ageest.validate(records, {}, known)
    assert [r["pdga"] for r in results] == [1, 2, 3, 4]
    assert all(r["history"]["divisions"] for r in results)
    assert all("PDGA number alone" in r["number"]["basis"] for r in results)
    lines = ageest.summarise(results)
    assert "   4 players" in lines[0] and "   0 players" in lines[1]
    assert "   0 players" in lines[3] and "   4 players" in lines[4]


# ---------------------------------------------------------------- the export hook

def bundle_of(*pdgas, generated="2026-12-27T17:23:19+00:00"):
    return {"meta": {"division": "MPO", "generated": generated},
            "players": [{"pdga": p, "name": f"P{p}"} for p in pdgas]}


def write_estimates(rows):
    ageest._write(ageest.ESTIMATES, ageest.ESTIMATE_FIELDS, rows)


def test_annotate_adds_the_age_in_its_published_shape():
    write_known([(1, 21)])
    write_estimates([{"pdga_number": 2, "name": "P2", "lo": 22, "hi": 25, "mid": 23.4, "known": "false",
                      "rests_on": "history",
                      "basis": "last played MJ18 in 2019; first PDGA event 2015", "as_of": "2026-12-27",
                      "birth_years": "2001:0.30 2002:0.40 2003:0.30"}])
    b = bundle_of(1, 2, 3, None)
    line = ageest.annotate(b)
    assert line == "ages: 1 published, 1 estimated, 2 unknown"
    one, two, three, nobody = b["players"]
    assert one["age"] == {"lo": 21, "hi": 21, "mid": 21.8, "known": True,
                          "basis": "published age 21 on 2026-08-25"}
    assert set(two["age"]) == {"lo", "hi", "mid", "known", "basis"}
    assert two["age"]["known"] is False and isinstance(two["age"]["lo"], int)
    assert isinstance(two["age"]["mid"], float) and two["age"]["lo"] <= two["age"]["mid"] <= two["age"]["hi"] + 1
    assert two["age"]["basis"].startswith("last played MJ18")
    assert "age" not in three and "age" not in nobody     # unknown: absent, not null
    json.dumps(b)


def test_no_estimate_for_a_player_probably_under_18():
    write_known([(1, 15)])
    young = {"pdga_number": 2, "name": "P2", "lo": 9, "hi": 14, "mid": 12.4, "known": "false",
             "rests_on": "scan", "basis": "played MJ12 in 2024", "as_of": "2026-12-27",
             "birth_years": "2013:0.30 2014:0.40 2015:0.30"}
    write_estimates([young])
    b = bundle_of(1, 2)
    ageest.annotate(b)
    assert b["players"][0]["age"]["lo"] == 15            # a published age shows whatever it is
    assert "age" not in b["players"][1]                    # a guess at a child's age does not

    adult, minor = {**young, "pdga_number": 3, "mid": 18.0}, {**young, "pdga_number": 1, "known": "true"}
    rows, evidence = ageest.without_minors([young, adult, minor], [{"pdga_number": p} for p in (1, 2, 3)])
    assert [r["pdga_number"] for r in rows] == [3, 1]
    assert [r["pdga_number"] for r in evidence] == [1, 3]


def test_annotate_ages_on_the_bundles_date():
    write_estimates([{"pdga_number": 2, "known": "false", "basis": "x", "birth_years": "2000:1.000"}])
    now, later = bundle_of(2), bundle_of(2, generated="2028-12-27T00:00:00+00:00")
    ageest.annotate(now)
    ageest.annotate(later)
    assert later["players"][0]["age"]["lo"] == now["players"][0]["age"]["lo"] + 2


def test_annotate_never_raises_and_leaves_the_field_out(monkeypatch):
    def boom(*a, **k):
        raise ValueError("bad file")
    monkeypatch.setattr(ageest, "load_estimates", boom)
    b = bundle_of(1)
    b["players"][0]["age"] = {"lo": 1}                     # a stale value is not left behind
    line = ageest.annotate(b)
    assert "skipped" in line and "bad file" in line
    assert "age" not in b["players"][0]
    assert "skipped" in ageest.annotate({"meta": {}, "players": [{"pdga": 1}]})   # no date


def test_the_exported_bundle_carries_ages(tiny_world, monkeypatch):
    write_known([(5001, 30)])
    write_estimates([{"pdga_number": 5002, "known": "false", "basis": "x", "birth_years": "1999:1.000"}])
    table = standings.compute("MPO")
    standings.write_csv("MPO", table)
    export.export(simulate.run("MPO", n_sims=200, chunk=100))
    for name in ("mpo.json", "mpo.core.json"):
        players = {p["pdga"]: p for p in json.loads((export.DOCS_DATA / name).read_text())["players"]}
        assert players[5001]["age"]["known"] is True and players[5001]["age"]["lo"] >= 30
        assert players[5002]["age"]["known"] is False
        assert "age" not in players[5003]


# ---------------------------------------------------------------- the tracked files

def test_the_tracked_estimates_are_well_formed():
    path = config.DATA_DIR / "player_age_estimates.csv"
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) > 800
    for r in rows:
        lo, hi, mid = int(r["lo"]), int(r["hi"]), float(r["mid"])
        assert 5 <= lo <= hi <= 95 and lo - 1 <= mid <= hi + 1, r
        assert r["basis"] and r["known"] in ("true", "false") and r["rests_on"] in ageest.RESTS_ON
        assert (r["known"] == "true") == (r["rests_on"] == "published")
        assert (lo == hi) if r["known"] == "true" else True
        born = {int(b): float(p) for b, p in (x.split(":") for x in r["birth_years"].split())}
        assert abs(sum(born.values()) - 1) < 0.02, r["pdga_number"]
    assert len({r["pdga_number"] for r in rows}) == len(rows)
    assert ageest.load_estimates(path)
