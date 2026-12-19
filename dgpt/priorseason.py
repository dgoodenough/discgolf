"""The previous season's final standings, frozen into a tracked file.

A new season starts with nothing banked, and the live forecast still has to
say who is in the table and how often each player turns up. Both answers come
from the season before: its final World Standings are the preseason roster,
and its starts feed the participation rates until the new season has enough
of its own (season spec `participation.prior_season`).

Recomputing them would mean re-reading every one of last season's results
from the PDGA (the results cache is a CI cache keyed by season, so it does not
survive the rollover reliably). So they are frozen once, here, into
`data/seasons/final_<season>_<div>.json` — the table standings.compute
returned, events included — and read back from that file. Cross-run state:
tracked, like the prediction history.

    python -m dgpt.priorseason --from-bundle docs/data/mpo.json   # freeze from a published bundle
    python -m dgpt.priorseason --from-standings                    # freeze the live season's table

The experimental projection (project.py, the 2027 / EuroTour / What-if tabs)
reads the same file, so after the rollover it keeps projecting from the
season it always did.
"""
from __future__ import annotations

import argparse
import json
from functools import lru_cache

from . import config


def path(season: int, division: str):
    return config.DATA_DIR / "seasons" / f"final_{season}_{division.lower()}.json"


def _rows_from_bundle(bundle: dict) -> list[dict]:
    rows = []
    for p in bundle["players"]:
        if not p.get("banked"):
            continue   # a roster-added registrant, not a standings row
        rows.append({
            "pdga_number": int(p["pdga"]), "name": p["name"], "rating": p.get("rating"),
            "rank": int(p["rank"]), "points": float(p["points"]),
            "starts": len(p["banked"]),
            "events": [[int(b["tid"]), float(b["pts"]), int(b["place"]), b.get("event") or ""]
                       for b in p["banked"]],
        })
    rows.sort(key=lambda r: r["rank"])
    return rows


def freeze(season: int, division: str, rows: list[dict], source: str) -> str:
    out = path(season, division)
    out.parent.mkdir(parents=True, exist_ok=True)
    body = {"season": season, "division": division, "source": source,
            "players": [{**r, "events": [list(e) for e in r["events"]]} for r in rows]}
    out.write_text(json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "\n",
                   encoding="utf-8")
    load.cache_clear()
    return f"froze {len(rows)} {division} rows of {season} into {out}"


@lru_cache(maxsize=None)
def _read(season: int, division: str) -> tuple:
    p = path(season, division)
    if not p.exists():
        return ()
    body = json.loads(p.read_text(encoding="utf-8"))
    return tuple(body["players"])


def load(season: int | None, division: str, *, current_ratings: bool = True) -> list[dict]:
    """The frozen table for `season` ([] when there is none), with each row's
    events as standings.compute shapes them: (tid, points, place, name).

    Ratings are overlaid with today's official ones, as standings.compute
    does: a player's 2026 rating is not what they tee off on in 2027.
    """
    if not season:
        return []
    official = {}
    if current_ratings:
        from . import ratings
        official = ratings.current(division)
    out = []
    for r in _read(int(season), division):
        out.append({**r, "rating": official.get(r["pdga_number"]) or r["rating"],
                    "events": [tuple(e) for e in r["events"]]})
    return out


load.cache_clear = _read.cache_clear  # type: ignore[attr-defined]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--from-bundle", nargs="+", metavar="BUNDLE",
                     help="published <div>.json bundles (their meta says season and division)")
    src.add_argument("--from-standings", action="store_true",
                     help="the live season's standings.compute table")
    args = ap.parse_args()
    if args.from_bundle:
        for b in args.from_bundle:
            bundle = json.loads(open(b, encoding="utf-8").read())
            meta = bundle["meta"]
            print(freeze(int(meta["season"]), meta["division"], _rows_from_bundle(bundle),
                         f"bundle generated {meta.get('generated')}"))
    else:
        from . import standings
        for div in ("MPO", "FPO"):
            rows = [{**r, "events": [list(e) for e in r["events"]]} for r in standings.compute(div)]
            print(freeze(config.SEASON, div, rows, "standings.compute"))


if __name__ == "__main__":
    main()
