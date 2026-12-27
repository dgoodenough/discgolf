"""Player ages, from a published list. Most players have no known age.

data/player_ages.csv holds ages as a source printed them on one date. 2026's
source is Ultiworld's list of Pro Worlds competitors (2026-08-25). An age there
is whole years on that date, so a player's age on any other date is known to
within a year, and `age_on` returns the middle of that range. A player who is
not on the list has no known age: `age_on` returns None. That is the expected
case for most of the field, not a gap to be filled with a guess.

Names are matched to PDGA numbers exactly, ignoring accents and case: first
against that season's Pro Worlds field in the round archive, then against
anyone else in the season's archive. A name with no exact match, or with two,
keeps a blank pdga_number and names the closest entrant in `note`, for a
person to confirm by hand.

    python -m dgpt.ages --import list.txt --as-of 2026-08-25 --source URL
    python -m dgpt.ages --match        # fill in numbers after editing names

The import reads the list as the article prints it: a name line, with an
optional world-title count such as "(2x)", then an "Age: 33" line.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import difflib
import re
from pathlib import Path

from . import archive, config, season
from .fields import _norm_name

PATH = config.DATA_DIR / "player_ages.csv"
FIELDS = ["pdga_number", "name", "age", "as_of", "world_titles", "source", "note"]


# ------------------------------------------------------------------ reading

def load(path: Path | None = None) -> dict[int, dict]:
    """{pdga_number: {age, as_of, world_titles}} for every matched row."""
    path = path or PATH
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {int(r["pdga_number"]): {"age": int(r["age"]),
                                        "as_of": dt.date.fromisoformat(r["as_of"]),
                                        "world_titles": int(r["world_titles"] or 0)}
                for r in csv.DictReader(f) if r["pdga_number"]}


def age_on(pdga: int, when: dt.date, table: dict[int, dict] | None = None) -> float | None:
    """A player's age on `when`, in years, or None when it is not known.

    The source gives whole years on its date, so the true age then was
    somewhere in [age, age + 1); this is the middle of that range, moved on
    by the time since.
    """
    table = load() if table is None else table
    rec = table.get(int(pdga))
    if rec is None:
        return None
    return rec["age"] + 0.5 + (when - rec["as_of"]).days / 365.25


# ------------------------------------------------------------------ building

_NAME = re.compile(r"^(.*?)\s*(?:\((\d+)x\))?\s*$")
_AGE = re.compile(r"^Age:\s*(\d+)\s*$", re.I)


def parse_list(text: str) -> list[dict]:
    """[{name, age, world_titles}] from the article's "Name (2x)" / "Age: 33" lines."""
    out, name, titles = [], None, 0
    for line in (ln.strip() for ln in text.splitlines()):
        if not line:
            continue
        m = _AGE.match(line)
        if m and name:
            out.append({"name": name, "age": int(m.group(1)), "world_titles": titles})
            name = None
        elif not m:
            g = _NAME.match(line)
            name, titles = g.group(1), int(g.group(2) or 0)
    return out


def _roster(year: int) -> tuple[dict[str, set[int]], dict[str, set[int]], dict[int, str]]:
    """(Worlds entrants by normalized name, every archived player by name, names)."""
    worlds_tid = (season.load(year).events.get("worlds") or {}).get("tid")
    worlds: dict[str, set[int]] = {}
    anyone: dict[str, set[int]] = {}
    names: dict[int, str] = {}
    for r in archive._read(archive.season_dir(year) / "rounds.csv"):
        pdga, key = int(r["pdga_number"]), _norm_name(r["name"])
        names.setdefault(pdga, r["name"])
        anyone.setdefault(key, set()).add(pdga)
        if worlds_tid and int(r["tournament_id"]) == int(worlds_tid):
            worlds.setdefault(key, set()).add(pdga)
    return worlds, anyone, names


def _closest(key: str, pool: dict[str, set[int]]) -> int | None:
    """A candidate to show a person: the one name holding every word of
    `key` ("Anniken Steen" in "Anniken Kristiansen Steen"), else the closest
    spelling ("Bolodis" for "Balodis")."""
    words = set(key.split())
    holding = [k for k in pool if words <= set(k.split())]
    if len(holding) == 1 and len(pool[holding[0]]) == 1:
        return next(iter(pool[holding[0]]))
    close = difflib.get_close_matches(key, list(pool), n=1, cutoff=0.8)
    return min(pool[close[0]]) if close else None


def match(rows: list[dict], year: int) -> list[dict]:
    """Fill each blank pdga_number that has exactly one exact-name match."""
    worlds, anyone, names = _roster(year)
    for r in rows:
        if r.get("pdga_number"):
            continue
        key = _norm_name(r["name"])
        found = worlds.get(key) or anyone.get(key) or set()
        if len(found) == 1:
            r["pdga_number"] = next(iter(found))
            r["note"] = ("" if key in worlds else
                         f"exact name, but not in the {year} Worlds field: check it is the same player")
            continue
        if len(found) > 1:
            r["note"] = "several players share this name: " + ", ".join(
                f"{names[p]} ({p})" for p in sorted(found))
            continue
        p = _closest(key, worlds) or _closest(key, anyone)
        r["note"] = (f"no exact match; closest is {names[p]} ({p}), confirm by hand" if p
                     else f"no match in the {year} archive")
    return rows


def _write(rows: list[dict], path: Path | None = None) -> None:
    path = path or PATH
    rows = sorted(rows, key=lambda r: (r["as_of"], r["name"]))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows({k: r.get(k, "") for k in FIELDS} for r in rows)


def _read_rows(path: Path | None = None) -> list[dict]:
    path = path or PATH
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main() -> None:
    ap = argparse.ArgumentParser(description="Maintain data/player_ages.csv.")
    ap.add_argument("--import", dest="src", type=Path, help="a pasted list to add")
    ap.add_argument("--as-of", help="the date the list's ages are true on (YYYY-MM-DD)")
    ap.add_argument("--source", default="", help="where the list came from")
    ap.add_argument("--match", action="store_true", help="fill in blank PDGA numbers")
    args = ap.parse_args()

    rows = _read_rows()
    if args.src:
        if not args.as_of:
            ap.error("--import needs --as-of")
        dt.date.fromisoformat(args.as_of)
        have = {(_norm_name(r["name"]), r["as_of"]) for r in rows}
        new = [{**r, "as_of": args.as_of, "source": args.source, "pdga_number": "", "note": ""}
               for r in parse_list(args.src.read_text(encoding="utf-8"))
               if (_norm_name(r["name"]), args.as_of) not in have]
        rows += new
        print(f"imported {len(new)} ages as of {args.as_of}")
    if args.src or args.match:
        year = int((args.as_of or max(r["as_of"] for r in rows))[:4])
        rows = match(rows, year)
        _write(rows)
        unmatched = [r for r in rows if not r["pdga_number"]]
        print(f"{len(rows) - len(unmatched)} matched, {len(unmatched)} need a person:")
        for r in unmatched:
            print(f"  {r['name']}: {r['note']}")


if __name__ == "__main__":
    main()
