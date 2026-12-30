"""The round archive (dgpt/archive.py): every banked event's cards, kept for good."""
from __future__ import annotations

import csv
import datetime as dt

from dgpt import archive, config, live_api
from tests.conftest import load_payload, round_payload, row

USWDGC = 97341   # FPO major: rounds 1-3, a Finals sheet numbered 12, a playoff sheet 13
USWDGC_ROW = {"tournament_id": USWDGC, "name": "2026 USWDGC", "cls": "major",
              "start_date": "2026-07-16", "end_date": "2026-07-19"}


def _read(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def serve_uswdgc(fake_api):
    fake_api.event(USWDGC, load_payload(f"event_{USWDGC}"))
    for rnd in (1, 2, 3, 12, 13):
        fake_api.round(USWDGC, "FPO", rnd, load_payload(f"round_{USWDGC}_FPO_{rnd}"))


# ------------------------------------------------------------ one event, real payloads

def test_capture_keeps_every_card_hole_by_hole(fake_api):
    serve_uswdgc(fake_api)
    ev, layouts, rounds = archive.capture(USWDGC_ROW, "FPO", 2026, "2026-12-27")

    # the four real rounds, the Finals sheet as round 4, the playoff left out
    assert ev["sheets"] == "1;2;3;12" and ev["rounds"] == 4
    assert {(r["round"], r["seq"]) for r in rounds} == {(1, 1), (2, 2), (3, 3), (12, 4)}

    sheet = load_payload(f"round_{USWDGC}_FPO_2")["scores"]
    src = next(s for s in sheet if s.get("HasRoundScore") and s.get("PDGANum"))
    card = next(r for r in rounds if r["round"] == 2 and r["pdga_number"] == src["PDGANum"])
    assert card["status"] == "scored"
    assert card["hole_scores"].split(",") == [str(h) for h in src["HoleScores"]][:18]
    assert card["score"] == src["RoundScore"] and card["round_rating"] == src["RoundRating"]
    assert card["layout_id"] == src["LayoutID"] and card["tee_time"] == src["TeeTime"]

    # every layout a card names has its par and length per hole
    by_id = {int(x["layout_id"]): x for x in layouts}
    assert {int(r["layout_id"]) for r in rounds if r["layout_id"]} <= set(by_id)
    lay = by_id[src["LayoutID"]]
    pars, lengths = lay["hole_pars"].split(","), lay["hole_lengths"].split(",")
    assert len(pars) == len(lengths) == int(lay["holes"]) == 18
    assert all(p.isdigit() for p in pars) and all(x.isdigit() for x in lengths)
    assert sum(int(p) for p in pars) == int(lay["par"])
    assert "Rd1=" in lay["ssa"]   # scratch scoring average, from the sheets' layout records

    assert ev["time_zone"] and ev["entrants"] == len({r["pdga_number"] for r in rounds})


def test_a_withdrawal_keeps_its_partial_card_and_no_score():
    rows = [
        {**row(1, "A", 1000, round_to_par=-3, played=18, has_score=True, running_place=1),
         "RoundScore": 57, "Holes": 18, "HoleScores": ["3"] * 18},
        {**row(2, "B", 990, round_to_par=999, played=9, has_score=True, grand_total=999),
         "RoundScore": 999, "Holes": 18, "HoleScores": ["3"] * 9 + [""] * 9},
    ]
    out = archive.round_rows(2026, 1, "MPO", [(1, round_payload(rows))])
    a, b = out
    assert a["status"] == "scored" and a["score"] == 57 and a["to_par"] == -3
    assert b["status"] == "wd" and b["score"] == "" and b["to_par"] == ""
    assert b["hole_scores"].split(",") == ["3"] * 9 + [""] * 9   # slot = hole ordinal


# --------------------------------------------------------------- the refresh hook

def test_record_archives_banked_events_once(tiny_world, fake_api):
    msg = archive.record("2026-12-27")
    assert "event-divisions archived" in msg
    folder = archive.season_dir(config.SEASON)
    events = _read(folder / "events.csv")
    rounds = _read(folder / "rounds.csv")
    mpo = {r["tournament_id"] for r in events if r["division"] == "MPO" and r["sheets"]}
    assert str(tiny_world.completed_tid) in mpo
    assert any(r["tournament_id"] == str(tiny_world.completed_tid) for r in rounds)
    # FPO plays no sheet in the tiny world: an empty marker, never asked again
    assert any(r["division"] == "FPO" and r["entrants"] == "0" for r in events)
    # nothing live or unplayed is archived
    assert str(tiny_world.live_tid) not in {r["tournament_id"] for r in events}

    calls = len(fake_api.calls)
    assert archive.record("2026-12-28") == "round archive: nothing new; event ratings: nothing new"
    assert len(fake_api.calls) == calls
    assert len(_read(folder / "rounds.csv")) == len(rounds)


def test_an_unreadable_event_is_skipped_whole_and_retried(tiny_world, fake_api, monkeypatch):
    real = live_api.fetch_round

    def flaky(tid, division, rnd, **kw):
        if tid == tiny_world.completed_tid and rnd == 2:
            raise RuntimeError("timeout")
        return real(tid, division, rnd, **kw)

    monkeypatch.setattr(live_api, "fetch_round", flaky)
    archive.record("2026-12-27")
    folder = archive.season_dir(config.SEASON)
    key = (str(tiny_world.completed_tid), "MPO")
    assert key not in {(r["tournament_id"], r["division"]) for r in _read(folder / "events.csv")}
    assert str(tiny_world.completed_tid) not in {r["tournament_id"] for r in _read(folder / "rounds.csv")}

    monkeypatch.setattr(live_api, "fetch_round", real)
    archive.record("2026-12-28")
    assert key in {(r["tournament_id"], r["division"]) for r in _read(folder / "events.csv")}


def test_the_refresh_archives_a_bounded_number_per_run(tiny_world, fake_api, monkeypatch):
    monkeypatch.setattr(archive, "MAX_EVENTS_PER_RUN", 1)
    assert archive.record("2026-12-27").split("; ")[0].endswith("left")
    assert len(_read(archive.season_dir(config.SEASON) / "events.csv")) == 1


def test_the_check_names_what_a_finished_event_has_not_left(tiny_world, fake_api, monkeypatch):
    tid = tiny_world.completed_tid
    ended = next(r["end_date"] for r in archive.season_events(config.SEASON) if int(r["tournament_id"]) == tid)
    later = (dt.date.fromisoformat(ended) + dt.timedelta(days=archive.GRACE + 1)).isoformat()
    mine = lambda day: [x for x in archive.gaps(config.SEASON, day) if x.startswith(f"{tid} MPO")]
    assert mine(ended) == [] and mine(later)[0].endswith("not archived")      # two weeks to arrive
    archive.record(later)
    assert "throws" in mine(later)[0] and "not archived" not in mine(later)[0]
    folder = archive.season_dir(config.SEASON)
    key = {"season": config.SEASON, "tournament_id": tid, "division": "MPO"}
    archive._append(folder / "throws.csv", ["season", "tournament_id", "division"], [key])
    assert not any("throws" in x for x in mine(later))
    monkeypatch.setattr(archive, "_read", lambda path, real=archive._read: [] if path.name == "layouts.csv" else
                        [{**r, "layout_id": "9"} for r in real(path)] if path.name == "rounds.csv" else real(path))
    assert "pars or lengths" in mine(later)[0]


# --------------------------------------------------- a season the pipeline never ran

def test_classify_reads_the_class_from_the_name():
    assert archive.classify("DGPT - Ale Open presented by Discraft", "ES") == "elite"
    assert archive.classify("DGPT+ Discraft Ledgestone Open", "ES") == "elite_plus"
    assert archive.classify("DGPT Playoffs - Green Mountain Championship", "ES") == "playoff"
    assert archive.classify("DGPT Playoffs - The 10th Disc Golf Pro Tour Championship", "ES") == "championship"
    assert archive.classify("2026 DGPT Doubles Championship at The Preserve", "ES") == "doubles"
    assert archive.classify("DGPT Championship presented by Barbasol", "ES") == "championship"     # 2024's name
    assert archive.classify("DGPT Elite+ 2023 Portland Open", "ES") == "elite_plus"
    assert archive.classify("DGPT Match Play Championship presented by Pound", "ES") is None
    assert archive.classify("2025 PDGA Professional World Championships", "M") == "major"
    assert archive.classify("2025 PDGA Professional Masters World Championships", "M") is None
    assert archive.classify("2025 United States Disc Golf Championship", "XM") == "odds_only"
    assert archive.classify("2025 Collegiate Disc Golf National Championships", "XM") is None


def test_an_event_with_no_time_zone_goes_by_country():
    assert archive.continent({"time_zone": "Europe/Oslo", "country": "Norway"}) == "Europe"
    assert archive.continent({"time_zone": "", "country": "Finland"}) == "Europe"
    assert archive.continent({"time_zone": "", "country": "United States"}) == "America"
    assert archive.continent({"time_zone": "", "country": ""}) == ""


def test_the_tracked_seasons_are_whole():
    """Every archived card has its layout and is there once; every singles event has its ratings."""
    root = config.DATA_DIR / "archive"
    assert {2022, 2023, 2024, 2025, 2026} <= {int(p.name) for p in root.iterdir()}
    for folder in sorted(root.iterdir()):
        rounds, events = _read(folder / "rounds.csv"), _read(folder / "events.csv")
        layouts = {(x["tournament_id"], x["layout_id"]) for x in _read(folder / "layouts.csv")}
        keys = [(r["tournament_id"], r["division"], r["seq"], r["pdga_number"]) for r in rounds]
        assert len(keys) == len(set(keys)), folder.name
        assert all((r["tournament_id"], r["layout_id"]) in layouts for r in rounds if r["status"] == "scored"), folder.name
        rated = {(r["tournament_id"], r["division"]) for r in _read(folder / "event_ratings.csv")}
        assert {(e["tournament_id"], e["division"]) for e in events
                if e["sheets"] and e["cls"] != "doubles"} <= rated, folder.name


def _search_page(rows):
    return "".join(f'<tr><td><a href="/tour/event/{tid}">{name}</a></td><td>{klass}</td></tr>'
                   for tid, name, klass in rows)


def test_discover_writes_a_season_list_the_archive_then_reads(fake_api, fake_pages):
    fake_pages.pages[archive.SEARCH.format(y=2025, tier="ES", page=0)] = _search_page([
        (701, "DGPT - Test Open", "Pro"), (702, "DGPT Match Play Championship", "Pro"),
        (703, "DGPT - Hidden Doubles", "Pro")])
    fake_pages.pages[archive.SEARCH.format(y=2025, tier="M", page=0)] = _search_page([
        (704, "2025 PDGA Champions Cup", "Pro"), (705, "2025 Amateur Worlds", "Am")])
    for tid, start in ((701, "2025-03-01"), (703, "2025-06-01"), (704, "2025-05-01")):
        fake_api.event(tid, {"StartDate": start, "EndDate": start[:-2] + "03",
                             "Divisions": [{"Division": "MPO"}, {"Division": "FPO"}]})
        teams = [{"PDGANum": 2}] if tid == 703 else []
        fake_api.round(tid, "MPO", 1, round_payload([{**row(1, "A"), "Teammates": teams}]))

    rows = archive.discover(2025)
    assert [(r["tournament_id"], r["cls"]) for r in rows] == [
        (701, "elite"), (704, "major"), (703, "doubles")]   # by date; a team sheet is doubles
    assert (archive.season_dir(2025) / "schedule.csv").exists()
    back = archive.season_events(2025)          # 2025 has no season spec: the list is read
    assert [r["tournament_id"] for r in back] == [701, 704, 703]
    assert all(r["completed"] and r["mpo"] and r["fpo"] for r in back)


# --------------------------------------------------- the rating each player held at the event

def _results_page(tid, tables):
    """A PDGA results page in its real shape: per division, a hole-scores link,
    then a results table whose rows carry the number and the event rating."""
    out = ['<table class="summary sticky-enabled"><tr><td>Event complete</td></tr></table>']
    for div, rows in tables.items():
        out.append(f'<a href="/live/event/{tid}/{div}" class="tour-show-hole-scores-link">View hole scores</a>'
                   '<div class="table-container"><table class="results sticky-enabled"><tbody>')
        out += [f'<tr><td class="place">1</td><td class="player"><a href="/player/{p}">P{p}</a></td>'
                f'<td class="pdga-number">{p}</td><td title="propagator" class="player-rating propagator">{r}</td>'
                f'<td class="par">-3</td></tr>' for p, r in rows]
        out.append("</tbody></table></div>")
    return "".join(out)


def test_event_ratings_reads_each_division_table(fake_pages):
    fake_pages.pages[archive.EVENT_PAGE.format(tid=500)] = _results_page(
        500, {"MPO": [(1, 1040), (2, 1001)], "FPO": [(3, 950)]})
    assert archive.event_ratings(500) == {"MPO": {1: 1040, 2: 1001}, "FPO": {3: 950}}


def _archived_event(tid, division, players, cls="elite"):
    folder = archive.season_dir(2026)
    archive._append(folder / "events.csv", archive.EVENT_FIELDS, [
        {"season": 2026, "tournament_id": tid, "division": division, "cls": cls, "sheets": "1"}])
    archive._append(folder / "rounds.csv", archive.ROUND_FIELDS, [
        {"season": 2026, "tournament_id": tid, "division": division, "pdga_number": p,
         "status": "scored", "rating": 1050} for p in players])


def test_rate_writes_event_ratings_once_and_marks_a_missing_table(fake_pages):
    _archived_event(500, "MPO", [1, 2])
    _archived_event(500, "FPO", [3])
    _archived_event(501, "MPO", [1], cls="doubles")          # teams: never asked
    fake_pages.pages[archive.EVENT_PAGE.format(tid=500)] = _results_page(500, {"MPO": [(1, 1040), (2, 1001)]})
    assert archive.rate(2026, "2026-12-27") == "event ratings: 1 events, 2 player ratings"
    at = archive.ratings_at_events(2026)
    assert at == {(500, "MPO"): {1: 1040, 2: 1001}, (500, "FPO"): {}}   # FPO: a marker
    assert archive.rate(2026, "2026-12-27") == "event ratings: nothing new"


def test_rate_writes_nothing_when_the_page_names_too_few_players(fake_pages):
    _archived_event(500, "MPO", [1, 2, 3, 4])
    fake_pages.pages[archive.EVENT_PAGE.format(tid=500)] = _results_page(500, {"MPO": [(1, 1040)]})
    archive.rate(2026, "2026-12-27")
    assert archive.ratings_at_events(2026) == {}             # retried next run
