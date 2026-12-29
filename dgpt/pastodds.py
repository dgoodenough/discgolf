"""Every event the live odds were recorded at, for the "Event odds" dropdown.

`liveodds.json` holds one event a division: the one on now, or the last. This
writes the rest, one file per event and division, so a race stays on the site
once the next one starts:

    docs/data/odds/index.json          the events there are odds for, in date order
    docs/data/odds/<tid>-<div>.json    one race, shaped like a division of
                                       liveodds.json, plus `table`: the field
                                       at the last update recorded

All of it comes from the permanent log (dgpt/oddslog.py, a block every quarter
of an hour), so nothing here is state: a lost file is rebuilt by the next
refresh. A finished event's log never changes, so its file is only built once
per checkout; a change to what a race looks like bumps VERSION.

An archived season's files are frozen with it (docs/CLAUDE.md, "Archived
seasons"). Its log can also be drawn by hand:

    python -m dgpt.pastodds --season 2026 --out docs/archive/2026/data/odds

Never fatal: `write` turns its own failures into a workflow warning.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import config, liveodds, oddslog, schedule

VERSION = 1


def out_dir() -> Path:
    return liveodds.OUT.parent / "odds"


def _last_stamp(path: Path) -> str:
    """The newest block's time, without reading a finished event's whole log."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 1000))
        return f.read().decode("utf-8", "ignore").splitlines()[-1].split(",")[0]


def race(path: Path, tid: int, division: str, names: dict[int, str]) -> dict:
    """One log file as the chart's payload."""
    rows = [{**r, "tid": tid, "division": division, "name": names.get(int(r["pdga_number"]), f"#{r['pdga_number']}")}
            for r in oddslog._read(path)]
    # the log has the whole field, the chart only ever the players in the picture
    drawn = [r for r in rows if liveodds.in_picture(float(r["win"]), int(r["place"]) if r["place"] else None)]
    payload = liveodds._series(drawn, set(), {int(r["pdga_number"]): r["name"] for r in rows})
    return {**payload, "table": liveodds._side_table(rows), "v": VERSION}


def _current(path: Path, stamp: str) -> bool:
    try:
        have = json.loads(path.read_text(encoding="utf-8"))
        return have["v"] == VERSION and have["updated"] == stamp
    except (OSError, ValueError, KeyError):
        return False


def build(season: int, points_rows: list[dict], side_rows: list[dict], out: Path) -> str:
    """Bring `out` up to date with `season`'s log."""
    live = {r["tournament_id"] for r in (*schedule.live_events(points_rows), *schedule.live_events(side_rows))}
    rows = {**{r["tournament_id"]: (r, True) for r in side_rows},
            **{r["tournament_id"]: (r, False) for r in points_rows}}
    names, events, built, keep = oddslog.names(season), {}, 0, {"index.json"}
    out.mkdir(parents=True, exist_ok=True)
    for log in sorted((oddslog.LOG_DIR / str(season)).glob("*-*.csv")):
        tid, div = int(log.stem.split("-")[0]), log.stem.split("-")[1]
        if tid not in rows:
            continue    # nothing to call it
        row, side = rows[tid]
        path = out / f"{tid}-{div}.json"
        if not _current(path, _last_stamp(log)):
            path.write_text(json.dumps(race(log, tid, div.upper(), names), separators=(",", ":")), encoding="utf-8")
            built += 1
        keep.add(path.name)
        ev = events.setdefault(tid, {
            "tid": tid, "name": row["name"], "cls": row["cls"], "start": row["start_date"], "end": row["end_date"],
            "live": tid in live, **({"side": True} if side else {}), "divs": []})
        ev["divs"].append(div)
    index = sorted(events.values(), key=lambda e: (e["start"], e["tid"]))
    (out / "index.json").write_text(json.dumps({"events": index}, separators=(",", ":")), encoding="utf-8")
    for old in out.glob("*.json"):      # carried over from another season
        if old.name not in keep:
            old.unlink()
    return f"event odds: {len(index)} event(s), {built} race(s) drawn"


def write(ctx=None) -> str:
    """The refresh hook."""
    try:
        from . import sideodds
        return build(config.SEASON, ctx.schedule if ctx else schedule.load(), ctx.side if ctx else sideodds.load(),
                     out_dir())
    except Exception as e:  # noqa: BLE001 - never fails the publish
        print(f"::warning::past event odds skipped ({type(e).__name__}: {e})")
        return "past event odds skipped"


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--season", type=int, default=config.SEASON)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    from . import sideodds
    config.use_season(args.season)
    print(build(args.season, schedule.load(), sideodds.load(), args.out or out_dir()))


if __name__ == "__main__":
    main()
