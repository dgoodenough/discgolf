"""A 2027-shaped test world (notes/SEASON_ROLLOVER.md §4.2 step 2, audit #97).

The tiny world (conftest.tiny_world) is the 2026 season by construction —
GMC and the MVP Open are its playoffs, built from 2026's ids — so a suite
built on it stays green while 2027 is wrong. This world is the other shape:

- built by schedule.build_from_calendar from a small DGPT calendar, the way
  the 2027 live schedule is, with pinned PDGA ids and one placeholder;
- a Green Mountain Championship that is elite_plus, NOT a playoff;
- two playoffs that are not GMC / the MVP Open (Ivy Hill, Kansas City), with
  ids that mean nothing to the 2026 code;
- an MPO-only major (the USDGC) with an invited field, an FPO-only major
  (the USWDGC) whose winner is invited to Throw Pink;
- a doubles event with a non-2026 id;
- a frozen 2026 final table (dgpt.priorseason) as the preseason roster.

`build(...)` places the calendar relative to today, so a scenario says which
events are behind it; every banked event gets a results sheet.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from dgpt import (config, export, fields, invariants, live_api, liveodds, movers, points,
                  priorseason, oddslog, project, racecal, ratings, schedule, scorecard, sideodds, snapshot,
                  swings)
from tests.conftest import event_payload, finished_sheet, round_payload

HEIMBURG = (45971, "Calvin Heimburg", 1052)       # a past USDGC champion: exempt
HANDLEY = (133547, "Holyn Handley", 995)          # a past Throw Pink champion: exempt
MPO_PLAYERS = [HEIMBURG] + [(6000 + i, f"Mpo {i:02d}", 1046 - 2 * i) for i in range(2, 31)]
FPO_PLAYERS = [HANDLEY] + [(8000 + i, f"Fpo {i:02d}", 990 - 3 * i) for i in range(2, 13)]

# (event_id, name, short, cls, tour, mpo, fpo, pdga_id, day offset key)
CALENDAR = [
    (270101, "Cherry Blossom Open", "Cherry Blossom Open", "jomez", "dgpt", True, True, 910001),
    (270102, "Supreme Flight Open", "Supreme Flight Open", "elite", "dgpt", True, True, 910002),
    (270103, "PDGA Champions Cup", "Champions Cup", "major", "dgpt", True, True, 910003),
    (270104, "European Disc Golf Festival", "European Disc Golf Festival", "elite", "both", True, True, None),
    (270105, "DGPT Doubles Championship at the Preserve", "Doubles Championship", "doubles", "dgpt", True, True, 910005),
    (270106, "U.S. Women's Disc Golf Championship", "USWDGC", "major", "dgpt", False, True, 910006),
    (270107, "Green Mountain Championship", "Green Mountain Championship", "elite_plus", "dgpt", True, True, 910007),
    (270108, "United States Disc Golf Championship", "USDGC", "major", "dgpt", True, False, 910008),
    (270109, "DGPT Playoffs at Ivy Hill", "Ivy Hill", "playoff", "dgpt", True, True, 910009),
    (270110, "Kansas City Wide Open", "Kansas City Wide Open", "playoff", "dgpt", True, True, 910010),
    (270111, "Powerball Cup", "Powerball Cup", "championship", "dgpt", True, True, 910011),
    (270112, "RPM Open", "RPM Open", "et_a", "eurotour", True, True, None),
]
PRESEASON = {270101: 20, 270102: 30, 270103: 40, 270104: 50, 270105: 60, 270106: 70,
             270107: 80, 270108: 90, 270109: 100, 270110: 107, 270111: 120, 270112: 45}
# three events banked; the placeholder (EDGF) is ahead
EARLY = {270101: -40, 270102: -30, 270103: -20, 270104: 5, 270105: 10, 270106: 15,
         270107: 20, 270108: 30, 270109: 40, 270110: 47, 270111: 60, 270112: 2}
# everything through Ivy Hill banked: KC and the Cup to come
LATE = {270101: -150, 270102: -140, 270103: -130, 270104: -120, 270105: -110, 270106: -100,
        270107: -90, 270108: -80, 270109: -10, 270110: 4, 270111: 20, 270112: -125}


@dataclass
class World2027:
    tmp: Path
    days: dict[int, int]
    tids: dict[str, int] = field(default_factory=dict)   # short name -> tournament id


class _NoClient:
    """Stands in for PDGAClient without credentials: the calendar build then
    runs on its pinned ids alone (and says so)."""

    def events(self, **kw):
        raise RuntimeError("no PDGA credentials in a test")


def _day(offset: int) -> str:
    return (dt.date.today() + dt.timedelta(days=offset)).isoformat()


def setup(tmp_path, monkeypatch, fake_api, days: dict[int, int], *,
          results: dict[int, dict[str, list]] | None = None) -> World2027:
    """Point the pipeline at a 2027 world in tmp_path and build its schedule.

    `results` = {event_id: {"MPO": [players in finishing order], "FPO": [...]}}
    for the banked events; by default each banked event is won in rating order.
    """
    data_dir = tmp_path / "data"
    cache_dir = data_dir / "cache"
    docs_data = tmp_path / "docs" / "data"
    for d in (data_dir, cache_dir, docs_data, data_dir / "seasons"):
        d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config, "DATA_DIR", data_dir)
    monkeypatch.setattr(config, "CACHE_DIR", cache_dir)
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(config, "SIDE_EVENTS", ())
    monkeypatch.setattr(schedule, "SCHEDULE_CSV", data_dir / "schedule_live_2027.csv")
    monkeypatch.setattr(sideodds, "SIDE_CSV", data_dir / "side_events_2027.csv")
    monkeypatch.setattr(ratings, "RATINGS_FILE", data_dir / "current_ratings.json")
    monkeypatch.setattr(ratings, "FETCH_STAMP", cache_dir / "ratings_fetch_stamp")
    monkeypatch.setattr(live_api, "LIVE_CACHE", cache_dir / "live")
    monkeypatch.setattr(live_api, "RESULTS_CACHE", cache_dir / "results")
    monkeypatch.setattr(live_api, "FLIGHT_DIR", cache_dir / "flight")
    monkeypatch.setattr(invariants, "MARKER", cache_dir / "invariant_violations.txt")
    monkeypatch.setattr(fields, "OVERRIDES_CSV", data_dir / "overrides" / "fields.csv")
    monkeypatch.setattr(export, "DOCS_DATA", docs_data)
    monkeypatch.setattr(project, "DOCS_DATA", docs_data)
    monkeypatch.setattr(snapshot, "SNAP_DIR", tmp_path / "predictions")
    monkeypatch.setattr(movers, "APP_DATA", docs_data)
    monkeypatch.setattr(movers, "OUT", docs_data / "movers.json")
    monkeypatch.setattr(liveodds, "HISTORY", data_dir / "live_odds.csv")
    monkeypatch.setattr(liveodds, "OUT", docs_data / "liveodds.json")
    monkeypatch.setattr(swings, "LEDGER", data_dir / "hole_swings.csv")
    monkeypatch.setattr(swings, "OUT", docs_data / "swings.json")
    monkeypatch.setattr(racecal, "LEDGER", data_dir / "win_calibration.csv")
    monkeypatch.setattr(oddslog, "LOG_DIR", data_dir / "live_odds_log")
    monkeypatch.setattr(scorecard, "APP_DATA", docs_data)
    monkeypatch.setattr(scorecard, "OUT", docs_data / "scorecard.json")
    monkeypatch.setattr(scorecard, "OUTCOMES", tmp_path / "predictions" / "outcomes.json")
    monkeypatch.setattr(scorecard, "HISTORY_DIR", tmp_path / "predictions")
    monkeypatch.setattr(schedule, "PDGAClient", _NoClient)
    priorseason.load.cache_clear()

    # the pieces copied from the real data dir: the 2025 base curves
    (data_dir / "pointslogic").mkdir()
    real = Path(__file__).resolve().parent.parent / "data" / "pointslogic" / "base_curves_2025.csv"
    (data_dir / "pointslogic" / "base_curves_2025.csv").write_bytes(real.read_bytes())
    config.use_season(2027)   # re-point BASE_CURVES_CSV at the copy
    monkeypatch.setattr(config, "SIDE_EVENTS", ())
    monkeypatch.setattr(schedule, "SCHEDULE_CSV", data_dir / "schedule_live_2027.csv")
    monkeypatch.setattr(sideodds, "SIDE_CSV", data_dir / "side_events_2027.csv")
    points.base_curves.cache_clear()

    # --- the calendar ---
    with open(data_dir / "schedule_2027.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["event_id", "name", "short_name", "location", "cls", "tour", "et_cat",
                    "start_date", "end_date", "mpo", "fpo", "pdga_id"])
        for eid, name, short, cls, tour, mpo, fpo, pdga in CALENDAR:
            span = 3 if cls in ("major", "elite_plus", "playoff", "championship") else 2
            w.writerow([eid, name, short, "Somewhere", cls, tour, "3" if cls == "et_a" else "",
                        _day(days[eid]), _day(days[eid] + span), mpo, fpo, pdga or ""])

    # --- ratings: fresh stamp, so no fetch is attempted ---
    ratings.RATINGS_FILE.write_text(json.dumps({
        "MPO": {str(p): r for p, _, r in MPO_PLAYERS},
        "FPO": {str(p): r for p, _, r in FPO_PLAYERS},
    }), encoding="utf-8")
    ratings.FETCH_STAMP.write_text(str(time.time()), encoding="utf-8")

    # --- the 2026 season behind it: a schedule and a frozen final table ---
    with open(data_dir / "schedule_2026.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=schedule.FIELDS)
        w.writeheader()
        for tid, cls in ((880001, "elite"), (880002, "major"), (880003, "elite")):
            w.writerow({"tournament_id": tid, "name": f"2026 event {tid}", "cls": cls,
                        "start_date": "2026-05-01", "end_date": "2026-05-03",
                        "mpo": True, "fpo": True, "fpo_points": True, "completed": True})
    for div, players in (("MPO", MPO_PLAYERS), ("FPO", FPO_PLAYERS)):
        rows = []
        for rank, (p, name, r) in enumerate(players, 1):
            evs = [[880001, 150.0 - rank, rank, "2026 event 880001"]]
            if rank % 2:   # half the table played the 2026 major too
                evs.append([880002, 300.0 - 2 * rank, rank, "2026 event 880002"])
            rows.append({"pdga_number": p, "name": name, "rating": r, "rank": rank,
                         "points": sum(e[1] for e in evs), "starts": len(evs), "events": evs})
        priorseason.freeze(2026, div, rows, "test world")

    # --- results for every banked event ---
    results = results or {}
    for eid, name, short, cls, tour, mpo, fpo, pdga in CALENDAR:
        if pdga is None or days[eid] >= 0 or cls == "championship":
            continue
        span = 3 if cls in ("major", "elite_plus", "playoff") else 2
        if days[eid] + span >= 0:
            continue
        divs = [d for d, on in (("MPO", mpo), ("FPO", fpo)) if on]
        fake_api.event(pdga, event_payload(name, 3, [(d, 3) for d in divs],
                                           end_date=_day(days[eid] + span)))
        for d in divs:
            order = (results.get(eid) or {}).get(d) or (MPO_PLAYERS if d == "MPO" else FPO_PLAYERS)
            sheet = finished_sheet(order, list(range(1, len(order) + 1)))
            for rnd in (1, 2, 3):
                fake_api.round(pdga, d, rnd, round_payload(sheet))

    rows = schedule.build()
    points.refresh_classes()
    return World2027(tmp=tmp_path, days=days,
                     tids={r["short_name"]: r["tournament_id"] for r in rows})
