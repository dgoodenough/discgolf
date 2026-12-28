"""Additive offseason captures: the dated ratings archive and the per-round
withdrawal summary (notes/MODEL_IDEAS.md items 1 and 2)."""
from __future__ import annotations

import csv
import json

from dgpt import archive, live_api, ratings, refresh, roundquality
from tests.conftest import finished_sheet, round_payload, row


def _read(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------- ratings archive

def _set_ratings(monkeypatch, data):
    monkeypatch.setattr(ratings, "_memo", data)


def test_archive_seeds_above_the_floor_then_appends_only_changes(monkeypatch):
    _set_ratings(monkeypatch, {"MPO": {"1": 1000, "2": 900}, "FPO": {"3": 900, "4": 800}})
    assert "2 rating changes" in ratings.archive("2026-12-01")
    rows = _read(ratings.ARCHIVE_FILE)
    assert [(r["division"], r["pdga_number"], r["rating"]) for r in rows] == [
        ("MPO", "1", "1000"), ("FPO", "3", "900")]

    # nothing moved: nothing appended
    assert ratings.archive("2026-12-02") == "ratings archive: no changes"

    # player 1 drops BELOW the floor: still recorded (no truncated declines);
    # player 2 is still under it and never archived
    _set_ratings(monkeypatch, {"MPO": {"1": 925, "2": 901}, "FPO": {"3": 900, "4": 800}})
    ratings.archive("2027-01-10")
    rows = _read(ratings.ARCHIVE_FILE)
    assert rows[-1] == {"date": "2027-01-10", "division": "MPO", "pdga_number": "1", "rating": "925"}
    assert len(rows) == 3


def test_archive_is_append_only(monkeypatch):
    _set_ratings(monkeypatch, {"MPO": {"1": 1000}, "FPO": {}})
    ratings.archive("2026-12-01")
    first = ratings.ARCHIVE_FILE.read_text(encoding="utf-8")
    _set_ratings(monkeypatch, {"MPO": {"1": 1004}, "FPO": {}})
    ratings.archive("2027-01-10")
    assert ratings.ARCHIVE_FILE.read_text(encoding="utf-8").startswith(first)


def test_archive_floor_keeps_the_seed_small():
    """The committed snapshot seeds to well under its full ~19k players."""
    from dgpt import config
    data = json.loads((config.DATA_DIR / "current_ratings.json").read_text(encoding="utf-8"))
    total = sum(len(v) for v in data.values())
    seeded = sum(1 for div, m in data.items() for r in m.values()
                 if r >= ratings.ARCHIVE_FLOOR[div])
    assert seeded < 0.7 * total


# ------------------------------------------------------------- round quality

def test_summarize_round_counts_withdrawals_wherever_marked():
    scores = [
        row(1, "A", 1020, has_score=True, played=18, grand_total=200),
        row(2, "B", 990, has_score=True, played=18, grand_total="999"),        # WD in GrandTotal
        row(3, "C", 960, has_score=True, played=18, round_to_par=999),          # WD in round to-par
        row(4, "D", 1000, has_score=False, played=0),                            # no score
    ]
    q = roundquality.summarize_round(scores)
    assert (q["n_rows"], q["n_scored"], q["n_wd"], q["n_no_score"]) == (4, 1, 2, 1)
    assert q["wd_rate"] == round(2 / 3, 4)
    assert q["wd_ratings"] == "960;990"
    assert q["mean_rating_scored"] == 1020.0


def test_record_summarizes_banked_events_once(tiny_world, fake_api):
    msg = roundquality.record("2026-12-09")
    assert "event-divisions summarized" in msg
    rows = _read(roundquality.OUT)
    by_event = {(r["tournament_id"], r["round"]) for r in rows if r["division"] == "MPO"}
    assert {("900001", "1"), ("900001", "2"), ("900001", "3"), ("900002", "3")} <= by_event
    r2 = next(r for r in rows if r["tournament_id"] == "900001" and r["round"] == "2")
    assert r2["n_no_score"] == "1"   # the DNF who posted no round-2 score
    assert r2["cls"] == "elite"
    # FPO plays no sheet in the tiny world: a zero-row marker, not a refetch
    assert any(r["division"] == "FPO" and r["n_rows"] == "0" for r in rows)

    calls = len(fake_api.calls)
    assert roundquality.record("2026-12-10") == "round quality: nothing new"
    assert len(fake_api.calls) == calls


def test_an_unreadable_event_is_skipped_whole_and_retried(tiny_world, fake_api, monkeypatch):
    real = live_api.fetch_round

    def flaky(tid, division, rnd, **kw):
        if tid == 900002 and rnd == 2:
            raise RuntimeError("timeout")
        return real(tid, division, rnd, **kw)

    monkeypatch.setattr(live_api, "fetch_round", flaky)
    roundquality.record("2026-12-09")
    assert not any(r["tournament_id"] == "900002" and r["division"] == "MPO"
                   for r in _read(roundquality.OUT))
    monkeypatch.setattr(live_api, "fetch_round", real)
    roundquality.record("2026-12-10")
    assert {r["round"] for r in _read(roundquality.OUT)
            if r["tournament_id"] == "900002" and r["division"] == "MPO"} == {"1", "2", "3"}


def test_backfill_is_bounded_per_run(tiny_world, monkeypatch):
    monkeypatch.setattr(roundquality, "MAX_EVENTS_PER_RUN", 1)
    assert "left to backfill" in roundquality.record("2026-12-09")


def test_capture_never_fails_the_refresh(monkeypatch, capsys):
    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(ratings, "archive", boom)
    monkeypatch.setattr(roundquality, "record", boom)
    monkeypatch.setattr(archive, "record", boom)
    refresh.capture()
    out = capsys.readouterr().out
    for label in ("ratings archive", "round quality", "round archive"):
        assert f"{label} skipped (OSError: disk full)" in out


def test_finals_non_qualifiers_read_as_no_score():
    finals = finished_sheet([(1, "A", 1000), (2, "B", 990)], [1, 2])
    finals.append(row(3, "C", 980, has_score=False))
    q = roundquality.summarize_round(round_payload(finals)["scores"])
    assert (q["n_scored"], q["n_no_score"], q["n_wd"]) == (2, 1, 0)
