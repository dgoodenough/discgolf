"""Golden: the 2026 season spec changes nothing.

The season rollover (notes/SEASON_ROLLOVER.md §4.2) moved every 2026 rule out
of code and into data/seasons/2026.json, and moved roles (the first playoff,
the Cup, the doubles event) from hardcoded tournament ids to the schedule.
These goldens were captured from the tiny world on the code as it stood
BEFORE that move (commit 78a6e27a), and the refactored pipeline must
reproduce them exactly: same simulated numbers, same bundle, byte for byte
once the run's wall-clock stamp and calendar dates are normalised.

Regenerate only on purpose (a deliberate 2026 behaviour change):
    DGPT_WRITE_GOLDEN=1 python -m pytest tests/test_golden_2026.py
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

from dgpt import export, simulate, standings

GOLDEN = Path(__file__).parent / "fixtures" / "golden"
_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})(T[0-9:+.Z-]+)?\b")


RELATIVE_KEYS = {"start", "end", "start_date", "end_date"}


def normalise(obj, key=None, *, relative=True):
    """The tiny world's calendar (schedule and event start / end dates, all
    placed relative to today) becomes day offsets from today, so the goldens
    hold on any day; every other date (the 2026 registration phases, the
    2027 calendar) stays absolute, time of day dropped. The generated stamp
    goes."""
    if isinstance(obj, dict):
        return {k: normalise(v, k, relative=relative) for k, v in obj.items() if k != "generated"}
    if isinstance(obj, list):
        return [normalise(v, key, relative=relative) for v in obj]
    if isinstance(obj, str):
        m = _DATE.fullmatch(obj)
        if m:
            if relative and key in RELATIVE_KEYS:
                return f"D{(dt.date.fromisoformat(m.group(1)) - dt.date.today()).days:+d}"
            return m.group(1)
    return obj


def _legacy_only(bundle: dict) -> dict:
    """The bundle minus the season-generic fields the rollover ADDED
    (export.NEW_META_FIELDS / NEW_PLAYER_FIELDS, and the schedule's
    calendar-only keys). Every field that existed before must be unchanged."""
    from dgpt import export
    if "players" not in bundle or "meta" not in bundle or "tour" in bundle["meta"]:
        return bundle
    out = dict(bundle)
    out["meta"] = {k: v for k, v in bundle["meta"].items() if k not in export.NEW_META_FIELDS}
    out["players"] = [{k: v for k, v in p.items() if k not in export.NEW_PLAYER_FIELDS}
                      for p in bundle["players"]]
    return out


def _check(name: str, got, *, relative: bool = True) -> None:
    path = GOLDEN / name
    got = normalise(_legacy_only(got), relative=relative)
    if os.environ.get("DGPT_WRITE_GOLDEN"):
        path.write_text(json.dumps(got, indent=0, sort_keys=True), encoding="utf-8")
    want = json.loads(path.read_text(encoding="utf-8"))
    if got != want and os.environ.get("DGPT_GOLDEN_DUMP"):
        Path(os.environ["DGPT_GOLDEN_DUMP"]).write_text(json.dumps(got), encoding="utf-8")
    assert got == want


def test_tiny_world_bundle_is_unchanged(tiny_world):
    standings.write_csv("MPO", standings.compute("MPO"))
    res = simulate.run("MPO", n_sims=400, chunk=200)
    export.export(res)
    bundle = json.loads((export.DOCS_DATA / "mpo.json").read_text(encoding="utf-8"))
    _check("tiny_2026_mpo.json", bundle)


def test_tiny_world_signups_and_banked_playoff_unchanged(tiny_world, fake_pages):
    """The playoff paths: published signup lists for both playoffs."""
    everyone = [p for p, _, _ in tiny_world.players]
    fake_pages.signups(96418, everyone[:24])
    fake_pages.signups(96419, everyone[:10])
    res = simulate.run("MPO", n_sims=400, chunk=200)
    export.export(res)
    bundle = json.loads((export.DOCS_DATA / "mpo.json").read_text(encoding="utf-8"))
    _check("tiny_2026_mpo_signups.json", bundle)


def test_tiny_world_both_playoffs_banked_unchanged(tiny_world, fake_api):
    """GMC and the MVP Open played and banked: the Cup's performance spots
    come from the banked MVP result."""
    import csv

    from dgpt import points, schedule
    from tests.conftest import event_payload, round_payload, row

    rows = schedule.load()
    for r in rows:
        if r["tournament_id"] in (96418, 96419):
            r["completed"] = True
    with open(schedule.SCHEDULE_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=schedule.FIELDS)
        w.writeheader()
        w.writerows(rows)
    points.refresh_classes()
    players = tiny_world.players
    deep = players[25:28]
    for tid, field_ in ((96418, players[:24] + deep), (96419, players[:12] + deep)):
        sheet = [row(p, n, r, played=18, has_score=True,
                     running_place=(140 + i if (p, n, r) in deep else i), grand_total=200)
                 for i, (p, n, r) in enumerate(field_, 1)]
        fake_api.event(tid, event_payload("PO", 3, [("MPO", 3)], end_date="2000-01-01"))
        for rnd in (1, 2, 3):
            fake_api.round(tid, "MPO", rnd, round_payload(sheet))
    standings.write_csv("MPO", standings.compute("MPO"))
    res = simulate.run("MPO", n_sims=400, chunk=200)
    export.export(res)
    bundle = json.loads((export.DOCS_DATA / "mpo.json").read_text(encoding="utf-8"))
    _check("tiny_2026_mpo_playoffs_banked.json", bundle)


def test_the_2027_projection_is_unchanged(monkeypatch, tmp_path):
    """The experimental 2027 / EuroTour projection (project.py), whose
    postseason now runs through the shared playoff engine."""
    from dgpt import fields, project, season2027
    from tests.test_project_2027 import _table, seen_in_europe

    countries: dict[int, str] = {}
    table = _table("MPO", 40, countries, euro=16)
    monkeypatch.setattr(fields, "load_countries", lambda: countries)
    monkeypatch.setattr(project, "DOCS_DATA", tmp_path / "data")
    seen_in_europe(monkeypatch, [(i, f"Home {i:02d}", ("FI", "EE", "LV")[i % 3], 1010 - 3 * i, "national", "FI")
                                 for i in range(1, 13)])
    sched = [
        {"tournament_id": 900001, "name": "A", "cls": "elite", "start_date": "2026-03-01",
         "end_date": "2026-03-03", "mpo": True, "fpo": True, "fpo_points": True, "completed": True},
        {"tournament_id": 900002, "name": "B", "cls": "elite", "start_date": "2026-04-01",
         "end_date": "2026-04-03", "mpo": True, "fpo": True, "fpo_points": True, "completed": True},
    ]
    for spec in (season2027.DGPT, season2027.EUROTOUR):
        res = project.run(spec, "MPO", table, sched, n_sims=400, chunk=100)
        project.export(res)
        out = json.loads((tmp_path / "data" / f"{spec.key}_mpo.json").read_text(encoding="utf-8"))
        _check(f"projection_{spec.key}_mpo.json", out, relative=False)
