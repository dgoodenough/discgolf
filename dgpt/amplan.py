"""The Am planner's bundle: every sanctioned event, for the browser.

Usage:
    python -m dgpt.amplan                       # pull from the PDGA API and export
    python -m dgpt.amplan --from-json FILE      # export from saved API records (offline)

The 2027 Tour planner (dgpt/tourplan.py) plans over ~200 A-tier-and-up events
with a real road-time matrix. This is its amateur sibling: every sanctioned
event open to amateurs, B and C tiers included — about 7,000 a year in the
US and Canada. dgpt/tourscan.py measured what that takes (notes in its
docstring); the design that came out of it:

  * the PDGA REST API carries coordinates for 99.8% of events, so there is no
    geocoding;
  * a full road-time matrix (13.7M pairs) is out, so drive time is a
    straight-line estimate calibrated on the Tour planner's real OSRM matrix —
    good to 3-8% on long legs, rough (~30%) under 200 km;
  * the browser searches one home at a time, keeping only the events nearest
    home each weekend, which the scan showed finds the exact best trip.

Runs inside `dgpt.refresh` (daily, not the live loop) and never fails it. The
last good pull is kept in data/cache (which the daily workflow restores), so a
failed pull re-exports yesterday's events rather than dropping the tab.

The bundle also carries `likely`: events held the two previous years that are
not on the planned year's calendar yet but still could be (dgpt/repeats.py:
no A-tiers once their schedule is out, no B-tier under four weeks away or C-tier under two), for the tab's
"+ Likely repeats" mode. That needs the finished years too, which are pulled
once each and kept in data/cache/events_<year>.json; if one can't be pulled,
the bundle just has no `likely` rows and the page offers no such mode.

`events` is what a North American amateur can drive to, as the page first had
it. `more` (and `more_likely`) is the rest of the PDGA's calendar in the same
columns: every event in every other country, and the pro-only ones here. They
are apart so that a page cached from before them still reads the bundle right.
Leagues are the one thing left out: nobody travels to a ten-week weeknight.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib

from . import config, lands, womens

BUNDLE = config.REPO_ROOT / "docs" / "data" / "amplan.json"
CACHE = config.CACHE_DIR / "amplan_events.json"
COUNTRIES = {"United States": "US", "Canada": "CA", "Mexico": "MX"}
# Tier codes as the API spells them, folded into the boxes the page offers.
# Split tiers ("C/B") count under every tier they name.
TIER_GROUPS = ["A", "B", "C", "X", "M"]
PRO_TIERS = {"ES": "ES", "NT": "ES"}       # the tour's own stops, only ever in `more`


def seasons(today: dt.date | None = None) -> list[int]:
    """This year and next: the season being played and the one being planned."""
    y = (today or dt.date.today()).year
    return [y, y + 1]


def tier_groups(tier: str) -> list[str]:
    """'C/B' -> ['C', 'B']; 'XC' -> ['X']; 'ES' -> [] (pro-only tour stops)."""
    out = []
    for t in str(tier).upper().split("/"):
        t = t.strip()
        g = "X" if t.startswith("X") else ("M" if t == "M" else t)
        if g in TIER_GROUPS and g not in out:
            out.append(g)
    return out


def weekend_ord(d: dt.date) -> int:
    """The Sunday nearest a date, as a day ordinal (dgpt/tourplan.py's rule)."""
    ahead = (6 - d.weekday()) % 7
    return (d + dt.timedelta(days=ahead if ahead <= 3 else ahead - 7)).toordinal()


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and v != 0.0 else None


def keep(e: dict) -> bool:
    """Open to amateurs, on, drivable, located, and not a league night."""
    return (str(e.get("status", "")).lower() == "sanctioned"
            and "am" in str(e.get("class", "")).lower()
            and str(e.get("country", "")) in COUNTRIES
            and bool(tier_groups(e.get("tier", "")))
            and _num(e.get("latitude")) is not None and _num(e.get("longitude")) is not None)


def keep_more(e: dict) -> bool:
    """On, located, not a league, and not already in `events`."""
    tiers = {t.strip() for t in str(e.get("tier", "")).upper().split("/")}
    return (str(e.get("status", "")).lower() == "sanctioned"
            and bool(tier_groups(e.get("tier", "")) or tiers & set(PRO_TIERS))
            and _num(e.get("latitude")) is not None and _num(e.get("longitude")) is not None
            and not keep(e))


def _place(e: dict) -> str:
    country = str(e.get("country") or "").strip()
    if country and country not in COUNTRIES:
        return f"{str(e.get('city') or '').strip()}, {country}".strip(", ")
    return f"{str(e.get('city') or '').strip()}, {str(e.get('state_prov') or '').strip()}".strip(", ")


def _cls(c) -> int:
    return {"am": 1, "pro": -1}.get(str(c or "").strip().lower(), 0)


def bundle(events: list[dict], years: list[int], likely: list | None = None) -> dict:
    """Column-packed rows, a few hundred KB for ~7,000 events.

    Each row: [tournament_id, name, tier, am_only (1 Am, 0 Pro-Am, -1 Pro), start day,
    end day, weekend index, lat, lon, place index, registration URL].
    Days are days since 1970-01-01 (what JS gets from Date.UTC / 864e5);
    the weekend index counts Sundays from the same epoch.

    `likely` (repeats.Likely) rows are packed the same way under
    meta.likely_fields: the id is the last edition's (the page links it), the
    dates are projected, and `held` lists the years it was held.

    `women` lists the ids of events for women only, as far as their names say
    (dgpt/womens.py): the page leaves those out unless asked.

    `lands` gives the land (dgpt/lands.py) of every place that isn't on the
    North American mainland, by place index.
    """
    epoch = dt.date(1970, 1, 1).toordinal()
    places: dict[str, int] = {}
    off: dict[int, str] = {}

    def place(e: dict) -> int:
        pi = places.setdefault(_place(e), len(places))
        land = lands.land(str(e.get("country") or ""), str(e.get("state_prov") or ""))
        if land != "NA":
            off[pi] = land
        return pi

    rows, more = [], []
    for e in events:
        ours = keep(e)
        if not ours and not keep_more(e):
            continue
        try:
            sd = dt.date.fromisoformat(str(e["start_date"])[:10])
            ed = dt.date.fromisoformat(str(e.get("end_date") or e["start_date"])[:10])
        except (KeyError, ValueError):
            continue
        if sd.year not in years:
            continue
        (rows if ours else more).append([
            int(e["tournament_id"]), str(e.get("tournament_name", "")).strip(), str(e.get("tier", "")),
            _cls(e.get("class")),
            sd.toordinal() - epoch, ed.toordinal() - epoch, (weekend_ord(ed) - epoch) // 7,
            round(_num(e["latitude"]), 4), round(_num(e["longitude"]), 4), place(e),
            str(e.get("registration_url") or ""),
        ])
    rows.sort(key=lambda r: (r[4], r[1]))
    more.sort(key=lambda r: (r[4], r[1]))
    likely_rows, more_likely = [], []
    for x in likely or ():
        e = x.last.raw
        (likely_rows if keep(e) else more_likely).append([
            x.last.id, x.name, x.last.tier, _cls(x.last.cls),
            x.start.toordinal() - epoch, x.end.toordinal() - epoch,
            (weekend_ord(x.end) - epoch) // 7,
            round(x.last.lat, 4), round(x.last.lon, 4), place(e), x.held,
        ])
    from .tourscan import calibrate
    a, b, bands = calibrate()
    likely_years = sorted({x.start.year for x in likely or ()})
    return {
        "meta": {
            "years": years,
            "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "source": "PDGA REST API (api.pdga.com), every sanctioned event",
            "drive": {"a": round(a, 2), "b": round(b, 5),
                      "note": "minutes = a + b x straight-line km, fit to OSRM road times",
                      "error": {k: [round(v[1], 3), round(v[2], 3)] for k, v in bands.items()}},
            "fields": ["id", "name", "tier", "am_only", "start", "end", "wk", "lat", "lon", "place", "reg"],
            "likely_fields": ["id", "name", "tier", "am_only", "start", "end", "wk", "lat", "lon", "place", "held"],
            "likely": {"years": likely_years, "n": len(likely_rows),
                       "rule": "held the two previous years, not on this year's calendar yet, bar the tiers whose "
                               "schedule is final, B-tiers under four weeks away and C-tiers under two; "
                               "dates are last year's moved to the same weekend"},
        },
        "places": list(places),
        "events": rows,
        "likely": likely_rows,
        "more": more,
        "more_likely": more_likely,
        "lands": off,
        "women": sorted({r[0] for r in [*rows, *more, *likely_rows, *more_likely] if womens.only(r[1])}),
    }


def pull(years: list[int]) -> list[dict]:
    from .tourscan import pull as scan_pull
    return scan_pull(years, pause=0.2)


def likely_events(events: list[dict], years: list[int], history: list[dict],
                  today: dt.date | None = None) -> list:
    """Every planned year's likely repeats (dgpt/repeats.py)."""
    from . import repeats
    by_year = repeats.by_year([*history, *events])
    out = []
    for y in repeats.targets(years, today):
        out += repeats.predict(by_year, y, today=today, eligible=lambda e: keep(e.raw) or keep_more(e.raw))
    return out


def build(years: list[int] | None = None, events: list[dict] | None = None,
          history: list[dict] | None = None, today: dt.date | None = None) -> str:
    """Pull (or take) events, export the bundle; on a failed pull, re-export
    from the last good one in data/cache.

    `history` is the finished years' records the likely repeats need; left
    out, each missing year is pulled once into data/cache and read back from
    there. A year that can't be had costs only the predictions."""
    from . import repeats
    years = years or seasons(today)
    note = ""
    if events is None:
        try:
            events = pull(years)
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            CACHE.write_text(json.dumps(events))
        except Exception as e:  # noqa: BLE001 - fall back to the last good pull
            if not CACHE.exists():
                raise
            events = json.loads(CACHE.read_text())
            note = f" (pull failed: {e}; re-exported the cached pull)"
    if history is None:
        need = repeats.history_years(years, today)
        failed = repeats.ensure_history(need, pull)
        if failed:
            note += f" (no history for {', '.join(failed)})"
        history = []
        for y in need:
            p = repeats.history_path(y)
            if p.exists():
                history += json.loads(p.read_text())
    try:
        likely = likely_events(events, years, history, today)
    except Exception as e:  # noqa: BLE001 - the alternate mode is optional
        likely, note = [], note + f" (likely repeats skipped: {type(e).__name__}: {e})"
    b = bundle(events, years, likely)
    BUNDLE.parent.mkdir(parents=True, exist_ok=True)
    BUNDLE.write_text(json.dumps(b, separators=(",", ":"), ensure_ascii=False))
    # a country dgpt/lands.py doesn't know is an island to the page until it is added
    unknown = sorted({str(e.get("country") or "").strip() for e in events if keep_more(e)} - set(lands.ISO) - {""})
    if unknown:
        note += f" (countries not in lands.ISO: {', '.join(unknown)})"
    return (f"amplan: {len(b['events'])} events + {len(b['more'])} overseas or pro-only, "
            f"{len(b['likely'])} + {len(b['more_likely'])} likely repeats, {len(b['places'])} places{note}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from-json", help="saved PDGA event records (a list), instead of pulling")
    ap.add_argument("--history-json", help="saved records of the finished years (a list), instead of pulling")
    ap.add_argument("--years", type=int, nargs="+")
    args = ap.parse_args()
    events = json.loads(pathlib.Path(args.from_json).read_text()) if args.from_json else None
    history = json.loads(pathlib.Path(args.history_json).read_text()) if args.history_json else None
    print(build(args.years, events, history))


if __name__ == "__main__":
    main()
