"""The bundles the site tests run on, written by the real pipeline.

Not part of the pytest suite (the name keeps it out of collection); the site
tests ask for it by path, with somewhere to put the result:

    SITE_BUNDLES=/tmp/site-bundles python -m pytest tests/js/make_bundles.py -q

Each test runs refresh.main() over the 2027 test world (tests/world_2027.py) at
one moment of a season and copies the docs/data it wrote to
$SITE_BUNDLES/<moment>/. So the site is tested against what dgpt/export.py
writes today, and a field renamed on either side of the seam fails here.

    preseason   nothing played
    live        three events banked, one in progress, scored twice
    playoffs    everything through the first playoff banked

`dropin.json` is an invented player simulated inside the full field, for the
test that holds the What-if tab to it. `cards.json` is the same for the
EuroTour rows' what-if: real players made to play, or skip, some events.

`model.json` is the score model's own answers, for the test that holds the
browser's copy of it (docs/js/sim.js) to dgpt/scoremodel.py.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from dgpt import (amplan, availability, config, eurofield, eurotour, export, fields, invariants, live_api, liveodds, poolnames, prizes, project, ratings, refresh, rookies, scoremodel, sponsors,
                  season2027)
from dgpt.lab import tails
from tests import world_2027 as w27
from tests.conftest import event_payload, round_payload, row

OUT = os.environ.get("SITE_BUNDLES")
SIMS = "4000"          # enough for the browser's what-if to be held to the odds
LIVE_EVENT, LIVE_TID = 270107, 910007     # the Green Mountain Championship, 4 days

pytestmark = pytest.mark.usefixtures("shipped_model")


@pytest.fixture(autouse=True)
def _somewhere_to_write():
    if not OUT:
        pytest.fail("set SITE_BUNDLES to the directory to write the bundles to")


def _world(tmp_path, monkeypatch, fake_api, days) -> None:
    """The 2027 test world, plus the two files the projections and planners read."""
    # the real tour has some 300 men and 100 women chasing 90 and 45 cards
    monkeypatch.setitem(season2027.CARD_RULES, "world_standings", {"MPO": 40, "FPO": 28})
    drive, paid = config.DATA_DIR / "tourplan", prizes.path()
    # more players than a playoff takes, and not the same ones every week, so
    # that every column of the table has something to say
    mpo = [w27.HEIMBURG] + [(6000 + i, f"Mpo {i:02d}", 1048 - i) for i in range(2, 131)]
    fpo = [w27.HANDLEY] + [(8000 + i, f"Fpo {i:02d}", 990 - 2 * i) for i in range(2, 66)]
    monkeypatch.setattr(w27, "MPO_PLAYERS", mpo)
    monkeypatch.setattr(w27, "FPO_PLAYERS", fpo)
    results = {eid: {div: [p for i, p in enumerate(players) if (i * 7 + eid) % 5]
                     for div, players in (("MPO", mpo), ("FPO", fpo))} for eid in days}
    w27.setup(tmp_path, monkeypatch, fake_api, days, results=results)
    shutil.copytree(drive, config.DATA_DIR / "tourplan")
    shutil.copy(paid, config.DATA_DIR)
    with open(config.DATA_DIR / "player_countries.csv", "w", encoding="utf-8") as f:
        f.write("pdga_number,country,checked\n")
        for i, (p, _, _) in enumerate(w27.MPO_PLAYERS + w27.FPO_PLAYERS):
            f.write(f"{p},{('US', 'FI', 'EE')[i % 3]},2026-12-01\n")
    # everyone has had their rookie year but these
    new = {6010: 9, 6024: 3, 6031: 0, 8006: 4, 8019: 0}
    with open(rookies.path(), "w", encoding="utf-8") as f:
        f.write(",".join(rookies.FIELDS) + "\n")
        for div, players in (("MPO", mpo), ("FPO", fpo)):
            for p, name, _ in players:
                f.write(f"{div},{p},{name},{new.get(p, 40)},{'' if p in new else 2020},\n")
    with open(sponsors.path(), "w", encoding="utf-8") as f:
        f.write("pdga_number,name,season,sponsor,bag,since,source\n")
        for p, season, brand, bag in ((6002, 2027, "Innova", ""), (6003, 2026, "Discraft", ""), (6004, 2027, "Free agent", ""),
                                      (6005, 2027, "Infinite Discs", "mixed"), (8002, 2027, "MVP", "")):
            f.write(f"{p},,{season},{brand},{bag},,\n")


def _pool(monkeypatch) -> None:
    """Four more men, good enough for the tour, who weren't on it."""
    held = json.loads(ratings.RATINGS_FILE.read_text(encoding="utf-8"))
    held["MPO"].update({str(7001 + i): r for i, r in enumerate((1040, 1015, 990, 986))})
    ratings.RATINGS_FILE.write_text(json.dumps(held), encoding="utf-8")
    monkeypatch.setattr(ratings, "_memo", None)
    monkeypatch.setattr(poolnames, "PATH", config.DATA_DIR / "player_pool.csv")
    poolnames.save({7001 + i: (f"Newface {n}", "US") for i, n in enumerate(("One", "Two", "Three", "Four"))})


def _refresh(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["refresh", "--sims", SIMS, "--project-sims", "2000"])
    refresh.main()
    assert invariants.MARKER.read_text(encoding="utf-8") == ""     # a bundle CI would publish


def _keep(moment: str) -> None:
    """The Am planner's events come from the PDGA, so its bundle is built here."""
    ev = {"tournament_name": "Test Open", "tier": "C", "class": "Pro-Am", "status": "sanctioned",
          "country": "United States", "registration_url": "https://example.test/reg"}
    towns = [("Emporia", "KS", 38.40, -96.18), ("Tulsa", "OK", 36.15, -95.99), ("Austin", "TX", 30.27, -97.74),
             ("Des Moines", "IA", 41.59, -93.62), ("Peoria", "IL", 40.69, -89.59), ("Nashville", "TN", 36.16, -86.78)]
    # fixed years, not today's: the tests name the weekends, and a season that
    # follows the clock broke them on 1 January
    def _on(n: int) -> str:
        return (dt.date(2027, 1, 1) + dt.timedelta(days=n)).isoformat()

    events = [{**ev, "tournament_id": str(i + 1), "tournament_name": f"Test Open {i + 1}", "city": c, "state_prov": s,
               "latitude": str(lat), "longitude": str(lon), "tier": "CBA"[i % 3],
               "start_date": _on(20 + 7 * i), "end_date": _on(21 + 7 * i)}
              for i in range(18) for c, s, lat, lon in [towns[i % len(towns)]]]
    # and what only flying, or playing as a pro, puts in reach
    events += [{**ev, "tournament_id": str(100 + i), "tournament_name": f"Oslo Open {i + 1}", "country": "Norway", "city": "Oslo",
                "state_prov": "", "latitude": "59.91", "longitude": "10.75", "start_date": _on(20 + 7 * i),
                "end_date": _on(21 + 7 * i)} for i in range(6)]
    events += [{**ev, "tournament_id": str(120 + i), "tournament_name": f"Tallinn Open {i + 1}", "country": "Estonia",
                "city": "Tallinn", "state_prov": "", "latitude": "59.44", "longitude": "24.75",
                "start_date": _on(20 + 7 * i), "end_date": _on(21 + 7 * i)} for i in range(3)]
    events += [{**ev, "tournament_id": "200", "tournament_name": "Pro Stop", "class": "Pro", "tier": "ES", "city": "Emporia",
                "state_prov": "KS", "latitude": "38.4", "longitude": "-96.18", "start_date": _on(20 + 7 * 18),
                "end_date": _on(22 + 7 * 18)}]
    events += [{**ev, "tournament_id": "201", "tournament_name": "Emporia Ladies Open", "city": "Emporia", "state_prov": "KS",
                "latitude": "38.4", "longitude": "-96.18", "start_date": _on(20 + 7 * 19), "end_date": _on(20 + 7 * 19)}]
    (export.DOCS_DATA / "amplan.json").write_text(json.dumps(amplan.bundle(events, [2026, 2027])))
    to = Path(OUT) / moment
    shutil.rmtree(to, ignore_errors=True)
    shutil.copytree(export.DOCS_DATA, to)


def _score(fake_api, days, holes: int) -> None:
    """Round 1 is in and everyone has played `holes` of round 2."""
    fake_api.event(LIVE_TID, event_payload("Green Mountain Championship", 4, [("MPO", 2), ("FPO", 2)],
                                           end_date=w27._day(days[LIVE_EVENT] + 3)))
    for div, players in (("MPO", w27.MPO_PLAYERS), ("FPO", w27.FPO_PLAYERS)):
        one = [-8 + i // 2 for i in range(len(players))]
        two = [-(i % 4) - (holes // 9) * (i == 2) * 3 for i in range(len(players))]
        first, second = [], []
        for i, (p, name, rating) in enumerate(players):
            place = 1 + sum(a + b < one[i] + two[i] for a, b in zip(one, two))
            first.append(row(p, name, rating, round_to_par=one[i], to_par=one[i], played=18, has_score=True,
                             running_place=place, grand_total=60))
            second.append(row(p, name, rating, round_to_par=two[i], played=holes, running_place=place))
        fake_api.round(LIVE_TID, div, 1, round_payload(first))
        fake_api.round(LIVE_TID, div, 2, round_payload(second))


def test_preseason(tmp_path, monkeypatch, fake_api, season_2027):
    _world(tmp_path, monkeypatch, fake_api, w27.PRESEASON)
    _pool(monkeypatch)
    _refresh(monkeypatch)
    _keep("preseason")
    with monkeypatch.context() as patch:
        (Path(OUT) / "dropin.json").write_text(json.dumps(_dropped_in(patch)))
    with monkeypatch.context() as patch:
        (Path(OUT) / "cards.json").write_text(json.dumps(_made_to_play(patch)))


def _dropped_in(patch) -> dict:
    """What the What-if tab estimates, simulated outright: an invented player
    put in the projected field, at every DGPT, DGPT+ and major, never out."""
    me, at = 999_999_999, {}
    attendance, ratings, paths = project._attendance, scoremodel.ScoreModel.ratings, availability.paths

    def enters(evs, roster, *rest):
        out = attendance(evs, roster, *rest)
        at_row = [r["pdga_number"] for r in roster].index(me)       # the pool comes after them
        out[:, at_row] = [e.cls in ("elite", "elite_plus", "major") for e in evs]
        return out

    def drawn_at(self, division, pdga, official, components=None):
        out = np.array(ratings(self, division, pdga, official, components), dtype=float)
        out[np.asarray(pdga) == me] = at["rating"]
        return out

    class Fit:
        def __init__(self, absences):
            self.absences, self.gone = absences, absences.gone

        def draw(self, rng, c):
            out = self.absences.draw(rng, c)
            for missing in out.values():
                missing[:, -1] = False
            return out

    patch.setattr(project, "_attendance", enters)
    patch.setattr(scoremodel.ScoreModel, "ratings", drawn_at)
    patch.setattr(availability, "paths", lambda *a, **k: Fit(paths(*a, **k)))
    found = {}
    for div, tries in (("MPO", (1050.0, 1035.0, 985.0)), ("FPO", (990.0, 975.0, 915.0))):
        table, sched = refresh.projection_base(div, [], [])
        found[div.lower()] = []
        for at["rating"] in tries:
            mine = {"pdga_number": me, "name": "Nobody", "rating": at["rating"], "points": 0.0,
                    "rank": len(table) + 1, "starts": 0, "events": []}
            res = project.run(season2027.DGPT, div, table + [mine], sched, n_sims=6000)
            i = res.pdga_numbers.index(me)
            found[div.lower()].append({
                "rating": at["rating"], "mean_pts": float(res.mean_points[i]), "mean_rank": float(res.mean_rank[i]),
                "p_cut": float(res.p_cut[i]), "p_champ": float(res.p_champ[i]), "p_cup_win": float(res.p_cup_win[i])})
    return found


def _made_to_play(patch) -> dict:
    """What a click in a EuroTour row estimates, simulated outright: one player
    in the race for a card, settled at some events and as forecast at the rest."""
    now, attendance, paths, chance = {}, project._attendance, availability.paths, eurofield.Field.chance
    ours = {e.event_id for e in season2027.load() if e.tour == "eurotour"}

    def enters(evs, roster, *rest):
        """At the shared events, which the DGPT projection plays."""
        out = attendance(evs, roster, *rest)
        listed = [r["pdga_number"] for r in roster]
        if now["pdga"] not in listed:       # only plays the EuroTour's own
            now.update(i=None, at=[])
            return out
        now["i"] = listed.index(now["pdga"])
        now["at"] = [i for i, e in enumerate(evs) if now["settled"].get(e.event_id)]
        for i, e in enumerate(evs):
            if e.event_id in now["settled"]:
                out[i, now["i"]] = now["settled"][e.event_id]
        return out

    class Fit:
        def __init__(self, absences):
            self.absences, self.gone = absences, absences.gone

        def draw(self, rng, c):
            out = self.absences.draw(rng, c)
            for i in now["at"]:
                out[i][:, now["i"]] = False
            return out

    class Feed(eurotour.Feed):
        def season(self, *a):
            super().season(*a)
            if now["i"] is None:
                return
            me = list(self.eu).index(now["i"])
            for tid in ours & set(now["settled"]):
                self.chunks[-1].away[tid][:, me] = False

    def turns_up(self, cls, host=""):
        """At the EuroTour's own, asked for in calendar order."""
        ev, p = next(now["next"]), chance(self, cls, host)
        if ev.event_id in ours and ev.event_id in now["settled"]:
            p[now["row"]] = now["settled"][ev.event_id]
        return p

    patch.setattr(project, "_attendance", enters)
    patch.setattr(availability, "paths", lambda *a, **k: Fit(paths(*a, **k)))
    patch.setattr(eurotour, "Feed", Feed)
    patch.setattr(eurofield.Field, "chance", turns_up)
    found = {}
    for div in ("mpo", "fpo"):
        table, sched = refresh.projection_base(div.upper(), [], [])
        players = json.loads((export.DOCS_DATA / f"et_{div}.json").read_text())["players"]
        countries = fields.load_countries()
        listed = [r["pdga_number"] for r in table if r.get("rating") and countries.get(r["pdga_number"]) in fields.EU_COUNTRIES]
        new = eurofield.newcomers(2026, div.upper(), {r["pdga_number"] for r in table})
        roster = listed + [r["pdga_number"] for r in new]
        ids = {e["ei"]: e["id"] for e in json.loads((export.DOCS_DATA / f"et_{div}.json").read_text())["schedule"]}
        # one racing for the EuroTour's cards, who the DGPT has never seen and its
        # three stops can't settle; and one from its table who is made to play everywhere
        def near_even(who):
            return min(who, key=lambda p: abs(p["p_any"] - 0.5))

        home = near_even(p for p in players if not p["rank26"])
        tour = near_even(p for p in players if p["rank26"])
        own = [ei for ei, tid in ids.items() if tid in ours]
        found[div] = []
        for p, settled in ((home, dict.fromkeys(own, True)), (tour, dict.fromkeys(range(9), True))):
            now.update(pdga=p["pdga"], settled={ids[ei]: v for ei, v in settled.items()},
                       next=iter([e for e in season2027.load() if e.on("eurotour") and e.plays(div.upper())]))
            now["row"] = roster.index(p["pdga"])
            res = project.run(season2027.EUROTOUR, div.upper(), table, sched, n_sims=4000)
            i = res.pdga_numbers.index(p["pdga"])
            found[div].append({"pdga": p["pdga"], "settled": settled, "p_full": float(res.p_full[i]),
                               "p_any": float(res.p_full[i] + res.p_card[i])})
    return found


def test_live(tmp_path, monkeypatch, fake_api, season_2027):
    days = {**w27.EARLY, LIVE_EVENT: -1}
    _world(tmp_path, monkeypatch, fake_api, days)
    clock = iter(f"2027-09-0{d}T{h:02d}:00:00+00:00" for d in (2, 3) for h in range(24))
    monkeypatch.setattr(liveodds, "_now", lambda: next(clock))
    for holes in (3, 9, 12):
        _score(fake_api, days, holes)
        live_api._memo.clear()
        _refresh(monkeypatch)
    race = json.loads((export.DOCS_DATA / "liveodds.json").read_text())
    assert race["mpo"]["live"] and len(race["mpo"]["x"]) == 3
    _keep("live")


def test_playoffs(tmp_path, monkeypatch, fake_api, season_2027):
    # the event with no PDGA id yet cannot be behind us
    _world(tmp_path, monkeypatch, fake_api, {**w27.LATE, 270104: 2})
    _refresh(monkeypatch)
    _keep("playoffs")


def test_model():
    """What dgpt/scoremodel.py says, over ratings and rounds either side of
    every bend in it. The season-long part is measured the way `scores` splits
    it: what one more unit of a player's season adds to an event. `steady` has
    a share big enough to meet the limit on it (OWN_NOISE), which the shipped
    one never does."""
    out = {}
    steady = replace(scoremodel.LIVE, season_share=dict.fromkeys(scoremodel.DIVISIONS, 0.6))
    for name, model in {**scoremodel.MODELS, "steady": steady}.items():
        for div in scoremodel.DIVISIONS:
            ratings = np.arange(850.0, 1071.0, 10.0)
            rows = []
            for rounds in (1, 3, 4, 5):
                spread = np.broadcast_to(model.spread(div, ratings, rounds), ratings.shape)
                felt = np.zeros_like(ratings)
                if model.season_share is not None:
                    sd = np.broadcast_to(model.season_share[div] * model.spread(div, ratings, 1.0), ratings.shape)
                    still = SimpleNamespace(normal=lambda loc, scale, shape: np.zeros(shape))
                    felt = scoremodel.scores(still, ratings.shape, 0.0, spread,
                                             scoremodel.Levels(sd, sd), rounds)
                expected = model.expected(div, ratings, 1000.0, rounds)
                rows += [{"rating": float(r), "rounds": rounds, "expected": float(e), "spread": float(s),
                          "season": float(f)} for r, e, s, f in zip(ratings, expected, spread, felt)]
            worse = tails.table("skewed", model.lean(div))[1]
            out[f"{name} {div}"] = {"meta": model.bundle(div), "rows": rows, "below": [
                [x, float(1 - np.interp(x, tails.GRID, worse))] for x in (-3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0, 4.0)]}
    Path(OUT).mkdir(parents=True, exist_ok=True)
    (Path(OUT) / "model.json").write_text(json.dumps(out))
