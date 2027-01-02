"""Whose discs a player throws: data/sponsors.csv, kept by hand.

One row per player and season, plus one with a `since` date for a change made
mid-season. `sponsor` is the disc brand, "Open bag" for a player who throws what
they like, or "Free agent" for one known to be without a deal. `bag` is "mixed"
where the main sponsor lets them carry other brands. `source` says where it was
read, or that it was filled in: the year before a deal reported as a renewal, and
a gap with the same brand either side of it.

Collected 2027-01-02 from Ultiworld Disc Golf's player pages and yearly lists,
Disc Golf Fanatic's tracker and Innova's team pages. Deals nobody reported are
missing, not "no sponsor". Nothing in the forecast reads this: it is a column on
the site, and what dgpt/lab/sponsor.py studies.
"""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

from . import config

NO_BRAND = ("Open bag", "Free agent")


def path() -> Path:
    return config.DATA_DIR / "sponsors.csv"


def load(file: Path | None = None) -> dict[int, list[tuple[dt.date, str, bool]]]:
    """{pdga: [(from when, sponsor, mixed bag)]}, oldest first"""
    out: dict[int, list] = {}
    with open(file or path(), newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            since = dt.date.fromisoformat(r["since"] or f"{r['season']}-01-01")
            out.setdefault(int(r["pdga_number"]), []).append((since, r["sponsor"], r["bag"] == "mixed"))
    return {p: sorted(v) for p, v in out.items()}


def at(held: list[tuple[dt.date, str, bool]] | None, when: dt.date) -> tuple[str, bool] | None:
    """(sponsor, mixed bag) on a date, None when that season's is not known"""
    now = [x for x in held or () if x[0] <= when and x[0].year == when.year]
    return now[-1][1:] if now else None


def current(season: int) -> dict[int, dict]:
    """{pdga: {name, mixed?, season?}} for the site, from `season` or the one before; `season`
    only when it is the one before, with nothing reported since. Last year's free agent is
    left out. A missing or unreadable file costs the column, never the refresh."""
    try:
        table = load()
    except Exception as e:  # noqa: BLE001
        print(f"[sponsors] no sponsors this time: {e}")
        return {}
    out = {}
    for p, held in table.items():
        for y in (season, season - 1):
            got = at(held, dt.date(y, 12, 31))
            if got and not (y < season and got[0] == "Free agent"):
                out[p] = {"name": got[0], **({"mixed": 1} if got[1] else {}), **({"season": y} if y < season else {})}
                break
    return out
