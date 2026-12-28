"""Correctable snapshots (notes/HARDENING.md item 8): --resnapshot replaces the
day, the publish gate skips a known-bad day, and evaluate can tell which
snapshots were taken while the checks were failing."""
from __future__ import annotations

import csv
import sys

import pytest

from dgpt import evaluate, invariants, refresh, simulate, snapshot, standings


@pytest.fixture
def res(tiny_world):
    standings.compute("MPO")
    return simulate.run("MPO", n_sims=200, chunk=200)


def _history(world) -> list[dict]:
    with open(world.tmp / "predictions" / "history_mpo.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_a_clean_gate_records_rows_marked_ok(tiny_world, res):
    msg = snapshot.record(res, "MPO", violations=[])
    assert "recorded snapshot" in msg
    rows = _history(tiny_world)
    assert rows and {r["checks"] for r in rows} == {"ok"}


def test_the_day_first_write_still_wins_without_resnapshot(tiny_world, res):
    snapshot.record(res, "MPO")
    assert snapshot.record(res, "MPO") == "MPO: snapshot already taken today"


def test_resnapshot_replaces_today_and_keeps_earlier_days(tiny_world, res):
    snapshot.record(res, "MPO")
    rows = _history(tiny_world)
    # an earlier day, and a corrupted today (the 2026-07-27 shape)
    earlier = [{**r, "snapshot_date": "2000-01-01", "p_champ": "0.123"} for r in rows]
    bad_today = [{**r, "registered": "", "p_champ": "0.999"} for r in rows]
    snapshot._write(tiny_world.tmp / "predictions" / "history_mpo.csv", earlier + bad_today)

    msg = snapshot.record(res, "MPO", replace_today=True)
    assert "REPLACED today's snapshot" in msg
    after = _history(tiny_world)
    assert [r for r in after if r["snapshot_date"] == "2000-01-01"] == earlier
    today = [r for r in after if r["snapshot_date"] != "2000-01-01"]
    assert len(today) == len(rows)
    assert "0.999" not in {r["p_champ"] for r in today}


def test_resnapshot_with_no_block_today_just_records(tiny_world, res):
    assert "recorded snapshot" in snapshot.record(res, "MPO", replace_today=True)


def test_violations_skip_the_snapshot_loudly(tiny_world, res, capsys):
    snapshot.record(res, "MPO")
    before = _history(tiny_world)
    msg = snapshot.record(res, "MPO", violations=["900003 MPO bounds cur X"], replace_today=True)
    assert "SNAPSHOT SKIPPED" in msg
    assert "::warning::" in capsys.readouterr().out
    assert _history(tiny_world) == before   # not replaced with a known-bad day


def test_unrunnable_checks_record_but_mark_unchecked(tiny_world, res):
    snapshot.record(res, "MPO", violations=None)
    assert {r["checks"] for r in _history(tiny_world)} == {"unchecked"}


def test_schema_growth_keeps_old_rows_with_a_blank_checks_column(tiny_world, res):
    path = tiny_world.tmp / "predictions" / "history_mpo.csv"
    path.parent.mkdir(exist_ok=True)
    old_fields = [f for f in snapshot.FIELDS if f != "checks"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=old_fields)
        w.writeheader()
        w.writerow({k: "" for k in old_fields} | {"snapshot_date": "2000-01-01", "pdga_number": "1"})
    snapshot.record(res, "MPO")
    rows = _history(tiny_world)
    assert rows[0]["snapshot_date"] == "2000-01-01" and rows[0]["checks"] == ""
    assert rows[-1]["checks"] == "ok"


def test_the_gate_is_per_division():
    live = ["900003 MPO bounds cur X"]
    banked = ["banked 900001 FPO points 5"]
    assert refresh.snapshot_gate("MPO", live, banked) == live
    assert refresh.snapshot_gate("FPO", live, banked) == banked
    assert refresh.snapshot_gate("FPO", None, []) is None        # unchecked
    assert refresh.snapshot_gate("FPO", None, banked) == banked  # still skipped


def test_ingest_checks_report_none_when_they_crash(monkeypatch):
    def boom(ctx=None):
        raise RuntimeError("no network")

    monkeypatch.setattr(invariants, "live_violations", boom)
    assert refresh.ingest_checks() is None


def test_refresh_cli_accepts_resnapshot(monkeypatch):
    """The flag reaches snapshot.record (the parser is the cheap thing to pin
    here; the full refresh needs the PDGA API)."""
    seen = {}

    def fake_build():
        raise SystemExit(0)

    monkeypatch.setattr(refresh.schedule, "build", fake_build)
    monkeypatch.setattr(sys, "argv", ["refresh", "--resnapshot"])
    real_parse = refresh.argparse.ArgumentParser.parse_args

    def spy(self, *a, **k):
        ns = real_parse(self, *a, **k)
        seen["resnapshot"] = ns.resnapshot
        return ns

    monkeypatch.setattr(refresh.argparse.ArgumentParser, "parse_args", spy)
    with pytest.raises(SystemExit):
        refresh.main()
    assert seen == {"resnapshot": True}


# ------------------------------------------------------------------ evaluate

def _write_hist(tmp_path, rows):
    pred = tmp_path / "predictions"
    pred.mkdir(exist_ok=True)
    with open(pred / "history_mpo.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=snapshot.FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: "" for k in snapshot.FIELDS} | r)


def test_evaluate_flags_unchecked_and_listed_days(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate.config, "REPO_ROOT", tmp_path)
    base = {"pdga_number": "1", "events_completed": "3", "p_champ": "0.5", "p_cut": "0.5",
            "p_gmc": "0.5", "p_mvp": "0.5", "p_cup_win": "0.1"}
    _write_hist(tmp_path, [
        base | {"snapshot_date": "2026-07-20", "checks": ""},
        base | {"snapshot_date": "2026-07-24", "checks": ""},
        base | {"snapshot_date": "2026-08-01", "checks": "unchecked"},
        base | {"snapshot_date": "2026-08-02", "checks": "ok"},
    ])
    (tmp_path / "predictions" / "flagged_snapshots.csv").write_text(
        "snapshot_date,division,reason\n2026-07-24,ALL,doubles roster\n2026-07-21,FPO,fpo only\n",
        encoding="utf-8")
    hist = evaluate.load_history("MPO")
    flagged = evaluate.flagged_dates(hist, "MPO")
    assert flagged == {"2026-07-24": "doubles roster",
                       "2026-08-01": "publish-gate checks could not run"}

    actuals = tmp_path / "actuals.csv"
    actuals.write_text("pdga_number,auto_bid,made_cup,made_gmc,made_mvp,won_cup\n1,1,1,1,0,0\n",
                       encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["evaluate", "--division", "MPO", "--actuals", str(actuals)])
    evaluate.main()   # marks, does not exclude
    monkeypatch.setattr(sys, "argv", ["evaluate", "--division", "MPO", "--actuals", str(actuals),
                                      "--exclude-flagged"])
    evaluate.main()


def test_evaluate_output_marks_or_excludes(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(evaluate.config, "REPO_ROOT", tmp_path)
    base = {"pdga_number": "1", "events_completed": "3", "p_champ": "0.5", "p_cut": "0.5",
            "p_gmc": "0.5", "p_mvp": "0.5", "p_cup_win": "0.1"}
    _write_hist(tmp_path, [base | {"snapshot_date": "2026-08-01", "checks": "unchecked"},
                           base | {"snapshot_date": "2026-08-02", "checks": "ok"}])
    actuals = tmp_path / "a.csv"
    actuals.write_text("pdga_number,auto_bid,made_cup,made_gmc,made_mvp,won_cup\n1,1,1,1,0,0\n",
                       encoding="utf-8")
    argv = ["evaluate", "--division", "MPO", "--actuals", str(actuals)]
    monkeypatch.setattr(sys, "argv", argv)
    evaluate.main()
    marked = capsys.readouterr().out
    assert any(ln.startswith("2026-08-01") and ln.rstrip().endswith("!") for ln in marked.splitlines())
    monkeypatch.setattr(sys, "argv", argv + ["--exclude-flagged"])
    evaluate.main()
    excluded = capsys.readouterr().out
    assert not any(ln.startswith("2026-08-01") for ln in excluded.splitlines())
    assert any(ln.startswith("2026-08-02") for ln in excluded.splitlines())


def test_the_committed_flag_list_parses():
    from dgpt import config
    path = config.REPO_ROOT / "predictions" / "flagged_snapshots.csv"
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert {r["snapshot_date"] for r in rows} >= {"2026-07-24", "2026-07-25", "2026-07-26"}
    assert all(r["division"] in ("MPO", "FPO", "ALL") and r["reason"] for r in rows)
