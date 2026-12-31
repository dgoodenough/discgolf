"""Events cut short: how often, who wins them, and should the forecast expect them?

    python -m dgpt.lab.shortened collect             # 2017-2021 results pages, once (~2 min)
    python -m dgpt.lab.shortened [--report notes/LAB_SHORTENED.md]     # ~6 min

The forecast simulates every event at its full length. Some are not: a storm takes a
round, or half of one. Fewer rounds is more luck, so a favorite is worth a little less
than the forecast says and everybody else a little more, by however likely that is.

What was cut is data/shortened_events.csv, by hand: an event-division that finished with
fewer rounds than it set out to play (`played` 2.5 is a last round of 9 holes; `last` 1 if
what was lost came off the end). 2022 on is the round archive. 2017 to 2021, before the
archive, is data/event_lengths.csv: each tour-level event's PDGA results page (DGPT, National Tour,
majors), which has ratings and round scores but no holes, so those events are forecast by
rating alone. An event called off altogether is not here; the forecast has no place for one.
Waco 2020 was cut by the pandemic. It counts as a short event, and not toward the rate.

Written down before the first grade. The list of short events and who won them had been
seen; no chance, spread or log loss had.

    how often      by division. MPO tees off after FPO, so a storm that ends the day
                   may catch only MPO
    who wins       what the winners of short events were given before the event, at full
                   length and at the length played. If a short event is only a shorter
                   one, the second is right; if it is wilder than that, both are too kind to
                   favorites. `size` is how far players finished from the forecast, in spreads
    stopped early  there are few short events, so every full one is also stopped a
                   round early: was the leader then a weaker player than the winner?
    before         win odds with a chance of a cut mixed in, against odds that assume every
                   round is played. The chance is each division's rate over events
                   that ended before, pulled toward both divisions' by PULL events
    in play        the same before the last round, where a cut hands the leader the event
    2027           the season simulated with cuts and without, on the same draws

The bar, for each of `before` and `in play`: the winner's log loss improves by an amount
clear of zero in either division and is no worse in the other. And it has to be worth
having: somebody's Win Cup or No. 1 odds for 2027 move by WORTH or more (`before`), or
the average leader's odds do (`in play`). With so few cuts the first may be out of reach
even for a chance that is exactly right, so the report says what gain to expect
if it is, and how many events it would take to see it.

Added after the first look, because `in play` gained far more than a right chance could:
the same gain over only the events that did play their last round, where a chance of
losing it can only have been wrong. And the odds' moves at today's rate, not the
average of every rate along the way.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import math
import re
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from .. import archive, config, live_api, scoremodel
from . import data
from .models import Shipped
from .tails import win_chances

CUT = config.DATA_DIR / "shortened_events.csv"
LENGTHS = config.DATA_DIR / "event_lengths.csv"
FIELDS = ("season", "tournament_id", "division", "name", "start_date", "end_date", "rounds", "places", "ratings", "scores")
OLD = range(2017, 2022)       # the seasons before the round archive
PANDEMIC = "COVID-19"
PULL = 30                     # events
WARMUP = 20                   # events of a division behind a rate before it is graded
WORTH = 0.005
BOOT = 4000
SIMS = 30_000
# tour events of 2017 whose names don't say so
UNNAMED = {30560, 32553}
BRACKETS = ("championship",)  # head starts or byes: counted for the rate, not graded
DNF = 200                     # the results page prints 999 for a round not finished


# ------------------------------------------------------- 2017 to 2021, once

def tour_events(year: int) -> list[tuple[int, str]]:
    """(tournament id, name) of the season's tour-level events."""
    out = []
    for tier in ("NT", "A", "M", "XM"):
        for tid, name, _ in archive._search(year, tier):
            if any(s in name for s in archive.SKIP_NAMES + ("Silver", "Non-DGPT", "College", "Women's National")):
                continue
            tour = (tier == "NT" or tid in UNNAMED or (tier == "A" and name.startswith("DGPT"))
                    or (tier == "M") or "United States Disc Golf Championship" in name)
            if tour:
                out.append((tid, name))
    return out


def _cells(row: str, cls: str) -> list[str]:
    return [html.unescape(re.sub(r"<[^>]+>", "", v)).strip()
            for v in re.findall(rf'<td[^>]*class="{cls}(?: [^"]*)?"[^>]*>(.*?)</td>', row, re.S)]


def parse(page: str) -> dict[str, dict]:
    """{division: {rounds, places, ratings, scores}} of a results page; the lists in its order.
    `rounds` leaves out one nobody played, and `scores` has a dash where a player has none."""
    out = {}
    tables = list(re.finditer(r'<table[^>]*class="results', page))
    for k, m in enumerate(tables):
        head = page[tables[k - 1].end() if k else 0: m.start()]
        div = re.findall(r'<h3 class="division" id="(\w+)"', head)
        if not div or div[-1] not in scoremodel.DIVISIONS:
            continue
        body = page[m.start(): tables[k + 1].start() if k + 1 < len(tables) else len(page)]
        players = []
        for row in re.findall(r'<tr class="(?:odd|even)">(.*?)</tr>', body, re.S):
            place, rating = _cells(row, "place"), _cells(row, "player-rating")
            cards = [int(x) if x.isdigit() and 0 < int(x) < DNF else None for x in _cells(row, "round")]
            if place and place[0].isdigit() and rating and rating[0].isdigit():
                players.append((int(place[0]), int(rating[0]), cards))
        width = max((len(p[2]) for p in players), default=0)
        cols = [j for j in range(width) if any(j < len(p[2]) and p[2][j] for p in players)]
        out[div[-1]] = {"rounds": len(cols), "places": [p[0] for p in players], "ratings": [p[1] for p in players],
                        "scores": [[p[2][j] if j < len(p[2]) else None for j in cols] for p in players]}
    return out


def dates(page: str) -> tuple[dt.date, dt.date]:
    text = re.sub(r"<[^>]+>", "", re.search(r'tournament-date[^>]*>(.*?)</li>', page, re.S).group(1))
    m = re.search(r"(\d+-\w+(?:-\d+)?) to (\d+-\w+-\d+)", text)
    end = dt.datetime.strptime(m.group(2), "%d-%b-%Y").date()
    start = m.group(1) if m.group(1).count("-") == 2 else f"{m.group(1)}-{end.year}"
    return dt.datetime.strptime(start, "%d-%b-%Y").date(), end


def collect() -> None:
    def one(job):
        year, tid, name = job
        try:
            page = live_api._fetch_page(archive.EVENT_PAGE.format(tid=tid))
        except Exception as e:  # noqa: BLE001 - a cancelled event has no page
            print(f"  {year} {tid} {name}: {e}")
            return []
        a, b = dates(page)
        return [dict(season=year, tournament_id=tid, division=d, name=name, start_date=a, end_date=b, rounds=v["rounds"],
                     places=" ".join(map(str, v["places"])), ratings=" ".join(map(str, v["ratings"])),
                     scores=" ".join("|".join(str(x or "-") for x in p) for p in v["scores"]))
                for d, v in parse(page).items() if v["rounds"]]
    jobs = [(y, tid, name) for y in OLD for tid, name in tour_events(y)]
    with ThreadPoolExecutor(3) as pool:
        rows = [r for rs in pool.map(one, jobs) for r in rs]
    rows.sort(key=lambda r: (r["start_date"], r["tournament_id"], r["division"]))
    with LENGTHS.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {LENGTHS}: {len(rows)} event-divisions")


# --------------------------------------------------------------- the events

@dataclass
class Week:
    """One event-division, as forecast and as played."""
    season: int
    tid: int
    division: str
    name: str
    start: dt.date
    end: dt.date
    scheduled: int
    played: float
    last: bool                # what was cut came off the end
    cause: str
    graded: bool              # has odds worth grading (not a bracket or a head start)
    mu: np.ndarray            # strokes a round against the field
    sd: np.ndarray            # of one round
    rating: np.ndarray
    place: np.ndarray
    cards: np.ndarray         # (n, rounds) each round's score, NaN where there is none
    z: np.ndarray | None = None   # finish against the forecast at the length played, in spreads

    @property
    def short(self) -> bool:
        return self.played < self.scheduled

    @property
    def lost(self) -> float:
        return self.scheduled - self.played

    @property
    def won(self) -> np.ndarray:
        return self.place == self.place.min()


def cuts() -> dict[tuple[int, str], dict]:
    with CUT.open(encoding="utf-8") as f:
        return {(int(r["tournament_id"]), r["division"]): r for r in csv.DictReader(f)}


def _week(cut, season, tid, division, name, start, end, rounds, **kw) -> Week:
    c = cut.get((tid, division))
    return Week(season, tid, division, name, start, end, int(c["scheduled"]) if c else rounds,
                float(c["played"]) if c else rounds, bool(c and c["last"] == "1"), c["cause"] if c else "", **kw)


def old_weeks(cut) -> list[Week]:
    model, out = replace(scoremodel.LIVE, lag=None, signals=None), []
    with LENGTHS.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        ints = lambda k: np.array(r[k].split(), dtype=float)
        cards = np.array([[float(x) if x != "-" else np.nan for x in p.split("|")] for p in r["scores"].split()])
        rating, place, there = ints("ratings"), ints("places"), ~np.isnan(cards)
        full = there.sum(axis=0) >= data.COMMON_SHARE * there.sum(axis=0).max()     # not a final after a cut
        keep = there[:, full].all(axis=1)
        rating, place, cards = rating[keep], place[keep], cards[keep]
        d = r["division"]
        mu = model.expected(d, rating, rating.mean(), 1)
        sd = np.broadcast_to(model.spread(d, rating, 1), rating.shape)
        n, total = int(full.sum()), cards[:, full].sum(axis=1)
        out.append(_week(cut, int(r["season"]), int(r["tournament_id"]), d, r["name"], dt.date.fromisoformat(r["start_date"]),
                         dt.date.fromisoformat(r["end_date"]), int(r["rounds"]), mu=mu, sd=sd, rating=rating, place=place, cards=cards,
                         graded="Championship Presented by Guaranteed" not in r["name"] and "Tour Championship" not in r["name"] and len(rating) >= 8,
                         z=(total - total.mean() - n * mu) / (sd * math.sqrt(n))))
    return out


def new_weeks(cut) -> list[Week]:
    live, out, cards = Shipped("live", "", (), model=scoremodel.LIVE), [], {}
    for y in data.seasons():
        for r in archive._read(archive.season_dir(y) / "rounds.csv"):
            if r["status"] == "scored":
                cards.setdefault((int(r["tournament_id"]), r["division"]), {}).setdefault(int(r["pdga_number"]), {})[int(r["seq"])] = float(r["to_par"])
    for e in data.load():
        p, held = live.predict(e), cards[e.tid, e.division]
        seqs = sorted({s for by in held.values() for s in by})
        sd = np.asarray(p.sd)
        out.append(_week(cut, e.start.year, e.tid, e.division, e.name, e.start, e.end, len(seqs), mu=p.mu, sd=sd, rating=e.rating,
                         place=e.place, graded=e.cls not in BRACKETS,
                         cards=np.array([[held[int(q)].get(s, np.nan) for s in seqs] for q in e.pdga]),
                         z=(e.score - e.score.mean() - e.rounds * p.mu) / (sd * math.sqrt(e.rounds))))
    return out


def load() -> list[Week]:
    cut = cuts()
    out = old_weeks(cut) + new_weeks(cut)
    return sorted(out, key=lambda w: (w.start, w.tid, w.division))


def unlisted(year: int) -> list[str]:
    """Archived events that look cut short and are not in CUT: fewer rounds than days, or a
    round of fewer than 18 holes (a championship's bracket aside). Somebody should
    look at them and add a row."""
    folder, listed, holes = archive.season_dir(year), cuts(), {}
    for r in archive._read(folder / "rounds.csv"):
        if r["status"] == "scored":
            holes.setdefault((r["tournament_id"], r["division"]), {}).setdefault(r["seq"], []).append(int(r["holes"]))
    out = []
    for e in archive._read(folder / "events.csv"):
        rounds = [np.median(v) for v in holes.get((e["tournament_id"], e["division"]), {}).values()]
        days = (dt.date.fromisoformat(e["end_date"]) - dt.date.fromisoformat(e["start_date"])).days + 1
        if (rounds and e["cls"] not in BRACKETS and (int(e["tournament_id"]), e["division"]) not in listed
                and (len(rounds) < days or min(rounds) < 18)):
            out.append(f"{year} {e['name']}, {e['division']}")
    return out


# ---------------------------------------------------------------- the odds

def chances(w: Week, rounds: float) -> np.ndarray:
    """Win odds before the event, over `rounds` rounds."""
    return win_chances(w.mu * rounds, w.sd * math.sqrt(rounds), "skewed", scoremodel.LIVE.skew[w.division])


def last_round(w: Week, rounds: float = 1.0) -> tuple[np.ndarray, np.ndarray] | None:
    """(who is left, their win odds) with `rounds` to play and the rest of the event in."""
    before = w.scheduled - 1 - (0 if w.last else int(math.ceil(w.lost)))
    if before < 1:
        return None
    here = ~np.isnan(w.cards[:, :before]).any(axis=1)
    if w.cards.shape[1] > before:                          # a cut before the final
        here &= ~np.isnan(w.cards[:, before])
    ix = np.flatnonzero(here)
    if len(ix) < 4:
        return None
    score = w.cards[ix, :before].sum(axis=1)
    score = score - score.min()
    if not rounds:
        first = score == 0
        return ix, first / first.sum()
    share = (scoremodel.LIVE.live_spread or {}).get(w.division)
    sd = w.sd[ix] * math.sqrt(rounds) * (1.0 if share is None else float(scoremodel.easing(share, rounds)))
    return ix, win_chances(score + w.mu[ix] * rounds, sd, "skewed", scoremodel.LIVE.skew[w.division])


KINDS = ((1.0, "a round"), (0.5, "9 holes"))


def rates(weeks: list[Week], division: str, last: bool = False) -> np.ndarray:
    """P(an event loses a round), P(it loses half of one). `last`: off the end only."""
    out = []
    for lost, _ in KINDS:
        hit = lambda w: w.lost == lost and w.cause != PANDEMIC and (w.last or not last)
        own = [w for w in weeks if w.division == division]
        both = (sum(map(hit, weeks)) + 0.5) / (len(weeks) + 1) if weeks else 0.0
        out.append((sum(map(hit, own)) + PULL * both) / (len(own) + PULL))
    return np.array(out)


def mixed(full: np.ndarray, shorter: list[np.ndarray], p: np.ndarray) -> np.ndarray:
    return (1 - p.sum()) * full + sum(q * s for q, s in zip(p, shorter))


def loss(p: np.ndarray, won: np.ndarray) -> float:
    return -math.log(max(float(p[won].sum()), 1e-6))


@dataclass
class Graded:
    week: Week
    rate: np.ndarray
    base: float               # winner log loss, every round played
    mix: float                # with a chance of a cut
    expected: float           # the gain, if that chance is exactly right
    top: float                # the leader's (or favorite's) odds
    held: float               # did they win (their share of it)
    shift: float              # how far the mix moves them, at the rate over all seasons


def walk(weeks: list[Week], division: str, in_play: bool) -> list[Graded]:
    out, today = [], rates(weeks, division, last=in_play)
    for w in weeks:
        before = [b for b in weeks if b.end < w.start]
        if w.division != division or not w.graded or sum(b.division == division for b in before) < WARMUP:
            continue
        p = rates(before, division, last=in_play)
        if in_play:
            state = last_round(w)
            if state is None:
                continue
            ix, full = state
            shorter = [last_round(w, 1.0 - lost)[1] for lost, _ in KINDS]
            won = w.won[ix]
            if not won.any():
                continue
        else:
            full, won = chances(w, w.scheduled), w.won
            shorter = [chances(w, w.scheduled - lost) for lost, _ in KINDS]
        mix = mixed(full, shorter, p)
        i = int((shorter[0] if in_play else full).argmax())
        with np.errstate(divide="ignore", invalid="ignore"):
            gain = np.where(mix > 1e-12, mix * np.log(np.maximum(mix, 1e-300) / np.maximum(full, 1e-300)), 0.0).sum()
        out.append(Graded(w, p, loss(full, won), loss(mix, won), float(gain), float(full[i]),
                          float(won[i] / won.sum()), float(mixed(full, shorter, today)[i] - full[i])))
    return out


def ci(values, seed: int = 11) -> tuple[float, float, float]:
    v = np.asarray(values, float)
    idx = np.random.default_rng(seed).integers(0, len(v), (BOOT, len(v)))
    lo, hi = np.percentile(v[idx].mean(axis=1), [2.5, 97.5])
    return float(v.mean()), float(lo), float(hi)


def rate_range(k: int, n: int) -> tuple[float, float]:
    """Wilson 95% interval."""
    z, p = 1.96, k / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (mid - half) / (1 + z * z / n), (mid + half) / (1 + z * z / n)


def stopped_early(weeks: list[Week], division: str) -> dict[str, np.ndarray]:
    """Each full event a round early: who led, against who won."""
    out = {"rating won": [], "rating led": [], "chance won": [], "chance led": [], "favorite won": [], "favorite led": [],
           "favorite, full": [], "favorite, a round less": []}
    for w in weeks:
        if w.division != division or not w.graded or w.short:
            continue
        before = w.scheduled - 1
        here = ~np.isnan(w.cards[:, :before]).any(axis=1)
        score = np.where(here, np.nan_to_num(w.cards[:, :before]).sum(axis=1), np.inf)
        led, won = score == score.min(), w.won
        full, less = chances(w, w.scheduled), chances(w, before)
        fav = int(full.argmax())
        for name, value in (("rating won", w.rating[won].mean()), ("rating led", w.rating[led].mean()),
                            ("chance won", np.log(full[won]).mean()), ("chance led", np.log(full[led]).mean()),
                            ("favorite won", won[fav] / won.sum()), ("favorite led", led[fav] / led.sum()),
                            ("favorite, full", full[fav]), ("favorite, a round less", less[fav])):
            out[name].append(value)
    return {k: np.array(v) for k, v in out.items()}


# ------------------------------------------------------------- the 2027 season

def season_odds(job) -> dict:
    """One division's 2027, each event and the Cup losing a round (or half) with the chances
    given. The cut seasons are drawn again on a generator of their own, so every
    other event is the same draw with cuts and without."""
    division, p, sims = job
    from .. import guests, simulate
    rng, whole_event, whole_cup = np.random.default_rng(77), guests.scores, scoremodel.scores

    def lost(c):
        u = rng.random(c)
        return [(np.flatnonzero((u >= a) & (u < a + q)), k) for a, q, (k, _) in zip((0, p[0]), p, KINDS)]

    def part(levels, ix):
        return None if levels is None else scoremodel.Levels(levels.sd, levels.draw[ix])

    def event(model, own, div, rtg, plays, avg, rounds, levels, n0, cls=None):
        out = whole_event(model, own, div, rtg, plays, avg, rounds, levels, n0, cls)
        if cls != "doubles":
            for ix, k in lost(len(out)):
                if len(ix):
                    out[ix] = whole_event(model, rng, div, rtg, plays[ix], avg[ix], rounds - k, part(levels, ix), n0, cls)
        return out

    class Cup:                                             # scoremodel, as simulate.py sees it
        def __getattr__(self, name):
            return getattr(scoremodel, name)

        @staticmethod
        def scores(own, shape, expected, spread, levels=None, rounds=0.0, skew=0.0):
            out = whole_cup(own, shape, expected, spread, levels, rounds, skew)
            if levels is not None and np.ndim(rounds) == 0 and rounds:
                for ix, k in lost(shape[0]):
                    if len(ix):
                        f = (rounds - k) / rounds
                        out[ix] = whole_cup(rng, (len(ix), shape[1]), np.broadcast_to(expected, shape)[ix] * f, spread * math.sqrt(f),
                                            part(levels, ix), rounds - k, skew)
            return out
    held = simulate.guests.scores, simulate.scoremodel
    if sum(p):
        guests.scores, simulate.scoremodel = event, Cup()
    try:
        r = simulate.run(division, n_sims=sims)
    finally:
        guests.scores, simulate.scoremodel = held
    return {"names": list(r.names), "Win Cup": np.array(r.p_cup_win), "No. 1": np.array(r.p_first),
            "Cup field": np.array(r.p_champ), "points": np.array(r.mean_points)}


# -------------------------------------------------------------------- report

def pct(x, places=1):
    return f"{100 * x:.{places}f}%"


def report(weeks: list[Week], seasons: dict | None) -> str:
    span = lambda t, k=4: f"{t[0]:+.{k}f} [{t[1]:+.{k}f}, {t[2]:+.{k}f}]"
    divs = scoremodel.DIVISIONS
    L = ["# Events cut short", "",
         "Generated by `python -m dgpt.lab.shortened`, which says how and what the bar was. Brackets are 95%",
         "intervals from resampling events; one that includes zero is not a finding.", "",
         "## How often", "", "| | " + " | ".join(divs) + " |", "|---|---|---|"]

    def line(label, keep, base):
        cells = []
        for d in divs:
            some = [w for w in weeks if w.division == d and base(w)]
            k = sum(map(keep, some))
            lo, hi = rate_range(k, len(some))
            cells.append(f"{k} of {len(some)} ({pct(k / len(some))}; {pct(lo, 0)} to {pct(hi, 0)})")
        L.append(f"| {label} | " + " | ".join(cells) + " |")
    nature = lambda w: w.short and w.cause != PANDEMIC
    line("cut short, 2017 on", lambda w: w.short, lambda w: True)
    line("... not by the pandemic", nature, lambda w: True)
    line("2017-2021", nature, lambda w: w.season < 2022)
    line("2022-2026", nature, lambda w: w.season >= 2022)
    line("lost the last round", lambda w: nature(w) and w.last and w.lost == 1, lambda w: True)
    line("... 2022-2026", lambda w: nature(w) and w.last and w.lost == 1, lambda w: w.season >= 2022)
    line("lost half the last round", lambda w: nature(w) and w.last and w.lost < 1, lambda w: True)
    both = {}
    for w in weeks:
        both.setdefault(w.tid, {})[w.division] = nature(w)
    pairs = [v for v in both.values() if len(v) == 2]
    only = {d: sum(v[d] and not v[o] for v in pairs) for d, o in zip(divs, divs[::-1])}
    n = sum(only.values())
    k = max(only.values())
    p = min(1.0, 2 * sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n) if n else 1.0
    years = sorted({w.season for w in weeks})
    look = [x for y in data.seasons() for x in unlisted(y)]
    if look:
        L += ["", "**Looks cut short and is not in data/shortened_events.csv:** " + "; ".join(look) + "."]
    L += ["", f"Seasons with one: {len({w.season for w in weeks if w.short})} of {len(years)}. At the {len(pairs)} events both divisions played, "
          f"{sum(all(v.values()) for v in pairs)} were cut for both, {only['MPO']} for MPO alone and {only['FPO']} for FPO alone "
          f"(p = {p:.2f} that the two are equally exposed).", "", "## Who won them", "",
          "The winner's odds before the event. A tie for first is one winner, at their odds together.", "",
          "| event | rounds | winner's rating | best rating there | odds, full length | odds, as played | odds rank | favorite's odds, full to played |",
          "|---|---|---|---|---|---|---|---|"]
    shorts = [w for w in weeks if w.short and w.graded]
    seen = {id(w): (chances(w, w.scheduled), chances(w, w.played)) for w in shorts}
    for w in shorts:
        full, cut = seen[id(w)]
        fav = int(full.argmax())
        L.append(f"| {w.season} {cuts()[w.tid, w.division]['name']}, {w.division} | {w.played:g} of {w.scheduled} | "
                 f"{' and '.join(f'{r:.0f}' for r in w.rating[w.won])} | {w.rating.max():.0f} | {pct(full[w.won].sum())} | {pct(cut[w.won].sum())} | "
                 f"{int((full > full[w.won].max()).sum()) + 1} | {pct(full[fav])} to {pct(cut[fav])} |")
    L += ["", "| | " + " | ".join(divs) + " |", "|---|---|---|"]
    row = lambda label, f: L.append(f"| {label} | " + " | ".join(f(d) for d in divs) + " |")
    of = lambda d, short: [w for w in weeks if w.division == d and w.graded and w.short == short]
    odds = {id(w): seen[id(w)] if w.short else (chances(w, w.scheduled),) * 2 for w in weeks if w.graded}
    mean = lambda ws, i: np.mean([loss(odds[id(w)][i], w.won) for w in ws])
    row("winner log loss, short events, full-length odds", lambda d: f"{mean(of(d, True), 0):.3f}")
    row("... odds at the length played", lambda d: f"{mean(of(d, True), 1):.3f}")

    def entropy(d):
        return np.mean([-(q * np.log(np.maximum(q, 1e-300))).sum() for w in of(d, True) for q in (odds[id(w)][1],)])
    row("... what those odds expect of themselves", lambda d: f"{entropy(d):.3f}")
    row("winner log loss, full events", lambda d: f"{mean(of(d, False), 0):.3f}")
    row("favorite won, short events (expected)", lambda d: f"{sum(w.won[odds[id(w)][1].argmax()] for w in of(d, True))} of {len(of(d, True))} "
        f"({sum(odds[id(w)][1].max() for w in of(d, True)):.1f})")

    def size(d):
        a, b = (np.array([np.mean(w.z ** 2) for w in of(d, s)]) for s in (True, False))
        rng = np.random.default_rng(3)
        draw = lambda v: v[rng.integers(0, len(v), (BOOT, len(v)))].mean(axis=1)
        r = np.sqrt(draw(a) / draw(b))
        return f"{math.sqrt(a.mean() / b.mean()):.2f} [{np.percentile(r, 2.5):.2f}, {np.percentile(r, 97.5):.2f}]"
    row("size of the misses, short events over full ones", size)

    L += ["", "## Every full event, stopped a round early", "", "| | " + " | ".join(divs) + " |", "|---|---|---|"]
    early = {d: stopped_early(weeks, d) for d in divs}
    row("events", lambda d: str(len(early[d]["rating won"])))
    row("winner's rating", lambda d: f"{early[d]['rating won'].mean():.1f}")
    row("leader's rating a round earlier", lambda d: f"{early[d]['rating led'].mean():.1f}")
    row("difference", lambda d: span(ci(early[d]["rating led"] - early[d]["rating won"]), 1))
    row("typical odds before the event: winner", lambda d: pct(math.exp(early[d]["chance won"].mean())))
    row("... leader a round earlier", lambda d: pct(math.exp(early[d]["chance led"].mean())))
    row("favorite won", lambda d: pct(early[d]["favorite won"].mean()))
    row("favorite led a round earlier", lambda d: pct(early[d]["favorite led"].mean()))
    row("difference", lambda d: span(ci(100 * (early[d]["favorite led"] - early[d]["favorite won"])), 1) + " points")
    row("the model's favorite: full length, a round less",
        lambda d: f"{pct(early[d]['favorite, full'].mean())}, {pct(early[d]['favorite, a round less'].mean())}")

    for in_play, title in ((False, "## A chance of a cut, before the event"), (True, "## A chance of a cut, before the last round")):
        g = {d: walk(weeks, d, in_play) for d in divs}
        L += ["", title, "", "| | " + " | ".join(divs) + " |", "|---|---|---|"]
        row("events graded", lambda d: f"{len(g[d])}")
        row("chance of losing it, today", lambda d: " and ".join(f"{pct(q)} {k}" for q, (_, k) in zip(rates(weeks, d, in_play), KINDS)))
        row("winner log loss, every round played", lambda d: f"{np.mean([x.base for x in g[d]]):.4f}")
        row("change with a chance of a cut (negative is better)", lambda d: span(ci([x.mix - x.base for x in g[d]])))
        row("... 2022-2026", lambda d: span(ci([x.mix - x.base for x in g[d] if x.week.season >= 2022])))
        if in_play:
            row("leader's odds and how often they won, events that played their last round", lambda d: "{}, {}".format(
                *(pct(np.mean([getattr(x, k) for x in g[d] if not (x.week.short and x.week.last)])) for k in ("top", "held"))))
            row("... events that played their last round", lambda d: span(ci([x.mix - x.base for x in g[d] if not (x.week.short and x.week.last)])))
        row("change to expect if the chance is right", lambda d: f"{-np.mean([x.expected for x in g[d]]):+.4f}")

        def needed(d):
            ex = np.mean([x.expected for x in g[d]])
            return f"{(1.96 ** 2) * 2 * ex / ex ** 2:,.0f}"    # log-loss gains of a small mixture: variance about twice the mean
        row("events needed to see that", needed)
        row(("leader's" if in_play else "favorite's") + " odds, and how far they move",
            lambda d: f"{pct(np.mean([x.top for x in g[d]]))}, {100 * np.mean([x.shift for x in g[d]]):+.2f} points")
    if seasons:
        L += ["", "## 2027", "",
              f"{seasons['sims']:,} seasons a column on the same draws. *Cuts* gives every event before it starts, and the Cup, the chance above:",
              "; ".join(f"{d} " + " and ".join(f"{pct(q)} {k}" for q, (_, k) in zip(seasons[d, 'rate'], KINDS)) for d in divs)
              + ". *Always* takes a round off every one of them.", ""]
        for d in divs:
            a, b, c = seasons[d, "none"], seasons[d, "cuts"], seasons[d, "always"]
            L += [f"| {d} | Win Cup | cuts | always | No. 1 | cuts | always | points | cuts | always |", "|---|" + "---|" * 9]
            for i in np.argsort(-a["Win Cup"])[:6]:
                cells = []
                for m in ("Win Cup", "No. 1"):
                    cells += [pct(a[m][i])] + [f"{100 * (x[m][i] - a[m][i]):+.2f}" for x in (b, c)]
                cells += [f"{a['points'][i]:,.0f}"] + [f"{x['points'][i] - a['points'][i]:+.0f}" for x in (b, c)]
                L.append(f"| {a['names'][i]} | " + " | ".join(cells) + " |")
            big = {m: float(np.abs(b[m] - a[m]).max()) for m in ("Win Cup", "No. 1", "Cup field")}
            L += ["", f"The biggest move anybody makes with cuts, in points: " + ", ".join(f"{m} {100 * v:.2f}" for m, v in big.items()) + ".", ""]
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", nargs="?", choices=("collect",), help="fetch 2017-2021's results pages")
    ap.add_argument("--report", type=Path, help="write the markdown here (default: print it)")
    ap.add_argument("--sims", type=int, default=SIMS, help="simulated 2027 seasons (0: skip them)")
    args = ap.parse_args()
    if args.what:
        return collect()
    weeks, seasons = load(), None
    if args.sims:
        rate = {d: rates(weeks, d) for d in scoremodel.DIVISIONS}
        ways = {"none": lambda d: (0.0, 0.0), "cuts": lambda d: tuple(rate[d]), "always": lambda d: (1.0, 0.0)}
        jobs = [(d, w) for d in scoremodel.DIVISIONS for w in ways]
        with ProcessPoolExecutor(4) as pool:
            done = list(pool.map(season_odds, [(d, ways[w](d), args.sims) for d, w in jobs]))
        seasons = {"sims": args.sims, **dict(zip(jobs, done)), **{(d, "rate"): r for d, r in rate.items()}}
    text = report(weeks, seasons)
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
