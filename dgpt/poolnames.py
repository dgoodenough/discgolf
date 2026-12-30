"""Names and countries of the players dgpt/pool.py could add, off the ratings
sweep (ratings.refresh_if_stale), in data/player_pool.csv.

Standard library only, and not part of pool.py for that reason: the workflows
ask "is anything live, has anything changed?" (sideodds, livecheck, and ratings
under them) before anything is installed.
"""
from __future__ import annotations

import csv

from . import config, lands

PATH = config.DATA_DIR / "player_pool.csv"
FIELDS = ["pdga_number", "name", "country"]
# Rated below this, a player is not worth a line: nobody reads it.
KEEP = {"MPO": 930, "FPO": 800}


def load() -> dict[int, tuple[str, str]]:
    if not PATH.exists():
        return {}
    with open(PATH, newline="", encoding="utf-8") as f:
        return {int(r["pdga_number"]): (r["name"], r["country"]) for r in csv.DictReader(f)}


def profile(rec: dict) -> tuple[str, str]:
    """(name, country code) from a player-statistics record. The PDGA leaves the
    country out for players who keep it private."""
    name = " ".join(f"{rec.get('first_name') or ''} {rec.get('last_name') or ''}".split())
    where = str(rec.get("country") or "").strip()
    return name, lands.ISO.get(where, where.upper() if len(where) == 2 else "")


def save(found: dict[int, tuple[str, str]]) -> str:
    """Keep what a sweep of the ratings gave: a field that came back empty
    never wipes one on file, and nobody is dropped. Written only on a change."""
    old = load()
    new = dict(old)
    for n, (name, country) in found.items():
        was = old.get(n, ("", ""))
        new[n] = (name or was[0], country or was[1])
    if new != old:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(PATH, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(FIELDS)
            w.writerows((n, *new[n]) for n in sorted(new))
    named, placed = sum(bool(v[0]) for v in new.values()), sum(bool(v[1]) for v in new.values())
    return f"player pool: {len(new)} profiles, {named} with a name, {placed} with a country"
