"""The permanent record of the in-play odds, one block per quarter-hour.

`data/live_odds.csv` has every refresh, but only for the newest two events
(`liveodds.KEEP_EVENTS`): it feeds a chart. Measuring the live model needs the
odds themselves for every event, so that they can be graded again when the
question changes (by round, by holes left, against a refitted model). This
keeps them, thinned, in `data/live_odds_log/<season>/<tid>-<division>.csv`:

- the first block recorded in each clock quarter-hour, exactly as published;
- the newest block, so a finished event's file ends where the recording did.

One file per event, so a finished event's file never changes again. A
quarter-hour with no block means nothing was recorded in it: `liveodds` writes
only when the odds change, so the previous block still stood (or the loop was
down, which this cannot tell apart). Players are left out as `liveodds` leaves
them out: once someone has appeared, missing from a block means 0% in it.

Never fatal: `write` swallows its own failures, like `swings.write`.
"""
from __future__ import annotations

import csv
import datetime as dt
from collections import defaultdict
from pathlib import Path

from . import config

LOG_DIR = config.DATA_DIR / "live_odds_log"
FIELDS = ["taken_at", "pdga_number", "thru", "rem", "place", "cur", "win"]
MINUTES = 15


def _slot(taken_at: str) -> int:
    return int(dt.datetime.fromisoformat(taken_at).timestamp() // (MINUTES * 60))


def thin(rows: list[dict]) -> list[dict]:
    """One event and division's rows, cut to the blocks worth keeping."""
    stamps = sorted({r["taken_at"] for r in rows})
    first: dict[int, str] = {}
    for t in stamps:
        first.setdefault(_slot(t), t)
    keep = {*first.values(), *stamps[-1:]}
    out = [{k: str(r[k]) for k in FIELDS} for r in rows if r["taken_at"] in keep]
    out.sort(key=lambda r: (r["taken_at"], int(r["pdga_number"])))
    return out


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def update(live_rows: list[dict]) -> int:
    """Bring every event in `live_rows` up to date; returns files written.

    What a file already holds is merged in rather than replaced, so a live
    history that has lost its early blocks cannot shorten the record."""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in live_rows:
        groups[(str(r["tid"]), r["division"])].append(r)
    written = 0
    for (tid, div), rows in groups.items():
        season = min(r["taken_at"] for r in rows)[:4]
        path = LOG_DIR / season / f"{tid}-{div.lower()}.csv"
        old = _read(path)
        seen = {(r["taken_at"], r["pdga_number"]) for r in old}
        new = thin(old + [r for r in rows if (r["taken_at"], str(r["pdga_number"])) not in seen])
        if new == old:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
            w.writeheader()
            w.writerows(new)
        written += 1
    return written


def write() -> str:
    try:
        from . import liveodds
        return f"live odds log: {update(_read(liveodds.HISTORY))} event files updated"
    except Exception as e:  # noqa: BLE001 - never fails the publish
        # loud on the run: a gap here is only recoverable from git history
        print(f"::warning::live odds log skipped ({type(e).__name__}: {e})")
        return "live odds log: skipped"


if __name__ == "__main__":
    print(write())
