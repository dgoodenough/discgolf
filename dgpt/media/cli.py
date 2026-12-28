"""python -m dgpt.media <step>, in this order:

    discover   download the hole maps, and the caddie books the schedule links
    text       read the printed rules and elevation, by OCR
    vision     rate what only a look can tell (--model asks the Claude API and
               costs money; --from-csv takes readings already made)

`text` and `vision` change the staged table (data/hole_meta/), which only the
hole audit reads. --table names another; the live one is data/hole_attributes.csv.
Nothing is written with --dry-run. See the package docstring for setup.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from pathlib import Path

from . import caddie_discover as discover
from . import caddie_parse_text as text
from . import caddie_parse_vision as vision
from . import manifest, reconcile


def _say_merge(counts: dict) -> None:
    print("  " + ", ".join(f"{v:,} {k.replace('_', ' ')}" for k, v in counts.items() if k != "changes"))
    for c in counts["changes"][:40]:
        print("  changed: course {} layout {} hole {} {}: {} -> {} (was {})".format(*c))
    if len(counts["changes"]) > 40:
        print(f"  ... and {len(counts['changes']) - 40} more")


def _merge(new: list[dict], args) -> None:
    rows, counts = reconcile.merge(reconcile.read_table(args.table), new)
    _say_merge(counts)
    if not args.dry_run:
        reconcile.write(args.table, rows)


def do_discover(args) -> None:
    lays = manifest.layouts(args.seasons)
    maps = discover.download_maps(lays)
    print(f"hole maps: {sum(maps.values()):,} holes of {sum(v > 0 for v in maps.values())} "
          f"of {len(lays)} layouts")
    books = discover.download_books(args.book_seasons or sorted({x.season for x in lays}))
    if not args.dry_run:
        kept = {b["source_url"]: b for b in discover.read_books()} if discover.books_csv().exists() else {}
        for b in books:                 # what `text` found out about a book is kept
            old = kept.get(b["source_url"], {})
            kept[b["source_url"]] = {**old, **b} if b["status"] != "ok" or not old.get("layout_ids") \
                else {**b, **old}
        discover.write_books(list(kept.values()))
    print("caddie books:", dict(Counter(b["status"] for b in books)))
    for b in books:
        if b["status"] != "ok":
            print(f"  {b['status']}: {b['title']}  {b['source_url']}")


def match_books(books: list[dict], lays, pages: list[list[dict]]):
    """{layout_id: [(book, {hole: page number}, notes)]}, by the distances printed."""
    out = defaultdict(list)
    for book, pp in zip(books, pages):
        words = [p["text"] for p in pp]
        book["pages"] = len(pp)
        book["layout_ids"] = []
        found = text.notes([p["columns"] for p in pp])
        for lay in lays:
            if lay.season == int(book["season"]):
                where = text.bind(words, lay)
                if where:
                    out[lay.layout_id].append((book, where, found))
                    book["layout_ids"].append(lay)
        hit = book["layout_ids"]
        book["status"] = "matched" if hit else "no_match"
        if hit:
            book["tournament_id"], book["course_id"] = hit[0].tournament_id, hit[0].course_id
        book["layout_ids"] = " ".join(sorted(str(x.layout_id) for x in hit))
    return out


def do_text(args) -> None:
    lays = manifest.layouts(args.seasons)
    maps = text.read_maps(lays, args.workers)
    listed = discover.read_books() if discover.books_csv().exists() else []
    seasons = {x.season for x in lays}
    folder = manifest.local() / "caddie_books"
    books = [b for b in listed if int(b["season"]) in seasons and b["local_pdf"]
             and (folder / b["local_pdf"]).exists()]
    pages = text.read_books([folder / b["local_pdf"] for b in books], args.workers)
    found = match_books(books, lays, pages)

    def wanted(lid, h):                 # no map, or one too poor to read
        return (lid, h) not in maps or maps[lid, h]["status"] == "unread"
    jobs = [(folder / book["local_pdf"], n, lay.layout_id, h) for lay in lays
            for book, where, _ in found.get(lay.layout_id, [])[:1] for h, n in where.items()
            if wanted(lay.layout_id, h)]
    for (_, _, lid, h), page in zip(jobs, text.read_book_holes([j[:2] for j in jobs], args.workers)):
        if page["status"] != "unread" or (lid, h) not in maps:
            maps[lid, h] = page
    for lay in lays:
        if text.distrust_silence([maps[lay.layout_id, h] for h in lay.holes if (lay.layout_id, h) in maps]):
            print(f"  layout {lay.layout_id} ({lay.name}): no rules on any hole, so none believed")

    new, meta, tally = [], [], Counter()
    for lay in lays:
        division = lay.divisions[0] if len(lay.divisions) == 1 else "MPO"
        facts = {}
        for h in lay.holes:
            page = maps.get((lay.layout_id, h))
            tally[page["status"] if page else "no page"] += 1
            if page is None:
                continue
            said = [n.get((h, d), "") for _, _, n in found.get(lay.layout_id, []) for d in ("", division)]
            facts[h], notes = reconcile.hole_facts(page, "\n".join(s for s in said if s), division)
            meta.append({"course_id": lay.course_id, "layout_id": lay.layout_id, "hole": h,
                         "map_asset_path": f"{lay.tournament_id}/hole-maps/{lay.layout_id}/hole{h}.jpg"
                         if lay.map_path(h).exists() else "", **notes})
        new += reconcile.rows_for(lay, facts, reconcile.source(lay.season))
    print(f"holes: {dict(tally)}")
    print(f"books: {dict(Counter(b['status'] for b in books))}")
    _merge(new, args)
    if not args.dry_run:
        discover.write_books(listed)
        ours = {(str(m["layout_id"]), int(m["hole"])) for m in meta}
        before = {(m["layout_id"], int(m["hole"])): m for m in reconcile.read_table(reconcile.meta_csv())}
        rest = [m for k, m in before.items() if k not in ours]
        for m in meta:                  # a shape comes from looking, not from here
            m["hole_shape"] = before.get((str(m["layout_id"]), int(m["hole"])), {}).get("hole_shape", "")
        rows = sorted(rest + meta, key=lambda m: (int(m["course_id"]), str(m["layout_id"]), int(m["hole"])))
        reconcile.write(reconcile.meta_csv(), rows, reconcile.META_FIELDS)


def do_vision(args) -> None:
    lays = manifest.layouts(args.seasons)
    if args.layouts:
        lays = [x for x in lays if x.layout_id in args.layouts]
    if args.from_csv:
        got = vision.read_csv(args.from_csv)
        by_id = {x.layout_id: x for x in lays}
        lost = {lid for lid, _ in got} - set(by_id)
        if lost:
            raise SystemExit(f"not archived layouts: {sorted(lost)}")
        new = [r for (lid, h), f in got.items()
               for r in reconcile.rows_for(by_id[lid], {h: f}, args.source)]
        _merge(new, args)
        return
    if not args.model:
        raise SystemExit("name the model to ask with --model, or give readings with --from-csv")
    have = {(r["layout_id"], int(r["hole"])) for r in reconcile.read_table(args.table)
            if r["attribute"] == "ob_tight"}
    jobs = [(x, h) for x in lays for h in x.holes
            if x.map_path(h).exists() and (str(x.layout_id), h) not in have][:args.limit]
    print(f"{len(jobs):,} pictures to send")
    if args.dry_run or not jobs:
        return
    if not args.yes:
        raise SystemExit("this costs money: run again with --yes to send them")
    client, new = vision.client(), []
    try:
        for x, h in jobs:
            division = x.divisions[0] if len(x.divisions) == 1 else "MPO"
            try:
                got = vision.ask(client, args.model, x.map_path(h), h, division, args.effort)
            except vision.Unusable as e:
                print(f"  layout {x.layout_id} hole {h}: no reading ({e})")
                continue
            new += reconcile.rows_for(x, {h: {k: got[k] for k in vision.ATTRIBUTES}},
                                      reconcile.source(x.season, "vision"))
    finally:
        if new:                         # a failure part way keeps what was paid for
            _merge(new, args)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="python -m dgpt.media", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = p.add_subparsers(dest="step", required=True)
    for name, fn in (("discover", do_discover), ("text", do_text), ("vision", do_vision)):
        s = steps.add_parser(name)
        s.set_defaults(fn=fn)
        s.add_argument("--seasons", type=int, nargs="+", help="default: every archived season")
        s.add_argument("--dry-run", action="store_true")
        s.add_argument("--table", type=Path, default=reconcile.staged_csv())
        s.add_argument("--workers", type=int, default=4)
        if name == "discover":
            s.add_argument("--book-seasons", type=int, nargs="+",
                           help="seasons to list books for, archived or not")
        if name == "vision":
            s.add_argument("--from-csv", type=Path)
            s.add_argument("--source", default="caddie:map_vision", help="for --from-csv")
            s.add_argument("--model", help="the Claude model to ask")
            s.add_argument("--effort", default="medium")
            s.add_argument("--layouts", type=int, nargs="+")
            s.add_argument("--limit", type=int)
            s.add_argument("--yes", action="store_true", help="send the pictures, which costs money")
    args = p.parse_args(argv)
    args.fn(args)
