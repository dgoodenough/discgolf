"""Biggest single-hole win-probability swings, per event and over the season.

"Hole 14, Reese went from 22% to 61%" (notes/UX_IDEAS.md rec 9). The live
win probability is already recorded every refresh in `data/live_odds.csv`, one
row per player with that player's OWN holes played (`thru`), so the swing is a
diff over a series we already keep — no new capture during play.

What a swing is. For each player, the win probability after their hole h is
the last observation at which they stood on `thru == h`; the swing on hole h
is that minus the same reading at h-1. Only steps of exactly one hole count —
when two refreshes straddle more than one of a player's holes (about 2% of
steps at the live loop's cadence) there is no single hole to name, so the
step is skipped rather than pinned on the later one. A swing is honest about
one more thing the page says out loud: it is everything that moved that
player's odds while they played the hole, which includes the rest of the
field's holes over the same minutes.

Why a ledger. `live_odds.csv` keeps only the newest two events
(`liveodds.KEEP_EVENTS`) so it shrinks back after every tournament — which is
right for the chart, and fatal for a season leaderboard. So each event's top
swings are written to `data/hole_swings.csv`, tracked cross-run state like the
history it is cut from: re-computed while the event is still in
`live_odds.csv`, then kept once it is pruned. The ledger for 2026 starts at
Worlds (2026-08-29), when the live recorder started; it was backfilled from
the git history of `live_odds.csv`, and nothing earlier was ever recorded.

Never fatal: `write` swallows its own failures, like `feed.write_feed`.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
from collections import defaultdict

from . import config

LEDGER = config.DATA_DIR / "hole_swings.csv"
OUT = config.REPO_ROOT / "docs" / "data" / "swings.json"

FIELDS = ["tid", "division", "event", "pdga_number", "name", "hole",
          "p_from", "p_to", "delta", "taken_at"]

HOLES_PER_ROUND = 18   # as liveodds assumes when it turns `rem` rounds into holes
PER_EVENT = 10         # swings kept per event and division
LEADERS = 10           # rows in the season leaderboard
# A swing smaller than this is not a story — and keeping the ledger to real
# moves keeps a quiet event from padding the season board with 0.1pp steps.
MIN_SWING = 0.02


def hole_label(hole: int) -> str:
    """Absolute hole number -> "R2 · hole 14"."""
    r, h = divmod(hole - 1, HOLES_PER_ROUND)
    return f"R{r + 1} · hole {h + 1}"


def event_swings(rows: list[dict], top: int = PER_EVENT) -> list[dict]:
    """The biggest single-hole swings in one event's rows (one division)."""
    # Wait for the whole field. Normally every player is recorded from the
    # first block (at thru 0), but the 2026 Powerball Cup MPO feed listed
    # players only once they teed off, so its first hour priced the race
    # among the early wave alone: Mason Ford read 61% on hole 2 and "fell" to
    # 20% as the top seeds appeared, without playing a shot. A player first
    # seen at thru <= 1 has just teed off; until the last of those has
    # appeared, a block is missing part of the field, and no swing may start
    # from it. (Costs a few early-R1 observations at an ordinary event, where
    # nothing much moves anyway.)
    first: dict[str, dict] = {}
    for r in sorted(rows, key=lambda r: r["taken_at"]):
        first.setdefault(str(r["pdga_number"]), r)
    t0 = max((r["taken_at"] for r in first.values() if int(float(r["thru"])) <= 1), default="")
    by_player: dict[int, list[dict]] = defaultdict(list)
    for r in rows:
        if r["taken_at"] >= t0:
            by_player[int(r["pdga_number"])].append(r)
    out = []
    for pdga, rs in by_player.items():
        rs.sort(key=lambda r: r["taken_at"])
        after: dict[int, tuple[float, str]] = {}   # own holes played -> (win, taken_at)
        for r in rs:
            after[int(float(r["thru"]))] = (float(r["win"]), r["taken_at"])
        holes = sorted(after)
        for a, b in zip(holes, holes[1:]):
            if b - a != 1:
                continue
            p0, p1 = after[a][0], after[b][0]
            d = p1 - p0
            if abs(d) < MIN_SWING:
                continue
            out.append({"pdga": pdga, "name": rs[-1]["name"], "hole": b,
                        "from": round(p0, 4), "to": round(p1, 4), "delta": round(d, 4),
                        "at": after[b][1]})
    out.sort(key=lambda s: (-abs(s["delta"]), s["at"]))
    return out[:top]


# ------------------------------------------------------------------ ledger

def _read(path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _ledger_rows(tid, division: str, event: str, swings: list[dict]) -> list[dict]:
    return [{"tid": tid, "division": division, "event": event,
             "pdga_number": s["pdga"], "name": s["name"], "hole": s["hole"],
             "p_from": s["from"], "p_to": s["to"], "delta": s["delta"],
             "taken_at": s["at"]} for s in swings]


def merge(ledger: list[dict], live_rows: list[dict], names: dict[str, str]) -> list[dict]:
    """Replace every event still in the live history with a fresh computation;
    keep the rest of the ledger as it is. Order: by time of the swing, so a
    new event appends and the diff stays small."""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in live_rows:
        groups[(str(r["tid"]), r["division"])].append(r)
    kept = [r for r in ledger if (str(r["tid"]), r["division"]) not in groups]
    fresh = []
    for (tid, div), rows in groups.items():
        fresh += _ledger_rows(tid, div, names.get(tid, tid), event_swings(rows))
    out = kept + fresh
    out.sort(key=lambda r: (r["taken_at"], r["division"], str(r["pdga_number"])))
    return out


def _write_ledger(rows: list[dict]) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with open(LEDGER, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows({k: r.get(k, "") for k in FIELDS} for r in rows)


def payload(ledger: list[dict], season: int, side: set[int] = frozenset()) -> dict:
    """docs/data/swings.json: per event (newest first) and the season board."""
    def swing(r):
        s = {"pdga": int(r["pdga_number"]), "name": r["name"], "hole": int(r["hole"]),
             "label": hole_label(int(r["hole"])), "from": float(r["p_from"]),
             "to": float(r["p_to"]), "delta": float(r["delta"]), "at": r["taken_at"],
             "tid": int(r["tid"]), "event": r["event"]}
        if s["tid"] in side:
            s["side"] = True
        return s
    mine = [r for r in ledger if r["taken_at"][:4] == str(season)]
    out = {"season": season,
           "since": min((r["taken_at"] for r in mine), default=None),
           "min_swing": MIN_SWING}
    for div in ("MPO", "FPO"):
        rows = [swing(r) for r in mine if r["division"] == div]
        events: dict[int, dict] = {}
        for s in rows:
            ev = events.setdefault(s["tid"], {"tid": s["tid"], "event": s["event"], "swings": [], "last": ""})
            ev["swings"].append(s)
            ev["last"] = max(ev["last"], s["at"])
        for ev in events.values():
            ev["swings"].sort(key=lambda s: -abs(s["delta"]))
        out[div.lower()] = {
            "events": sorted(events.values(), key=lambda e: e["last"], reverse=True),
            "leaders": sorted(rows, key=lambda s: -abs(s["delta"]))[:LEADERS],
        }
    return out


def _event_names(ctx=None) -> dict[str, str]:
    from . import schedule, sideodds
    names = {}
    rows = (list(ctx.side) + list(ctx.schedule)) if ctx else list(sideodds.load()) + list(schedule.load())
    for r in rows:
        names[str(r["tournament_id"])] = r["name"]
    return names


def _side_tids(ctx=None) -> set[int]:
    """Odds-only events (USDGC, Throw Pink): on the board, but marked, since
    they are not part of the points season."""
    from . import sideodds
    return {int(r["tournament_id"]) for r in (ctx.side if ctx else sideodds.load())}


def write(ctx=None) -> str:
    """Refresh the ledger from the live history and write docs/data/swings.json.

    Never raises: the swings board is a side panel on the event-odds tab and
    must not be able to fail a publish."""
    try:
        from . import liveodds
        live_rows = _read(liveodds.HISTORY)
        try:
            names, side = _event_names(ctx), _side_tids(ctx)
        except Exception:  # noqa: BLE001 - a name is cosmetic; the ledger keeps the last one
            names, side = {}, set()
        ledger = _read(LEDGER)
        # an event's name, once recorded, outlives the schedule file it came from
        for r in ledger:
            names.setdefault(str(r["tid"]), r["event"])
        merged = merge(ledger, live_rows, names)
        if merged != ledger:
            _write_ledger(merged)
        data = payload(merged, config.SEASON, side)
        data["generated"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        n = sum(len(data[d]["events"]) for d in ("mpo", "fpo"))
        return f"hole swings: {len(merged)} in ledger, {n} event boards -> {OUT.name}"
    except Exception as e:  # noqa: BLE001 - never fails the publish
        return f"hole swings: skipped ({type(e).__name__}: {e})"


if __name__ == "__main__":
    print(write())
