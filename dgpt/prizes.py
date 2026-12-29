"""Prize money: what each finishing position paid at last season's events.

The What-if tab's winnings estimate. The PDGA's event pages list the prize
beside every finisher; this keeps them in finishing order in
data/prizes_<season>.csv, one row per event and division, and `curve` averages
them by class. Read once, after a season ends, never by the refresh:

    python -m dgpt.prizes --season 2026

Prize money only, in US dollars as the PDGA lists it: no sponsor, appearance or
season-long bonus money. Next season's purses are not announced, so the tab
pays last season's.
"""
from __future__ import annotations

import argparse
import csv
import html
import re
import time

import numpy as np

from . import config, live_api, season2027

SEASON = 2026                 # the season whose purses the projection pays
FIELDS = ("tournament_id", "division", "cls", "name", "prizes")
# Not a points event in 2026, so not on that schedule; a major in 2027.
ALSO = [{"tournament_id": 97346, "name": "United States Disc Golf Championship", "cls": "major", "divs": ("MPO",)}]


def path(season: int = SEASON):
    return config.DATA_DIR / f"prizes_{season}.csv"


def parse(page: str, division: str) -> list[int]:
    """Prizes in finishing order, 0 for the unpaid; [] when the page has no
    such division or lists no prizes. Raises on money that is not in dollars."""
    parts = re.split(r'<h3 class="division" id="([^"]+)"', page)
    body = dict(zip(parts[1::2], parts[2::2])).get(division, "")
    table = re.search(r'<table class="results.*?</table>', body, re.S)
    if not table:
        return []
    out = []
    for row in re.findall(r"<tr\b.*?</tr>", table.group(0), re.S):
        cell = re.search(r'<td[^>]*class="prize"[^>]*>(.*?)</td>', row, re.S)
        if not cell:
            continue
        text = html.unescape(re.sub(r"<[^>]+>", "", cell.group(1))).strip()
        if text and not re.fullmatch(r"\$[\d,]+(\.\d+)?", text):
            raise ValueError(f"not a dollar amount: {text!r}")
        out.append(round(float(text[1:].replace(",", ""))) if text else 0)
    return out if any(out) else []


def load(season: int = SEASON) -> list[dict]:
    if not path(season).exists():
        return []
    with open(path(season), encoding="utf-8") as f:
        return [{**r, "prizes": [int(x) for x in r["prizes"].split()]} for r in csv.DictReader(f)]


def curve(division: str, cls: str, depth: int, season: int = SEASON) -> list[int]:
    """Average dollars by finishing position (index 0 = first) over the class's
    events, cut after the last one paid. [] when none is on file."""
    rows = [r["prizes"] for r in load(season) if r["division"] == division and r["cls"] == cls]
    if not rows:
        return []
    pay = np.zeros((len(rows), depth))
    for i, p in enumerate(rows):
        # largest first: an amateur who turns the cash down leaves a gap
        p = sorted(p, reverse=True)[:depth]
        pay[i, : len(p)] = p
    mean = pay.mean(axis=0)
    return [int(round(x)) for x in mean[: np.flatnonzero(mean)[-1] + 1]]


def fetch(season: int = SEASON) -> None:
    with open(config.DATA_DIR / f"schedule_{season}.csv", encoding="utf-8") as f:
        events = [{**r, "divs": [d for d in ("MPO", "FPO") if r[d.lower()] == "True"]} for r in csv.DictReader(f)]
    classes = {e.cls for e in season2027.load()}
    rows = []
    for e in events + (ALSO if season == SEASON else []):
        if e["cls"] not in classes or e["cls"] == "doubles":      # doubles pays teams
            continue
        page = live_api._fetch_page(live_api.EVENT_PAGE.format(tid=e["tournament_id"]))
        for div in e["divs"]:
            prizes = parse(page, div)
            print(f"{e['tournament_id']} {div} {e['cls']:12} {len(prizes):4} places  ${sum(prizes):>8,}  "
                  f"first ${max(prizes, default=0):,}  {e['name'][:44]}")
            if prizes:
                rows.append({"tournament_id": e["tournament_id"], "division": div, "cls": e["cls"],
                             "name": e["name"], "prizes": " ".join(map(str, prizes))})
        time.sleep(1.0)
    with open(path(season), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--season", type=int, default=SEASON)
    fetch(ap.parse_args().season)
