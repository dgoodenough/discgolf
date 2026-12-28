"""The score model's own history, so a change of model is not read as the field moving.

predictions/model_changes.csv holds one row per score model the forecast has
run, in order: when it first ran (`at`, the same clock as the snapshots'
`taken_at`), the one-line description `scoremodel.LIVE.signature()` gives of
it with the absence model's (dgpt/availability.py) after it, and a note. The refresh calls `record()` before it simulates: when the
model in force differs from the last row's, it appends one. The movers panel
asks `between()` whether a window's two snapshots straddle a change, and
names it as the driver where nothing of the player's own moved.

The file is cross-run state and stays tracked. Its first row is the model that
published 2026, so the first refresh on a new model records the change.
"""
from __future__ import annotations

import csv
import datetime as dt

from . import availability, config, scoremodel

PATH = config.REPO_ROOT / "predictions" / "model_changes.csv"
FIELDS = ["at", "model", "note"]


def history() -> list[dict]:
    try:
        with open(PATH, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []


def in_force() -> str:
    """One line naming everything the forecast draws a season with."""
    parts = [scoremodel.LIVE.signature()]
    if availability.LIVE is not None:
        parts.append(availability.LIVE.signature())
    return "; ".join(parts)


def record(note: str = "", now: str | None = None) -> str:
    """Append the model in force if it is not the last one recorded; a log line."""
    model = in_force()
    rows = history()
    if rows and rows[-1]["model"] == model:
        return "score model: unchanged"
    at = now or dt.datetime.now().isoformat(timespec="seconds")
    new = not PATH.exists()
    PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(PATH, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow({"at": at, "model": model, "note": note})
    return f"score model: changed ({model})" if rows else f"score model: recorded ({model})"


def between(after: str | None, upto: str | None) -> list[dict]:
    """Changes recorded after `after` and at or before `upto` (both `at`-style
    stamps; None for `upto` is now). The first row is where the history starts,
    not a change, so it never counts."""
    if after is None:
        return []
    return [r for r in history()[1:] if after < r["at"] and (upto is None or r["at"] <= upto)]
