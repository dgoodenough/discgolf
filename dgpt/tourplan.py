"""The 2027 driving-tour planner: schedule, venues, and real road times.

Usage:
    python -m dgpt.tourplan            # fetch schedule, geocode new towns, route, export
    python -m dgpt.tourplan --export   # export only, from the tracked data (offline)

This is a one-shot builder, not a stage of the live run. Everything that
touches the network happens here, by hand, and lands in tracked files under
data/tourplan/:

  events_2027.csv     the PDGA's published 2027 Major / Elite / A-tier table
                      (pdga.com/news/2027schedule), normalised. Only its
                      A-tiers are used: the DGPT stops and the majors come
                      from the season's own calendar (below).
  venues.csv          one row per town, with coordinates (OpenStreetMap
                      Nominatim). A row is only ever added, never re-fetched,
                      so a hand-corrected coordinate stays corrected.
  drive_minutes_eu.json  the same matrix (below) for the European venues, which
                      only the page's Fly + rental mode reaches
  drive_minutes.json  the town-to-town road-time matrix (OSRM, OpenStreetMap
                      data), in whole minutes

The DGPT stops, the majors, the playoffs and the Cup are not taken from that
scrape. They come from the forecast's own 2027 calendar, data/schedule_2027.csv
(dgpt.com/schedule: the names, dates and classes the DGPT publishes), with the
PDGA ids and dates the daily refresh links in from data/schedule_live_2027.csv.
That calendar is kept current for the forecast anyway, and it is ahead of the
PDGA's table on renames (the MVP Open is now The Classic at Maple Hill).

`export()` reads only those files and writes docs/data/tourplan.json, so the
refresh can call it every run at no network cost and with no way to wedge the
publish: a missing or broken file just leaves the last published bundle up.
The one optional input is the PDGA event history the Am planner's pull keeps
in data/cache (dgpt/repeats.py): with it, the bundle also carries the A-tiers
likely to repeat in 2027 that are not on the PDGA's table yet, for the tab's
"+ Likely repeats" mode. Without it, the mode is simply absent, as it is once
the PDGA's A-tier schedule for the year is out (December: repeats.locked).

The search itself — best home base, best trip — runs in the browser
(docs/js/tourplan.js), because every slider position is a different question
and the whole problem is a few million additions.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request

from . import config, lands

SEASON = 2027
SOURCE_URL = "https://www.pdga.com/news/2027schedule"
TOURPLAN_DIR = config.DATA_DIR / "tourplan"
EVENTS_CSV = TOURPLAN_DIR / "events_2027.csv"
VENUES_CSV = TOURPLAN_DIR / "venues.csv"
DRIVE_JSON = TOURPLAN_DIR / "drive_minutes.json"
DRIVE_EU_JSON = TOURPLAN_DIR / "drive_minutes_eu.json"
BUNDLE = config.REPO_ROOT / "docs" / "data" / "tourplan.json"

# A generic client name. Nominatim's policy asks for an identifying
# User-Agent; the project URL identifies us without putting anyone's address
# into a request.
UA = {"User-Agent": "dgpt-forecast-tourplan/1.0 (+https://github.com/dgoodenough/discgolf)"}
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OSRM = "https://router.project-osrm.org/table/v1/driving/"
# The public OSRM server caps a table request at 100 coordinates in total.
OSRM_BLOCK = 50

# Everything a pro can drive to from the US. The 2027 table has nothing in
# Mexico or further south; listed so an event there is picked up if one appears.
DRIVABLE = {"USA", "Canada", "Mexico"}
# Where a pro can fly to instead: the countries of the DGPT's and EuroTour's
# European events, with the codes the geocoder wants.
EUROPE = {"Norway": "no", "Sweden": "se", "Finland": "fi", "Estonia": "ee", "Latvia": "lv",
          "Lithuania": "lt", "Denmark": "dk"}
# No road between two venues: what the bundle's matrix says across the Atlantic.
NO_ROAD = 99999
EVENT_FIELDS = ["start", "end", "tier", "cls", "name", "location", "city",
                "region", "country", "cat", "mpo", "fpo", "wk"]

# Town spellings the geocoder can't place as written. Keyed on the town as
# the PDGA lists it; the value is what we ask Nominatim for instead.
CITY_ALIASES = {
    "Cranberry Twnshp": "Cranberry Township",
    "Greater Peoria": "Peoria",
    "Hartstelle": "Hartselle",          # PDGA typo
    "Marerro": "Marrero",               # PDGA typo
    "Rainer": "Rainier",                # PDGA typo
    "Jefferson Parish": "Metairie",     # Lafreniere Park
    "Mountain View County": "Didsbury",
    "Superior, WI/Duluth": "Duluth",    # listed as one town spanning the state line
}
# Venue not announced yet: nothing to route to, so the event is left out.
UNPLACED = {"TBD", "TBA", ""}

# The forecast's 2027 calendar, and the same calendar with PDGA ids linked in
# (dgpt/schedule.py's calendar mode, run by every refresh).
CALENDAR_CSV = config.DATA_DIR / f"schedule_{SEASON}.csv"
CALENDAR_LIVE_CSV = config.DATA_DIR / f"schedule_live_{SEASON}.csv"
CALENDAR_SOURCE = "https://www.dgpt.com/schedule/"
# Calendar class -> planner set. JomezPro stops are PDGA A-tiers, open
# without a tour card, so they sit with the A-tiers, and so do the EuroTour's.
# Not the European Championships or the national championships weekend: those
# are for European players.
CALENDAR_CAT = {"elite": "elite", "elite_plus": "elite", "doubles": "elite",
                "playoff": "elite", "championship": "elite",
                "major": "major", "jomez": "a", "et_a": "a"}
CALENDAR_TIER = {"elite": "ES", "major": "M", "a": "A"}
CA_PROVINCES = {"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"}
# A scraped A-tier is the calendar's JomezPro stop when it is on the same
# weekend in a town this close. Only JomezPro stops: a USDGC week also has
# Throw Pink at Rock Hill, and Charlotte is within 40 km of it.
SAME_EVENT_KM = 15

# Who may enter an event, where the PDGA's "class" column doesn't say. The
# published table under-labels restricted events: a women-only or juniors-only
# A-tier can be listed plain "Pro/Am". Keyed on the event name exactly as the
# PDGA lists it; `restrict` is one of fpo, mpo, juniors, masters, exclude.
OVERRIDES_CSV = TOURPLAN_DIR / "eligibility_overrides.csv"


# --------------------------------------------------------------- schedule

def parse_schedule(page: str, season: int = SEASON) -> list[dict]:
    """The event table on the PDGA schedule page, as normalised rows.

    The page is a news post with one six-column table: start, end, tier,
    class, name, location. Dates are "1-Jan" with no year. A layout change
    that leaves no rows is an error, not an empty schedule.
    """
    overrides = load_overrides()
    rows = []
    for tr in re.findall(r"<tr.*?</tr>", page, re.S):
        cells = [_text(c) for c in re.findall(r"<td.*?</td>", tr, re.S)]
        if len(cells) != 6:
            continue
        start, end, tier, cls, name, location = cells
        try:
            sd, ed = _date(start, season), _date(end, season)
        except ValueError:
            continue
        city, region, country = split_location(location)
        row = {"start": sd.isoformat(), "end": ed.isoformat(), "tier": tier,
               "cls": cls, "name": name, "location": location, "city": city,
               "region": region, "country": country}
        row.update(classify(row, overrides))
        row["wk"] = weekend_index(ed, season)
        rows.append(row)
    if len(rows) < 50:
        raise ValueError(f"schedule page parsed to {len(rows)} events; the layout has probably changed")
    return rows


def _text(cell: str) -> str:
    t = html.unescape(re.sub(r"<[^>]+>", "", cell))
    return t.replace("\xa0", " ").strip()


def _date(s: str, season: int) -> dt.date:
    return dt.datetime.strptime(f"{s.strip()}-{season}", "%d-%b-%Y").date()


def split_location(loc: str) -> tuple[str, str, str]:
    """'Charlotte, NC  USA' -> ('Charlotte', 'NC', 'USA').

    The PDGA separates the country with a run of spaces (non-breaking in the
    source). International rows are ragged — 'Krokhol,  Norway',
    'Ale Disc Golf Center, Sweden' — and come back with what they have.
    """
    parts = re.split(r"\s{2,}", loc.strip())
    if len(parts) >= 2:
        place, country = " ".join(parts[:-1]), parts[-1]
    else:
        m = re.match(r"(.*?)\s+(USA|Canada)$", loc.strip())
        place, country = (m.group(1), m.group(2)) if m else (loc.strip(), "")
    if "," in place:
        city, region = (p.strip() for p in place.rsplit(",", 1))
    else:
        city, region = place.strip(), ""
    if not country and region and not re.fullmatch(r"[A-Z]{2}", region):
        country, region = region, ""
    return city, region, country


def load_overrides() -> dict[str, str]:
    if not OVERRIDES_CSV.exists():
        return {}
    with open(OVERRIDES_CSV, newline="") as f:
        return {r["name"].strip(): r["restrict"].strip().lower()
                for r in csv.DictReader(f) if r.get("name") and not r["name"].startswith("#")}


def classify(row: dict, overrides: dict[str, str] | None = None) -> dict:
    """Which planner set an event belongs to, and who may play it.

    cat is 'elite' (DGPT Elite Series), 'major' (PDGA Majors and the USDGC)
    or 'a' (any A-tier, including the A/B and B/A splits). Anything else, or
    anything an open MPO / FPO pro can't enter, gets cat ''.

    Excluded on purpose: amateur-only, collegiate and junior events; the
    DGPT Companion events, which are explicitly non-MPO/FPO; and the masters
    events (US Masters, Masters Worlds), which are age-protected divisions,
    not the open ones this tab plans for. Masters is a known gap: a 40+ pro
    planning a masters tour would want those events and not the open ones,
    which needs a masters division here and on the page.

    Also excluded: anything with "Amateur" in its name or run by the NADGT
    (the amateur tour), whatever its class column says, and any event
    eligibility_overrides.csv restricts away from the open divisions.
    """
    tier, cls, name = row["tier"].upper(), row["cls"].lower(), row["name"]
    low = name.lower()
    out = {"cat": "", "mpo": False, "fpo": False}
    restrict = (overrides or {}).get(name.strip(), "")
    if ("am only" in cls or "collegiate" in cls or "junior" in cls
            or "non-mpo/fpo" in low or "masters" in low
            or "amateur" in low or "nadgt" in low
            or restrict in ("juniors", "masters", "exclude")):
        return out
    if tier == "ES":
        cat = "elite"
    elif tier in ("M", "XM"):
        cat = "major"
    elif "A" in tier.split("/"):
        cat = "a"
    else:
        return out
    # Exact matches: "MPO/FPO Only" contains both "mpo" and "fpo only", and a
    # substring test once read every Elite Series stop as women-only.
    mpo = fpo = True
    if cls == "mpo only" or restrict == "mpo":
        fpo = False
    if cls == "fpo only" or "women" in low or restrict == "fpo":
        mpo = False
    return {"cat": cat, "mpo": mpo, "fpo": fpo}


# Week 0 is the weekend of Sunday 3 Jan 2027.
def weekend_index(end: dt.date, season: int = SEASON) -> int:
    """Which weekend an event belongs to: the Sunday nearest its last day.

    Back-to-back means consecutive weekend indices. Keying on the nearest
    Sunday (not the ISO week) keeps a Tue–Sat Masters Worlds and a Fri–Mon
    holiday event on the weekend they are actually played.
    """
    jan1 = dt.date(season, 1, 1)
    first_sunday = jan1 + dt.timedelta(days=(6 - jan1.weekday()) % 7)
    return round((end - first_sunday).days / 7)


def fetch_schedule() -> list[dict]:
    req = urllib.request.Request(SOURCE_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return parse_schedule(r.read().decode("utf-8", "replace"))


def write_events(rows: list[dict]) -> None:
    TOURPLAN_DIR.mkdir(parents=True, exist_ok=True)
    with open(EVENTS_CSV, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=EVENT_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def load_scraped() -> list[dict]:
    """The PDGA table as scraped, every row re-classified."""
    with open(EVENTS_CSV, newline="") as f:
        rows = list(csv.DictReader(f))
    # Re-classified on every load, so an edit to the overrides file takes
    # effect at the next export without re-fetching the schedule.
    overrides = load_overrides()
    for r in rows:
        r.update(classify(r, overrides))
        r["wk"] = int(r["wk"])
    return rows


def split_calendar_location(loc: str) -> tuple[str, str, str]:
    """The calendar's 'Conyers, GA' / 'Milton, ON, Canada' / 'Nol, Sweden'.

    A bare two-letter region is a US state or a Canadian province. Spaces
    around a slash are dropped, so 'Lynchburg / Bedford County, VA' is the
    same town the PDGA table spells 'Lynchburg/Bedford County'.
    """
    parts = [re.sub(r"\s*/\s*", "/", p.strip()) for p in loc.split(",")]
    if len(parts) >= 3:
        return ", ".join(parts[:-2]), parts[-2], parts[-1]
    if len(parts) == 2:
        city, rest = parts
        if re.fullmatch(r"[A-Z]{2}", rest):
            return city, rest, "Canada" if rest in CA_PROVINCES else "USA"
        return city, "", rest
    return loc.strip(), "", ""


def load_calendar() -> list[dict]:
    """The DGPT's 2027 calendar as planner rows.

    Names, dates, classes and divisions are the calendar's. Where the daily
    refresh has linked a PDGA event (schedule_live_2027.csv), its id comes
    along — the page links the name — and so do its dates, which is the
    PDGA's word once the event exists.
    """
    linked = {}
    if CALENDAR_LIVE_CSV.exists():
        with open(CALENDAR_LIVE_CSV, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("calendar_id"):
                    linked[int(r["calendar_id"])] = r
    rows = []
    with open(CALENDAR_CSV, newline="", encoding="utf-8") as f:
        for c in csv.DictReader(f):
            cat = CALENDAR_CAT.get(c["cls"], "")
            city, region, country = split_calendar_location(c["location"])
            live = linked.get(int(c["event_id"]), {})
            pdga = None
            if live and live.get("placeholder") != "True":
                pdga = int(live["tournament_id"])
            elif (c.get("pdga_id") or "").strip():
                pdga = int(c["pdga_id"])
            start = live.get("start_date") or c["start_date"]
            end = live.get("end_date") or c["end_date"]
            rows.append({
                "start": start, "end": end, "tier": CALENDAR_TIER.get(cat, ""), "cls": c["cls"],
                "name": c["name"], "location": c["location"], "city": city, "region": region,
                "country": country, "cat": cat, "mpo": c["mpo"] == "True", "fpo": c["fpo"] == "True",
                "wk": weekend_index(dt.date.fromisoformat(end)), "pdga_id": pdga,
            })
    return rows


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    import math
    r = math.pi / 180
    h = (math.sin((b[0] - a[0]) * r / 2) ** 2
         + math.cos(a[0] * r) * math.cos(b[0] * r) * math.sin((b[1] - a[1]) * r / 2) ** 2)
    return 12742 * math.asin(math.sqrt(h))


def merge(scraped: list[dict], calendar: list[dict], venues: dict[str, dict]) -> list[dict]:
    """The calendar's events, plus the scraped table's other A-tiers.

    Every scraped Elite Series stop and major is dropped: the calendar is the
    authority on those, and a scraped one it lacks is a rename or a move, not
    a second event. A scraped A-tier is dropped when a calendar JomezPro stop
    is on the same weekend within SAME_EVENT_KM: the PDGA lists those as
    plain A-tiers, sometimes under an older name (the scrape's "Greater
    Atlanta Open" is PDGA event 109873, now the Cherry Blossom Open). The
    calendar has every European event too, so the scrape's are all dropped.
    """
    def at(r):
        v = venues.get(venue_key(r))
        return (v["lat"], v["lon"]) if v else None
    jomez = [(c, at(c)) for c in plannable(calendar) if c["cls"] == "jomez"]
    out = list(calendar)
    for r in scraped:
        if r["cat"] in ("elite", "major") or r["country"] in EUROPE:
            continue
        if r["cat"]:
            here = at(r)
            if here and any(r["wk"] == c["wk"] and there and _km(here, there) <= SAME_EVENT_KM
                            for c, there in jomez):
                continue
        out.append(r)
    return out


def load_events(venues: dict[str, dict] | None = None) -> list[dict]:
    """Every 2027 row the planner knows: the calendar merged into the scrape."""
    return merge(load_scraped(), load_calendar(), venues if venues is not None else load_venues())


def plannable(rows: list[dict]) -> list[dict]:
    """Events the planner offers: in a planner set, and drivable."""
    return [r for r in rows
            if r["cat"] and r["country"] in DRIVABLE and r["city"] not in UNPLACED]


def flyable(rows: list[dict]) -> list[dict]:
    """The European events: in play only when the page's trip flies."""
    return [r for r in rows if r["cat"] and r["country"] in EUROPE and r["city"] not in UNPLACED]


def venue_key(row: dict) -> str:
    return f"{row['city']}, {row['region']}, {row['country']}"


# ----------------------------------------------------------------- venues

def load_venues() -> dict[str, dict]:
    if not VENUES_CSV.exists():
        return {}
    with open(VENUES_CSV, newline="") as f:
        return {r["key"]: {**r, "lat": float(r["lat"]), "lon": float(r["lon"])}
                for r in csv.DictReader(f)}


def write_venues(venues: dict[str, dict]) -> None:
    TOURPLAN_DIR.mkdir(parents=True, exist_ok=True)
    with open(VENUES_CSV, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["key", "lat", "lon", "matched"], lineterminator="\n")
        w.writeheader()
        for k in sorted(venues):
            v = venues[k]
            w.writerow({"key": k, "lat": f"{v['lat']:.5f}", "lon": f"{v['lon']:.5f}",
                        "matched": v.get("matched", "")})


def _get_json(url: str, tries: int = 4):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.load(r)
        except Exception:  # noqa: BLE001 - retried, then re-raised
            if attempt == tries - 1:
                raise
            time.sleep(2 ** (attempt + 1))


def norm_city(s: str) -> str:
    """Without accents: Nominatim's front end has refused 'Pärnu' outright."""
    import unicodedata
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def geocode(row: dict) -> dict:
    """One town via Nominatim, checked against the state / province we asked for."""
    city = CITY_ALIASES.get(row["city"], row["city"]).split("/")[0].strip()
    if row["country"] in EUROPE:            # no region listed to check against
        q = urllib.parse.urlencode({"city": norm_city(city), "countrycodes": EUROPE[row["country"]],
                                    "format": "jsonv2", "limit": 1})
        for hit in _get_json(f"{NOMINATIM}?{q}"):
            return {"lat": float(hit["lat"]), "lon": float(hit["lon"]), "matched": hit.get("display_name", "")[:120]}
        raise LookupError(f"no geocode in {row['country']} for {row['city']!r}")
    cc = {"USA": "us", "Canada": "ca", "Mexico": "mx"}[row["country"]]
    q = urllib.parse.urlencode({"city": city, "state": row["region"], "countrycodes": cc,
                                "format": "jsonv2", "addressdetails": 1, "limit": 5})
    want = f"{cc.upper()}-{row['region']}"
    for hit in _get_json(f"{NOMINATIM}?{q}"):
        if hit.get("address", {}).get("ISO3166-2-lvl4") == want:
            return {"lat": float(hit["lat"]), "lon": float(hit["lon"]),
                    "matched": hit.get("display_name", "")[:120]}
    raise LookupError(f"no geocode in {want} for {row['city']!r}")


def ensure_venues(rows: list[dict]) -> dict[str, dict]:
    """Geocode every town not already in venues.csv; fail listing the misses."""
    venues = load_venues()
    missing, failed = {}, []
    for r in plannable(rows) + flyable(rows):
        k = venue_key(r)
        if k not in venues:
            missing.setdefault(k, r)
    for i, (k, r) in enumerate(sorted(missing.items())):
        try:
            venues[k] = geocode(r)
            print(f"  geocoded {k} -> {venues[k]['lat']:.3f},{venues[k]['lon']:.3f}")
        except Exception as e:  # noqa: BLE001 - collected and reported together
            failed.append(f"{k}: {e}")
        time.sleep(1.1)  # Nominatim: at most one request a second
        if i % 20 == 19:
            write_venues(venues)  # keep progress across a crash
    write_venues(venues)
    if failed:
        raise RuntimeError("could not geocode (add a row to data/tourplan/venues.csv by hand, or an alias):\n  "
                           + "\n  ".join(failed))
    return venues


# ----------------------------------------------------------------- routing

def build_matrix(keys: list[str], venues: dict[str, dict]) -> list[list[int]]:
    """Road minutes between every pair of towns, via OSRM, in blocks."""
    n = len(keys)
    m = [[-1] * n for _ in range(n)]
    blocks = [list(range(i, min(i + OSRM_BLOCK, n))) for i in range(0, n, OSRM_BLOCK)]
    for src in blocks:
        for dst in blocks:
            idx = src + [j for j in dst if j not in src]
            coords = ";".join(f"{venues[keys[i]]['lon']:.5f},{venues[keys[i]]['lat']:.5f}" for i in idx)
            pos = {g: p for p, g in enumerate(idx)}
            q = urllib.parse.urlencode({"sources": ";".join(str(pos[i]) for i in src),
                                        "destinations": ";".join(str(pos[j]) for j in dst),
                                        "annotations": "duration"})
            res = _get_json(f"{OSRM}{coords}?{q}")
            if res.get("code") != "Ok":
                raise RuntimeError(f"OSRM: {res.get('code')} {res.get('message', '')}")
            for a, i in enumerate(src):
                for b, j in enumerate(dst):
                    d = res["durations"][a][b]
                    m[i][j] = -1 if d is None else round(d / 60)
            time.sleep(1.0)
    return m


def ensure_matrix(rows: list[dict], venues: dict[str, dict], force: bool = False, path=None) -> dict:
    """The road times between every venue of `rows`, routed again only when the
    set of venues has changed."""
    path = path or DRIVE_JSON
    keys = sorted({venue_key(r) for r in rows})
    if path.exists() and not force:
        cur = json.loads(path.read_text())
        if cur.get("keys") == keys:
            return cur
    print(f"  routing {len(keys)} towns ({len(keys) ** 2} pairs) ...")
    out = {"keys": keys, "minutes": build_matrix(keys, venues),
           "source": "OSRM (router.project-osrm.org), OpenStreetMap data",
           "built": dt.date.today().isoformat()}
    unrouted = sum(v < 0 for row in out["minutes"] for v in row)
    if unrouted:
        print(f"  warning: {unrouted} pairs have no road route")
    path.write_text(json.dumps(out, separators=(",", ":")) + "\n")
    return out


# ------------------------------------------------------------------ export

# Likely repeats (dgpt/repeats.py): A-tiers held in 2025 and 2026 that are on
# neither the calendar nor the PDGA's table yet. One within this distance of a
# routed town is placed at that town; any other gets a venue of its own with
# estimated road times, marked `est` in the bundle.
LIKELY_SNAP_KM = 15
# The page's custom home hops to a routed town on a fit of legs this short.
NEAR_KM = 150
API_COUNTRY = {"United States": "USA", "Canada": "Canada", "Mexico": "Mexico"}


def _api_cls(cls: str) -> str:
    """The API's class ('Pro', 'Am', 'Pro-Am') in the PDGA table's words."""
    c = cls.strip().lower()
    return "Am only" if c == "am" else "Pro only" if "am" not in c else "Pro/Am"


def likely_eligible(e) -> dict | None:
    """A history event's planner set and divisions, or None if no open pro could
    play it or it isn't an A-tier (the calendar has every Elite stop and major)."""
    country = API_COUNTRY.get(e.country)
    if not country:
        return None
    c = classify({"tier": e.tier, "cls": _api_cls(e.cls), "name": e.name}, load_overrides())
    if c["cat"] != "a" or not (c["mpo"] or c["fpo"]):
        return None
    return {**c, "country": country}


def likely_events(rows: list[dict], venues: dict[str, dict], today: dt.date | None = None) -> list:
    """2027's likely A-tier repeats, from the PDGA history data/cache holds.

    Everything on the calendar or the PDGA's table counts as decided, so a
    series already listed (under any class, even Am only) is never predicted
    twice. Empty when the cache lacks either history year, and from the day
    the PDGA's A-tier schedule is final (repeats.locked)."""
    from . import repeats
    years = repeats.load_cached([SEASON - 2, SEASON - 1, SEASON])
    decided = []
    for r in rows:
        v = venues.get(venue_key(r))
        if v is None:
            continue
        decided.append(repeats.Ev(id=0, name=r["name"], tier=r["tier"], cls=r["cls"], status="listed",
                                  country=r["country"], city=r["city"], region=r["region"],
                                  lat=v["lat"], lon=v["lon"], start=dt.date.fromisoformat(r["start"]),
                                  end=dt.date.fromisoformat(r["end"]), tok=repeats.tokens(r["name"])))
    return repeats.predict(years, SEASON, today=today, decided=decided,
                           eligible=lambda e: likely_eligible(e) is not None)


def place_likely(likely: list, keys: list[str], venues: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    """Each likely event's venue: a routed town if one is near, else a new one.

    Returns (events, new venues), new venues indexed after the routed ones."""
    routed = [(i, venues[k]["lat"], venues[k]["lon"]) for i, k in enumerate(keys)]
    new: list[dict] = []
    events = []
    for x in likely:
        e = x.last
        here = (e.lat, e.lon)
        near = min(((_km(here, (lat, lon)), i) for i, lat, lon in routed), default=(9e9, -1))
        if near[0] <= LIKELY_SNAP_KM:
            v = near[1]
        else:
            got = next((len(keys) + j for j, nv in enumerate(new)
                        if _km(here, (nv["lat"], nv["lon"])) <= LIKELY_SNAP_KM), None)
            if got is None:
                new.append({"name": f"{e.city}, {e.region}".strip(", "), "lat": e.lat, "lon": e.lon, "est": 1})
                got = len(keys) + len(new) - 1
            v = got
        c = likely_eligible(e)
        events.append({"name": x.name, "start": x.start.isoformat(), "end": x.end.isoformat(),
                       "tier": e.tier, "cat": c["cat"], "mpo": c["mpo"], "fpo": c["fpo"],
                       "wk": weekend_index(x.end), "v": v, "id": e.id, "held": x.held, "likely": 1})
    events.sort(key=lambda r: (r["start"], r["name"]))
    return events, new


def extend_minutes(flat: list[int], points: list[tuple[float, float]], n_routed: int) -> list[int]:
    """The routed matrix grown to every venue: a pair with an unrouted venue
    takes the straight-line estimate the Am planner uses (dgpt/tourscan.py's
    fit to this matrix), and the same town (under a km) is no drive at all."""
    n = len(points)
    if n == n_routed:
        return flat
    from .tourscan import calibrate
    a, b, _ = calibrate()
    out = [0] * (n * n)
    for i in range(n):
        for j in range(n):
            if i < n_routed and j < n_routed:
                out[i * n + j] = flat[i * n_routed + j]
            elif i != j:
                d = _km(points[i], points[j])
                out[i * n + j] = 0 if d < 1 else round(a + b * d)
    return out


def add_europe(out_venues: list[dict], flat: list[int], drive_eu: dict, venues: dict[str, dict]) -> list[int]:
    """The European venues appended (marked `sea`) and the matrix grown to
    them: their own routed block, and NO_ROAD to and from everywhere else."""
    keys, old = drive_eu["keys"], len(out_venues)
    out_venues += [{"name": f"{k.split(', ')[0]}, {k.split(', ')[2]}", "lat": venues[k]["lat"],
                    "lon": venues[k]["lon"], "sea": 1, "land": lands.land(k.split(", ")[2])} for k in keys]
    n = len(out_venues)
    out = [NO_ROAD] * (n * n)
    for i in range(old):
        out[i * n:i * n + old] = flat[i * old:(i + 1) * old]
    for i, row in enumerate(drive_eu["minutes"]):
        for j, v in enumerate(row):
            out[(old + i) * n + old + j] = v if v >= 0 else NO_ROAD
    return out


def _event(r: dict, v: int) -> dict:
    e = {"name": r["name"], "start": r["start"], "end": r["end"],
         "tier": r["tier"], "cat": r["cat"], "mpo": r["mpo"], "fpo": r["fpo"], "wk": r["wk"], "v": v}
    if r.get("pdga_id"):
        e["id"] = int(r["pdga_id"])
    return e


def bundle(rows: list[dict], venues: dict[str, dict], drive: dict, likely: list | None = None,
           drive_eu: dict | None = None) -> dict:
    """The site's view: venues, the matrix (flat, row-major), and events.

    `likely` (repeats.Likely) become the `likely` events, which the page plays
    only in its "+ Likely repeats" mode; venues only they reach come after the
    routed ones, marked `est`, and the page offers them as homes only then.

    With `drive_eu`, the European events become the `europe` events, at venues
    after all of those: the page plays them only when the trip flies."""
    keys = drive["keys"]
    pos = {k: i for i, k in enumerate(keys)}
    events = []
    for r in plannable(rows):
        k = venue_key(r)
        if k not in pos:
            raise ValueError(f"{r['name']}: venue {k!r} is not in the drive-time matrix; rerun dgpt.tourplan")
        events.append(_event(r, pos[k]))
    events.sort(key=lambda e: (e["start"], e["name"]))
    n = len(keys)
    flat = [v for row in drive["minutes"] for v in row]
    if len(flat) != n * n:
        raise ValueError("drive-time matrix is not square")
    out_venues = [{"name": f"{k.split(', ')[0]}, {k.split(', ')[1]}",
                   "lat": venues[k]["lat"], "lon": venues[k]["lon"]} for k in keys]
    likely_ev, new = place_likely(likely or [], keys, venues)
    out_venues += new
    flat = extend_minutes(flat, [(v["lat"], v["lon"]) for v in out_venues], n)
    europe = []
    if drive_eu:
        at = {k: len(out_venues) + i for i, k in enumerate(drive_eu["keys"])}
        flat = add_europe(out_venues, flat, drive_eu, venues)
        for r in flyable(rows):
            if venue_key(r) not in at:
                raise ValueError(f"{r['name']}: venue {venue_key(r)!r} has no road times; rerun dgpt.tourplan")
            europe.append(_event(r, at[venue_key(r)]))
        europe.sort(key=lambda e: (e["start"], e["name"]))
    # The straight-line fits the page estimates with, for a home that is not
    # a routed town: `drive` for a whole leg, `near` (legs under 150 km) for
    # its hop to the nearest routed towns. Optional: the page has defaults.
    fits = {}
    try:
        from .tourscan import calibrate
        a, b_, _ = calibrate()
        na, nb, _ = calibrate(max_km=NEAR_KM)
        fits = {"drive": {"a": round(a, 2), "b": round(b_, 5)}, "near": {"a": round(na, 2), "b": round(nb, 5)}}
    except Exception:  # noqa: BLE001 - a fit is a nicety, never a failed export
        pass
    return {
        "meta": {
            "season": SEASON,
            "source": SOURCE_URL,
            "calendar": CALENDAR_SOURCE,
            "routing": drive.get("source", ""),
            "routed": drive.get("built", ""),
            "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "n_venues": len(out_venues),
            "n_routed": n,
            **fits,
            "likely": {"n": len(likely_ev), "held": sorted({y for e in likely_ev for y in e["held"]}),
                       "rule": "A-tiers held the two previous years that are not on the 2027 schedule yet; "
                               "dates are last year's moved to the same weekend"},
        },
        "venues": out_venues,
        "minutes": flat,
        "events": events,
        "likely": likely_ev,
        "europe": europe,
    }


def export(today: dt.date | None = None) -> str:
    """Write docs/data/tourplan.json from the tracked files. No network.

    The likely repeats read data/cache (the Am planner's pull); any trouble
    there costs only them."""
    venues = load_venues()
    rows = load_events(venues)
    drive = json.loads(DRIVE_JSON.read_text())
    note = ""
    try:
        likely = likely_events(rows, venues, today)
    except Exception as e:  # noqa: BLE001 - the alternate mode is optional
        likely, note = [], f" (likely repeats skipped: {type(e).__name__}: {e})"
    b = bundle(rows, venues, drive, likely, json.loads(DRIVE_EU_JSON.read_text()))
    BUNDLE.parent.mkdir(parents=True, exist_ok=True)
    BUNDLE.write_text(json.dumps(b, separators=(",", ":")))
    m = b["meta"]
    return (f"tourplan: {len(b['events'])} events, {len(b['likely'])} likely repeats, "
            f"{len(b['europe'])} in Europe, {m['n_routed']} towns (+{m['n_venues'] - m['n_routed']} others){note}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export", action="store_true", help="export only, from the tracked files")
    ap.add_argument("--reroute", action="store_true", help="rebuild the drive-time matrix even if unchanged")
    args = ap.parse_args()
    if not args.export:
        print(f"fetching {SOURCE_URL} ...")
        rows = fetch_schedule()
        write_events(rows)
        print(f"  {len(rows)} events, {len(plannable(rows))} plannable")
        # The calendar's towns are routed too: a new DGPT venue needs a row
        # in the matrix before the export can place it.
        rows += load_calendar()
        venues = ensure_venues(rows)
        ensure_matrix(plannable(rows), venues, force=args.reroute)
        ensure_matrix(flyable(rows), venues, force=args.reroute, path=DRIVE_EU_JSON)
    print(export())


if __name__ == "__main__":
    sys.exit(main())
