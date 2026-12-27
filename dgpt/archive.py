"""The round archive: every banked event's cards, hole by hole, kept for good.

A PDGA Live round sheet carries far more than the forecast uses: each player's
score on every hole, the layout they played (par and length per hole), PDGA's
scratch scoring average for the round, the player's round rating, their card
and tee time. Until this module the pipeline kept those sheets only in the CI
cache, which evicts. The archive writes them once, as plain CSV, to
data/archive/<season>/:

    events.csv    one row per (event, division): name, class, dates, place,
                  time zone, which sheets were read
    layouts.csv   one row per (event, layout): course, par and length per hole,
                  scratch scoring average by round
    rounds.csv    one row per (event, division, round, player): the card

It is the research record, not a forecast input: nothing in the refresh reads
it back. Rows are keyed so they join on their own: rounds to layouts on
(tournament_id, layout_id), to events on (tournament_id, division).

When it runs. refresh.capture() archives every event-division the schedule has
banked and the archive does not hold yet, a few per run. A past season is
backfilled by hand, since live scoring still serves finished events:

    python -m dgpt.archive --season 2026

Additive capture: a failure never costs the forecast its publish, and an
event-division whose sheets cannot all be read is skipped whole and retried on
the next run, never written in part.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import urllib.error
from pathlib import Path

from . import config, live_api, schedule, season, sideodds

ROOT = config.DATA_DIR / "archive"

EVENT_FIELDS = [
    "season", "tournament_id", "division", "name", "cls", "tier",
    "start_date", "end_date", "location", "country", "time_zone",
    "sheets", "rounds", "entrants", "captured",
]
LAYOUT_FIELDS = [
    "season", "tournament_id", "layout_id", "course_id", "course_name", "layout_name",
    "holes", "par", "length", "units", "hole_pars", "hole_lengths", "ssa",
]
ROUND_FIELDS = [
    "season", "tournament_id", "division", "round", "seq", "pdga_number", "name",
    "rating", "layout_id", "card", "tee_time", "tee_start", "updated", "status",
    "holes", "played", "score", "to_par", "round_rating", "place", "team", "hole_scores",
]

# The refresh archives at most this many event-divisions per run, so the first
# runs of a season (or a gap after an outage) never make one refresh slow.
MAX_EVENTS_PER_RUN = 4


# ------------------------------------------------------------------ files

def season_dir(year: int) -> Path:
    return ROOT / str(year)


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _append(path: Path, fields: list[str], rows: list[dict]) -> None:
    if not rows:
        return
    new_file = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        if new_file:
            w.writeheader()
        w.writerows({k: r.get(k, "") for k in fields} for r in rows)


def archived(year: int) -> set[tuple[int, str]]:
    """(tournament_id, division) pairs already in the archive."""
    return {(int(r["tournament_id"]), r["division"])
            for r in _read(season_dir(year) / "events.csv")}


def season_events(year: int, ctx=None) -> list[dict]:
    """A season's points events and odds-only events, as its schedule files say."""
    if year == config.SEASON:
        return (ctx.schedule + ctx.side) if ctx else schedule.load() + sideodds.load()
    spec = season.load(year)
    rows = schedule.load(config.DATA_DIR / spec.schedule["live_csv"])
    side_csv = spec.schedule.get("side_csv")
    if side_csv:
        rows += sideodds.load(config.DATA_DIR / side_csv)
    return rows


# ------------------------------------------------------------ one sheet set

def _status(s: dict) -> str:
    """scored, wd (PDGA's withdrawal marker), or none (no score this round)."""
    if live_api._wd_total(s.get("GrandTotal")) or live_api._wd_to_par(s.get("RoundtoPar")):
        return "wd"
    return "scored" if s.get("HasRoundScore") else "none"


def round_rows(year: int, tid: int, division: str,
               sheets: list[tuple[int, dict]]) -> list[dict]:
    """One row per player per round sheet.

    `sheets` is [(round id, sheet body)] in round order; `seq` is the position
    in that order, so a "Finals" sheet numbered 12 is still round 4. Hole
    scores keep one slot per hole of the player's layout, empty where no score
    was posted, so a slot's position is the hole's ordinal.
    """
    out = []
    for seq, (rnd, sheet) in enumerate(sheets, 1):
        for s in sheet.get("scores") or []:
            pdga = s.get("PDGANum")
            if not pdga:
                continue
            n_holes = live_api._row_length(s)
            holes = [str(h).strip() for h in live_api._hole_list(s)][:n_holes]
            status = _status(s)
            scored = status == "scored"
            team = [m.get("PDGANum") for m in s.get("Teammates") or []
                    if isinstance(m, dict) and m.get("PDGANum") and m.get("PDGANum") != pdga]
            out.append({
                "season": year, "tournament_id": tid, "division": division,
                "round": rnd, "seq": seq, "pdga_number": pdga, "name": s.get("Name") or "",
                "rating": s.get("Rating") or "", "layout_id": s.get("LayoutID") or "",
                "card": s.get("CardNum") or "", "tee_time": s.get("TeeTime") or "",
                "tee_start": s.get("TeeStart") or "", "updated": s.get("ScorecardUpdatedAt") or "",
                "status": status, "holes": n_holes, "played": s.get("Played") or 0,
                "score": s.get("RoundScore") if scored else "",
                "to_par": s.get("RoundtoPar") if scored else "",
                "round_rating": s.get("RoundRating") or "",
                "place": s.get("RunningPlace") or "",
                "team": ";".join(str(p) for p in team),
                "hole_scores": ",".join(holes),
            })
    return out


def _ssa(layout: dict) -> str:
    """The layout's scratch scoring averages, as "Rd1=54.5;Finals=55.1"."""
    keys = [f"SSARd{i}" for i in range(1, 11)] + ["SSASemis", "SSAFinals"]
    return ";".join(f"{k[3:]}={layout[k]}" for k in keys if layout.get(k) not in (None, ""))


def _layout_row(year: int, tid: int, lay: dict) -> dict:
    """A layout record (event `Layouts[]` or a sheet's `layouts[]`) as a row.

    Par and length per hole come from `Details`, which only the event payload
    carries; a sheet's record has the pars alone, as H1..Hn.
    """
    details = lay.get("Details") or []
    n = int(lay.get("Holes") or 0)
    pars = ([h.get("Par") for h in details] if details
            else [lay.get(f"H{i}") for i in range(1, n + 1)])
    return {
        "season": year, "tournament_id": tid, "layout_id": int(lay["LayoutID"]),
        "course_id": lay.get("CourseID") or "", "course_name": lay.get("CourseName") or "",
        "layout_name": lay.get("Name") or "", "holes": lay.get("Holes") or "",
        "par": lay.get("Par") or "", "length": lay.get("Length") or "",
        "units": lay.get("Units") or "",
        "hole_pars": ",".join(str(p or "") for p in pars),
        "hole_lengths": ",".join(str(h.get("Length") or "") for h in details),
        "ssa": _ssa(lay),
    }


def layout_rows(year: int, tid: int, event: dict, sheets: list[tuple[int, dict]]) -> list[dict]:
    """One row per layout this division's cards were played on.

    Hole pars and lengths come from the event payload's record of the layout;
    the scratch scoring averages exist only on the sheets' own records. A
    pooled event's sheets are merged by live_api, which keeps the first pool's
    layout records, so the other pool's averages can be missing.
    """
    used = {int(s["LayoutID"]) for _, sheet in sheets
            for s in sheet.get("scores") or [] if s.get("PDGANum") and s.get("LayoutID")}
    on_sheets = {int(lay["LayoutID"]): lay for _, sheet in sheets
                 for lay in sheet.get("layouts") or []}
    in_event = {int(lay["LayoutID"]): lay for lay in event.get("Layouts") or []}
    out = []
    for lid in sorted(used | set(on_sheets)):
        record = in_event.get(lid) or on_sheets.get(lid)
        if record is None:   # a card names a layout no record describes
            continue
        row = _layout_row(year, tid, record)
        if lid in on_sheets:
            row["ssa"] = _ssa(on_sheets[lid])
        out.append(row)
    return out


# ---------------------------------------------------------- one event-division

def capture(row: dict, division: str, year: int, captured: str) -> tuple[dict, list, list]:
    """(event row, layout rows, round rows) for one banked event-division.

    Raises if any sheet fails for a reason other than "never published" (404),
    so the caller can skip the event whole and retry it later.
    """
    tid = int(row["tournament_id"])
    event = live_api.fetch_event(tid, cache=True)
    div = live_api._division(event, division)
    sheets: list[tuple[int, dict]] = []
    n_rounds = 0
    if div is not None:
        latest = int(div.get("LatestRound") or event.get("FinalRound") or 1)
        ids, n_rounds = live_api._round_plan(event, latest)
        for rnd in ids:
            try:
                sheets.append((rnd, live_api.fetch_round(tid, division, rnd, cache=True)))
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
    rounds = round_rows(year, tid, division, sheets)
    ev = {
        "season": year, "tournament_id": tid, "division": division,
        "name": row["name"], "cls": row["cls"],
        "tier": event.get("FormattedTier") or event.get("Tier") or "",
        "start_date": row["start_date"], "end_date": row["end_date"],
        "location": event.get("Location") or "", "country": event.get("Country") or "",
        "time_zone": event.get("TimeZone") or "",
        "sheets": ";".join(str(r) for r, _ in sheets), "rounds": n_rounds,
        "entrants": len({r["pdga_number"] for r in rounds}), "captured": captured,
    }
    layouts = layout_rows(year, tid, event, sheets) if sheets else []
    return ev, layouts, rounds


def record(today: str | None = None, ctx=None) -> str:
    """The refresh hook: archive up to MAX_EVENTS_PER_RUN of the live season's
    banked event-divisions the archive does not hold yet. Returns a log line."""
    return _archive(config.SEASON, today or dt.date.today().isoformat(), MAX_EVENTS_PER_RUN, ctx)


def backfill(year: int, limit: int | None = None) -> str:
    """Archive a whole season by hand (`python -m dgpt.archive --season 2026`)."""
    return _archive(year, dt.date.today().isoformat(), limit)


def _archive(year: int, today: str, max_events: int | None, ctx=None) -> str:
    """Archive banked event-divisions the archive does not hold; a log line.

    An event-division with no sheet for that division is still recorded in
    events.csv (no sheets, no entrants), so it is not asked about again.
    """
    have = archived(year)
    todo = [(r, d) for r in season_events(year, ctx)
            if r.get("completed") and not r.get("placeholder")
            for d in ("MPO", "FPO")
            if r.get(d.lower()) and (int(r["tournament_id"]), d) not in have]
    folder = season_dir(year)
    known_layouts = {(int(r["tournament_id"]), int(r["layout_id"]))
                     for r in _read(folder / "layouts.csv")}
    done = n_rounds = 0
    for r, d in todo:
        if max_events is not None and done >= max_events:
            break
        try:
            ev, layouts, rounds = capture(r, d, year, today)
        except Exception as e:  # noqa: BLE001 - skip whole, retry next run
            print(f"  round archive: {r['tournament_id']} {d} skipped ({type(e).__name__}: {e})")
            continue
        new_layouts = [x for x in layouts
                       if (int(x["tournament_id"]), int(x["layout_id"])) not in known_layouts]
        known_layouts |= {(int(x["tournament_id"]), int(x["layout_id"])) for x in new_layouts}
        # the event row goes last: it is what marks the event-division done
        _append(folder / "layouts.csv", LAYOUT_FIELDS, new_layouts)
        _append(folder / "rounds.csv", ROUND_FIELDS, rounds)
        _append(folder / "events.csv", EVENT_FIELDS, [ev])
        done += 1
        n_rounds += len(rounds)
    if not done:
        return "round archive: nothing new"
    left = len(todo) - done
    return (f"round archive: {done} event-divisions archived ({n_rounds} player-rounds)"
            + (f", {left} left" if left > 0 else ""))


def main() -> None:
    ap = argparse.ArgumentParser(description="Archive banked events' round sheets.")
    ap.add_argument("--season", type=int, default=config.SEASON,
                    help="the season to archive (default: the live one)")
    ap.add_argument("--max", type=int, default=None,
                    help="stop after this many event-divisions (default: all)")
    args = ap.parse_args()
    print(backfill(args.season, args.max))


if __name__ == "__main__":
    main()
