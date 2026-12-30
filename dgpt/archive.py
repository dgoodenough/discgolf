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
    event_ratings.csv
                  one row per (event, division, player): the rating they held
                  at the event, from its PDGA results page

Two ratings, deliberately apart. rounds.csv's `rating` is what live scoring
shows when the sheet is read, which is the player's rating on the day of
capture: for a season backfilled later (2025 and 2026 both were, in December
2026) that is a rating from after the event, which knows how the player went
on to play. event_ratings.csv is the rating the PDGA rated the event with,
read from the results page, and is the one to model with.

It is the research record. The forecast reads it back only while the
live score model carries the rating's lag (dgpt/record.py). Rows are keyed so
they join on their own: rounds to layouts on
(tournament_id, layout_id), to events on (tournament_id, division).

When it runs. refresh.capture() archives every event-division the schedule has
banked and the archive does not hold yet, a few per run. A past season is
backfilled by hand, since live scoring still serves finished events:

    python -m dgpt.archive --season 2026              # a season the pipeline ran
    python -m dgpt.archive --season 2025 --discover   # one it never did

A season the pipeline never ran has no schedule file and no season spec, so
`--discover` builds its event list from PDGA's public event search (Elite
Series, majors, the USDGC), classifies each event by name, takes its dates and
divisions from live scoring, and writes data/archive/<season>/schedule.csv,
which the archive reads from then on.

Additive capture: a failure never costs the forecast its publish, and an
event-division whose sheets cannot all be read is skipped whole and retried on
the next run, never written in part.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import re
import time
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

RATING_FIELDS = ["season", "tournament_id", "division", "pdga_number", "rating", "captured"]
EVENT_PAGE = "https://www.pdga.com/tour/event/{tid}"
PAGE_PAUSE = 1.0     # seconds between results pages in a by-hand backfill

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


def continent(event: dict) -> str:
    """An events.csv row's continent, from its time zone. Live scoring has no
    zone for events before 2024 (and a few since), so those go by country: all
    of them were in North America or Europe."""
    zone, country = event.get("time_zone") or "", event.get("country") or ""
    if "/" in zone:
        return zone.split("/")[0]
    return "" if not country else "America" if country in ("United States", "Canada") else "Europe"


def season_events(year: int, ctx=None) -> list[dict]:
    """A season's points events and odds-only events, as its schedule files say.

    A season with no spec (one the pipeline never ran) is read from its own
    discovered list, data/archive/<season>/schedule.csv (see discover)."""
    if year == config.SEASON:
        return (ctx.schedule + ctx.side) if ctx else schedule.load() + sideodds.load()
    try:
        spec = season.load(year)
    except season.SeasonError:
        own = season_dir(year) / "schedule.csv"
        return schedule.load(own) if own.exists() else []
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
    banked event-divisions the archive does not hold yet, then the at-event
    ratings of as many events. Returns a log line."""
    today = today or dt.date.today().isoformat()
    return "; ".join((_archive(config.SEASON, today, MAX_EVENTS_PER_RUN, ctx),
                      rate(config.SEASON, today, MAX_EVENTS_PER_RUN)))


def backfill(year: int, limit: int | None = None) -> str:
    """Archive a whole season by hand (`python -m dgpt.archive --season 2026`)."""
    today = dt.date.today().isoformat()
    return "; ".join((_archive(year, today, limit), rate(year, today, limit, pause=PAGE_PAUSE)))


# ------------------------------------------------------------ at-event ratings

def event_ratings(tid: int) -> dict[str, dict[int, int]]:
    """{division: {pdga: rating at the event}} from the event's results page.

    The page lists every division; each division's table follows its "View
    hole scores" link (/live/event/<tid>/<division>), and every row carries
    the player's number and the rating the event was rated with
    (`player-rating`, marked `propagator` when it helped rate the rounds).
    """
    page = live_api._fetch_page(EVENT_PAGE.format(tid=tid))
    tables = list(re.finditer(r'<table[^>]*class="results', page))
    out: dict[str, dict[int, int]] = {}
    for k, m in enumerate(tables):
        head = page[tables[k - 1].end() if k else 0: m.start()]
        divs = re.findall(rf'/live/event/{tid}/(\w+)"', head)
        if not divs:
            continue
        body = page[m.start(): tables[k + 1].start() if k + 1 < len(tables) else len(page)]
        rows = re.findall(r'<td class="pdga-number">(\d+)</td>\s*'
                          r'<td[^>]*class="player-rating[^"]*"[^>]*>(\d+)</td>', body)
        out[divs[-1]] = {int(p): int(r) for p, r in rows}
    return out


def rate(year: int, today: str, max_events: int | None = None, pause: float = 0.0) -> str:
    """Add at-event ratings for archived event-divisions that have none; a log line.

    One results page per event serves both divisions; doubles events are
    left out (their tables are teams). A division the page
    has no table for gets a marker row (no player), so it is not asked about
    again. A table that names fewer than half the archived players is taken
    for changed markup: nothing is written and the event is retried.
    """
    folder = season_dir(year)
    have = {(int(r["tournament_id"]), r["division"]) for r in _read(folder / "event_ratings.csv")}
    scored: dict[tuple[int, str], set[int]] = {}
    for r in _read(folder / "rounds.csv"):
        if r["status"] == "scored":
            scored.setdefault((int(r["tournament_id"]), r["division"]), set()).add(int(r["pdga_number"]))
    need: dict[int, list[str]] = {}
    for e in _read(folder / "events.csv"):
        key = (int(e["tournament_id"]), e["division"])
        # a doubles page lists teams, not players; the lab leaves doubles out
        if e["sheets"] and e["cls"] != "doubles" and key not in have:
            need.setdefault(key[0], []).append(key[1])
    done = n = 0
    for tid, divs in need.items():
        if max_events is not None and done >= max_events:
            break
        if done and pause:
            time.sleep(pause)
        try:
            page = event_ratings(tid)
        except Exception as e:  # noqa: BLE001 - never fatal, retried next run
            print(f"  event ratings: {tid} skipped ({type(e).__name__}: {e})")
            continue
        rows = []
        for d in divs:
            got = page.get(d)
            if got is None:
                rows.append({"season": year, "tournament_id": tid, "division": d,
                             "pdga_number": "", "rating": "", "captured": today})
                continue
            players = scored.get((tid, d), set())
            if players and len(players & set(got)) < 0.5 * len(players):
                print(f"  event ratings: {tid} {d} names {len(players & set(got))} of "
                      f"{len(players)} archived players; markup changed? skipped")
                continue
            rows += [{"season": year, "tournament_id": tid, "division": d, "pdga_number": p,
                      "rating": r, "captured": today} for p, r in sorted(got.items())]
        _append(folder / "event_ratings.csv", RATING_FIELDS, rows)
        done += 1
        n += sum(1 for r in rows if r["pdga_number"] != "")
    if not done:
        return "event ratings: nothing new"
    return f"event ratings: {done} events, {n} player ratings"


def ratings_at_events(year: int) -> dict[tuple[int, str], dict[int, int]]:
    """{(tournament_id, division): {pdga: rating at the event}} for one season."""
    out: dict[tuple[int, str], dict[int, int]] = {}
    for r in _read(season_dir(year) / "event_ratings.csv"):
        key = (int(r["tournament_id"]), r["division"])
        out.setdefault(key, {})
        if r["pdga_number"]:
            out[key][int(r["pdga_number"])] = int(r["rating"])
    return out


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


# ------------------------------------------------- a season the pipeline never ran

SEARCH = ("https://www.pdga.com/tour/search?date_filter%5Bmin%5D%5Bdate%5D={y}-01-01"
          "&date_filter%5Bmax%5D%5Bdate%5D={y}-12-31&Tier%5B%5D={tier}&page={page}")
SEARCH_TIERS = ("ES", "M", "XM")
# Pro events only: these never belong in a pro season's archive
SKIP_NAMES = ("Match Play", "Masters", "Amateur", "Junior", "Collegiate")


def classify(name: str, tier: str) -> str | None:
    """A searched event's class, by its name (the 2026 pdga_listing rules), or
    None to leave it out. The USDGC carried no DGPT points before 2027."""
    if any(s in name for s in SKIP_NAMES):
        return None
    if tier == "XM":
        return "odds_only" if "United States Disc Golf Championship" in name else None
    if tier == "M":
        return "major"
    if "Doubles" in name:
        return "doubles"
    # 2024 called its finale plain "DGPT Championship"
    if ("Pro Tour Championship" in name or "Powerball Cup" in name
            or name.startswith("DGPT Championship")):
        return "championship"
    if name.startswith("DGPT Playoffs"):
        return "playoff"
    if name.startswith(("DGPT+", "DGPT +", "DGPT Elite+")):     # the last is 2023's spelling
        return "elite_plus"
    return "elite" if name.startswith("DGPT") else None


def _search(year: int, tier: str) -> list[tuple[int, str, str]]:
    """(tournament id, name, class) rows of PDGA's public event search."""
    import html
    import re
    out, seen = [], set()
    for page in range(5):
        raw = live_api._fetch_page(SEARCH.format(y=year, tier=tier, page=page))
        found = 0
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", raw, re.S):
            m = re.search(r'href="/tour/event/(\d+)">([^<]+)</a>', row)
            if not m or int(m.group(1)) in seen:
                continue
            cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                     for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            seen.add(int(m.group(1)))
            found += 1
            out.append((int(m.group(1)), html.unescape(m.group(2)).strip(),
                        next((c for c in cells if c in ("Pro", "Pro-Am", "Am")), "")))
        if not found:
            break
    return out


def discover(year: int) -> list[dict]:
    """Build and write data/archive/<year>/schedule.csv; returns its rows.

    Dates and divisions come from live scoring, the source the cards will be
    read from; an event live scoring does not have is left out and named.
    """
    rows = []
    for tier in SEARCH_TIERS:
        for tid, name, klass in _search(year, tier):
            cls = classify(name, tier)
            if cls is None or klass == "Am":
                continue
            try:
                ev = live_api.fetch_event(tid, cache=True)
            except Exception as e:  # noqa: BLE001 - say which, keep going
                print(f"  {tid} {name}: not on live scoring ({type(e).__name__}), left out")
                continue
            divs = {d.get("Division") for d in ev.get("Divisions") or []}
            if cls != "doubles" and "MPO" in divs:
                # a team event that is not named as one would be graded as singles
                first = live_api.fetch_round(tid, "MPO", 1, cache=True).get("scores") or []
                if any(s.get("Teammates") for s in first):
                    cls = "doubles"
            rows.append({
                "tournament_id": tid, "name": name, "cls": cls,
                "start_date": ev.get("StartDate"), "end_date": ev.get("EndDate"),
                "mpo": "MPO" in divs, "fpo": "FPO" in divs,
                "fpo_points": "FPO" in divs and cls not in ("odds_only",),
                "completed": True,
            })
    rows.sort(key=lambda r: (r["start_date"], r["tournament_id"]))
    path = season_dir(year) / "schedule.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=schedule.FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return rows


# ------------------------------------------------------------ is it all here?

GRACE = 14                    # days after an event ends for its records to arrive


def gaps(year: int, today: str, ctx=None) -> list[str]:
    """What a finished event should have left in the archive and has not: its cards,
    the rating each player held, par and length for each layout, and the throws. The lab
    refits and retests every part of the score model from these
    (notes/MODEL_IDEAS.md §17), and a season nobody noticed was missing cannot always be
    read back later."""
    folder, out = season_dir(year), []
    of = lambda name: {(int(r["tournament_id"]), r["division"]) for r in _read(folder / name)}
    held, rated, thrown = {(int(e["tournament_id"]), e["division"]): e for e in _read(folder / "events.csv")}, \
        of("event_ratings.csv"), of("throws.csv")
    laid_out: dict[int, set[str]] = {}
    for x in _read(folder / "layouts.csv"):
        if x["hole_pars"] and x["hole_lengths"]:
            laid_out.setdefault(int(x["tournament_id"]), set()).add(x["layout_id"])
    played: dict[tuple[int, str], set[str]] = {}
    for r in _read(folder / "rounds.csv"):
        if r["status"] == "scored":
            played.setdefault((int(r["tournament_id"]), r["division"]), set()).add(r["layout_id"])
    before = (dt.date.fromisoformat(today) - dt.timedelta(days=GRACE)).isoformat()
    for r in season_events(year, ctx):
        if not r.get("completed") or r.get("placeholder") or r["end_date"] > before:
            continue
        for d in ("MPO", "FPO"):
            key = int(r["tournament_id"]), d
            if not r.get(d.lower()):
                continue
            if key not in held:
                out.append(f"{key[0]} {d} {r['name']}: not archived")
                continue
            if key not in played:                       # no such division there
                continue
            lost = [what for what, gone in (
                ("at-event ratings", held[key]["cls"] != "doubles" and key not in rated),
                ("throws", key not in thrown),
                ("pars or lengths", not played[key] <= laid_out.get(key[0], set()))) if gone]
            if lost:
                out.append(f"{key[0]} {d} {r['name']}: no {', '.join(lost)}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Archive banked events' round sheets.")
    ap.add_argument("--season", type=int, default=config.SEASON,
                    help="the season to archive (default: the live one)")
    ap.add_argument("--max", type=int, default=None,
                    help="stop after this many event-divisions (default: all)")
    ap.add_argument("--discover", action="store_true",
                    help="first build the season's event list from PDGA's public search")
    ap.add_argument("--check", action="store_true",
                    help="only say what finished events are missing; exit 1 if anything is")
    args = ap.parse_args()
    if args.check:
        missing = gaps(args.season, dt.date.today().isoformat())
        for line in missing:
            print(f"::error::research archive: {line}")
        if missing:
            raise SystemExit(1)
        print(f"research archive: nothing missing for {args.season}")
        return
    if args.discover:
        found = discover(args.season)
        print(f"discovered {len(found)} events -> {season_dir(args.season) / 'schedule.csv'}")
    print(backfill(args.season, args.max))


if __name__ == "__main__":
    main()
