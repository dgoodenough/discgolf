"""Likely repeats: matching an event to its next edition, and predicting the rest."""
import datetime as dt
import json

import pytest

from dgpt import config, repeats


def rec(tid, name, start, end=None, lat=38.40, lon=-96.18, status="sanctioned", **kw):
    return {"tournament_id": tid, "tournament_name": name, "tier": kw.pop("tier", "C"),
            "class": kw.pop("cls", "Pro-Am"), "status": status, "country": "United States",
            "city": kw.pop("city", "Emporia"), "state_prov": "KS", "latitude": lat, "longitude": lon,
            "start_date": start, "end_date": end or start, **kw}


@pytest.fixture
def cache(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(repeats, "CURRENT_CACHE", tmp_path / "amplan_events.json")
    return tmp_path


@pytest.mark.parametrize("name,want", [
    ("2026 Charlotte Roar - Presented by MVP Disc Sports", {"charlotte", "roar"}),
    ("SunKingDiscs.com presents Winter Wonderland 2027 powered by Climo", {"winter", "wonderland"}),
    ("Silver Cup XXVII Pro", {"silver", "cup", "pro"}),
    ("IOS #144 Forest City Frenzy", {"ios", "forest", "city", "frenzy"}),
    ("22nd Annual Mayhem Open", {"mayhem", "open"}),
    ("Team Figgins Open 7.0", {"team", "figgins", "open"}),
    ("Flower Frenzy - MPO, FP40, MA2", {"flower", "frenzy"}),
    ("México Tour - 3ᵉʳ Abierto", {"mexico", "tour", "abierto"}),
])
def test_tokens_drop_the_yearly_churn(name, want):
    assert repeats.tokens(name) == want


def test_week_shift_and_projection():
    d = dt.date.fromisoformat
    assert repeats.week_shift(d("2026-06-28"), d("2027-06-27")) == 0     # same weekend a year on
    assert repeats.week_shift(d("2026-06-28"), d("2027-07-11")) == 2
    assert repeats.week_shift(d("2024-03-03"), d("2025-03-02")) == 0     # across a leap day
    e = repeats.from_api(rec(1, "Test Open", "2026-06-27", "2026-06-28"))
    assert repeats.project(e, 2027) == (d("2027-06-26"), d("2027-06-27"))  # Sat-Sun stays Sat-Sun
    e = repeats.from_api(rec(1, "Long Weekend Open", "2026-05-23", "2026-05-25"))  # Sat-Mon
    s, f = repeats.project(e, 2027)
    assert (s.weekday(), f.weekday()) == (5, 0) and s == d("2027-05-22")
    # the anniversary, not the nth weekend of the month: 1 Mar 2026 was the
    # first Sunday of March, and its anniversary weekend is 28 Feb 2027
    e = repeats.from_api(rec(1, "Lion Open", "2026-02-28", "2026-03-01"))
    assert repeats.project(e, 2027) == (d("2027-02-27"), d("2027-02-28"))


def test_from_api_needs_place_and_dates():
    assert repeats.from_api(rec(1, "X", "2026-01-01", lat=0, lon=0)) is None
    assert repeats.from_api(rec(1, "X", "not a date")) is None
    assert repeats.from_api(rec(1, "X", "2026-01-01")).end == dt.date(2026, 1, 1)


def _link(prev, cur):
    p = [repeats.from_api(r) for r in prev]
    c = [repeats.from_api(r) for r in cur]
    return {(a.id, b.id): band for a, b, band in repeats.link(p, c, repeats.Names([*p, *c]))}


def test_link_pairs_editions_one_to_one():
    got = _link(
        [rec(1, "2026 Prairie Fire Open presented by Innova", "2026-04-11"),
         rec(2, "Flint Hills Flex #1", "2026-02-07"),
         rec(3, "Flint Hills Flex #2", "2026-03-07"),
         rec(4, "Tallgrass Classic", "2026-08-01"),
         rec(5, "Prairie Fire Open", "2026-04-11", lat=39.1, lon=-94.6)],      # Kansas City: too far
        [rec(11, "2027 Prairie Fire Open sponsored by Discraft", "2027-04-17"),
         rec(12, "Flint Hills Flex #4", "2027-03-06"),
         rec(13, "Flint Hills Flex #3", "2027-02-06"),
         rec(14, "Bluestem Shootout", "2027-07-31")])                          # a different event
    assert got == {(1, 11): "strong", (2, 13): "strong", (3, 12): "strong"}


def test_link_moved_date_needs_the_same_name_at_the_same_park():
    got = _link([rec(1, "The Challenge @ Reidy Creek (2026)", "2026-06-19"),
                 rec(2, "Spring Fling", "2026-04-04")],
                [rec(11, "The Challenge @ Reidy Creek (2027)", "2027-05-07"),
                 rec(12, "Spring Thing", "2027-07-03")])
    assert got == {(1, 11): "moved"}


def years(*recs):
    return repeats.by_year(list(recs))


def test_predict_needs_two_years_running():
    Y = years(rec(1, "Prairie Fire Open", "2025-04-12"), rec(2, "Prairie Fire Open", "2026-04-11"),
              rec(3, "One-Off Open", "2026-05-02"),                           # only 2026
              rec(4, "Gone Open", "2025-06-07"),                              # only 2025
              rec(5, "Tallgrass Classic", "2025-08-02"), rec(6, "Tallgrass Classic", "2026-08-01"),
              rec(7, "Tallgrass Classic", "2027-08-07"))                      # already sanctioned
    out = repeats.predict(Y, 2027, today=dt.date(2026, 12, 27))
    assert [(x.last.id, x.first.id, x.held) for x in out] == [(2, 1, [2025, 2026])]
    assert (out[0].start, out[0].end) == (dt.date(2027, 4, 10), dt.date(2027, 4, 10))


def test_predict_counts_any_listing_as_decided_and_filters():
    Y = years(rec(1, "Prairie Fire Open", "2025-04-12"), rec(2, "Prairie Fire Open", "2026-04-11"),
              rec(3, "Prairie Fire Open", "2027-04-10", status="cancelled"),
              rec(4, "Winter Toss", "2025-01-11"), rec(5, "Winter Toss", "2026-01-10"),
              rec(6, "Ladies Day", "2025-05-03"), rec(7, "Ladies Day", "2026-05-02"),
              rec(8, "Cancelled Last Year", "2025-09-06"),
              rec(9, "Cancelled Last Year", "2026-09-05", status="cancelled"))
    out = repeats.predict(Y, 2027, today=dt.date(2027, 2, 1),
                          eligible=lambda e: e.name != "Winter Toss")
    # Prairie Fire: 2027 listed (cancelled) -> decided; Winter Toss: filtered;
    # Cancelled Last Year: not held in 2026; Ladies Day: predicted
    assert [x.last.id for x in out] == [7]
    # a past projection is dropped, and the Tour planner's table rows count as decided
    Y2 = years(rec(6, "Ladies Day", "2025-05-03"), rec(7, "Ladies Day", "2026-05-02"))
    assert repeats.predict(Y2, 2027, today=dt.date(2027, 6, 1)) == []
    table = repeats.Ev(id=0, name="Ladies Day", tier="A", cls="Pro/Am", status="listed", country="USA",
                       city="Emporia", region="KS", lat=38.40, lon=-96.18, start=dt.date(2027, 5, 1),
                       end=dt.date(2027, 5, 1), tok=repeats.tokens("Ladies Day"))
    assert repeats.predict(Y2, 2027, today=dt.date(2027, 1, 1), decided=[table]) == []
    assert repeats.predict(years(rec(7, "Ladies Day", "2026-05-02")), 2027) == []  # no 2025 at all


@pytest.mark.parametrize("tier,today,want", [
    ("A", dt.date(2026, 12, 5), True),        # the day before the PDGA's schedule is out
    ("A", dt.date(2026, 12, 6), False),
    ("B/A", dt.date(2026, 12, 31), False),
    ("XA", dt.date(2026, 12, 31), False),
    ("ES", dt.date(2026, 12, 31), False),
    ("M", dt.date(2026, 12, 31), False),
    ("B", dt.date(2026, 12, 31), True),
    ("C/B", dt.date(2026, 12, 31), True),
    ("XC", dt.date(2026, 12, 31), True),
])
def test_the_top_tiers_lock_in_december(tier, today, want):
    Y = years(rec(1, "Prairie Fire Open", "2025-04-12", tier=tier),
              rec(2, "Prairie Fire Open", "2026-04-11", tier=tier))
    assert bool(repeats.predict(Y, 2027, today=today)) is want


@pytest.mark.parametrize("tier,days", [("B", 28), ("XB", 28), ("C", 14), ("XC", 14), ("C/B", 14), ("B/C", 14)])
def test_an_unlisted_event_is_dropped_close_to_its_start(tier, days):
    Y = years(rec(1, "Prairie Fire Open", "2025-04-12", "2025-04-13", tier=tier),
              rec(2, "Prairie Fire Open", "2026-04-11", "2026-04-12", tier=tier))
    last = dt.date(2027, 4, 10) - dt.timedelta(days=days)
    (x,) = repeats.predict(Y, 2027, today=last)
    assert x.start == dt.date(2027, 4, 10)
    assert repeats.predict(Y, 2027, today=last + dt.timedelta(days=1)) == []


def test_likely_name_moves_the_year_on():
    Y = years(rec(1, "2025 Beaver State Fling", "2025-05-03"),
              rec(2, "2026 Beaver State Fling (2026) - No. 12026", "2026-05-02"))
    (x,) = repeats.predict(Y, 2027, today=dt.date(2027, 1, 1))
    assert x.name == "2027 Beaver State Fling (2027) - No. 12026"


@pytest.mark.parametrize("today,years,targets,history", [
    (dt.date(2026, 12, 27), [2026, 2027], [2027], [2025]),
    (dt.date(2027, 1, 2), [2027, 2028], [2027, 2028], [2025, 2026]),
    (dt.date(2027, 6, 1), [2027, 2028], [2027, 2028], [2025, 2026]),
])
def test_targets_and_history_years(today, years, targets, history):
    assert repeats.targets(years, today) == targets
    assert repeats.history_years(years, today) == history


def test_ensure_history_pulls_each_missing_year_once(cache):
    (cache / "events_2024.json").write_text("[]")
    calls = []

    def pull(ys):
        calls.append(ys)
        if ys == [2023]:
            raise OSError("no network")
        return [rec(1, "Prairie Fire Open", "2025-04-12", registration_url="x", extra="dropped")]
    failed = repeats.ensure_history([2023, 2024, 2025], pull)
    assert calls == [[2023], [2025]]
    assert len(failed) == 1 and failed[0].startswith("2023")
    saved = json.loads((cache / "events_2025.json").read_text())
    assert set(saved[0]) == set(repeats.SLIM)
    (cache / "amplan_events.json").write_text(json.dumps([rec(2, "Prairie Fire Open", "2026-04-11")]))
    got = repeats.load_cached([2025, 2026, 2027])
    assert {y: [e.id for e in v] for y, v in got.items()} == {2025: [1], 2026: [2]}
