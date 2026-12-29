"""The permanent record of the live model's projections, one block per
quarter-hour, for the whole field.

`data/live_odds.csv` has every refresh, but only the contenders' win odds and
only for the newest two events (`liveodds.KEEP_EVENTS`): it feeds a chart.
Measuring the live model needs more. An event has one winner, so win odds
build evidence slowly; every player has a finishing place, so the projected
places build it fast. This keeps both, straight from the simulation, in
`data/live_odds_log/<season>/<tid>-<division>.csv`:

    taken_at, pdga_number
    thru, rem, place, cur      where they stood: holes played, rounds left,
                               place, score (the Cup's head start included)
    win                        P(wins)
    mean_place                 mean simulated finishing place
    q10 q25 q50 q75 q90        quantiles of it (simulate.PLACE_Q)

The simulation breaks every tie, so its places are 1, 2, 3...: grade a tied
result against the span of places it covers. At the doubles event a place is
the team's.

Kept: the first block recorded in each clock quarter-hour, exactly as
published, and the newest one, so a finished event's file ends where the
recording did. One file per event, so a finished event's file never changes
again (dgpt/pastodds.py draws the site's past events from them). `names.json`
beside them has every logged player's name. A quarter-hour with no block means the projection had not changed, so
the previous block still stood (or the loop was down, which this cannot tell
apart).

**The 2026 files are thinner.** They were cut from the git history of
`live_odds.csv`, so they have no place columns, and a player who has appeared
and is then missing from a block was at 0% in it.

Never fatal: `record` turns its own failures into a workflow warning.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
from pathlib import Path

from . import config

LOG_DIR = config.DATA_DIR / "live_odds_log"
QUANTILES = ["q10", "q25", "q50", "q75", "q90"]   # simulate.PLACE_Q, by name
FIELDS = ["taken_at", "pdga_number", "thru", "rem", "place", "cur", "win", "mean_place", *QUANTILES]
MINUTES = 15


def _slot(taken_at: str) -> int:
    return int(dt.datetime.fromisoformat(taken_at).timestamp() // (MINUTES * 60))


def thin(rows: list[dict]) -> list[dict]:
    """One file's rows, cut to the blocks worth keeping."""
    stamps = sorted({r["taken_at"] for r in rows})
    first: dict[int, str] = {}
    for t in stamps:
        first.setdefault(_slot(t), t)
    keep = {*first.values(), *stamps[-1:]}
    return [r for r in rows if r["taken_at"] in keep]


def _block(stats: dict[int, dict], taken: str) -> list[dict]:
    out = []
    for pdga in sorted(stats):
        st = stats[pdga]
        row = {"taken_at": taken, "pdga_number": pdga, "thru": st.get("thru", 0), "rem": st["rem"],
               "place": "" if st.get("place") is None else st["place"], "cur": st["cur"],
               "win": st["win"], "mean_place": st["mean_place"],
               **dict(zip(QUANTILES, st["place_q"], strict=True))}
        out.append({k: str(v) for k, v in row.items()})
    return out


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _append(path: Path, block: list[dict]) -> bool:
    """Add one block and re-thin; False if the projection has not changed."""
    old = _read(path)

    def shape(rows):
        return [{k: r.get(k) for k in FIELDS[1:]} for r in rows]
    if old and shape(r for r in old if r["taken_at"] == old[-1]["taken_at"]) == shape(block):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(thin(old + block))
    return True


def names(season: int) -> dict[int, str]:
    """{pdga number: name} of every player in the season's log."""
    path = LOG_DIR / str(season) / "names.json"
    return {int(p): n for p, n in json.loads(path.read_text(encoding="utf-8")).items()} if path.exists() else {}


def add_names(season: int, new: dict[int, str]) -> None:
    """Remember these too. A line each, and no write when nothing is new."""
    old = names(season)
    if new.items() <= old.items():
        return
    path = LOG_DIR / str(season) / "names.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({str(p): n for p, n in sorted({**old, **new}.items())}, ensure_ascii=False, indent=0)
    path.write_text(text + "\n", encoding="utf-8")


def record(res, division: str) -> str:
    """Log this refresh's projection of every live event in `res`."""
    try:
        from . import liveodds
        taken = liveodds._now()
        n = 0
        for tid, stats in sorted(res.live_stats.items()):
            if stats:
                path = LOG_DIR / str(config.SEASON) / f"{tid}-{division.lower()}.csv"
                n += _append(path, _block(stats, taken))
        called = dict(zip(getattr(res, "pdga_numbers", ()), getattr(res, "names", ())))
        add_names(config.SEASON, {int(p): called[p] for stats in res.live_stats.values() for p in stats if p in called})
        return f"{division}: live projection log, {n} event(s) updated"
    except Exception as e:  # noqa: BLE001 - never fails the publish
        # loud on the run: nothing else keeps these numbers
        print(f"::warning::{division} live projection log skipped ({type(e).__name__}: {e})")
        return f"{division}: live projection log skipped"
