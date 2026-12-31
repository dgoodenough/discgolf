"""Rookie of the Year: who is still a rookie, for the odds the simulation counts.

The DGPT's rule since 2024 (https://www.dgpt.com/awards/): a player's rookie
year is the first season in which they

  - begin the season with a Tour Card, or
  - play six World Standings points events (majors and Elite Series), or
  - complete their tenth, counted over their career, or
  - qualify for the DGPT Championship.

Everyone has one, once. The last three depend on how the season goes, so the
simulation settles them in every simulated season (simulate._rookies): the
rookie who ends highest in the standings takes that season's award.

THE AWARD ITSELF IS PART VOTE: a third standings, a third media, a third Tour
Card holders. What is forecast here is the standings part, the top rookie.

Two stages, like dgpt/tourcards.py:

  python -m dgpt.rookies build
      by hand, once the season before is final and archived. Writes
      data/rookies_<season>.csv: every player with a tour start before the
      season, how many they have, and their rookie year if they have had it.
      Someone not in the file has never started one, so is still eligible.
      ~2 minutes of public pages the first time; they are cached.

  candidates(division, players)
      pure: that file, plus who holds a card for the season (dgpt/tourcards.py),
      which can still change until registration closes.

What counts as a start. Every event-division that paid World Standings points
in data/archive/ (2022 on), and before it the majors, National Tour and DGPT
events on PDGA's results pages, back to 2003. The US Silver events of 2022-23
count (the rule grandfathers them); the USDGC does before 2022 only when it
was a listed major, and from 2027, when it pays points.

What cannot be seen: cards given by exemption or as partial ones, and the
European Tour Cards of 2025 and 2026. StatMando's own rookie standings name the
2026 rookies, however they got there, so the builder takes that list as it is.
For 2025 the DGPT gave European cards to the top 16 MPO and 8 FPO of the 2024
Europe standings; rebuilt from results, that band held nobody whose rookie year
this file leaves open.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import config, tourcards

SOURCE = "https://www.dgpt.com/awards/"
SEASON_STARTS = 6       # points events in one season
CAREER_STARTS = 10      # points events ever
FIELDS = ("division", "pdga_number", "name", "starts", "rookie_year", "why")

FIRST_YEAR = 2003                       # the first National Tour
POINTS_CLASSES = ("elite", "elite_plus", "major", "playoff", "championship", "doubles", "jomez")
CARD_LIST = "https://www.statmando.com/stats/qual-dgpt-tourcard-{year}-{div}"
ROOKIE_LIST = "https://www.statmando.com/rankings/dgpt-rookies/{div}"
# named by the DGPT's awards as rookies of a season, on a card no list shows
NAMED = {("FPO", 216558): (2025, "2025 runner-up")}


def path(season: int | None = None) -> Path:
    return config.DATA_DIR / f"rookies_{season or config.SEASON}.csv"


def load(division: str, season: int | None = None) -> dict[int, dict] | None:
    """{pdga: {"starts", "rookie_year"}}, or None without a file: no forecast
    of the award is made for that season."""
    p = path(season)
    if not p.exists():
        return None
    with p.open(newline="", encoding="utf-8") as f:
        return {int(r["pdga_number"]): {"starts": int(r["starts"]),
                                        "rookie_year": int(r["rookie_year"]) if r["rookie_year"] else None}
                for r in csv.DictReader(f) if r["division"] == division}


class Candidates:
    """The players whose rookie year this could be, in roster order."""

    def __init__(self, open_: np.ndarray, card: np.ndarray, starts: np.ndarray):
        self.open = open_        # (n,) no rookie year yet
        self.card = card         # (n,) and starts this season with a first Tour Card
        self.starts = starts     # (n,) points events before this season

    def eligible(self, played: np.ndarray, in_cup: np.ndarray) -> np.ndarray:
        """(c, n): it is their rookie year, given each simulated season's
        number of points events played and the Cup field."""
        return self.open & (self.card | (played >= SEASON_STARTS)
                            | (self.starts + played >= CAREER_STARTS) | in_cup)


def candidates(division: str, players: list[dict]) -> Candidates | None:
    """`players`: dicts with "pdga_number" and "name". None when there is no
    history file, or it cannot be read: a side number never costs the forecast."""
    try:
        history = load(division)
        if history is None:
            return None
        rows = [history.get(p["pdga_number"]) or {"starts": 0, "rookie_year": None} for p in players]
        open_ = np.array([r["rookie_year"] is None for r in rows], dtype=bool)
        cards = {}
        if tourcards.load_rules().get("card_season") == config.SEASON:
            cards = tourcards.classify([{"pdga": p["pdga_number"], "name": p["name"]} for p in players], division)
        card = np.array([cards.get(p["pdga_number"], {}).get("status") == tourcards.GUARANTEED
                         for p in players], dtype=bool)
        return Candidates(open_, card & open_, np.array([r["starts"] for r in rows]))
    except Exception as e:  # noqa: BLE001 - see docstring
        print(f"  rookies: skipped ({type(e).__name__}: {e})")
        return None


# ---------------------------------------------------------------- build

def rookie_year(starts: dict[int, int], cards: set[int], cups: set[int]) -> tuple[int | None, str]:
    """The first season that meets the rule, and how. `starts` is points events
    by season, `cards` and `cups` the seasons begun with a card and the Cups made."""
    total = 0
    for year in sorted(set(starts) | cards | cups):
        n = starts.get(year, 0)
        total += n
        if year in cards:
            return year, "Tour Card"
        if n >= SEASON_STARTS:
            return year, f"{n} events"
        if total >= CAREER_STARTS:
            return year, "10th event"
        if year in cups:
            return year, "Championship"
    return None, ""


def parse_results(page: str) -> dict[str, list[int]]:
    """{division: PDGA numbers} off a PDGA results page, pro open divisions only."""
    out: dict[str, list[int]] = {}
    tables = list(re.finditer(r'<table[^>]*class="results', page))
    for i, m in enumerate(tables):
        heads = re.findall(r'<h3 class="division" id="(\w+)"', page[tables[i - 1].end() if i else 0:m.start()])
        if heads and heads[-1] in ("MPO", "FPO"):
            body = page[m.start():tables[i + 1].start() if i + 1 < len(tables) else len(page)]
            out[heads[-1]] = [int(x) for x in re.findall(r'<td class="pdga-number">(\d+)</td>', body)]
    return out


def parse_rookies(page: str) -> list[str]:
    """The players on StatMando's rookie standings."""
    names = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        m = re.search(r'href="[^"]*/player/[^"]*">(.*?)</a>', tr, re.S)
        if m:
            names.append(html.unescape(re.sub(r"\s+", " ", m.group(1))).strip())
    return names


def _old_events() -> list[tuple[int, int, str]]:
    """(year, tournament id, name) of the points events data/archive/ does not have."""
    from . import archive
    skip = archive.SKIP_NAMES + ("College", "Women's National", "Non-DGPT", "non-DGPT", "NCDGC", "Am Side",
                                 "AM SIDE", "Team Disc Golf")
    # the DGPT's own early events, sanctioned as A-tiers without saying so
    early = {30560, 32553}

    def one(job):
        year, tier = job
        out = []
        for tid, name, klass in archive._search(year, tier):
            if klass == "Am" or any(s in name for s in skip):
                continue
            if tier in ("NT", "ES", "M") or "DGPT Silver" in name or tid in early or (year < 2022 and "DGPT" in name):
                out.append((year, tid, name))
        return out

    jobs = [(y, t) for y in range(FIRST_YEAR, 2022) for t in ("NT", "A", "M", "ES")] + [(2022, "A"), (2023, "A")]
    with ThreadPoolExecutor(3) as ex:
        return [e for part in ex.map(one, jobs) for e in part]


def _results(tid: int) -> dict[str, list[int]] | None:
    """One event's finishers, through a page cache; None if it has no page."""
    from . import archive, live_api
    p = config.DATA_DIR / "cache" / "rookies" / f"{tid}.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    try:
        out = parse_results(live_api._fetch_page(archive.EVENT_PAGE.format(tid=tid)))
    except Exception as e:  # noqa: BLE001 - named by the caller
        print(f"  {tid}: no results page ({type(e).__name__})")
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out), encoding="utf-8")
    return out


def build(season: int | None = None) -> Path:
    from . import archive, priorseason
    season = season or config.SEASON
    starts: dict[tuple[str, int], dict[int, int]] = defaultdict(lambda: defaultdict(int))
    cups: dict[tuple[str, int], set[int]] = defaultdict(set)
    names: dict[tuple[str, int], str] = {}

    events = _old_events()
    with ThreadPoolExecutor(3) as ex:
        for (year, _, name), res in zip(events, ex.map(_results, [e[1] for e in events])):
            for div, players in (res or {}).items():
                for pdga in set(players):
                    starts[div, pdga][year] += 1
                    if "Tour Championship" in name:
                        cups[div, pdga].add(year)
    print(f"  {len(events)} events before the archive")

    for year in range(2022, season):
        root = archive.season_dir(year)
        with open(root / "events.csv", newline="", encoding="utf-8") as f:
            cls = {(e["tournament_id"], e["division"]): e["cls"] for e in csv.DictReader(f)}
        seen = set()
        with open(root / "rounds.csv", newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if not r["pdga_number"]:
                    continue
                key, c = (r["division"], int(r["pdga_number"])), cls.get((r["tournament_id"], r["division"]))
                names[key] = r["name"]
                if c in POINTS_CLASSES and (key, r["tournament_id"]) not in seen:
                    seen.add((key, r["tournament_id"]))
                    starts[key][year] += 1
                    if c == "championship":
                        cups[key].add(year)

    by_name: dict[tuple[str, str], int] = {(d, tourcards._norm(n)): p for (d, p), n in names.items()}
    for div in ("MPO", "FPO"):
        for r in priorseason.load(season - 1, div):
            by_name.setdefault((div, tourcards._norm(r["name"])), r["pdga_number"])
            names.setdefault((div, r["pdga_number"]), r["name"])
    cards: dict[tuple[str, int], set[int]] = defaultdict(set)
    listed: dict[tuple[str, int], tuple[int, str]] = dict(NAMED)
    lost = []
    for div in ("MPO", "FPO"):
        for year in range(2024, season):
            rows = tourcards.parse_official(tourcards._fetch(CARD_LIST.format(year=year, div=div.lower())))
            if len(rows) < tourcards.MIN_OFFICIAL_ROWS:
                raise ValueError(f"{div} {year} Tour Card list: {len(rows)} rows parsed")
            for r in rows:
                pdga = by_name.get((div, tourcards._norm(r["name"])))
                if pdga:
                    cards[div, pdga].add(year)
                else:
                    lost.append(f"{r['name']} ({div} {year} card)")
        page = tourcards._fetch(ROOKIE_LIST.format(div=div.lower()))
        m = re.search(r"Week:\s*(\d{4})-", re.sub(r"<[^>]+>", " ", page))
        if not m or int(m.group(1)) != season - 1:
            raise ValueError(f"{div} rookie standings are not {season - 1}'s; keep the file there is")
        for name in parse_rookies(page):
            pdga = by_name.get((div, tourcards._norm(name)))
            if pdga:
                listed.setdefault((div, pdga), (season - 1, f"StatMando's {season - 1} rookies"))
            else:
                lost.append(f"{name} ({div} rookie list)")
    print(f"  {len(lost)} listed names not matched to a player: {', '.join(lost) or 'none'}")

    out = []
    for key in sorted(set(starts) | set(cards) | set(listed)):
        year, why = rookie_year(starts[key], cards[key], cups[key])
        if key in listed and (year is None or listed[key][0] < year):
            year, why = listed[key]
        out.append({"division": key[0], "pdga_number": key[1], "name": names.get(key, ""),
                    "starts": sum(starts[key].values()), "rookie_year": year or "", "why": why})
    p = path(season)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    print(f"  wrote {p}: {len(out)} players, {sum(not r['rookie_year'] for r in out)} still to have a rookie year")
    return p


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Who can still be Rookie of the Year.")
    ap.add_argument("command", choices=["build"])
    ap.parse_args(argv)
    build()


if __name__ == "__main__":
    main()
