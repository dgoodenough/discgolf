"""Player nationalities, backfilled from the PDGA so the Nat. column is whole.

`data/player_countries.csv` used to be a static 626-row table, so a third of
the forecast's players (the deep field, and anyone new) had no flag. Each
refresh now asks the PDGA's player search (`players?pdga_number=a,b,...`, up to
200 numbers a request) for the roster players it has never seen, and records
what comes back. The PDGA omits the country for members who keep their
location private: those rows are written with a blank country and the date
asked, and asked again only after RETRY_DAYS, so a private player costs one
lookup a quarter rather than one a refresh.

Tracked cross-run state, read by `fields.load_countries`. Never fatal: no
credentials, an API error or a malformed record leaves the file as it was.
"""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path
from typing import Iterable

from . import config

PATH = config.DATA_DIR / "player_countries.csv"
FIELDS = ("pdga_number", "country", "checked")
BATCH = 200          # the API's limit on a comma-separated pdga_number list
MAX_PER_RUN = 2000   # ten requests: a whole roster at worst, never a sweep
RETRY_DAYS = 90


def load(path: Path = PATH) -> dict[int, dict]:
    """{pdga: {"country", "checked"}} including blanks (asked, none given)."""
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        out = {}
        for r in csv.DictReader(f):
            try:
                out[int(r["pdga_number"])] = {"country": (r.get("country") or "").strip(),
                                              "checked": (r.get("checked") or "").strip()}
            except (KeyError, ValueError):
                continue
        return out


def _write(rows: dict[int, dict], path: Path) -> None:
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        for pdga in sorted(rows):
            w.writerow({"pdga_number": pdga, **rows[pdga]})
    tmp.replace(path)


def _due(row: dict | None, today: dt.date) -> bool:
    """Ask about a player we've never seen, or a blank older than RETRY_DAYS."""
    if row is None:
        return True
    if row["country"]:
        return False
    try:
        return (today - dt.date.fromisoformat(row["checked"])).days >= RETRY_DAYS
    except ValueError:
        return True  # a blank from the old static table, never asked


def backfill(pdgas: Iterable[int], client=None, path: Path = PATH,
             today: dt.date | None = None) -> str:
    """Look up the players in `pdgas` the file can't place. Never raises."""
    today = today or dt.date.today()
    try:
        rows = load(path)
        wanted = list(dict.fromkeys(int(p) for p in pdgas if p))
        missing = [p for p in wanted if _due(rows.get(p), today)][:MAX_PER_RUN]
        if not missing:
            return f"countries: {sum(1 for p in wanted if rows.get(p, {}).get('country'))}/{len(wanted)} known, nothing to ask"
        if client is None:
            from .pdga_api import PDGAClient
            client = PDGAClient()
        found = 0
        for i in range(0, len(missing), BATCH):
            chunk = missing[i:i + BATCH]
            got = client.players(chunk)
            by_num = {}
            for rec in got:
                try:
                    by_num[int(rec.get("pdga_number"))] = rec
                except (TypeError, ValueError):
                    continue
            # only a chunk that came back counts as asked
            for p in chunk:
                cc = str((by_num.get(p) or {}).get("country") or "").strip().upper()
                cc = cc if len(cc) == 2 and cc.isalpha() else ""
                found += bool(cc)
                rows[p] = {"country": cc, "checked": today.isoformat()}
        _write(rows, path)
        return f"countries: asked {len(missing)}, {found} found"
    except Exception as e:  # noqa: BLE001 — a flag column is never worth a publish
        return f"countries: skipped ({type(e).__name__}: {e})"
