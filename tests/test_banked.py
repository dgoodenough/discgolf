"""The banked-points structural cross-check (notes/HARDENING.md item 7).

Against the tiny world: clean when the engine is right, and loud — per event,
with stable keys — when the engine drifts in each of the ways it could.
"""
from __future__ import annotations

import pytest

from dgpt import banked, invariants, points, refresh, standings, validate


def test_a_correct_engine_recomputes_exactly(tiny_world):
    assert banked.check_division("MPO", standings.compute("MPO")) == []


def test_tie_averaging_drift_is_caught_per_event(tiny_world, monkeypatch):
    """If the engine stopped averaging ties, the T2 pair at event 900001
    would bank 125 and 125 instead of 120 and 120."""
    real = points.assign_points

    def no_ties(places, division, cls):
        curve = points.event_curve(division, cls)
        return [curve[p] for p in places] if cls != "jomez" else real(places, division, cls)

    monkeypatch.setattr(points, "assign_points", no_ties)
    keys = banked.check_division("MPO", standings.compute("MPO"))
    assert "banked 900001 MPO points 5002" in keys
    assert "banked 900001 MPO points 5003" in keys
    assert not any(k.startswith("banked 900002") for k in keys)  # no ties there


def test_a_dropped_finisher_is_reported_missing(tiny_world, monkeypatch):
    real = standings.event_points

    def drop_one(row, division):
        out = real(row, division)
        if row["tournament_id"] == 900002:
            out.pop(5025, None)
        return out

    monkeypatch.setattr(standings, "event_points", drop_one)
    keys = banked.check_division("MPO", standings.compute("MPO"))
    assert keys == ["banked 900002 MPO missing 5025"]


def test_counting_cap_drift_shows_up_as_a_delta(tiny_world, monkeypatch):
    """Award right, aggregation wrong: a season_total that counted only the
    best DGPT event would bank the right points and move the table wrongly."""
    def best_one(events, division):
        return round(max((p for _, p in events), default=0.0), 2)

    monkeypatch.setattr(points, "season_total", best_one)
    keys = banked.check_division("MPO", standings.compute("MPO"))
    assert any(k.startswith("banked 9000") and " delta " in k for k in keys)
    assert any(k.startswith("banked total MPO") for k in keys)


def test_counted_total_applies_per_class_caps():
    many = [("elite", 10.0)] * 12 + [("major", 5.0)] * 3 + [("jomez", 1.0)] * 4
    many += [("championship", 999.0)]
    assert banked.counted_total(many) == pytest.approx(10 * 10 + 2 * 5 + 4)


def test_recompute_matches_the_engine_on_doubles_and_jomez():
    places = [1, 2, 2, 4, 5, 5, 5, 8]
    for cls in ("elite", "elite_plus", "major", "playoff", "doubles", "jomez"):
        assert banked._award(places, "MPO", cls) == points.assign_points(places, "MPO", cls), cls
    assert banked._award([150], "FPO", "elite") == points.assign_points([150], "FPO", "elite")


def test_refresh_folds_a_crashed_check_into_the_marker(monkeypatch):
    def boom(division, table):
        raise RuntimeError("bad cache file")

    monkeypatch.setattr(banked, "check_division", boom)
    keys = refresh.banked_check("FPO", [])
    assert keys == ["banked check-error FPO"]
    assert invariants.for_division(keys, "FPO") == keys
    assert invariants.for_division(keys, "MPO") == []


def test_banked_keys_reach_the_workflow_marker(tiny_world, monkeypatch):
    monkeypatch.setattr(invariants, "live_violations", lambda ctx=None: [])
    invariants.run_checks(extra=["banked 900001 MPO points 5002"])
    assert invariants.MARKER.read_text(encoding="utf-8") == "banked 900001 MPO points 5002\n"


def test_validate_fails_on_a_banked_disagreement_without_statmando(monkeypatch, capsys):
    monkeypatch.setattr(banked, "run_checks", lambda: ["banked 1 MPO points 2"])
    monkeypatch.setattr(validate, "check", lambda division: ([], [], True))  # StatMando unavailable
    with pytest.raises(SystemExit) as exc:
        validate.main()
    assert exc.value.code == 1
    assert "banked-points" in capsys.readouterr().out
