"""The archived layouts, as a map or a caddie book has to match them."""
from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .. import config

FEET_PER = {"Feet": 1.0, "Meters": 3.28084}


def local() -> Path:
    """Where downloads go: ignored by git, never committed."""
    return config.REPO_ROOT / "local_media"


@dataclass(frozen=True)
class Layout:
    season: int
    tournament_id: int
    layout_id: int
    course_id: int          # the archive's own: -1 where PDGA names no course
    course_name: str
    name: str
    pars: tuple[int, ...]
    feet: tuple[float, ...]
    divisions: tuple[str, ...]

    @property
    def holes(self) -> range:
        return range(1, len(self.pars) + 1)

    def map_path(self, hole: int) -> Path:
        return local() / "maps" / str(self.layout_id) / f"h{hole:02d}.jpg"


def seasons() -> list[int]:
    return sorted(int(p.parent.name) for p in (config.DATA_DIR / "archive").glob("*/layouts.csv"))


def _rows(season: int, table: str):
    with open(config.DATA_DIR / "archive" / str(season) / f"{table}.csv", newline="",
              encoding="utf-8") as f:
        yield from csv.DictReader(f)


def layouts(only=None) -> list[Layout]:
    """Every layout played in the archived seasons (or in `only` some of them)."""
    out = []
    for season in only or seasons():
        played = defaultdict(set)
        for r in _rows(season, "rounds"):
            if r["layout_id"]:
                played[r["layout_id"]].add(r["division"])
        for r in _rows(season, "layouts"):
            if not (r["units"] and r["hole_pars"] and r["hole_lengths"]):
                continue            # never set up on PDGA: nothing to match
            k = FEET_PER[r["units"]]
            out.append(Layout(
                season, int(r["tournament_id"]), int(r["layout_id"]),
                int(r["course_id"] or 0), r["course_name"], r["layout_name"],
                tuple(int(p or 0) for p in r["hole_pars"].split(",")),
                tuple(k * float(x or 0) for x in r["hole_lengths"].split(",")),
                tuple(sorted(played[r["layout_id"]]))))
    return out
