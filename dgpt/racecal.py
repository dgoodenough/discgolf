"""Calibration of the in-play odds: when the site gave a player 30% to win the
event in progress, how often did they win it?

The season markets are graded from the daily snapshots (`dgpt.scorecard`). The
event-win odds are not in those: they live in `data/live_odds.csv`, one block
per refresh during play, which keeps only the newest two events
(`liveodds.KEEP_EVENTS`). So, like `dgpt.swings`, this cuts what it needs into
a small tracked ledger, `data/win_calibration.csv`: one row per event, division
and probability band, re-computed while the event is still in `live_odds.csv`
and kept once it is pruned. The 2026 rows start at Worlds (2026-08-29), when
the live recorder started, and were backfilled from the git history of
`live_odds.csv`.

**The winner** comes from the results, not from the odds: the only banked first
place in the bundle. An event that banks no points (the Cup, a side event) has
no such row, and takes the player its final block had at 100%. Either way the
schedule has to call the event complete first; with no single winner it is not
graded.

**What counts as a forecast.** Every block published while the event could
still move: somebody had holes left to play, or nobody was at 100% yet (a
playoff). The block that merely reports the final result is dropped.

**Zeros.** `liveodds` stops writing a row for a player once they are at 0% and
outside the top 25, so a player who has appeared and is then missing from a
block was at 0% in it, and is counted there.
"""
from __future__ import annotations

import csv
from collections import defaultdict

from . import config

LEDGER = config.DATA_DIR / "win_calibration.csv"
FIELDS = ["season", "tid", "division", "event", "winner", "first", "last", "blocks", "entrants",
          "band", "n", "sum_p", "yes", "players", "yes_players"]

BINS = 10
ZERO, ONE = "zero", "one"   # the exact calls; the rest are "0".."9"


def band(p: float) -> str:
    if p <= 0:
        return ZERO
    if p >= 1:
        return ONE
    return str(min(BINS - 1, int(p * BINS)))


def open_blocks(rows: list[dict]) -> list[tuple[str, dict[int, float]]]:
    """(taken_at, {pdga: win}) for each block that was still a forecast, with
    the unwritten zeros filled in (module docstring)."""
    blocks: dict[str, dict[int, dict]] = defaultdict(dict)
    for r in rows:
        blocks[r["taken_at"]][int(r["pdga_number"])] = r
    stamps = sorted(blocks)
    final: dict[int, float] = {}
    for t in stamps:
        for p, r in blocks[t].items():
            final[p] = max(final.get(p, 0.0), float(r["thru"]))
    out, seen = [], set()
    for t in stamps:
        b = blocks[t]
        seen |= set(b)
        playing = any(float(r["thru"]) < final[p] for p, r in b.items())
        if playing or max(float(r["win"]) for r in b.values()) < 1:
            out.append((t, {p: float(b[p]["win"]) if p in b else 0.0 for p in seen}))
    return out


def grade(rows: list[dict], winner: int) -> tuple[list[dict], dict]:
    """Per-band counts for one event and division, and what they cover."""
    blocks = open_blocks(rows)
    n: dict[str, int] = defaultdict(int)
    total: dict[str, float] = defaultdict(float)
    who: dict[str, set[int]] = defaultdict(set)
    yes: dict[str, int] = defaultdict(int)
    for _t, odds in blocks:
        for p, v in odds.items():
            k = band(v)
            n[k] += 1
            total[k] += v
            who[k].add(p)
            yes[k] += p == winner
    order = [ZERO, *map(str, range(BINS)), ONE]
    bands = [{"band": k, "n": n[k], "sum_p": round(total[k], 4), "yes": yes[k],
              "players": len(who[k]), "yes_players": int(winner in who[k])}
             for k in order if n[k]]
    info = {"first": blocks[0][0][:10], "last": blocks[-1][0][:10], "blocks": len(blocks),
            "entrants": len(set().union(*(o for _t, o in blocks)))} if blocks else {}
    return bands, info


def winner_of(tid: int, rows: list[dict], bundle: dict) -> int | None:
    firsts = [int(p["pdga"]) for p in bundle.get("players") or []
              for r in p.get("banked") or [] if r.get("tid") == tid and r.get("place") == 1]
    if firsts:
        return firsts[0] if len(firsts) == 1 else None
    last = max(r["taken_at"] for r in rows)
    sure = [int(r["pdga_number"]) for r in rows if r["taken_at"] == last and float(r["win"]) >= 1]
    return sure[0] if len(sure) == 1 else None


def _read(path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def merge(ledger: list[dict], live_rows: list[dict], bundles: dict[str, dict],
          side: list[dict] = ()) -> list[dict]:
    """The ledger with every decided event still in the live history graded
    afresh, and everything else kept as recorded."""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in live_rows:
        groups[(str(r["tid"]), r["division"])].append(r)
    fresh: dict[tuple[str, str], list[dict]] = {}
    for (tid, div), rows in groups.items():
        bundle = bundles.get(div.lower()) or {}
        ev = next((r for r in bundle.get("schedule") or [] if str(r.get("tid")) == tid), None) \
            or next((r for r in side if str(r["tournament_id"]) == tid), None)
        if not ev or not ev.get("completed"):
            continue
        winner = winner_of(int(tid), rows, bundle)
        if winner is None:
            continue
        bands, info = grade(rows, winner)
        if bands:
            head = {"season": info["first"][:4], "tid": tid, "division": div,
                    "event": ev["name"], "winner": winner, **info}
            fresh[(tid, div)] = [{k: str(v) for k, v in {**head, **b}.items()} for b in bands]
    out = [r for r in ledger if (r["tid"], r["division"]) not in fresh]
    out += [r for rs in fresh.values() for r in rs]
    out.sort(key=lambda r: (r["first"], r["tid"], r["division"]))   # stable: bands keep their order
    return out


def curve(ledger: list[dict], season: int, division: str) -> dict | None:
    """One division's season of races, in the shape of a scorecard market."""
    rows = [r for r in ledger if r["season"] == str(season) and r["division"] == division.upper()]
    if not rows:
        return None
    events = list({r["tid"]: r for r in rows}.values())
    acc: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for r in rows:
        for k in ("n", "sum_p", "yes", "players", "yes_players"):
            acc[r["band"]][k] += float(r[k])

    def certain(k):
        return {f: int(acc[k][f]) if k in acc else 0 for f in ("n", "players", "yes", "yes_players")}
    bins = [{"lo": b / BINS, "hi": (b + 1) / BINS, "n": int(a["n"]), "players": int(a["players"]),
             "p": round(a["sum_p"] / a["n"], 4), "obs": round(a["yes"] / a["n"], 4), "yes": int(a["yes"])}
            for b in range(BINS) if (a := acc.get(str(b)))]
    return {
        "first": min(r["first"] for r in events), "through": max(r["last"] for r in events),
        "outcome_players": len(events),
        "n_snapshots": sum(int(r["blocks"]) for r in events),
        "n_players": sum(int(r["entrants"]) for r in events),
        "n_forecasts": sum(int(r["n"]) for r in rows),
        "bins": bins, "zero": certain(ZERO), "one": certain(ONE),
    }


def update(bundles: dict[str, dict]) -> list[dict]:
    """Refresh the ledger from the live history; returns it."""
    from . import liveodds, sideodds
    ledger = _read(LEDGER)
    try:
        side = sideodds.load()
    except Exception:  # noqa: BLE001 - no side-event file: points events still grade
        side = []
    merged = merge(ledger, _read(liveodds.HISTORY), bundles, side)
    if merged != ledger:
        write_ledger(merged)
    return merged


def write_ledger(rows: list[dict]) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with open(LEDGER, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
