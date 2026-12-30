"""Do players score better near home? Home-field advantage, graded.

    python -m dgpt.lab.home collect                  # hometowns and towns, once (~1 min)
    python -m dgpt.lab.home [--report notes/LAB_HOME.md]      # ~2 min

Home. PDGA Live's round sheets carry each player's city, state and country, but as
the profile reads today, on a 2022 event as on a 2026 one. Somebody who has moved is
misplaced before they did, and a home that is only a mailing address is wrong
throughout. Both shrink a real effect toward zero, so what is found here is more likely
too small than too big. Hometowns are kept in data/cache/home/, not in the
repo: it is public, and some of them are children's.

What was tried, all of it written down before the first look at a result:

    near      1 if home is within NEAR miles of the event: own bed, own courses.
              This is the question asked; the rest are its neighbors
    miles     log(1 + miles / 100), for an effect that fades instead of stopping
    state     1 if home is the event's state (its country, outside the US)
    abroad    1 if home is on another continent
    zones     hours of clock between home and event, from longitude
    course    log(1 + rounds on file at this course before the event): knowing it
    record    strokes a round beyond the model at this course before, shrunk by
              SHRINK rounds: playing it well

What each explains is what the live model, all of it, leaves over: strokes a round
beyond the field's average miss, below zero for better than forecast.

    effect        the average for players with it less the average without, against
                  the same event's field, tournaments and players both resampled
    same player   the same, against each player's own average over other events. A
                  local who gets in on a local's spot is not a tour player at home,
                  so this is the fairer one
    shuffled      the range of `effect` when every home is dealt to somebody else
    log score     gain a player over the live model, each event by a weight fitted
                  on events that ended before it, pulled toward zero as the small
                  signals are (dgpt.lab.signals)

The bar, set beforehand and the same as every other part's (dgpt.lab.factors): it earns
a place if its log score gain is 0.0005 or more in either division, clear of zero, and
the same player shows it too.

And who turns up: locals may play more of the events near them, which moves points
whether or not they play better there. `turnout_grade` asks it of each chance to play an
open US event: does the distance, against that player's average over the season's other
events, say more than their own rate at those and the event's draw? By log loss, each
season by a fit on the other four.

And whether that is worth having: `seasons_replayed` forecasts each season from the end
of the one before, as dgpt.lab.season does, with every North American's chance of
playing each US event moved by how far it is next to last season's, at a weight fitted
on the other seasons. Graded on who plays, on final points (how far the forecast's average
is from what each player scored, for those it gives POINTS or more) and on who finishes inside the points cut.

Added after the first look, to try to break what it showed: `same player` against
shuffled homes, by season, and for US players at US events alone.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import time
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .. import archive, availability, config, scoremodel
from . import data, season

CACHE = config.DATA_DIR / "cache" / "home"
NEAR = 100                    # miles
BANDS = (0, 50, 100, 250, 500, 1000, 2000, 1e9)
SHRINK = 6                    # rounds
MEASURES = ("near", "miles", "state", "abroad", "zones", "course", "record")
PULL, NOISE = 0.1, 20.0       # as dgpt.lab.signals
WARMUP = 3
BOOT = 2000
SHUFFLES = 200
BAR = 0.0005
OPEN = ("elite", "elite_plus", "jomez")       # events anybody may enter
POINTS = 100                  # forecast points that make a player's total worth grading
REGULAR = 5                   # starts in a season
# event towns GeoNames has under another name, and the ones it lacks
PLACES = {"Nokia And Tampere, Finland": "Nokia, Finland",
          "København SV, Denmark": "Copenhagen, Denmark", "Tallinn, 37, Estonia": "Tallinn, Estonia",
          "Lynchburg & Bedford County, Virginia": "Lynchburg, Virginia"}
SPOTS = {"Antioch, Tennessee": (36.06, -86.67), "Jeffersonville, Vermont": (44.64, -72.83),
         "Smugglers' Notch, Vermont": (44.59, -72.79), "Siggerud, Norway": (59.79, 10.87), "Nol, Sweden": (57.92, 12.06)}
HAMLETS = {("minocqua", "WI"): (45.87, -89.71), ("rose bud", "AR"): (35.33, -92.08), ("hawthorne", "FL"): (29.59, -82.09),
           ("hot springs", "NC"): (35.90, -82.83), ("quad cities", "IA"): (41.52, -90.55), ("quad cities", "IL"): (41.52, -90.55),
           ("powell butte", "OR"): (44.25, -121.02), ("north adams", "MI"): (41.97, -84.53), ("zionsville", "PA"): (40.46, -75.52),
           ("pittsville", "WI"): (44.44, -90.13), ("lakeside", "AZ"): (34.16, -109.98), ("montrose", "IA"): (40.53, -91.41),
           ("fiskarstrand", ""): (62.43, 6.30), ("tyreso", ""): (59.24, 18.23), ("siggerud", ""): (59.79, 10.87)}
STATES = dict(zip(
    ["Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware", "Florida",
     "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana", "Maine",
     "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi", "Missouri", "Montana", "Nebraska", "Nevada",
     "New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina", "North Dakota", "Ohio", "Oklahoma",
     "Oregon", "Pennsylvania", "Rhode Island", "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah",
     "Vermont", "Virginia", "Washington", "West Virginia", "Wisconsin", "Wyoming"],
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA "
    "RI SC SD TN TX UT VT VA WA WV WI WY".split()))
PROVINCES = {"AB": "01", "BC": "02", "MB": "03", "NB": "04", "NS": "07", "ON": "08", "QC": "10", "SK": "11"}   # GeoNames' codes
WORDS = {"st": "saint", "ft": "fort", "mt": "mount", "n": "north", "s": "south", "e": "east", "w": "west", "fls": "falls",
         "jct": "junction", "cty": "city", "ctr": "center", "hts": "heights", "spgs": "springs"}
SPELLED = {"munchen": "munich", "goteborg": "gothenburg", "kobenhavn": "copenhagen", "kobenhavn north": "copenhagen",
           "geneve": "geneva", "wien": "vienna", "torino": "turin", "praha 8": "prague", "aarhus north": "arhus",
           "saint polten": "sankt polten", "o fallon": "ofallon", "kristiansand south": "kristiansand", "tuscon": "tucson",
           "saint jean": "saint jean sur richelieu"}
COUNTRIES = {"Czech Republic": "CZ", "Denmark": "DK", "Estonia": "EE", "Finland": "FI", "Norway": "NO", "Sweden": "SE",
             "United States": "US"}


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.replace("ø", "o").replace("Ø", "O").replace("æ", "ae").replace("ß", "ss"))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower().replace(".", "").replace("-", " ").replace("'", "")
    s = " ".join(WORDS.get(w, w) for w in s.split())
    return SPELLED.get(s, s)


# --------------------------------------------------------------- collecting

def collect() -> str:
    """Every graded player's home as PDGA Live shows it, and where the towns are."""
    from .. import geodata, live_api
    CACHE.mkdir(parents=True, exist_ok=True)
    sheets = [(int(e["tournament_id"]), e["division"], int(e["sheets"].split(";")[0]), y) for y in data.seasons()
              for e in archive._read(archive.season_dir(y) / "events.csv") if e["sheets"] and e["cls"] != "doubles"]

    def read(job):
        tid, div, rnd, year = job
        body = live_api.fetch_round(tid, div, rnd)
        time.sleep(0.2)
        pools = body if isinstance(body, list) else [body]
        return year, tid, [s for p in pools for s in p.get("scores") or []]
    homes: dict[str, list] = {}
    changed: set[str] = set()
    with ThreadPoolExecutor(3) as pool:
        for year, tid, rows in pool.map(read, sheets):
            for s in rows:
                if s.get("PDGANum"):
                    home = [s.get("City") or "", s.get("StateProv") or "", s.get("Country") or ""]
                    was = homes.setdefault(str(s["PDGANum"]), home)
                    changed |= {str(s["PDGANum"])} if was != home else set()
    (CACHE / "homes.json").write_text(json.dumps(homes, ensure_ascii=False), encoding="utf-8")
    (CACHE / "cities.json").write_bytes(geodata.member(geodata.fetch("cities.json"), "cities.json"))
    return f"{len(homes)} players from {len(sheets)} sheets; {len(changed)} with more than one home"


class Towns:
    """(lat, lon) of a town by name, state or country. A name used twice in one goes
    to nobody unless the two are close together."""

    def __init__(self, cities: list[dict]):
        self.by: dict[tuple, list] = defaultdict(list)
        for c in cities:
            at = float(c["lat"]), float(c["lng"])
            self.by[_plain(c["name"]), c["country"]].append(at)
            if c["country"] in ("US", "CA"):
                self.by[_plain(c["name"]), c["country"], c["admin1"]].append(at)

    def find(self, city: str, state: str, country: str) -> tuple[float, float] | None:
        if (_plain(city), state) in HAMLETS:
            return HAMLETS[_plain(city), state]
        state = PROVINCES.get(state, state) if country == "CA" else state
        key = (_plain(city), country, state) if country in ("US", "CA") else (_plain(city), country)
        got = self.by.get(key) or []
        if not got or max(miles(got[0], x) for x in got) > 50:
            return None
        return got[0]


def miles(a, b) -> float:
    la, lo, lb, lp = map(math.radians, (*a[:2], *b[:2]))
    h = math.sin((lb - la) / 2) ** 2 + math.cos(la) * math.cos(lb) * math.sin((lp - lo) / 2) ** 2
    return 7917.5 * math.asin(min(1.0, math.sqrt(h)))


def places(towns: Towns) -> dict[int, tuple]:
    """{tournament: (lat, lon, state or country)}"""
    out = {}
    for y in data.seasons():
        for e in archive._read(archive.season_dir(y) / "events.csv"):
            loc = PLACES.get(e["location"], e["location"])
            city, _, region = loc.partition(", ")
            country = COUNTRIES[e["country"]]
            state = STATES[region] if country == "US" else ""
            at = SPOTS.get(loc) or towns.find(city, state, country)
            if at:
                out[int(e["tournament_id"])] = (*at, state or country)
    return out


def homes(towns: Towns) -> dict[int, tuple]:
    """{pdga: (lat, lon, state or country)}, the ones that can be placed"""
    out = {}
    for p, (city, state, country) in json.loads((CACHE / "homes.json").read_text(encoding="utf-8")).items():
        at = towns.find(city, state, country)
        if at:
            out[int(p)] = (*at, state if country == "US" else country)
    return out


# --------------------------------------------------------------- measuring

@dataclass
class Row:
    """One event-division: what the live model leaves over, and each player's measures."""
    event: data.Event
    who: np.ndarray           # PDGA numbers
    X: np.ndarray             # (n, MEASURES); NaN where the home is unknown
    away: np.ndarray          # miles from home, NaN where unknown
    beyond: np.ndarray        # strokes a round beyond the model's expectation, field average 0
    rating: np.ndarray        # the live model's
    won: np.ndarray


def measure(home, venue) -> list[float]:
    """near, miles, state, abroad, zones for a home (lat, lon, region) and an event's"""
    if home is None or venue is None:
        return [np.nan] * 5
    d = miles(home, venue)
    abroad = (home[1] < -30) != (venue[1] < -30) or home[1] > 60
    return [float(d <= NEAR), math.log1p(d / 100), float(home[2] == venue[2]), float(abroad), abs(home[1] - venue[1]) / 15]


def rows_for(events, div: str, home: dict, venue: dict) -> list[Row]:
    live, out = scoremodel.LIVE, []
    past: dict[tuple[int, int], list] = defaultdict(list)       # (player, course) -> [(end, rounds, sum beyond)]
    for e in sorted((e for e in events if e.division == div), key=lambda e: e.start):
        drawn = live.ratings(div, e.pdga, e.rating, components={**e.record, **e.signals})
        y = e.score / e.rounds
        beyond = y - y.mean() - live.expected(div, drawn, drawn.mean(), 1)
        beyond = beyond - beyond.mean()
        # the course each player's rounds were on (the one most of them were, where an event used two)
        course = []
        for i in range(e.n):
            ids, times = np.unique(e.h_course[e.h_i == i], return_counts=True)
            course.append(int(ids[times.argmax()]) if len(ids) else 0)
        X, away = [], []
        for i, p in enumerate(e.pdga.tolist()):
            seen = [x for x in past[p, course[i]] if x[0] < e.start] if course[i] else []
            n = sum(x[1] for x in seen)
            at = home.get(p)
            X.append([*measure(at, venue.get(e.tid)), math.log1p(n), sum(x[2] for x in seen) / (n + SHRINK)])
            away.append(miles(at, venue[e.tid]) if at and e.tid in venue else np.nan)
        out.append(Row(e, e.pdga, np.array(X), np.array(away), beyond, drawn, e.place == e.place.min()))
        for i, p in enumerate(e.pdga.tolist()):
            if course[i]:
                past[p, course[i]].append((e.end, e.rounds, beyond[i] * e.rounds))
    return out


def _stack(rows: list[Row]):
    return (np.concatenate([r.beyond for r in rows]), np.concatenate([np.full(len(r.who), float(r.event.rounds)) for r in rows]),
            np.concatenate([np.full(len(r.who), k) for k, r in enumerate(rows)]), np.concatenate([r.who for r in rows]))


def _within(v, w, group, n):
    """v less its group's weighted mean"""
    return v - (np.bincount(group, w * v, n) / np.maximum(np.bincount(group, w, n), 1e-12))[group]


def slope(x, y, w, event, player=None) -> float:
    """Strokes a round per unit of x, within events; and within players too, when given them."""
    ok = np.isfinite(x) & (w > 0)
    x, y, w, event = x[ok], y[ok], w[ok], event[ok]
    ne = event.max() + 1
    if player is None:
        x, y = _within(x, w, event, ne), _within(y, w, event, ne)
    else:
        player = player[ok]
        np_ = player.max() + 1
        for _ in range(12):               # both at once, by turns
            x, y = _within(x, w, event, ne), _within(y, w, event, ne)
            x, y = _within(x, w, player, np_), _within(y, w, player, np_)
    den = (w * x * x).sum()
    return float((w * x * y).sum() / den) if den > 1e-9 else np.nan


def spread_of(x, rows, same: bool, boot: int = 400, seed: int = 5) -> tuple[float, float, float]:
    """The slope, with a 95% interval from resampling tournaments and players both."""
    y, w, ev, who = _stack(rows)
    _, pl = np.unique(who, return_inverse=True)
    rng, got = np.random.default_rng(seed), []
    for _ in range(boot):                 # each event and each player counted a random number of times
        ww = w * rng.poisson(1, ev.max() + 1)[ev] * rng.poisson(1, pl.max() + 1)[pl]
        got.append(slope(x, y, ww, ev, pl if same else None))
    return (slope(x, y, w, ev, pl if same else None), *np.nanpercentile(got, [2.5, 97.5]))


def shuffled(rows: list[Row], home: dict, venue: dict, col: int, same: bool, times: int = SHUFFLES,
             seed: int = 9) -> np.ndarray:
    """The slope of measure `col` with every home dealt to another player on its side of the ocean, `times` times."""
    y, w, ev, who = _stack(rows)
    ids, pl = np.unique(who, return_inverse=True)
    held = [home.get(int(p)) for p in ids]
    known = np.array([h is not None for h in held])
    # every home against every event, once
    events = [r.event.tid for r in rows]
    table = np.array([[measure(h, venue.get(t))[col] for t in events] for h in held])
    rng, out = np.random.default_rng(seed), []
    abroad = np.array([h is not None and h[1] > -30 for h in held])       # dealt within each side of the ocean
    for _ in range(times):
        deal = np.arange(len(ids))
        for side in (known & abroad, known & ~abroad):
            at = np.flatnonzero(side)
            deal[at] = rng.permutation(at)
        out.append(slope(table[deal[pl], ev], y, w, ev, pl if same else None))
    return np.array(out)


# ---------------------------------------------------------------- grading

def _used(rows, cols):
    """Each row's measures, an unknown home as the field's average, less that average."""
    out = []
    for r in rows:
        X = r.X[:, cols]
        with np.errstate(all="ignore"):
            mean = np.nan_to_num(np.nanmean(X, axis=0)) if np.isfinite(X).any() else np.zeros(len(cols))
        X = np.where(np.isfinite(X), X, mean)
        out.append(X - X.mean(axis=0))
    return out


def fit(rows, used) -> np.ndarray:
    X, w = np.vstack(used), np.concatenate([np.full(len(r.who), float(r.event.rounds)) for r in rows])
    y = np.concatenate([r.beyond for r in rows])
    size = np.sqrt((w[:, None] * X ** 2).sum(0) / w.sum())
    size[size == 0] = 1.0
    Z = X / size
    return np.linalg.solve((Z.T * w) @ Z + NOISE / PULL ** 2 * np.eye(Z.shape[1]), (Z.T * w) @ y) / size


def grade(rows: list[Row], names) -> np.ndarray:
    """(events, 3): log score gain, players, change in -log P(the winner), walking forward"""
    from ..liereplay import win_odds
    cols = [MEASURES.index(n) for n in names]
    used, out = _used(rows, cols), []
    for k, r in enumerate(rows):
        past = [j for j, b in enumerate(rows) if b.event.end < r.event.start]
        if len(past) < WARMUP:
            continue
        said = used[k] @ fit([rows[j] for j in past], [used[j] for j in past])
        R = r.event.rounds
        sd = np.broadcast_to(scoremodel.LIVE.spread(r.event.division, r.rating, R), said.shape)
        miss = r.beyond * R
        gain = 0.5 * ((miss / sd) ** 2 - ((miss - said * R) / sd) ** 2)
        mu = scoremodel.LIVE.expected(r.event.division, r.rating, r.rating.mean(), R)
        odds = lambda m: -math.log(max(win_odds(m, sd)[r.won].sum(), 1e-6))
        out.append((gain.sum(), len(said), odds(mu + said * R) - odds(mu)))
    return np.array(out)


def _ci(g: np.ndarray, f, seed: int = 3) -> tuple[float, float, float]:
    pick = np.random.default_rng(seed).integers(0, len(g), (BOOT, len(g)))
    return (f(g), *np.percentile([f(g[i]) for i in pick], [2.5, 97.5]))


# --------------------------------------------------------------- who plays

def _open_us(rows, venue) -> dict[int, list[Row]]:
    out = defaultdict(list)
    for r in rows:
        if r.event.cls in OPEN and r.event.tid in venue and venue[r.event.tid][1] < -30:
            out[r.event.start.year].append(r)
    return out


def turnout(rows: list[Row], home: dict, venue: dict) -> list[tuple]:
    """[(band, chances, expected, played)] at open US events for US players on tour that season (5 starts or
    more): how often they played, by miles from home, against their own rate over the season's others."""
    out = defaultdict(lambda: np.zeros(3))
    for some in _open_us(rows, venue).values():
        starts = Counter(int(p) for r in some for p in r.who)
        for p, n in starts.items():
            if n < REGULAR or p not in home or home[p][1] > -30:
                continue
            for r in some:
                played = p in set(r.who.tolist())
                rate = (n - played) / (len(some) - 1)
                d = miles(home[p], venue[r.event.tid])
                k = next(i for i in range(len(BANDS) - 1) if BANDS[i] <= d < BANDS[i + 1])
                out[k] += (1, rate, played)
    return [(k, *out[k]) for k in sorted(out)]


def _logit(A: np.ndarray, a: np.ndarray) -> np.ndarray:
    b = np.zeros(A.shape[1])
    for _ in range(30):
        p = 1 / (1 + np.exp(-A @ b))
        b += np.linalg.solve((A.T * (p * (1 - p))) @ A + 1e-6 * np.eye(len(b)), A.T @ (a - p))
    return b


def turnout_grade(rows: list[Row], home: dict, venue: dict) -> dict:
    """{chances, loss (without distance), saved (value, low, high), slopes (by season)}"""
    D, lg = [], lambda p: math.log(p / (1 - p))
    for year, some in _open_us(rows, venue).items():
        sets = [set(r.who.tolist()) for r in some]
        n = Counter(p for s in sets for p in s)
        who = [p for p, k in n.items() if k >= REGULAR and p in home and home[p][1] < -30]
        there = np.array([[p in s for s in sets] for p in who], float)
        far = np.array([[math.log1p(miles(home[p], venue[r.event.tid]) / 100) for r in some] for p in who])
        others = lambda M, axis: (M.sum(axis=axis, keepdims=True) - M) / (M.shape[axis] - 1)
        rate = (there.sum(1, keepdims=True) - there + 0.5) / there.shape[1]
        draw = (there.sum(0, keepdims=True) - there + 0.5) / there.shape[0]
        for i, p in enumerate(who):
            for k in range(len(some)):
                D.append((year, p, there[i, k], 1.0, lg(min(rate[i, k], 0.99)), lg(min(draw[i, k], 0.99)), far[i, k] - others(far, 1)[i, k]))
    D = np.array(D)
    year, who, a, A = D[:, 0], D[:, 1], D[:, 2], D[:, 3:]
    loss = lambda M, b, y: np.logaddexp(0, M @ b) - y * (M @ b)
    base, new = np.zeros(len(a)), np.zeros(len(a))
    for y in set(year.tolist()):
        fit_on, on = year != y, year == y
        base[on] = loss(A[on, :3], _logit(A[fit_on, :3], a[fit_on]), a[on])
        new[on] = loss(A[on], _logit(A[fit_on], a[fit_on]), a[on])
    _, ix = np.unique(who, return_inverse=True)
    per = np.column_stack([np.bincount(ix, base - new), np.bincount(ix)])
    return {"chances": len(a), "loss": float(base.mean()), "saved": _ci(per, lambda q: q[:, 0].sum() / q[:, 1].sum()),
            "slopes": {int(y): float(_logit(A[year == y], a[year == y])[3]) for y in sorted(set(year.tolist()))}}


def replay_setup(events, cal, div: str, year: int, home: dict, venue: dict) -> dict:
    """What the forecast of `year` from the end of the one before knows: each player's
    chance at each event, and the distance to it less their average to last season's."""
    cut, got = sum(r["season"] < year for r in cal.rows), {}
    held = season.held_before(events, div, f"{year}-01-01")
    season.attendance(cal, cut, availability.LIVE, div, sims=1, ratings=held,
                      nudge=lambda ids, past, coming, rate: got.update(ids=ids, past=past, coming=coming, rate=rate) or rate)
    far = lambda p, r: math.log1p(miles(home[p], venue[r["tournament_id"]]) / 100)
    last = [r for r in got["past"] if r["group"] == "us" and r["season"] == year - 1 and r["cls"] not in availability.INVITED]
    tilt = np.zeros(got["rate"].shape)
    for i, p in enumerate(got["ids"]):
        if p in home and home[p][1] < -30:
            usual = np.mean([far(p, r) for r in last])
            tilt[i] = [far(p, r) - usual if r["group"] == "us" else 0.0 for r in got["coming"]]
    return {**got, "cut": cut, "held": held, "tilt": tilt}


def tilted(rate: np.ndarray, tilt: np.ndarray, weight: float) -> np.ndarray:
    """`rate` moved by `weight` log odds a unit of `tilt`; somebody who never plays still never does."""
    q = np.clip(rate, 1e-4, 0.98)
    return np.where((tilt != 0) & (rate > 0), 1 / (1 + np.exp(-(np.log(q / (1 - q)) + weight * tilt))), rate)


def seasons_replayed(events, div: str, home: dict, venue: dict, seeds=(1, 2)) -> list[tuple]:
    """[(year, weight, then without distance and with it: who-plays loss, miss in final points, Cup-cut loss)]"""
    cal = season.calendar(div, data.seasons())
    years = data.seasons()[1:]
    known = {y: replay_setup(events, cal, div, y, home, venue) for y in years}

    def chances(y):
        g, seen = known[y], {r["tournament_id"] for r in known[y]["past"]}
        who = [i for i, p in enumerate(g["ids"]) if p in home and home[p][1] < -30 and len(cal.came[p] & seen) >= season.ON_TOUR
               and any(r["tournament_id"] in cal.came[p] for r in g["coming"])]
        at = np.ix_(who, [k for k, r in enumerate(g["coming"]) if r["group"] == "us"])
        came = np.array([[r["tournament_id"] in cal.came[p] for r in g["coming"]] for p in g["ids"]], float)
        q = np.clip(g["rate"], 0.005, 0.98)
        return np.log(q / (1 - q))[at].ravel(), g["tilt"][at].ravel(), came[at].ravel()
    made, out = {y: chances(y) for y in years}, []
    for y in years:
        z, x, a = (np.concatenate(v) for v in zip(*(made[o] for o in years if o != y)))
        b, g = float(_logit(np.column_stack([np.ones(len(z)), z, x]), a)[2]), known[y]
        move = lambda ids, past, coming, rate: tilted(rate, g["tilt"], b)
        came = [np.mean([season.grade_attendance(cal, g["cut"], availability.LIVE, div, g["held"], n, s)["event"] for s in seeds])
                for n in (None, move)]
        full = [[season.whole(events, cal, scoremodel.LIVE, availability.LIVE, div, y, nudge=n, seed=s, points_too=True)
                 for s in seeds] for n in (None, move)]
        mean = [np.mean([w["points"].mean(axis=0) for w in f], axis=0) for f in full]
        some = mean[0] >= POINTS
        miss = [np.abs(m - full[0][0]["truth"])[some].mean() for m in mean]
        out.append((y, b, *came, *miss, *(np.mean([w["cut_loss"] for w in f]) for f in full)))
    return out


# ------------------------------------------------------------------ report

def _cell(v, d=2) -> str:
    return f"{v[0]:+.{d}f} [{v[1]:+.{d}f}, {v[2]:+.{d}f}]"


def study(events, div: str, home: dict, venue: dict) -> dict:
    rows = rows_for(events, div, home, venue)
    X = np.vstack([r.X for r in rows])
    got = {"rows": rows, "X": X, "effect": {}, "same": {}, "log": {}, "winner": {}, "null": {}}
    for k, n in enumerate(MEASURES):
        got["effect"][n] = spread_of(X[:, k], rows, same=False)
        got["same"][n] = spread_of(X[:, k], rows, same=True)
        g = grade(rows, (n,))
        got["log"][n] = _ci(g, lambda q: q[:, 0].sum() / q[:, 1].sum())
        got["winner"][n] = _ci(g, lambda q: q[:, 2].mean())
        if n in ("near", "miles", "state"):
            got["null"][n] = [np.percentile(shuffled(rows, home, venue, k, same), [2.5, 97.5]) for same in (False, True)]
    away, y = np.concatenate([r.away for r in rows]), np.concatenate([r.beyond for r in rows])
    w, ev = _stack(rows)[1:3]
    far = (away >= 1000).astype(float)
    got["bands"] = []
    for lo, hi in zip(BANDS[:-2], BANDS[1:-1]):
        here = (away >= lo) & (away < hi)
        x = np.where(here, 1.0, np.where(far == 1, 0.0, np.nan))
        got["bands"].append((lo, hi, int(here.sum()), spread_of(x, rows, same=False)))
    who = np.concatenate([r.who for r in rows])
    _, pl = np.unique(who, return_inverse=True)
    year = np.array([r.event.start.year for r in rows])[ev]
    got["seasons"] = {k: slope(np.where(year == k, X[:, 0], np.nan), y, w, ev, pl) for k in sorted(set(year.tolist()))}
    us = np.array([p in home and home[p][1] < -30 for p in who.tolist()]) & np.array([venue[r.event.tid][1] < -30 for r in rows])[ev]
    got["us"] = spread_of(np.where(us, X[:, 0], np.nan), rows, same=True)
    got["replayed"] = seasons_replayed(events, div, home, venue)
    got["turnout"], got["turnout grade"] = turnout(rows, home, venue), turnout_grade(rows, home, venue)
    return got


def section(div: str, g: dict) -> list[str]:
    rows, X = g["rows"], g["X"]
    near = X[:, 0] == 1
    who = np.concatenate([r.who for r in rows])
    L = ["", f"## {div}", "", f"{len(rows)} events, {len(X):,} player-events, {np.isfinite(X[:, 0]).mean():.0%} with a home on the map. "
         f"{int(near.sum())} within {NEAR} miles of home, by {len(set(who[near].tolist()))} players; "
         f"{int((X[:, 2] == 1).sum())} in their own state (country, outside the US).", "",
         "| measure | effect, strokes a round | shuffled homes, 95% | same player | shuffled homes, 95% | log score gain | winner |",
         "|---|---|---|---|---|---|---|"]
    for n in MEASURES:
        null = [f"{lo:+.2f} to {hi:+.2f}" for lo, hi in g["null"].get(n, [])] or ["", ""]
        L.append(f"| {n} | {_cell(g['effect'][n])} | {null[0]} | {_cell(g['same'][n])} | {null[1]} | "
                 f"{_cell(g['log'][n], 4)} | {_cell(g['winner'][n], 3)} |")
    L += ["", "`near`, same player: " + ", ".join(f"{y} {v:+.2f}" for y, v in g["seasons"].items())
          + f"; US players at US events alone, {_cell(g['us'])}."]
    L += ["", "By distance, against the same field's players a thousand miles or more from home:", "",
          "| miles from home | player-events | strokes a round |", "|---|---|---|"]
    L += [f"| {lo:,} to {hi:,} | {n:,} | {_cell(v)} |" for lo, hi, n, v in g["bands"]]
    L += ["", "Who turns up: US players with five starts or more that season, at the US's open events.", "",
          "| miles from home | chances | expected at their own rate | played | ratio |", "|---|---|---|---|---|"]
    for k, n, want, played in g["turnout"]:
        hi = BANDS[k + 1]
        L.append(f"| {BANDS[k]:,} to {hi:,}" .replace(" to 1,000,000,000.0", " and up") +
                 f" | {int(n):,} | {want:.0f} | {int(played):,} | {played / want:.2f} |")
    t = g["turnout grade"]
    L += ["", f"Over their own rate and the event's draw, distance saves {_cell(t['saved'], 4)} of a log loss of {t['loss']:.4f} "
          f"({t['chances']:,} chances to play, seasons left out). Its weight by season: "
          + ", ".join(f"{y} {v:+.2f}" for y, v in t["slopes"].items()) + ".", "",
          "Each season forecast from the end of the one before, without distance and with it; lower is better.", "",
          "| season | weight | who plays, log loss | with distance | miss in final points | with distance | Cup cut, log loss | with distance |",
          "|---|---|---|---|---|---|---|---|"]
    a = np.array(g["replayed"])
    rows_ = [(f"{int(r[0])}", f"{r[1]:+.2f}", *r[2:]) for r in a] + [("all", "", *a[:, 2:6].mean(axis=0), *a[:, 6:].sum(axis=0))]
    L += [f"| {y} | {b} | {v[0]:.4f} | {v[1]:.4f} | {v[2]:.1f} | {v[3]:.1f} | {v[4]:.1f} | {v[5]:.1f} |" for y, b, *v in rows_]
    return L


def report(events) -> str:
    towns = Towns(json.loads((CACHE / "cities.json").read_text(encoding="utf-8")))
    home, venue = homes(towns), places(towns)
    with ProcessPoolExecutor(2) as pool:
        jobs = {div: pool.submit(study, events, div, home, venue) for div in scoremodel.DIVISIONS}
        got = {div: j.result() for div, j in jobs.items()}
    L = ["# Home-field advantage: do players score better near home?", "",
         "Generated by `python -m dgpt.lab.home`, which says how and what each measure is. Strokes a round beyond what the live",
         "model expects, below zero is better for the player. The log score gain is over the live model, above zero is better; the",
         "winner column is better below zero. Brackets are 95% intervals; one that includes zero is not a finding. Homes are",
         "today's, on every past event."]
    for div, g in got.items():
        L += section(div, g)
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("what", nargs="?", choices=["collect"], help="read homes and towns into data/cache/home/ first")
    ap.add_argument("--report", type=Path, help="write the markdown here (default: print it)")
    args = ap.parse_args()
    if args.what:
        print(collect())
        return
    text = report(data.load())
    if args.report:
        args.report.write_text(text, encoding="utf-8")
        print(f"wrote {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
