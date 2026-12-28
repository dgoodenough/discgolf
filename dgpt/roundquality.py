"""Per-round withdrawal / data-quality summary of banked events.

notes/MODEL_IDEAS.md item 1: the round-SD fit drops withdrawn (999) rounds, so
the worst rounds are missing — and possibly missing unevenly by rating, which
could mask or invert the heteroskedasticity it is looking for. This records,
once per banked event, what each round sheet held: how many rows, how many
posted a real score, how many withdrew, and the ratings of the withdrawals, so
the offseason fit can see what it is not seeing.

Append-only and keyed by (tournament_id, division): an event is summarized in
the first refresh after it banks and never again. TRACKED cross-run state
(data/round_quality.csv): the round sheets behind it live in the results cache,
which evicts, so this small file is the durable record. Event identity comes
from the schedule row (class, not a hardcoded id), so it carries across seasons.

Additive capture: refresh treats any failure here as non-fatal, and an event
whose sheets cannot all be read is skipped whole and retried next run, never
written partially.
"""
from __future__ import annotations

import csv
import datetime as dt
import urllib.error

from . import config, live_api, schedule

OUT = config.DATA_DIR / "round_quality.csv"
FIELDS = [
    "season", "tournament_id", "event", "cls", "division", "round", "captured",
    "n_rows", "n_scored", "n_wd", "n_no_score", "wd_rate",
    "mean_rating_scored", "mean_rating_wd", "wd_ratings",
]
# First run backfills the season's banked events; bound the fetches per run so
# it never makes one refresh (possibly a live-loop iteration) slow.
MAX_EVENTS_PER_RUN = 4


def _rating(s: dict) -> float | None:
    return live_api._num(s.get("Rating")) or None


def summarize_round(scores: list[dict]) -> dict:
    """Counts for one round sheet. A row is a withdrawal when PDGA marked it
    with the sentinel anywhere it uses one (GrandTotal, or the round to-par);
    "no score" is everything else without HasRoundScore — not yet played, or a
    finals sheet's non-qualifiers."""
    scored, wd, no_score = [], [], 0
    for s in scores:
        if not isinstance(s, dict) or not s.get("PDGANum"):
            continue
        if live_api._wd_total(s.get("GrandTotal")) or live_api._wd_to_par(s.get("RoundtoPar")):
            wd.append(_rating(s))
        elif s.get("HasRoundScore"):
            scored.append(_rating(s))
        else:
            no_score += 1

    def mean(xs):
        xs = [x for x in xs if x]
        return round(sum(xs) / len(xs), 1) if xs else ""

    played = len(scored) + len(wd)
    return {
        "n_rows": len(scored) + len(wd) + no_score,
        "n_scored": len(scored), "n_wd": len(wd), "n_no_score": no_score,
        "wd_rate": round(len(wd) / played, 4) if played else "",
        "mean_rating_scored": mean(scored), "mean_rating_wd": mean(wd),
        "wd_ratings": ";".join(str(int(x)) for x in sorted(x for x in wd if x)),
    }


def _done() -> set[tuple[int, str]]:
    if not OUT.exists():
        return set()
    with open(OUT, newline="", encoding="utf-8") as f:
        return {(int(r["tournament_id"]), r["division"]) for r in csv.DictReader(f)}


def summarize_event(row: dict, division: str, today: str) -> list[dict]:
    tid = row["tournament_id"]
    event = live_api.fetch_event(tid)
    div = next((d for d in (event.get("Divisions") or []) if d.get("Division") == division), None)
    if div is None:
        return []
    rounds = live_api._real_rounds(event, div.get("LatestRound") or event.get("FinalRound"))
    out = []
    for rnd in rounds:
        try:
            scores = live_api.fetch_round(tid, division, rnd, cache=True).get("scores") or []
        except urllib.error.HTTPError as e:
            if e.code == 404:   # sheet never published (restructured schedule)
                continue
            raise
        out.append({
            "season": row["end_date"][:4], "tournament_id": tid, "event": row["name"],
            "cls": row["cls"], "division": division, "round": rnd, "captured": today,
            **summarize_round(scores),
        })
    return out


def record(today: str | None = None, ctx=None) -> str:
    """Summarize banked events not yet in OUT; returns a log line."""
    today = today or dt.date.today().isoformat()
    done = _done()
    todo = [(r, d) for r in (ctx.schedule if ctx else schedule.load()) if r["completed"]
            for d in ("MPO", "FPO") if r[d.lower()] and (r["tournament_id"], d) not in done]
    rows: list[dict] = []
    events = 0
    for r, d in todo:
        if events >= MAX_EVENTS_PER_RUN:
            break
        try:
            got = summarize_event(r, d, today)
        except Exception as e:  # noqa: BLE001 - skip whole, retry next run
            print(f"  round quality: {r['tournament_id']} {d} skipped ({type(e).__name__}: {e})")
            continue
        events += 1
        # an event with no sheet for this division still counts as done:
        # write a zero-row marker so it is not refetched every run
        rows += got or [{"season": r["end_date"][:4], "tournament_id": r["tournament_id"],
                         "event": r["name"], "cls": r["cls"], "division": d, "round": "",
                         "captured": today, "n_rows": 0}]
    if not rows:
        return "round quality: nothing new"
    new_file = not OUT.exists()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        if new_file:
            w.writeheader()
        w.writerows({k: rr.get(k, "") for k in FIELDS} for rr in rows)
    left = len(todo) - events
    return (f"round quality: {events} event-divisions summarized ({len(rows)} rounds)"
            + (f", {left} left to backfill" if left > 0 else ""))
