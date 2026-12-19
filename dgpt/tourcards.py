"""Tour Card status dots: who already holds a 2027 Tour Card, who might, who won't.

Not a model. The DGPT publishes the qualification routes
(data/tourcards_2027/rules.json carries them, with the source URL and date);
this module checks each player against the ones the repo has data for and
returns one of three statuses with a one-line reason:

  guaranteed  a published route is met by final 2026 results
  unknown     no tracked route is met, but one we cannot see could be
              (just outside a band, a prior card holder, no data on file)
  unlikely    outside every route we can check

The routes we cannot see — Q-Series standings, amateur majors, NADGT,
exemption and partial-card awards — are listed in the rules file and shipped
in the bundle's meta, so the page says what the dots do not know.

Two stages, so the classifier never touches season internals:

  python -m dgpt.tourcards build --bundle-dir DIR
      by hand, once the season is final. Reads the final-season bundles
      (DIR/mpo.json, DIR/fpo.json — e.g. `git show origin/site:docs/data/...`)
      and the public PDGA live API for the few events those bundles do not
      carry (the previous Cup's field, majors outside the points schedule,
      points-schedule events with no points in a division), and writes
      data/tourcards_2027/facts_<div>.json.

  classify(players, division)
      pure: a lookup of those facts plus the snapshot of the DGPT Europe
      standings (europe_standings_2026_<div>.csv, captured by hand from
      dgpt.com because the page needs a browser).

`annotate(bundle, division)` is the export hook and never raises.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import csv
import html
import io
import re
from pathlib import Path
from typing import Iterable

from . import config

DIR = config.DATA_DIR / "tourcards_2027"
RULES_PATH = DIR / "rules.json"

GUARANTEED, UNKNOWN, UNLIKELY = "guaranteed", "unknown", "unlikely"

# Classes in the season bundle that map to a route, and the route they feed.
CLASS_ROUTE = {"major": "major", "elite_plus": "plus_playoff",
               "playoff": "plus_playoff", "elite": "elite"}


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _norm(name: str) -> str:
    from .fields import _norm_name
    return _norm_name(name)


# ---------------------------------------------------------------- inputs

OFFICIAL_FIELDS = ("name", "slug", "date", "event", "method", "place", "rating")


def official_path(division: str, directory: Path = DIR) -> Path:
    return directory / f"official_{division.lower()}.csv"


def load_official(division: str, directory: Path = DIR) -> dict[str, dict]:
    """StatMando's live list of players already qualified for the card,
    keyed by normalised name. {} when no list has been cached yet."""
    path = official_path(division, directory)
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {_norm(r["name"]): r for r in csv.DictReader(f) if r.get("name")}


def parse_official(page: str) -> list[dict]:
    """The qualified-players table on a StatMando qual-dgpt-tourcard page:
    one row per player, under the route StatMando credits them with."""
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, flags=re.S):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)
        if len(tds) < 4:
            continue
        slug = re.search(r'href="[^"]*?/players?/([^"/?#]+)', tds[0])
        cells = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t))).strip() for t in tds]
        cells += [""] * (6 - len(cells))
        if not cells[0]:
            continue
        rows.append({"name": cells[0], "slug": slug.group(1) if slug else "",
                     "date": cells[1], "event": cells[2], "method": cells[3],
                     "place": cells[4], "rating": cells[5]})
    return rows


MIN_OFFICIAL_ROWS = 20   # a page shorter than this is a layout change, not news


def refresh_official(rules: dict | None = None, directory: Path = DIR, fetch=None) -> str:
    """Re-read both official lists into the tracked CSVs. Never raises: a
    failed fetch or a page that no longer parses keeps the cached copy, so a
    StatMando outage can't cost the forecast its dots, let alone a publish."""
    rules = rules if rules is not None else load_rules()
    urls = rules.get("statmando_lists") or {}
    fetch = fetch or _fetch
    out = []
    for division, url in urls.items():
        try:
            rows = parse_official(fetch(url))
            if len(rows) < MIN_OFFICIAL_ROWS:
                out.append(f"{division} kept cache ({len(rows)} rows parsed)")
                continue
            path = official_path(division, directory)
            old = path.read_text(encoding="utf-8") if path.exists() else None
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=OFFICIAL_FIELDS, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
            if buf.getvalue() != old:
                path.write_text(buf.getvalue(), encoding="utf-8")
                out.append(f"{division} {len(rows)} (updated)")
            else:
                out.append(f"{division} {len(rows)}")
        except Exception as e:  # noqa: BLE001 — see docstring
            out.append(f"{division} kept cache ({type(e).__name__})")
    return "official tour-card lists: " + ", ".join(out or ["none configured"])


def _fetch(url: str) -> str:
    import urllib.request
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (dgpt-forecast tour cards; github.com/dgoodenough/discgolf)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def load_rules(path: Path = RULES_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_facts(division: str, directory: Path = DIR) -> dict:
    """{world_rank: {pdga: rank}, finishes: {pdga: [[cls, event, place]]},
    championship: {year: [pdga]}}. Empty when not built yet."""
    path = directory / f"facts_{division.lower()}.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {
        "world_rank": {int(k): int(v) for k, v in raw.get("world_rank", {}).items()},
        "finishes": {int(k): v for k, v in raw.get("finishes", {}).items()},
        "championship": {str(y): [int(p) for p in ps]
                         for y, ps in raw.get("championship", {}).items()},
    }


def load_europe(division: str, directory: Path = DIR) -> list[dict]:
    """The DGPT Europe standings snapshot, in place order."""
    path = directory / f"europe_standings_2026_{division.lower()}.csv"
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        rows = [{"place": int(r["place"]), "pdga": int(r["pdga_number"]), "name": r["name"]}
                for r in csv.DictReader(f) if r.get("pdga_number")]
    return sorted(rows, key=lambda r: r["place"])


def load_prior_cards(division: str) -> set[str]:
    """Normalised names on the previous season's qualified list, if tracked."""
    path = config.DATA_DIR / f"tourcard_2026_{division.lower()}.csv"
    if not path.exists():
        return set()
    with open(path, newline="", encoding="utf-8") as f:
        return {_norm(r["name"]) for r in csv.DictReader(f)}


# ---------------------------------------------------------------- classify

def _performance_route(pdga: int, division: str, rules: dict, facts: dict) -> str | None:
    """Reason for the first non-Europe route this player meets, else None."""
    routes = rules["routes"]
    rank = facts.get("world_rank", {}).get(pdga)
    n = routes["world_standings"][division]
    if rank is not None and rank <= n:
        return f"{routes['world_standings']['label'].format(n=n)} ({_ordinal(rank)})"
    for year in sorted(facts.get("championship", {}), reverse=True):
        if pdga in facts["championship"][year]:
            return routes["championship"]["label"].format(year=year)
    finishes = facts.get("finishes", {}).get(pdga, [])
    for route in ("major", "plus_playoff", "elite"):
        n = routes[route][division]
        hits = sorted((place, event) for cls, event, place in finishes
                      if CLASS_ROUTE.get(cls) == route and place <= n)
        if hits:
            place, event = hits[0]
            return f"{routes[route]['label'].format(n=n)} ({_ordinal(place)}, {event})"
    return None


def classify(players: Iterable[dict], division: str, *, rules: dict | None = None,
             facts: dict | None = None, europe: list[dict] | None = None,
             prior_cards: set[str] | None = None,
             official: dict[str, dict] | None = None) -> dict[int, dict]:
    """{pdga: {"status", "reason"}} for every player with a PDGA number.

    `players` needs only "pdga" and "name". Everything else is the tracked
    inputs, injectable for tests."""
    division = division.upper()
    rules = rules if rules is not None else load_rules()
    facts = facts if facts is not None else load_facts(division)
    europe = europe if europe is not None else load_europe(division)
    prior_cards = prior_cards if prior_cards is not None else load_prior_cards(division)
    official = official if official is not None else load_official(division)
    routes, judge = rules["routes"], rules["judgement"]

    # Europe standings, with displacement: anyone already qualified another
    # way passes their place down, so the full cards go to the first N of
    # the remainder. Our "already qualified" set can only miss someone (an
    # untracked route), which would push cards further down — so a player
    # counted inside the band here is inside it for certain.
    full_n = routes["europe_full"][division]
    card_n = routes["europe_card"][division]
    europe_full: dict[int, int] = {}
    europe_place: dict[int, int] = {}
    qualified_in_card_band = 0
    for row in europe:
        europe_place[row["pdga"]] = row["place"]
        if _performance_route(row["pdga"], division, rules, facts):
            if row["place"] <= card_n:
                qualified_in_card_band += 1
            continue
        if len(europe_full) < full_n:
            europe_full[row["pdga"]] = row["place"]
    # If displacement also applies to the European card (the page does not
    # say), it reaches this deep.
    displaced_reach = card_n + qualified_in_card_band

    world = facts.get("world_rank", {})
    near_n = judge["near_world_rank"][division]
    out: dict[int, dict] = {}
    for p in players:
        pdga = p.get("pdga")
        if not pdga:
            continue
        pdga = int(pdga)
        # StatMando's list is the DGPT's own record of who has qualified, so it
        # outranks everything derived below (and catches the routes we can't
        # see: Q-Series, amateur majors, exemptions as they're awarded).
        row = official.get(_norm(p.get("name", "")))
        if row:
            how = row["method"] + ("" if row["event"].startswith("- No Event") or not row["event"]
                                   else f" ({row['event']})")
            out[pdga] = {"status": GUARANTEED, "reason": f"On the official qualified list: {how}"}
            continue
        reason = _performance_route(pdga, division, rules, facts)
        if reason:
            out[pdga] = {"status": GUARANTEED, "reason": reason}
            continue
        if pdga in europe_full:
            out[pdga] = {"status": GUARANTEED, "reason":
                         f"{routes['europe_full']['label'].format(n=full_n)} "
                         f"({_ordinal(europe_full[pdga])} in Europe)"}
            continue
        place = europe_place.get(pdga)
        if place is not None and place <= card_n:
            out[pdga] = {"status": GUARANTEED, "reason":
                         f"{routes['europe_card']['label'].format(n=card_n)} ({_ordinal(place)})"}
            continue
        rank = world.get(pdga)
        if place is not None and place <= displaced_reach:
            out[pdga] = {"status": UNKNOWN, "reason":
                         f"{_ordinal(place)} in the 2026 DGPT Europe standings. "
                         f"{judge['europe_displacement']}"}
        elif rank is not None and rank <= near_n:
            n = routes["world_standings"][division]
            out[pdga] = {"status": UNKNOWN, "reason":
                         f"{_ordinal(rank)} in the 2026 World Standings, just outside the top {n}: "
                         "an exemption or partial card is plausible"}
        elif _norm(p.get("name", "")) in prior_cards:
            out[pdga] = {"status": UNKNOWN, "reason": judge["held_2026_card"]}
        elif rank is None and place is None:
            out[pdga] = {"status": UNKNOWN, "reason": "No 2026 DGPT results on file"}
        else:
            out[pdga] = {"status": UNLIKELY, "reason":
                         "Not on the official qualified list, and outside every route we can check"
                         if official else
                         "Outside every route we can check (Q-Series and exemptions are not tracked)"}
    return out


def meta(rules: dict, statuses: dict[int, dict]) -> dict:
    counts = {s: 0 for s in (GUARANTEED, UNKNOWN, UNLIKELY)}
    for v in statuses.values():
        counts[v["status"]] += 1
    return {
        "season": rules["card_season"],
        "source": rules["source"],
        "as_of": rules["checked"],
        "published": rules["published"],
        "counts": counts,
        "untracked": rules["untracked_routes"],
    }


def annotate(bundle: dict, division: str) -> str:
    """Add players[].tour_card and meta.tour_card in place. Never raises: the
    dots are a side panel and must not be able to cost the forecast a publish.
    On any failure the bundle is left without the fields (the page then draws
    no dots) and the returned log line says why."""
    try:
        rules = load_rules()
        players = bundle.get("players") or []
        statuses = classify(players, division, rules=rules)
        if not any(v["status"] != UNKNOWN for v in statuses.values()):
            return "tour cards: skipped (no facts built — python -m dgpt.tourcards build)"
        for p in players:
            s = statuses.get(int(p["pdga"])) if p.get("pdga") else None
            if s:
                p["tour_card"] = s
        bundle.setdefault("meta", {})["tour_card"] = meta(rules, statuses)
        c = bundle["meta"]["tour_card"]["counts"]
        return f"tour cards: {c[GUARANTEED]} guaranteed, {c[UNKNOWN]} unknown, {c[UNLIKELY]} unlikely"
    except Exception as e:  # noqa: BLE001 — see docstring
        for p in bundle.get("players") or []:
            p.pop("tour_card", None)
        bundle.get("meta", {}).pop("tour_card", None)
        return f"tour cards: skipped ({type(e).__name__}: {e})"


# ---------------------------------------------------------------- build

def facts_from_bundle(bundle: dict, max_place: int) -> dict:
    """World ranks and route-relevant finishes from a final season bundle."""
    world, finishes = {}, {}
    for p in bundle["players"]:
        pdga = p.get("pdga")
        if not pdga:
            continue
        world[int(pdga)] = int(p["rank"])
        hits = [[b["cls"], b["event"], int(b["place"])] for b in p.get("banked", [])
                if b.get("cls") in CLASS_ROUTE and b.get("place") and b["place"] <= max_place]
        if hits:
            finishes[int(pdga)] = hits
    return {"world_rank": world, "finishes": finishes}


def build(division: str, bundle_path: Path, rules: dict | None = None) -> dict:
    """Write facts_<div>.json. Network: the PDGA live API, a handful of calls."""
    from . import live_api
    division = division.upper()
    rules = rules or load_rules()
    bundle = json.loads(Path(bundle_path).read_text(encoding="utf-8"))
    max_place = max(rules["routes"][r][division] for r in ("major", "plus_playoff", "elite"))
    facts = facts_from_bundle(bundle, max_place)
    season = bundle.get("meta", {}).get("season")

    def add(pdga: int, cls: str, event: str, place: int) -> None:
        facts["finishes"].setdefault(pdga, []).append([cls, event, place])

    # Points-schedule events the bundle banks nothing for in this division
    # (an event run without points for it), and majors outside the points
    # schedule altogether: read the finishing order from PDGA.
    banked_tids = {b["tid"] for p in bundle["players"] for b in p.get("banked", [])}
    todo = [(row["tid"], row["cls"], row["name"]) for row in bundle.get("schedule", [])
            if row.get("completed") and row["cls"] in CLASS_ROUTE and row["tid"] not in banked_tids]
    for tid in rules["events"]["extra_majors"].get(division, []):
        todo.append((tid, "major", None))
    for tid, cls, name in todo:
        rows = live_api.final_results(tid, division, use_cache=False)
        if not rows:
            continue
        name = name or live_api.fetch_event(tid).get("Name") or str(tid)
        for r in rows:
            if r["place"] <= max_place:
                add(int(r["pdga_number"]), cls, name, int(r["place"]))
        print(f"  {division} {name}: {len(rows)} finishers")

    # Championship fields: this season's Cup (from the bundle's schedule) and
    # the previous one (two-year exemption). The field is everyone who teed
    # off in round 1.
    cups = {}
    for row in bundle.get("schedule", []):
        if row["cls"] == "championship" and season:
            cups[str(season)] = row["tid"]
    prev = rules["events"]["championship_previous"]
    cups[str(prev["year"])] = prev["tid"]
    facts["championship"] = {}
    for year, tid in cups.items():
        scores = live_api.fetch_round(tid, division, 1).get("scores") or []
        facts["championship"][year] = sorted({int(s["PDGANum"]) for s in scores if s.get("PDGANum")})
        print(f"  {division} {year} Championship field: {len(facts['championship'][year])}")

    out = {
        "built": dt.date.today().isoformat(),
        "season": season,
        "bundle_generated": bundle.get("meta", {}).get("generated"),
        "world_rank": {str(k): v for k, v in sorted(facts["world_rank"].items())},
        "finishes": {str(k): v for k, v in sorted(facts["finishes"].items())},
        "championship": facts["championship"],
    }
    path = DIR / f"facts_{division.lower()}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    print(f"wrote {path}")
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="derive facts_<div>.json from the final season bundles")
    b.add_argument("--bundle-dir", type=Path, required=True,
                   help="directory holding the final-season mpo.json and fpo.json")
    s = sub.add_parser("show", help="print every player's status")
    s.add_argument("--bundle-dir", type=Path, required=True)
    args = ap.parse_args(argv)
    for div in ("MPO", "FPO"):
        path = args.bundle_dir / f"{div.lower()}.json"
        if args.cmd == "build":
            build(div, path)
        else:
            bundle = json.loads(path.read_text(encoding="utf-8"))
            res = classify(bundle["players"], div)
            for p in bundle["players"]:
                r = res.get(p["pdga"])
                if r:
                    print(f"{div}\t{p['rank']}\t{p['name']}\t{r['status']}\t{r['reason']}")


if __name__ == "__main__":
    main()
