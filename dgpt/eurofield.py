"""Who plays the EuroTour besides the players in the DGPT World Standings.

The projection's field is last season's standings (project._roster), and a
European who plays at home never enters those. They do play the EuroTour: they
are most of an A-Tier's entry list and nearly all of a national championship's.
So their starts are read from the events themselves, one row per player and
event, into `data/euro_starts.csv`:

    python -m dgpt.eurofield build     # once a season, after the last of EVENTS
    python -m dgpt.eurofield fit       # the attendance model's numbers, and how well they hold

Cards come from PDGA live scoring, which needs no login. The file is tracked
and read as it stands: nothing in an unattended refresh fetches it.

`Field.chance` is how likely each player is to start at an event, fitted on who
of the Europeans seen in 2025 played what in 2026. It is the chance of starting
at all: long absences, and weeks spent at a US stop, are already in it.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from . import config, fields

PATH = config.DATA_DIR / "euro_starts.csv"
FIELDS = ["season", "tournament_id", "kind", "host", "division", "pdga_number", "name", "country", "rating"]

# (season, tournament, kind, host country). Kinds:
#   open      a DGPT or major stop in Europe: the whole tour is there
#   a_tier    a EuroTour or Q-Series A-Tier, or an A-Tier in a EuroTour city
#   champs    the European Championships
#   national  a national championship
EVENTS = [
    (2025, 88285, "open", "CZ"), (2025, 88287, "open", "SE"), (2025, 88289, "open", "NO"),
    (2025, 90652, "open", "NO"), (2025, 89546, "open", "EE"), (2025, 88290, "open", "FI"),
    (2025, 90947, "open", "FI"),
    (2025, 87961, "a_tier", "FI"), (2025, 89323, "a_tier", "SE"), (2025, 86818, "a_tier", "IS"),
    (2025, 89149, "a_tier", "GB"), (2025, 88645, "a_tier", "LV"),
    (2025, 90539, "champs", "NO"),
    (2025, 92081, "national", "FI"), (2025, 95090, "national", "EE"), (2025, 90100, "national", "SE"),
    (2025, 88829, "national", "DK"), (2025, 93760, "national", "CZ"),
    (2026, 97339, "open", "EE"), (2026, 96411, "open", "SE"), (2026, 96412, "open", "SE"),
    (2026, 96413, "open", "FI"),
    (2026, 101074, "a_tier", "EE"), (2026, 101076, "a_tier", "FI"), (2026, 101077, "a_tier", "CZ"),
    (2026, 101078, "a_tier", "PL"), (2026, 99359, "a_tier", "NO"), (2026, 106208, "a_tier", "FI"),
    (2026, 106923, "a_tier", "LV"),
    (2026, 102510, "national", "FI"), (2026, 106375, "national", "EE"), (2026, 103787, "national", "SE"),
    (2026, 102650, "national", "NO"), (2026, 106495, "national", "DK"), (2026, 106388, "national", "LV"),
    (2026, 106068, "national", "LT"), (2026, 98037, "national", "PL"), (2026, 106772, "national", "DE"),
    (2026, 104187, "national", "GB"), (2026, 103780, "national", "CH"), (2026, 100419, "national", "FR"),
    (2026, 105288, "national", "SK"), (2026, 100081, "national", "AT"), (2026, 101183, "national", "BE"),
    (2026, 107150, "national", "HU"), (2026, 102028, "national", "HR"),
]


def build() -> list[dict]:
    """Read every event in EVENTS and write PATH: whoever has a first-round card."""
    from . import live_api
    rows = []
    for season, tid, kind, host in EVENTS:
        divisions = {d.get("Division") for d in live_api.fetch_event(tid, cache=True).get("Divisions") or []}
        for division in ("MPO", "FPO"):
            if division not in divisions:
                continue
            for s in live_api.fetch_round(tid, division, 1, cache=True).get("scores") or []:
                if s.get("PDGANum"):
                    rows.append({"season": season, "tournament_id": tid, "kind": kind, "host": host,
                                 "division": division, "pdga_number": int(s["PDGANum"]),
                                 "name": " ".join((s.get("Name") or "").split()),
                                 "country": s.get("Country") or "", "rating": s.get("Rating") or ""})
    rows.sort(key=lambda r: (r["season"], r["tournament_id"], r["division"], r["pdga_number"]))
    with open(PATH, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return rows


@lru_cache(maxsize=1)
def starts() -> list[dict]:
    with open(PATH, newline="", encoding="utf-8") as f:
        return [{**r, "season": int(r["season"]), "tournament_id": int(r["tournament_id"]),
                 "pdga_number": int(r["pdga_number"]), "rating": int(r["rating"]) if r["rating"] else None}
                for r in csv.DictReader(f)]


# ------------------------------------------------------------- who they are

# Nobody rated below this gets near a card, and there are hundreds of them.
FLOOR = {"MPO": 930, "FPO": 800}
# The same for someone nobody saw at any of these events last season, who is a
# good deal less likely to be at one next season.
NEW_FLOOR = {"MPO": 960, "FPO": 860}


@dataclass(frozen=True)
class Seen:
    """What one player did in Europe in one season."""
    name: str
    country: str
    rating: int           # the last one an entry list gave them; 0 if none did
    opens: int = 0
    a_tiers: int = 0
    champs: bool = False
    nationals: bool = False


@lru_cache(maxsize=8)
def seen(season: int, division: str) -> dict[int, Seen]:
    """Every player on file for a season, whatever their country."""
    out: dict[int, Seen] = {}
    for r in starts():
        if r["season"] != season or r["division"] != division:
            continue
        was = out.get(r["pdga_number"], Seen(r["name"], r["country"], 0))
        out[r["pdga_number"]] = Seen(
            was.name, was.country or r["country"], r["rating"] or was.rating,
            was.opens + (r["kind"] == "open"), was.a_tiers + (r["kind"] == "a_tier"),
            was.champs or r["kind"] == "champs", was.nationals or r["kind"] == "national")
    return out


def newcomers(season: int, division: str, listed: set[int]) -> list[dict]:
    """Europeans who are not among `listed`, as roster rows: the ones who played
    in Europe in `season`, and the ones good enough to turn up (dgpt/pool.py).
    Rated as of now where the PDGA still rates them."""
    from . import pool, ratings
    now = ratings.current(division)
    rows = [{"pdga_number": n, "name": p.name, "country": p.country, "rating": now.get(n) or p.rating,
             "rank": None, "points": 0.0, "events": []}
            for n, p in seen(season, division).items()
            if n not in listed and p.country in fields.EU_COUNTRIES]
    rows += [r for r in pool.roster(division, listed | set(seen(season, division)), NEW_FLOOR[division])
             if r["country"] in fields.EU_COUNTRIES]
    return sorted((r for r in rows if r["rating"] >= FLOOR[division]), key=lambda r: (-r["rating"], r["pdga_number"]))


# ------------------------------------------------------------- do they come

NORTH = {"FI", "AX", "SE", "NO", "DK", "IS", "EE", "LV", "LT"}
CENTRE = {"MPO": 980.0, "FPO": 900.0}

# Log odds of starting (python -m dgpt.eurofield fit). A-Tiers: a level, per 10
# rating points, at home, in the same half of Europe, per A-Tier last season (up
# to two), for the share of the DGPT's European stops they played, for having
# played a national championship.
A_TIER = {"MPO": (-4.47, 0.32, 3.19, 0.91, 0.88, 0.29, -0.05),
          "FPO": (-4.33, 0.17, 2.09, 1.41, 0.45, 0.73, 0.86)}
# European Championships: a level, per 10 rating points, per log of their rank
# at home (each country has its quota), for the share of European stops.
CHAMPS = {"MPO": (1.01, 0.15, -1.46, 1.99), "FPO": (0.59, -0.03, -1.59, 1.23)}
# Their own national championship: nothing on file predicts it better than this.
NATIONAL = {"MPO": 0.56, "FPO": 0.63}
# The DGPT's European stops, for players outside the World Standings: the share
# they go on to play after none, one, and more of them.
OPEN = {"MPO": (0.020, 0.137, 0.207), "FPO": (0.024, 0.062, 0.500)}


# Someone who was at none of these events: how many of them (from NEW_FLOOR up)
# start for each player who was at one. 2026's in the four countries with an
# event on file in both seasons; a European Championships is taken as an A-Tier.
NEW_FACES = {"MPO": {"et_a": 48 / 220, "et_nat": 72 / 201}, "FPO": {"et_a": 5 / 73, "et_nat": 7 / 47}}


def _odds(x: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-x))


class Field:
    """Features of a list of players, from what they did in `season`."""

    def __init__(self, season: int, division: str, pdga: list[int], rating, country: list[str],
                 new: np.ndarray | None = None) -> None:
        """`new`: the players nobody saw last season, at these events or on tour."""
        self.division = division
        self.new = np.zeros(len(pdga), dtype=bool) if new is None else np.asarray(new, dtype=bool)
        self.pdga, self.season, self.official = pdga, season, np.asarray(rating, dtype=float)
        self.rating = (np.asarray(rating, dtype=float) - CENTRE[division]) / 10
        self.country = np.array(country)
        self.north = np.isin(self.country, list(NORTH))
        was = [seen(season, division).get(n) or Seen("", "", 0) for n in pdga]
        held = sum(1 for s, _, kind, _ in EVENTS if s == season and kind == "open"
                   ) - (division == "FPO" and season == 2026)      # Heinola was MPO only
        self.opens = np.array([p.opens for p in was])
        self.open_share = np.minimum(self.opens / min(4, max(held, 1)), 1.0)
        self.a_tiers = np.minimum([p.a_tiers for p in was], 2).astype(float)
        self.nationals = np.array([p.nationals for p in was], dtype=float)
        rank = np.ones(len(pdga))
        for c in set(country):
            ix = np.flatnonzero(self.country == c)
            rank[ix[np.argsort(-self.rating[ix], kind="stable")]] = np.arange(1, ix.size + 1)
            was_there = ix[~self.new[ix]]       # a new face takes nobody's place in the queue
            rank[was_there[np.argsort(-self.rating[was_there], kind="stable")]] = np.arange(1, was_there.size + 1)
        self.home_rank = np.log(rank)

    def a_tier_x(self, host: str) -> np.ndarray:
        home = self.country == host
        near = ~home & (self.north == (host in NORTH))
        return np.stack([np.ones(home.size), self.rating, home, near, self.a_tiers, self.open_share, self.nationals], 1)

    def champs_x(self) -> np.ndarray:
        return np.stack([np.ones(self.rating.size), self.rating, self.home_rank, self.open_share], 1)

    def chance(self, cls: str, host: str = "") -> np.ndarray:
        """(n,) P(starts) at an event of a season2027 class."""
        p = self._chance(cls, host)
        if not self.new.any():
            return p
        if cls not in ("et_a", "et_champs", "et_nat"):
            from . import pool
            return np.where(self.new, pool.chance_in_europe(
                self.division, self.official, self.pdga, self.country, self.season, host), p)
        # A set number of new faces turn up, whoever they are: the more of them
        # there are to choose from, the less likely each one is.
        ratio = NEW_FACES[self.division]["et_nat" if cls == "et_nat" else "et_a"]
        for c in set(self.country) if cls == "et_nat" else (None,):
            here = np.ones(p.size, dtype=bool) if c is None else self.country == c
            could = p[here & self.new].sum()
            if could > 0:
                p = np.where(here & self.new, p * min(ratio * p[here & ~self.new].sum() / could, 1.0), p)
        return p

    def _chance(self, cls: str, host: str) -> np.ndarray:
        """The same, for players who were there last season."""
        if cls == "et_a":
            return _odds(self.a_tier_x(host) @ np.array(A_TIER[self.division]))
        if cls == "et_champs":
            return _odds(self.champs_x() @ np.array(CHAMPS[self.division]))
        if cls == "et_nat":
            return np.where(self.country != "", NATIONAL[self.division], 0.0)
        return np.array(OPEN[self.division])[np.minimum(self.opens, 2)]


# --------------------------------------------------------------- the fit

def _logit(x: np.ndarray, y: np.ndarray, ridge: float = 0.5) -> np.ndarray:
    w, pen = np.zeros(x.shape[1]), np.eye(x.shape[1]) * ridge
    pen[0, 0] = 0
    for _ in range(40):
        p = _odds(x @ w)
        w = w + np.linalg.solve((x * (p * (1 - p))[:, None]).T @ x + pen, x.T @ (y - p) - pen @ w)
    return w


def _loss(y: np.ndarray, p: np.ndarray) -> float:
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def fit() -> None:
    """Refit on 2025 -> 2026 and print the numbers above. The A-Tier model is
    graded on each event with that event left out."""
    who = {t: {} for _, t, _, _ in EVENTS}
    for r in starts():
        who[r["tournament_id"]].setdefault(r["division"], set()).add(r["pdga_number"])
    for division in ("MPO", "FPO"):
        old = {n: p for n, p in seen(2025, division).items() if p.country in fields.EU_COUNTRIES and p.rating}
        pdga = list(old)
        f = Field(2025, division, pdga, [p.rating for p in old.values()], [p.country for p in old.values()])

        def came(tid: int) -> np.ndarray:
            return np.array([n in who[tid].get(division, ()) for n in pdga], dtype=float)

        rows = [(t, h, f.a_tier_x(h).astype(float), came(t)) for s, t, k, h in EVENTS
                if s == 2026 and k == "a_tier" and who[t].get(division)]
        x, y = np.concatenate([r[2] for r in rows]), np.concatenate([r[3] for r in rows])
        w = _logit(x, y)
        print(f"{division} A-Tiers    {tuple(round(float(v), 2) for v in w)}")
        out = []
        for i, (t, h, xi, yi) in enumerate(rows):
            rest = [r for j, r in enumerate(rows) if j != i]
            p = _odds(xi @ _logit(np.concatenate([r[2] for r in rest]), np.concatenate([r[3] for r in rest])))
            out.append((yi, p))
            print(f"    {h} {t}: {int(yi.sum())} came, {p.sum():.0f} expected without it")
        yy, pp = (np.concatenate(v) for v in zip(*out))
        print(f"    loss left out {_loss(yy, pp):.4f}, everyone at the average {_loss(y, np.full(y.size, y.mean())):.4f}")
        was = np.array([p.champs for p in old.values()], dtype=float)
        print(f"{division} Champs     {tuple(round(float(v), 2) for v in _logit(f.champs_x(), was))}")
        home = [came(t)[f.country == h] for s, t, k, h in EVENTS if s == 2026 and k == "national" and who[t].get(division)]
        home = np.concatenate(home)
        print(f"{division} Nationals  {home.mean():.2f} of {home.size}")
        opens = [came(t) for s, t, k, _ in EVENTS if s == 2026 and k == "open" and who[t].get(division)]
        share = np.mean(opens, axis=0)
        print(f"{division} Opens      {[round(float(share[m].mean()), 3) for m in (f.opens == 0, f.opens == 1, (f.opens > 1) & (f.opens < 4))]}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=("build", "fit"))
    if ap.parse_args().cmd == "build":
        print(f"wrote {PATH.name}: {len(build())} starts")
    else:
        fit()


if __name__ == "__main__":
    main()
