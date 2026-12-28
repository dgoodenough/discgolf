"""Build the season's points-eligible schedule, the way its season spec says.

Two modes (data/seasons/<year>.json, `schedule.mode`):

- **pdga_listing** (2026). The PDGA listing is the schedule. Elite Series
  events are tier=ES with the class encoded in the event name (DGPT- /
  DGPT+ / DGPT Playoffs / Powerball Cup / Doubles); Pro Majors are tier=M,
  kept only if the spec's id allowlist names them; JomezPro stops are A-tier
  listings carrying 'JomezPro' in the name. Kept exactly as it ran all
  2026 season, for the 2026 spec.
- **calendar** (2027 on). The DGPT's own calendar (`calendar_csv`, sourced
  from dgpt.com/schedule) is the schedule: names, dates, classes and the
  JomezPro flag are its, never inferred from PDGA names (owner, notes/
  SEASON_ROLLOVER.md §5a item 4). The PDGA supplies only tournament ids,
  joined to calendar rows by date and name (`_link`). An event the PDGA has
  not created keeps a synthetic placeholder id until it appears: never
  fetched, never banked, and an invariant goes red if one starts
  unlinked. The listing is optional — without credentials the build
  degrades to the calendar's pinned ids plus every id a previous build
  linked (the tracked live CSV), and says so.
"""
from __future__ import annotations

import csv
import datetime as dt
import re

from . import config, live_api
from .pdga_api import PDGAClient

FIELDS = [
    "tournament_id", "name", "cls", "start_date", "end_date",
    "mpo", "fpo", "fpo_points", "completed",
]
# A calendar-built schedule also carries the calendar's short name (what the
# season spec's roles and qualifier lists match on), the participation group
# (us / eu / jomez, from the calendar's tour) and whether the id is a
# placeholder. load() reads either shape.
CALENDAR_FIELDS = FIELDS + ["short_name", "group", "placeholder", "calendar_id"]
_BOOL = ("mpo", "fpo", "fpo_points", "completed", "placeholder")


def _paths() -> None:
    from . import season
    global SCHEDULE_CSV
    SCHEDULE_CSV = config.DATA_DIR / season.current().schedule["live_csv"]


SCHEDULE_CSV = config.DATA_DIR / "schedule_2026.csv"
_paths()
config.on_season_change(_paths)


def classify_es(name: str, tournament_id: int) -> str:
    from . import season
    rules = season.current().schedule
    by_tid = rules.get("es_tid_rules") or {}
    if str(tournament_id) in by_tid:
        return by_tid[str(tournament_id)]
    for pattern, cls in rules.get("es_name_rules") or ():
        if re.search(pattern, name) if pattern.startswith("^") else pattern in name:
            return cls
    return "elite"


def build(client: PDGAClient | None = None) -> list[dict]:
    from . import season as _season
    if _season.current().mode == "calendar":
        return build_from_calendar(client)
    return _build_from_listing(client)


def _build_from_listing(client: PDGAClient | None = None) -> list[dict]:
    """The 2026 build, unchanged in behaviour: the PDGA listing is the schedule."""
    from . import season as _season
    rules = _season.current().schedule
    client = client or PDGAClient()
    season = config.SEASON
    rows: list[dict] = []
    listed: list[dict] = []   # every listing fetched, for the odds-only lookup

    es = client.events(tier="ES", start_date=f"{season}-01-01", end_date=f"{season}-12-31")
    listed += es
    for e in es:
        tid = int(e["tournament_id"])
        cls = classify_es(e["tournament_name"], tid)
        rows.append(_row(e, cls, mpo=True, fpo=True,
                         fpo_points=tid not in set(rules.get("fpo_no_points") or ())))

    majors = client.events(tier="M", start_date=f"{season}-01-01", end_date=f"{season}-12-31")
    listed += majors
    for e in majors:
        tid = int(e["tournament_id"])
        if tid in config.MAJOR_TIDS_MPO:
            rows.append(_row(e, "major", mpo=True, fpo=True, fpo_points=True))
        elif tid in config.MAJOR_TIDS_FPO:   # the USWDGC: FPO field only
            rows.append(_row(e, "major", mpo=False, fpo=True, fpo_points=True))
        # all other M-tier events (Am/Masters/Junior worlds, USDGC=XM) are non-points

    # JomezPro Series: A-tier listings carrying "JomezPro" in the name
    a_tier = client.events(tier="A", start_date=f"{season}-01-01", end_date=f"{season}-12-31")
    listed += a_tier
    jomez = [
        e for e in a_tier
        if rules["jomez_name"] in e["tournament_name"]
        # the Finale awards no points
        and not any(x in e["tournament_name"] for x in rules.get("jomez_exclude") or ())
    ]
    for e in jomez:
        rows.append(_row(e, "jomez", mpo=True, fpo=True, fpo_points=True))

    rows.sort(key=lambda r: r["start_date"])
    _write(rows, FIELDS)

    # The no-points events whose live odds the Event odds tab carries. A
    # separate file, so nothing that reads the points schedule ever sees them.
    from . import sideodds
    sideodds.build(listed, client)
    return rows


def _write(rows: list[dict], fields: list[str]) -> None:
    SCHEDULE_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(SCHEDULE_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


# ------------------------------------------------------------ calendar mode

def load_calendar(spec=None) -> list[dict]:
    """The season's DGPT calendar rows that belong in the points schedule.

    EuroTour-only rows (A-tiers, European Championships, national weekend)
    award no DGPT points and are left out; `tour` both/dgpt stay.
    """
    from . import season as _season
    spec = spec or _season.current()
    rules = spec.schedule
    path = config.DATA_DIR / rules["calendar_csv"]
    tours = set(rules.get("tours") or ("dgpt", "both"))
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["tour"] not in tours:
                continue
            if r["cls"] not in (*_season.POINTS_CLASSES, "championship"):
                continue
            out.append(r)
    return sorted(out, key=lambda r: (r["start_date"], int(r["event_id"])))


def _tokens(name: str) -> set[str]:
    import unicodedata
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    drop = {"the", "at", "of", "open", "dgpt", "pdga", "presented", "by", "x", "and", "-",
            "jomezpro", "2027", "2026", "disc", "golf", "championship", "championships"}
    return {t for t in re.findall(r"[a-z0-9]+", s) if t not in drop}


_TIERS_BY_CLS = {
    "elite": ("ES",), "elite_plus": ("ES",), "doubles": ("ES",), "playoff": ("ES",),
    "championship": ("ES",), "jomez": ("A",), "major": ("M", "XM"),
}


def _link(cal: dict, listed: list[dict], window: int) -> tuple[dict | None, str]:
    """The one PDGA listing that is this calendar event, or (None, why).

    Joined by date first (a listing starting within `window` days of the
    calendar's start), then by name: the candidate sharing the most name
    tokens wins, and a tie between two different events is reported rather
    than guessed — picking the Pro-Am side event (Tulsa Open 109620 beside
    Tulsa Open at POSTOAK 109619) would bank somebody else's results.
    """
    start = dt.date.fromisoformat(cal["start_date"])
    want = _tokens(cal["name"]) | _tokens(cal.get("short_name", ""))
    # the PDGA tiers a calendar class can be listed under: a DGPT event is
    # Elite Series, a JomezPro stop an A-tier, a major M (the USDGC XM). A
    # local A-tier on a DGPT weekend sharing a word with it ("Cascade") must
    # never be linked: its results would be banked as the DGPT event's.
    tiers = _TIERS_BY_CLS.get(cal.get("cls"))
    need = max(1, (len(want) + 1) // 2)   # at least half the calendar name's words
    near = []
    for e in listed:
        try:
            d = dt.date.fromisoformat(e["start_date"])
        except (KeyError, ValueError):
            continue
        if abs((d - start).days) > window:
            continue
        if tiers and e.get("_tier") and e["_tier"] not in tiers:
            continue
        got = _tokens(e.get("tournament_name", ""))
        score = len(want & got)
        if score >= need:
            near.append((score, -abs((d - start).days), e))
    if not near:
        return None, "not listed yet"
    near.sort(key=lambda t: (t[0], t[1]), reverse=True)
    if len(near) > 1 and near[0][:2] == near[1][:2] and \
            int(near[0][2]["tournament_id"]) != int(near[1][2]["tournament_id"]):
        ids = ", ".join(f"{int(e['tournament_id'])} {e.get('tournament_name')}" for _, _, e in near[:3])
        return None, f"ambiguous ({ids}) — pin pdga_id in the calendar"
    return near[0][2], "linked"


def _previous_ids() -> dict[int, int]:
    """calendar_id -> PDGA id from the last build's tracked output."""
    try:
        return {int(r["calendar_id"]): r["tournament_id"] for r in load()
                if r.get("calendar_id") and not r.get("placeholder")}
    except Exception:  # noqa: BLE001 - no previous build is a normal first run
        return {}


def build_from_calendar(client: PDGAClient | None = None) -> list[dict]:
    """The points schedule from the season's calendar, PDGA ids linked in."""
    from . import season as _season
    spec = _season.current()
    rules = spec.schedule
    season = config.SEASON
    listed: list[dict] = []
    try:
        client = client or PDGAClient()
        for tier in rules.get("tiers") or ():
            listed += [{**e, "_tier": tier} for e in
                       client.events(tier=tier, start_date=f"{season}-01-01",
                                     end_date=f"{season}-12-31")]
    except Exception as e:  # noqa: BLE001 - the calendar is authoritative; ids can wait
        client = None
        print(f"::warning::PDGA event listing unavailable ({type(e).__name__}: {e}) — "
              "building the schedule from the calendar's pinned ids and the last build's links")
    prev = _previous_ids()
    window = int(rules.get("match_window_days") or 4)
    no_fpo = {str(x) for x in rules.get("fpo_no_points") or ()}
    by_id = {int(e["tournament_id"]): e for e in listed}
    rows = []
    for cal in load_calendar(spec):
        cid = int(cal["event_id"])
        pinned = int(cal["pdga_id"]) if (cal.get("pdga_id") or "").strip() else None
        e, why = (None, "")
        if pinned:
            e, why = by_id.get(pinned), "pinned"
        elif listed:
            e, why = _link(cal, listed, window)
        tid = pinned or (int(e["tournament_id"]) if e else None) or prev.get(cid)
        if e is None and listed and not pinned:
            if prev.get(cid):
                why = "kept from the last build"
            elif why != "not listed yet":
                print(f"::warning::{cal['name']}: {why}")
        placeholder = tid is None
        listing = {
            "tournament_id": tid or cid,
            # the calendar's name, not the PDGA's: the DGPT schedule is newer
            # (MVP Open -> The Classic at Maple Hill) and the page shows it
            "tournament_name": cal["name"],
            "start_date": (e or {}).get("start_date") or cal["start_date"],
            "end_date": (e or {}).get("end_date") or cal["end_date"],
        }
        fpo = cal["fpo"] == "True"
        row = _row(listing, cal["cls"], mpo=cal["mpo"] == "True", fpo=fpo,
                   fpo_points=fpo and not ({str(cid), str(tid)} & no_fpo),
                   placeholder=placeholder)
        row.update({
            "short_name": cal["short_name"],
            "group": "jomez" if cal["cls"] == "jomez"
            else "eu" if cal["tour"] in ("eurotour", "both") else "us",
            "placeholder": placeholder,
            "calendar_id": cid,
        })
        rows.append(row)
    rows.sort(key=lambda r: (r["start_date"], r["calendar_id"]))
    linked = sum(1 for r in rows if not r["placeholder"])
    print(f"  calendar: {len(rows)} points events, {linked} with PDGA ids, "
          f"{len(rows) - linked} placeholders")
    _write(rows, CALENDAR_FIELDS)
    from . import sideodds
    sideodds.build(listed, client)
    return rows


def live_events(rows: list[dict] | None = None) -> list[dict]:
    """Points events currently in progress.

    An event stays "live" for one grace day past its end date until a refresh
    has marked it completed. Sunday final rounds in US time zones finish after
    00:00 UTC (6pm CDT = 23:00Z), so a purely date-based window shuts the live
    loop down mid-final-round: Ledgestone 2026 froze on the second-to-last
    hole at 23:17Z and nothing recomputed until the Monday cron (the site
    showed the winner at 23% all night). With the grace day the loop keeps
    polling across the UTC rollover; the first refresh after the last scores
    post banks the event, commits completed=True, and the window closes.
    """
    rows = rows if rows is not None else load()
    today = dt.date.today()
    out = []
    for r in rows:
        if r.get("placeholder"):
            continue   # no PDGA event behind it: nothing to watch
        start = dt.date.fromisoformat(r["start_date"])
        end = dt.date.fromisoformat(r["end_date"])
        if start <= today <= end:
            out.append(r)
        elif end < today <= end + dt.timedelta(days=1) and not r["completed"]:
            out.append(r)
    return out


def starting_soon(rows: list[dict] | None = None) -> list[dict]:
    """Points events that start tomorrow (UTC), so the live loop can be up and
    waiting before the first tee shot.

    Nothing but GitHub's cron starts the loop, and from late October to
    December 2026 it left gaps of 6.5 hours in the middle and 26 at worst.
    Play starts 12 hours or more into the first day, so the day before gives
    it 36 hours to fire once.
    """
    rows = rows if rows is not None else load()
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    return [r for r in rows if not r.get("placeholder")
            and dt.date.fromisoformat(r["start_date"]) == tomorrow]


def load(path=None) -> list[dict]:
    """The points schedule on disk: the live season's, or the file at `path`."""
    with open(path or SCHEDULE_CSV, newline="", encoding="utf-8") as f:
        rows = []
        for r in csv.DictReader(f):
            r["tournament_id"] = int(r["tournament_id"])
            for k in _BOOL:
                if k in r:
                    r[k] = r[k] == "True"
            if r.get("calendar_id"):
                r["calendar_id"] = int(r["calendar_id"])
            rows.append(r)
        return rows


def _utc_now() -> dt.datetime:  # seam so tests can pin the grace-night clock
    return dt.datetime.now(dt.timezone.utc)


def _row(e: dict, cls: str, *, mpo: bool, fpo: bool, fpo_points: bool,
         placeholder: bool = False) -> dict:
    tid = int(e["tournament_id"])
    today = dt.date.today()
    start = dt.date.fromisoformat(e["start_date"])
    listed_end = dt.date.fromisoformat(e["end_date"])
    # an authorized overrun (config.END_DATE_EXTENSIONS) moves every calendar
    # rule below — "completed" by date, the grace night, and live_events()
    end = max(listed_end, dt.date.fromisoformat(config.END_DATE_EXTENSIONS.get(tid, e["end_date"])))
    completed = end < today and not placeholder
    # In progress: an event may finish before its end date passes. Grace
    # night: the reverse — a US Sunday finish runs past 00:00 UTC, and banking
    # on the date alone would cache a mid-final-round sheet as the permanent
    # result (final_results caches once the end date passes). In both cases
    # the scoreboard outranks the calendar. The grace override stops at 06:00
    # UTC — by then even a west-coast night finish is long done — so a player
    # abandoned mid-round without a WD marker (which reads as "still playing"
    # forever) can only delay banking a few hours, not past the Monday cron.
    in_grace_night = (
        end < today <= end + dt.timedelta(days=1) and _utc_now().hour < 6
    )
    if placeholder:
        # No PDGA event to ask, and nothing to bank: a placeholder that has
        # reached its dates is an invariant violation, never a result.
        pass
    elif start <= today and (not completed or in_grace_night):
        try:
            completed = live_api.event_complete(tid)
        except Exception:
            pass  # keep the date-based answer
    return {
        "tournament_id": tid,
        "name": e["tournament_name"],
        "cls": cls,
        "start_date": e["start_date"],
        # The extension is kept only while it is doing something: once the
        # event is finished its real end date stands, so a finished event
        # does not read as live through a Monday it never needed.
        "end_date": (listed_end if completed else end).isoformat(),
        "mpo": mpo,
        "fpo": fpo,
        "fpo_points": fpo_points,
        "completed": completed,
    }
