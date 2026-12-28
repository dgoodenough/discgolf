"""Merge what was read into the attribute table and the hole notes.

A rule printed in any one place counts: the hole's page, a label on its
drawing, or the book's summary. Where two sources give the same fact for the
same hole of the same layout:

    a row somebody entered by hand (its source is not caddie: or video:)
    is never touched, whatever was read;
    a row from another season's book gives way to this season's page;
    within one season a rule once found stands, even if this look missed it.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from .. import config
from ..lab.holes import ATTRIBUTE_FIELDS, BUILT_IN
from . import caddie_parse_text as text

MACHINE = ("caddie:", "video:")
META_FIELDS = ["course_id", "layout_id", "hole", "hole_shape", "ob_notes", "mando_notes",
               "drop_zone", "waiver", "map_asset_path", "geojson_path", "confidence"]


def meta_csv() -> Path:
    return config.DATA_DIR / "media" / "hole_visual_meta.csv"


def staged_csv() -> Path:
    return config.DATA_DIR / "hole_meta" / "staged_attributes.csv"


def source(season: int, how: str = "text") -> str:
    return f"caddie:dgpt_{season}_{how}"


# ----------------------------------------------------------- one hole's facts

def hole_facts(page: dict | None, summary: str = "", division: str = "MPO") -> tuple[dict, dict]:
    """(attributes, notes) for one hole and division. `page` is what was read
    off the hole's map or page, `summary` its part of the book's notes page.
    No attributes at all when the hole's own page could not be read."""
    if page is None or (page["status"] == "unread" and not summary):
        return {}, ({"confidence": "low"} if page else {})
    own = text.sections(page["text"]) if page["status"] == "rules" else []
    also = text.sections(summary)
    # a mandatory drawn for one division, in a box that does not say so
    only = text.one_division(page["whole"])
    if only and sum(k == "mando" for k, _, _ in own) == 1:
        own = [(k, d or (only if k == "mando" else ""), w) for k, d, w in own]
        also = [(k, d or (only if k == "mando" else ""), w) for k, d, w in also]
    named = {d for k, d, _ in also if k == "mando"}
    if len(named) == 1 and named != {""}:       # the summary says whose it is
        own = [(k, d or (min(named) if k == "mando" else ""), w) for k, d, w in own]
    f, g = text.flags(own, division), text.flags(also, division)
    facts = {k: max(f[k], g[k]) for k in text.FLAGS}
    if text.label(page["whole"]):
        facts["ob"] = 1
    if page["status"] == "unread" or text.lost_heading(page["text"]):
        # what was found stands, but what was not may only have been missed
        facts = {k: v for k, v in facts.items() if v}
    slope = text.elevation(page["text"])
    if slope is not None:
        facts["elevation_ft"] = slope

    def words(kind):
        for secs in (own, also):
            got = [w for k, d, w in secs if k == kind and d in ("", division)]
            if got:
                # one map maker signs its pages under the rules
                return re.sub(r"\W*C\w+ ?with ?P\w*ly.*", "", " ".join(got))[:300]
        return ""
    both = f"{page['text']} {summary}"
    return facts, {"ob_notes": words("ob"), "mando_notes": words("mando"),
                   "drop_zone": text.drop_zone(own or also, division),
                   "waiver": int(bool(re.search(r"waiver (?:acquired|obtained|approved|granted)", both,
                                                re.I))),
                   "confidence": "high" if own else "medium" if page["status"] == "none" else "low"}


def rows_for(layout, facts: dict[int, dict], src: str) -> list[dict]:
    return [{"course_id": layout.course_id, "layout_id": layout.layout_id, "hole": h,
             "attribute": k, "value": v, "source": src}
            for h, f in facts.items() for k, v in f.items()]


# ------------------------------------------------------------------ the table

def key(r: dict) -> tuple:
    return (int(r["course_id"]), str(r["layout_id"] or ""), int(r["hole"]), r["attribute"])


def read_table(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def merge(old: list[dict], new: list[dict]) -> tuple[list[dict], dict]:
    """(rows, counts). New rows replace machine-read ones and never a person's."""
    table = {key(r): r for r in old}
    if len(table) != len(old):
        raise ValueError("the table has two rows for one fact")
    counts = {"added": 0, "changed": 0, "same": 0, "kept_by_hand": 0, "kept_rule": 0,
              "changes": []}
    for r in new:
        if r["attribute"] in BUILT_IN:
            raise ValueError(f"{r['attribute']} is built in, never a row")
        if not r["source"].startswith(MACHINE):
            raise ValueError(f"source {r['source']!r} is not a machine's")
        v = float(r["value"])                       # raises on anything but a number
        r = {**r, "value": f"{v:g}"}
        k, was = key(r), table.get(key(r))
        if was is None:
            counts["added"] += 1
        elif not was["source"].startswith(MACHINE):
            counts["kept_by_hand"] += 1
            continue
        elif (r["attribute"] in text.FLAGS and was["source"] == r["source"]
              and float(was["value"]) > v):
            counts["kept_rule"] += 1
            continue
        elif float(was["value"]) == v:
            counts["same"] += 1
        else:
            counts["changed"] += 1
            counts["changes"].append((*k, was["value"], r["value"], was["source"]))
        table[k] = r
    return [table[k] for k in sorted(table)], counts


def write(path: Path, rows: list[dict], fields=ATTRIBUTE_FIELDS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fields, restval="", lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
