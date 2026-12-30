"""Append-only prediction snapshots for end-of-season backtesting.

Each refresh records the model's current probabilities per player so the
forecast can be scored later (Brier, log-loss, calibration) against the
actual outcomes, which are derivable from the final standings.

Cadence: at most one snapshot per calendar day, and only when the predictions
differ from the last snapshot — the sim is deterministic given its inputs, so
midweek days with no new results add nothing.

Correctable (notes/HARDENING.md item 8). The day's first write still wins on an
ordinary run, but:

- `python -m dgpt.refresh --resnapshot` replaces today's block instead of
  skipping, so correcting a bad day is a dispatch, not a hand-edit of this
  file's output;
- refresh passes the day's publish-gate violations (invariants' ingest checks
  plus dgpt.banked) and a division with any skips the snapshot and says so
  loudly: a missing day is far cheaper than a wrong one;
- each row carries `checks`: "ok" (the gate ran clean), "unchecked" (the
  checks themselves could not run) or blank (recorded before the gate
  existed). `dgpt.evaluate` reads it, plus the hand-kept FLAGGED_CSV list of
  known-bad days, to mark or exclude suspect snapshots.

Last-write-wins per day is deliberately NOT done here; that is the owner's call.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib

from . import config, schedule

SNAP_DIR = config.REPO_ROOT / "predictions"


def history_path(division: str, season: int | None = None, base=None):
    """One history file per season (audit #56): a 2027 snapshot must never
    land in 2026's file, or every window and grade spanning January would mix
    two seasons. 2026's file keeps the name it had all season
    (`history_<div>.csv`, season spec `history_csv`) and is never rewritten;
    later seasons are `history_<div>_<season>.csv`."""
    from . import season as _season
    year = season or config.SEASON
    pattern = _season.load(year).raw.get("history_csv") or "history_{div}_{season}.csv"
    return (base or SNAP_DIR) / pattern.format(div=division.lower(), season=year)
FIELDS = [
    "snapshot_date", "taken_at", "events_completed", "division",
    "pdga_number", "name", "rating", "cur_rank", "cur_points",
    "p_champ", "p_cut", "p_gmc", "p_mvp", "p_mvp_qual", "p_first", "p_cup_win",
    "mean_pts", "mean_rank", "registered", "signed", "checks",
]
# Hand-kept list of snapshot days known to be wrong that the gate could not
# catch (it postdates them, or the bug was not one a check could see):
# snapshot_date, division, reason. dgpt.evaluate marks / excludes them.
FLAGGED_CSV = "flagged_snapshots.csv"
POOL_MIN = 0.0005             # a pool player (dgpt/pool.py) is recorded from this chance of the Cup up
CHECKS_OK, CHECKS_UNCHECKED = "ok", "unchecked"
# columns whose change makes a snapshot "new" (exclude timestamps/names)
_PRED_KEYS = ["pdga_number", "cur_points", "p_champ", "p_cut", "p_gmc",
              "p_mvp", "p_mvp_qual", "p_first", "mean_pts", "mean_rank"]


def _rows(res, division: str, n_completed: int, date: str, taken: str,
          checks: str = CHECKS_OK) -> list[dict]:
    rows = []
    # remaining events each player is registered for,
    # so later snapshots can explain odds moves via registration changes
    reg_tids = [ev["tid"] for ev in res.events_meta]
    for i in range(len(res.names)):
        # hundreds of the pool's players are at nothing all season: a row a day
        # each would say so, and drown the scorecard in easy zeros
        if getattr(res, "in_pool", lambda _: False)(i) and res.p_champ[i] < POOL_MIN:
            continue
        registered = ";".join(
            str(reg_tids[e]) for e in range(len(reg_tids)) if res.registered[e, i]
        )
        # Playoff signups, tracked apart from attendance because attendance
        # there is a BLEND: p_gmc_field is the signup list unioned with the
        # qualification gate, so a player crossing it may have signed up or
        # may simply have climbed the standings. Only this column is a
        # registration fact. "-" (not blank) means "signed up for nothing" —
        # blank is reserved for pre-schema rows, and most players are on no
        # playoff list, so the two must stay distinguishable or every first
        # sign-up would look like missing history.
        # By role: each playoff's own tid (2026 GMC / MVP, 2027 Ivy Hill / KC).
        signed = ";".join(
            str(po["tid"]) for po in (getattr(res, "playoffs", None) or ())
            if po["reg"][i]
        ) or "-"
        rows.append({
            "snapshot_date": date,
            "taken_at": taken,
            "events_completed": n_completed,
            "division": division,
            "pdga_number": res.pdga_numbers[i],
            "name": res.names[i],
            "rating": int(res.ratings[i]) if res.ratings[i] else "",
            "cur_rank": res.current_rank[i],
            "cur_points": round(float(res.current_points[i]), 2),
            "p_champ": round(float(res.p_champ[i]), 5),
            "p_cut": round(float(res.p_cut[i]), 5),
            "p_gmc": round(float(res.p_gmc[i]), 5),
            "p_mvp": round(float(res.p_mvp[i]), 5),
            "p_mvp_qual": round(float(res.p_mvp_qual[i]), 5),
            "p_first": round(float(res.p_first[i]), 5),
            "p_cup_win": round(float(res.p_cup_win[i]), 5),
            "mean_pts": round(float(res.mean_points[i]), 1),
            "mean_rank": round(float(res.mean_rank[i]), 1),
            "registered": registered,
            "signed": signed,
            "checks": checks,
        })
    rows.sort(key=lambda r: r["pdga_number"])
    return rows


def _content_hash(rows: list[dict]) -> str:
    h = hashlib.md5()
    for r in rows:
        h.update("|".join(str(r[k]) for k in _PRED_KEYS).encode())
    return h.hexdigest()


def record(res, division: str, *, violations: list[str] | None = (),
           replace_today: bool = False, ctx=None) -> str:
    """Append a snapshot for this division if today's predictions are new.

    `violations` are this division's publish-gate keys: any at all skips the
    snapshot (and the existing history is left untouched); None means the
    checks could not run, which records the rows marked "unchecked".
    `replace_today` drops today's block, if any, and writes this one in its
    place regardless of whether it changed.
    """
    if violations:
        msg = (f"{division}: SNAPSHOT SKIPPED — {len(violations)} publish-gate violation(s) "
               f"({', '.join(sorted(violations)[:3])}{', ...' if len(violations) > 3 else ''}); "
               "no day of record is better than a known-bad one")
        print(f"::warning::{msg}")
        return msg
    checks = CHECKS_UNCHECKED if violations is None else CHECKS_OK

    SNAP_DIR.mkdir(exist_ok=True)
    path = history_path(division)
    today = dt.date.today().isoformat()
    sched = ctx.schedule if ctx else schedule.load()
    n_completed = sum(1 for r in sched if r["completed"] and r[division.lower()])
    rows = _rows(res, division, n_completed, today,
                 dt.datetime.now().isoformat(timespec="seconds"), checks)
    cur_hash = _content_hash(rows)

    existing: list[dict] = []
    if path.exists():
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            old_fields = reader.fieldnames or []
            existing = list(reader)
        if old_fields != FIELDS:  # schema grew: rewrite history with new columns blank
            _write(path, existing)

    if existing and existing[-1]["snapshot_date"] == today:
        if not replace_today:
            return f"{division}: snapshot already taken today"
        kept = [r for r in existing if r["snapshot_date"] != today]
        replaced = len(existing) - len(kept)
        _write(path, kept + rows)
        return (f"{division}: REPLACED today's snapshot ({today}, {replaced} rows -> "
                f"{len(rows)} players, {n_completed} events in, checks={checks})")
    if existing and not replace_today:
        last_date = existing[-1]["snapshot_date"]
        last_block = [r for r in existing if r["snapshot_date"] == last_date]
        if _content_hash(last_block) == cur_hash:
            return f"{division}: predictions unchanged — skipped"

    write_header = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if write_header:
            w.writeheader()
        w.writerows(rows)
    return (f"{division}: recorded snapshot ({today}, {len(rows)} players, "
            f"{n_completed} events in, checks={checks})")


def _write(path, rows: list[dict]) -> None:
    """Rewrite the whole history file (schema growth, or a replaced day)."""
    tmp = path.with_suffix(".csv.tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})
    tmp.replace(path)
