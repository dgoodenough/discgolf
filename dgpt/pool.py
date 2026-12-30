"""Players good enough for the tour who weren't on it last season.

The forecasts start from last season's World Standings, and a new season always
has starters who aren't there: about 80 MPO and 20 FPO players rated as in FLOOR
in a year, most of them for one stop near home. Everyone who could be one is
added here as a row of their own, with no points and a small chance of playing.

Who they are comes from two lists:

    current_ratings.json   everyone the PDGA rates in the division, and how good they are
    atier_starts.csv       who has started an A-tier, by name and country:
                               python -m dgpt.pool build 2026    # once a season, after the last A-tier

`player_pool.csv` keeps the names and countries of the rest, off the same PDGA
listing the ratings are read from (ratings.refresh_if_stale). A player nobody
has given us a name for yet stays out until it arrives.

How often they play is fitted on who turned up in 2026 without having been
there in 2025 (`python -m dgpt.pool fit 2026`): most never do, the rest usually enter
one event near home, and a couple a year join the tour outright. Nobody's
chance is zero anywhere: Europeans do come over for a US major.
"""
from __future__ import annotations

import argparse
import csv
import math
import re
import time
import urllib.error
from collections import Counter
from functools import lru_cache

import numpy as np

from . import config, fields
from .guests import Guests

STARTS = config.DATA_DIR / "atier_starts.csv"
PROFILES = config.DATA_DIR / "player_pool.csv"
PROFILE_FIELDS = ["pdga_number", "name", "country"]
STARTS_FIELDS = ["season", "tournament_id", "host", "division", "pdga_number", "name", "country", "rating"]
# Rated below this, a start is not worth a line: nobody reads it.
KEEP = {"MPO": 930, "FPO": 800}

SEARCH = ("https://www.pdga.com/tour/search?date_filter%5Bmin%5D%5Bdate%5D={y}-01-01"
          "&date_filter%5Bmax%5D%5Bdate%5D={y}-12-31&Tier%5B%5D=A&page={page}")
PAGES = 30           # far more than there are
PAGE_WAIT = 8.0


def _a_tiers(season: int) -> list[tuple[int, str]]:
    """(tournament, country) of every A-tier of a season that pros could enter."""
    import html

    from . import lands, live_api
    out: dict[int, str] = {}
    for page in range(PAGES):
        raw, found = live_api._fetch_page(SEARCH.format(y=season, page=page)), 0
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", raw, re.S):
            m = re.search(r'href="/tour/event/(\d+)"', row)
            cells = [html.unescape(re.sub(r"<[^>]+>", " ", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            if not m or len(cells) < 8:
                continue
            found += 1
            if cells[2] != "Am":
                out[int(m.group(1))] = lands.ISO.get(cells[6].split(", ")[-1], "")
        if not found:
            return sorted(out.items())
        time.sleep(PAGE_WAIT)
    raise RuntimeError(f"more than {PAGES} pages of A-tiers")


def build(season: int, events: list[tuple[int, str]] | None = None) -> list[dict]:
    """Read a season's A-tiers off PDGA live scoring (no login) into STARTS:
    whoever has a first-round card. Two requests an event."""
    from . import live_api
    rows = [r for r in _read() if r["season"] != season]
    for tid, host in events or _a_tiers(season):
        for division in ("MPO", "FPO"):
            try:
                sheet = live_api.fetch_round(tid, division, 1, cache=True)
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                continue             # not a division there, or not scored live
            for s in sheet.get("scores") or []:
                rating = int(s.get("Rating") or 0)
                if s.get("PDGANum") and rating >= KEEP[division]:
                    rows.append({"season": season, "tournament_id": tid, "host": host, "division": division,
                                 "pdga_number": int(s["PDGANum"]), "name": " ".join((s.get("Name") or "").split()),
                                 "country": s.get("Country") or "", "rating": rating})
    rows.sort(key=lambda r: (r["season"], r["tournament_id"], r["division"], r["pdga_number"]))
    with open(STARTS, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=STARTS_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    _load.cache_clear()
    return [r for r in rows if r["season"] == season]


def _read() -> tuple[dict, ...]:
    return _load(STARTS)


@lru_cache(maxsize=2)
def _load(path) -> tuple[dict, ...]:
    if not path.exists():
        return ()
    with open(path, newline="", encoding="utf-8") as f:
        return tuple({**r, **{k: int(r[k]) for k in ("season", "tournament_id", "pdga_number", "rating")}}
                     for r in csv.DictReader(f))


# --------------------------------------------------------------- who is in it

# Rated below this, a whole season on tour makes the Cup less than one time in
# ten thousand (measured on the 2027 projection).
FLOOR = {"MPO": 985, "FPO": 895}


def _profiles() -> dict[int, tuple[str, str]]:
    if not PROFILES.exists():
        return {}
    with open(PROFILES, newline="", encoding="utf-8") as f:
        return {int(r["pdga_number"]): (r["name"], r["country"]) for r in csv.DictReader(f)}


def profile(rec: dict) -> tuple[str, str]:
    """(name, country code) from a player-statistics record. The PDGA leaves the
    country out for players who keep it private."""
    from . import lands
    name = " ".join(f"{rec.get('first_name') or ''} {rec.get('last_name') or ''}".split())
    where = str(rec.get("country") or "").strip()
    return name, lands.ISO.get(where, where.upper() if len(where) == 2 else "")


def save_profiles(found: dict[int, tuple[str, str]]) -> str:
    """Keep what a sweep of the ratings gave: a field that came back empty
    never wipes one on file, and nobody is dropped. Written only on a change."""
    old = _profiles()
    new = dict(old)
    for n, (name, country) in found.items():
        was = old.get(n, ("", ""))
        new[n] = (name or was[0], country or was[1])
    if new != old:
        PROFILES.parent.mkdir(parents=True, exist_ok=True)
        with open(PROFILES, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(PROFILE_FIELDS)
            w.writerows((n, *new[n]) for n in sorted(new))
    named, placed = sum(bool(v[0]) for v in new.values()), sum(bool(v[1]) for v in new.values())
    return f"player pool: {len(new)} profiles, {named} with a name, {placed} with a country"


def people() -> dict[int, tuple[str, str]]:
    """{pdga: (name, country)} of everyone we could add, "" for a country the PDGA doesn't give."""
    out = _profiles()
    for r in _read():
        was = out.get(r["pdga_number"], ("", ""))
        out[r["pdga_number"]] = (was[0] or r["name"], was[1] or r["country"])
    return out


def countries() -> dict[int, str]:
    """fields.load_countries, with the pool's players in it."""
    return {**{n: c for n, (_, c) in people().items() if c}, **fields.load_countries()}


def roster(division: str, have: set[int], floor: float | None = None) -> list[dict]:
    """The pool as table rows, best rated first. `have`: already in the table."""
    from . import ratings
    floor, who = FLOOR[division] if floor is None else floor, people()
    if not who:
        return []
    rows = [{"pdga_number": n, "name": who[n][0], "country": who[n][1], "rating": r,
             "rank": None, "points": 0.0, "events": [], "pool": True}
            for n, r in ratings.current(division).items()
            if r >= floor and n not in have and who.get(n, ("",))[0]]
    return sorted(rows, key=lambda r: (-r["rating"], r["pdga_number"]))


# --------------------------------------------------------------- how often

CENTRE = {"MPO": 1000.0, "FPO": 910.0}
TOP = 30.0                    # rating points above it where rating stops counting: nobody left to fit on
# Log odds of entering an elite stop at home, over a season: a level, per 10
# rating points, any A-tier last season, per log of how many, per log of 1 +
# tour starts the season before that, being European (four or five stops, and
# half the field is local). Then the log of how alike they are (Beta's a + b).
ENTRY = {"MPO": (-5.43, 0.43, 0.45, 0.67, 0.30, 1.76, 3.23),
         "FPO": (-5.12, 0.37, 0.85, 0.34, 0.53, 0.91, 3.04)}
# The same, for joining the tour: a level and per 10 rating points. From the
# 14 newcomers of 2023-26 who played eight or more events.
JOINS = {"MPO": (-6.1, 1.0), "FPO": (-4.6, 1.0)}
JOINED = 0.6                  # of the events near home they then play
JOINED_ABROAD = 0.2
# Newcomers per event against an elite stop's, in North America
CLASS = {"elite_plus": 1.8, "jomez": 2.3, "major": 2.8, "doubles": 0.35}
# ... and on the other side of the Atlantic: (majors, the rest)
ABROAD = {"EU": (0.07, 0.02), "NA": (0.24, 0.07)}
# Within Europe: at a stop in their own country, and in another one
EURO_HOME, EURO_AWAY = 3.0, 0.65
EUROPE = "EU"                 # the host of a European stop whose country we can't tell


NORTH_AMERICA = ("US", "CA")


def side(country: str) -> str:
    """Which half of the calendar someone calls home."""
    return "EU" if country in fields.EU_COUNTRIES else "NA"


def _features(division: str, rating, a_tiers, before, european) -> np.ndarray:
    n = np.asarray(a_tiers, dtype=float)
    return np.stack([np.ones(n.size), np.minimum(np.asarray(rating, dtype=float) - CENTRE[division], TOP) / 10,
                     n > 0, np.log(np.maximum(n, 1)), np.log1p(before), np.asarray(european, dtype=float)], 1)


def odds_at(cls: str, host: str, country: np.ndarray, european: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(times their share, P(plays) if on tour) at one event, per player.
    `host`: the country of a European stop, "" for one in North America."""
    home = european == bool(host)
    if not host:
        there = CLASS.get(cls, 1.0)
    else:
        there = 1.0 if host == EUROPE else np.where(country == host, EURO_HOME, EURO_AWAY)
    away = ABROAD["NA" if host else "EU"][cls != "major"]
    return np.where(home, there, away), np.where(home, JOINED, JOINED_ABROAD)


def _tour_starts(season: int, division: str) -> dict[int, set[int]]:
    """{pdga: events started} off the season's archive."""
    path = config.DATA_DIR / "archive" / str(season) / "rounds.csv"
    out: dict[int, set[int]] = {}
    if path.exists():
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["division"] == division and r["pdga_number"]:
                    out.setdefault(int(r["pdga_number"]), set()).add(int(r["tournament_id"]))
    return out


def a_tiers(season: int, division: str) -> Counter:
    return Counter(r["pdga_number"] for r in _read() if r["season"] == season and r["division"] == division)


def _entry(division: str, rating, pdga: list[int], prior_season: int, european: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(features, share of an elite stop's worth of events entered) per player."""
    last, before = a_tiers(prior_season, division), _tour_starts(prior_season - 1, division)
    x = _features(division, rating, [last[n] for n in pdga], [len(before.get(n, ())) for n in pdga], european)
    return x, 1 / (1 + np.exp(-(x @ np.array(ENTRY[division][:-1]))))


def chance_in_europe(division: str, rating, pdga: list[int], country: np.ndarray, prior_season: int, host: str) -> np.ndarray:
    """P(plays) at one of the DGPT's European stops, for Europeans from the pool."""
    share = _entry(division, rating, pdga, prior_season, np.ones(len(pdga)))[1]
    return np.minimum(share * odds_at("elite", host or EUROPE, country, np.ones(len(pdga), dtype=bool))[0], 1.0)


def guests(rows: list[dict], division: str, events: list[tuple[int, str, str]], prior_season: int,
           missed: list[tuple[str, str]] = (), closed: tuple[int, ...] = ()) -> Guests | None:
    """How often each pool row plays. `events`: (key, class, host) of what
    is left; `missed`, the same of what this season has already played, all of
    it without them; `closed`, the keys whose entry list is out, also without them."""
    if not rows:
        return None
    pdga = [r["pdga_number"] for r in rows]
    rating = np.array([float(r["rating"]) for r in rows])
    country = np.array([r["country"] for r in rows])
    european = np.array([side(c) == "EU" for c in country])
    x, share = _entry(division, rating, pdga, prior_season, european)
    alike = np.exp(ENTRY[division][-1])
    level, slope = JOINS[division]
    joins = 1 / (1 + np.exp(-(level + slope * x[:, 1])))
    a, b = share * alike, (1 - share) * alike
    for cls, host in missed:           # each event without them makes the next one less likely
        there, on_tour = odds_at(cls, host, country, european)
        b = b + there
        joins = joins * (1 - on_tour) / (1 - joins * on_tour)
    odds, joined = {}, {}
    for key, cls, host in events:
        odds[key], joined[key] = odds_at(cls, host, country, european) if key not in closed else (np.zeros(len(rows)),) * 2
    return Guests(a, b, joins, odds, joined)


# ----------------------------------------------------------------- the fit

_GRID = np.linspace(-14, 4, 181)        # log odds of the share of events someone enters


def _events(season: int, division: str) -> dict[int, tuple[str, str]]:
    """{tournament: (class, host)} of a finished season's ordinary events."""
    from . import lands
    with open(config.DATA_DIR / "archive" / str(season) / "events.csv", newline="", encoding="utf-8") as f:
        return {int(r["tournament_id"]): (r["cls"], "" if (c := lands.ISO.get(r["country"], "")) in NORTH_AMERICA else c)
                for r in csv.DictReader(f) if r["division"] == division and r["cls"] not in ("championship", "playoff")}


def _likelihood(x: np.ndarray, came: list[list[tuple[bool, float]]]):
    """Minus the log likelihood of a set of ENTRY numbers, lightly held to zero."""
    share = 1 / (1 + np.exp(-_GRID))
    seen = np.array([sum(np.log(p) if y else np.log1p(-p) for y, q in row for p in (np.minimum(share * q, 0.97),)) for row in came])
    never = np.array([not any(y for y, _ in row) for row in came])
    gamma = np.vectorize(math.lgamma)

    def loss(w: np.ndarray) -> float:
        mean, alike = 1 / (1 + np.exp(-(x @ w[:-1]))), np.exp(w[-1])
        a, b = mean * alike, (1 - mean) * alike
        beta = np.exp(a[:, None] * np.log(share) + b[:, None] * np.log1p(-share)
                      - (gamma(a) + gamma(b) - gamma(a + b))[:, None]) * (_GRID[1] - _GRID[0])
        like = (beta * np.exp(seen)).sum(axis=1) + np.maximum(1 - beta.sum(axis=1), 0) * never   # below the grid: never seen
        return float(-np.log(like + 1e-300).sum() + 0.125 * np.sum(w[1:-1] ** 2))
    return loss


def _minimise(f, w: np.ndarray, rounds: int = 60) -> np.ndarray:
    """BFGS with numerical slopes: the repo has no scipy."""
    def slope(w):
        return np.array([(f(w + e) - f(w - e)) / 2e-3 for e in np.eye(w.size) * 1e-3])
    h, v, g = np.eye(w.size) * 0.02, f(w), slope(w)
    for _ in range(rounds):
        step, t = -h @ g, 1.0
        while f(w + t * step) > v + 1e-4 * t * (g @ step) and t > 1e-6:
            t /= 2
        s = t * step
        after, new = slope(w + s), f(w + s)
        y = after - g
        if s @ y > 1e-10:
            m = np.eye(w.size) - np.outer(s, y) / (s @ y)
            h = m @ h @ m.T + np.outer(s, s) / (s @ y)
        done, w, v, g = v - new < 1e-4, w + s, new, after
        if done:
            break
    return w


def fit(season: int) -> None:
    """Refit ENTRY on who started in `season` without having been on tour the
    season before, and grade it on players left out."""
    from . import ratings
    for division in ("MPO", "FPO"):
        held, last = ratings.current(division), _tour_starts(season - 1, division)
        now, events, who = _tour_starts(season, division), _events(season, division), countries()
        pdga = [n for n, r in held.items() if r >= FLOOR[division] and n not in last]
        country = np.array([who.get(n, "") for n in pdga])
        european = np.array([side(c) == "EU" for c in country])
        x, _ = _entry(division, [held[n] for n in pdga], pdga, season - 1, european)
        odds = {t: odds_at(cls, host, country, european)[0] for t, (cls, host) in events.items()}
        came = [[(t in now.get(n, ()), float(odds[t][i])) for t in events] for i, n in enumerate(pdga)]
        start = np.array(ENTRY[division])
        w = _minimise(_likelihood(x, came), start)
        print(f"{division} ENTRY {tuple(round(float(v), 2) for v in w)}")
        fold, joined = np.random.default_rng(0).integers(0, 4, len(pdga)), np.zeros(len(pdga))
        for k in range(4):
            out = fold == k
            v = _minimise(_likelihood(x[~out], [c for c, o in zip(came, out) if not o]), start)
            mean, alike = 1 / (1 + np.exp(-(x[out] @ v[:-1]))), np.exp(v[-1])
            share = np.random.default_rng(1).beta(mean * alike, (1 - mean) * alike, (2000, mean.size))
            joined[out] = 1 - np.prod([1 - np.minimum(share * odds[t][out], 0.97) for t in events], axis=0).mean(axis=0)
        real = np.array([any(y for y, _ in row) for row in came])
        print(f"    left out, came at all: {joined.sum():.0f} expected, {real.sum()} did, of {len(pdga)}")
        for lo, hi in ((0, 0.08), (0.08, 0.2), (0.2, 0.4), (0.4, 1)):
            m = (joined >= lo) & (joined < hi)
            print(f"        {lo:.0%} to {hi:.0%}: {joined[m].sum():.0f} expected, {real[m].sum()} did, of {m.sum()}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=("build", "fit"))
    ap.add_argument("season", nargs="?", type=int, default=config.SEASON - 1)
    args = ap.parse_args()
    if args.cmd == "build":
        rows = build(args.season)
        print(f"{STARTS.name}: {len({r['tournament_id'] for r in rows})} A-tiers of {args.season}, {len(rows)} starts")
    else:
        fit(args.season)


if __name__ == "__main__":
    main()
