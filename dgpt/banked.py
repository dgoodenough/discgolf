"""Structural cross-check of banked points (notes/HARDENING.md item 7).

StatMando is the reference for the official standings, but it is one fragile
source: weekly cadence, regex-parsed HTML, briefly empty while it ingests a
weekend. This check needs no external fetch. For every banked event it

1. recomputes each finisher's points from the cached final results, with its
   own small implementation of the curve, tie averaging, the doubles transform
   and the Jomez bands (deliberately NOT calling `points.assign_points` or
   `standings.event_points`), and diffs them against the points the standings
   table actually banked for that event; and
2. diffs the standings DELTA the event produced — each player's season total
   with the event minus without it, through the engine's own counting — against
   the delta an independent re-implementation of the counting caps predicts
   from the recomputed points.

So it catches engine drift — a points, tie, doubles-pairing, attribution or
counting-cap change — per event, in the same refresh that banks it. What it
cannot catch is a wrong RESULTS SHEET (both sides read the same
`live_api.final_results`) or a wrong rule TABLE (both read the base curves and
`config.MULTIPLIERS`, `points.POOL_BY_CLS`, `points.JOMEZ_BANDS`): those
remain StatMando's job, which is why this sits
alongside `dgpt.validate` rather than replacing it.

Posture is the invariants' posture: keys are stable (no scores), refresh folds
them into data/cache/invariant_violations.txt, and the workflows turn a
non-empty marker into a red run after the publish. A failing division also
skips that day's prediction snapshot (see snapshot.record).

    python -m dgpt.banked            # exit 1 on any disagreement
"""
from __future__ import annotations

import csv
import sys
from collections import Counter, defaultdict

from . import config, live_api, points, schedule

TOL = 0.015       # the engine rounds each award to 2 decimals
MAX_DETAIL = 10   # detail lines printed per event/division

# Rule TABLES are read from where the season's rules live (config, and the
# class->bucket / Jomez band tables in points.py), keyed by event class rather
# than by tournament id, so nothing here names a season's events. What is
# re-implemented is the CODE that applies them — tie averaging, the doubles
# transform, team grouping, the per-bucket caps — which is where engine drift
# lives. A wrong table is StatMando's catch, not this module's.
_POOL = {cls: pool for cls, pool in points.POOL_BY_CLS.items() if pool}
def _caps() -> dict:
    """The season's per-bucket caps, read at call time (config.use_season)."""
    return {"dgpt": config.COUNT_DGPT, "playoff": config.COUNT_PLAYOFF,
            "major": config.COUNT_MAJOR, "jomez": None}


def _jomez() -> tuple:
    return tuple(config.JOMEZ_BANDS or points.JOMEZ_BANDS)


def _base(division: str) -> list[float]:
    """The division's base curve as a list indexed by place - 1."""
    col = "mpo_points" if division == "MPO" else "fpo_points"
    with open(config.BASE_CURVES_CSV, newline="") as f:
        rows = sorted(csv.DictReader(f), key=lambda r: int(r["place"]))
    return [float(r[col]) for r in rows]


def _place_values(division: str, cls: str) -> list[float]:
    base = _base(division)
    if cls == "doubles":   # team place p spans singles places 2p-1 and 2p
        return [(base[2 * i] + base[2 * i + 1]) / 2.0 for i in range(len(base) // 2)]
    return [v * config.MULTIPLIERS[cls] for v in base]


def _award(places: list[int], division: str, cls: str) -> list[float]:
    """Points per entry of `places`, tie-averaged over the places a tie
    occupies; finishers past the table are paid its last (floor) value."""
    if cls == "jomez":
        return [next((p_ for top, p_ in _jomez() if pl <= top), 0.0) for pl in places]
    vals = _place_values(division, cls)
    at = lambda k: vals[k - 1] if k <= len(vals) else vals[-1]  # noqa: E731
    n_at = Counter(places)
    return [round(sum(at(p + i) for i in range(n_at[p])) / n_at[p], 2) for p in places]


def _awards_event(row: dict, division: str) -> bool:
    if division == "FPO" and not row["fpo_points"]:
        return False
    if not row[division.lower()]:
        return False
    return row["cls"] in _POOL and (config.MULTIPLIERS.get(row["cls"]) or row["cls"] == "jomez")


def expected_points(row: dict, division: str) -> dict[int, float]:
    """{pdga: points} this event should have banked, recomputed from the
    cached final results."""
    if not _awards_event(row, division):
        return {}
    tid = row["tournament_id"]
    results = [r for r in live_api.final_results(tid, division)
               if r.get("place") and r.get("pdga_number")]
    if row["cls"] != "doubles":
        pts = _award([r["place"] for r in results], division, row["cls"])
        return {r["pdga_number"]: p for r, p in zip(results, pts)}

    # Doubles: one sheet row per team (the entrant of record); the partner is
    # recovered from the pairing and paid the team's award.
    pairing = live_api.doubles_teams(tid, division)
    teams: dict[frozenset, int] = {}
    for r in results:
        partner = (pairing.get(r["pdga_number"]) or {}).get("partner")
        key = frozenset({r["pdga_number"], partner} if partner else {r["pdga_number"]})
        teams[key] = min(teams.get(key, r["place"]), r["place"])
    keys = sorted(teams, key=teams.get)
    awards = _award([teams[k] for k in keys], division, "doubles")
    return {pdga: a for k, a in zip(keys, awards) for pdga in k}


def counted_total(events: list[tuple[str, float]]) -> float:
    """Season total from [(cls, points)] under the per-bucket caps in config
    (best COUNT_DGPT / COUNT_PLAYOFF / COUNT_MAJOR, every Jomez bonus)."""
    pools: dict[str, list[float]] = defaultdict(list)
    for cls, pts in events:
        pool = _POOL.get(cls)
        if pool:
            pools[pool].append(pts)
    total = 0.0
    for pool, vals in pools.items():
        cap = _caps()[pool]
        total += sum(sorted(vals, reverse=True)[:cap] if cap else vals)
    return round(total, 2)


def check_division(division: str, table: list[dict], sched: list[dict] | None = None) -> list[str]:
    """Stable violation keys for one division's banked events ([] when clean).

    `table` is the standings table this refresh computed (standings.compute).
    """
    sched = sched if sched is not None else schedule.load()
    cls_by_tid = {r["tournament_id"]: r["cls"] for r in sched}
    banked: dict[int, dict[int, float]] = {
        r["pdga_number"]: {tid: pts for tid, pts, *_ in r["events"]} for r in table
    }
    totals = {r["pdga_number"]: r["points"] for r in table}
    out: list[str] = []
    n_events = 0

    for row in sched:
        if not row["completed"]:
            continue
        tid = row["tournament_id"]
        expected = expected_points(row, division)
        got = {p: ev[tid] for p, ev in banked.items() if tid in ev}
        if not expected and not got:
            continue
        n_events += 1
        found: list[tuple[str, str]] = []
        for p in sorted(set(expected) | set(got)):
            if p not in got:
                found.append((f"missing {p}", f"{p} should have banked {expected[p]} — absent from the standings"))
                continue
            if p not in expected:
                found.append((f"extra {p}", f"{p} banked {got[p]} but is not a finisher on the results"))
                continue
            if abs(expected[p] - got[p]) > TOL:
                found.append((f"points {p}", f"{p} banked {got[p]}, recomputed {expected[p]}"))
                continue
            # Same award: does the season table move by what the caps say it should?
            others = [(cls_by_tid.get(t, "elite"), v) for t, v in banked[p].items() if t != tid]
            want = counted_total(others + [(row["cls"], expected[p])]) - counted_total(others)
            without = points.season_total([(t, v) for t, v in banked[p].items() if t != tid], division)
            produced = totals[p] - without
            if abs(want - produced) > TOL:
                found.append((f"delta {p}", f"{p} total moved {produced:+.2f} for this event, caps say {want:+.2f}"))
        for key, detail in found[:MAX_DETAIL]:
            print(f"  banked: {row['name'][:40]} ({tid} {division}): {detail}")
        if len(found) > MAX_DETAIL:
            print(f"  banked: ... {len(found) - MAX_DETAIL} more ({tid} {division})")
        out += [f"banked {tid} {division} {key}" for key, _ in found]

    # And the table as a whole: every total must be its events under the caps.
    for r in table:
        want = counted_total([(cls_by_tid.get(t, "elite"), v) for t, v, *_ in r["events"]])
        if abs(want - r["points"]) > TOL:
            out.append(f"banked total {division} {r['pdga_number']}")
            print(f"  banked: {r['name']} ({division}) total {r['points']}, events sum under caps to {want}")

    print(f"  banked check {division}: {n_events} events, "
          + ("clean" if not out else f"{len(out)} DISAGREEMENTS"))
    return out


def run_checks() -> list[str]:
    """Both divisions, standings computed fresh. Used by validate and the CLI."""
    from . import standings

    sched = schedule.load()
    out: list[str] = []
    for division in ("MPO", "FPO"):
        out += check_division(division, standings.compute(division), sched)
    return out


def main() -> None:
    violations = run_checks()
    if violations:
        print(f"\nbanked-points check FAILED: {len(violations)} disagreements between the "
              "standings and the recomputed event points (engine drift)")
        sys.exit(1)
    print("\nbanked-points check passed: every banked event recomputes exactly")


if __name__ == "__main__":
    main()
