"""Estimated ages, as a range, for every rostered player, from their PDGA record.

A published age (data/player_ages.csv, read by dgpt/ages.py) covers 114 of the
898 rostered players. For the rest this module reads what the PDGA record
says about when a player was born and turns it into a range: "22-25, most
likely 23.6", with a sentence saying what it rests on.

What the record says
--------------------
Age-protected divisions. The PDGA's rule ("Divisions, Ratings and Points
Factors", November 2025) is the age reached on the birthday in the calendar
year: MJ18 is "<= 18 on birthday in calendar year", MP40 "40+ on birthday in
calendar year". So a season in MJ18 in year Y means born in Y-18 or later,
and a season in MP40 born in Y-40 or earlier. Until 2017 the divisions had
other codes (MJ1 "Junior I" for 18 and under, MPM "Masters" for 40+ ...:
OLD_JUNIOR, OLD_MASTERS) and juniors were eligible a year longer: 18 of the 48
known players with old-code junior seasons played one in the year they turned
one past its limit, and none of the 34 with new-code seasons did. The old
junior codes are read with that extra year.

Those bounds are one-sided, and most juniors play well inside them. Three
softer facts narrow them, each measured on the known ages (`calibrate`):

  - a junior who plays on after their last junior season has usually just
    aged out of that division: 61 of 69 known players were within two years
    of it (`Calibration.junior_gap`);
  - a masters player already playing the season before their first season in
    a masters bracket has usually just become eligible for it (8 of 10
    known within a year);
  - never entering a junior division while junior-aged and playing points to
    being older, and never entering masters while 40+ to being younger. Weak
    evidence, deliberately: at least NEVER_ENTERS of players are assumed to
    skip a division whatever their age, because the known ages are the Pro
    Worlds field, keener entrants than the rest of the roster.

And a prior: the age at a player's first PDGA event. The known players started
at 6 to 30 (median 15); some, whose parents play, were on a card before they
were ten, so the prior runs from 0 (START_AGES), measured ages spread a little
and a share spread evenly. It is anchored on the first season on record, not
on the PDGA number, which dates the membership: the same year for nearly
everyone, but not for a child given a number at birth or for some early
European numbers (Simon Lizotte, #8332, first event 2005).

How they combine
----------------
For each possible birth year, the prior times how well every season fits it.
A season that contradicts the year costs it the error rate measured on the
known ages (3 of their 248 season bounds, 1.6% with smoothing) rather than
ruling it out: a junior entered in a division below their age, a child's card
filed under MM1. A masters season that no junior season disputes is taken as
fact (`contradiction_costs`). The result is a distribution over birth years
(`birth_years` in the estimates file); `age_range` turns it into whole-year
ages on any date, the central LEVEL of it (from the number alone, less is cut
off the young end). The export recomputes the range on the bundle's own date,
so it ages correctly between builds.

Sources
-------
StatMando's player profile lists a player's every PDGA event with its year and
division (https://www.statmando.com/player/<slug>/profile, the slug from
https://www.statmando.com/players/search?s=<pdga number>): a whole history.
It indexes 599 of the 898 rostered players. For the rest, the PDGA's own
results pages of the events where age divisions gather (every major, and
every event its search types junior or masters: SCAN_FILTERS) give a partial
record: its divisions are bounds, but it holds only some seasons, so its
start comes from the number (the median first season of the NEIGHBOURS
players numbered nearest) and the softer facts are not used. Where the scan
and a StatMando history overlap they agree on 2,752 of 2,764 season-divisions;
the 12 StatMando lacks are added to its history. PDGA's player pages sit
behind a bot check and are not read. With credentials (.env), `build
--pdga-api` would take whole histories for the players StatMando lacks from
the PDGA REST API's season statistics; that path is untested against the
live API, and the shipped files were built without it.

How good it is
--------------
Leave-one-out on the 116 published ages (each player estimated by a model
calibrated without them, on the list's date, against the age it printed;
`python -m dgpt.ageest validate`; "off by" is the median distance of the
point estimate from the true age):

  whole history, a junior or masters season    80 players  coverage 94%  hi-lo median  3  off by 1.1
  whole history, no age division               36 players  coverage 94%  hi-lo median 16  off by 3.6
  PDGA results pages only, an age division     62 players  coverage 92%  hi-lo median  7  off by 2.8
  PDGA number alone                           116 players  coverage 96%  hi-lo median 20  off by 4.4

(the last two as if StatMando did not have the player). The seven misses
from a whole history: a prodigy who left juniors at 11, two juniors who played
a bracket up and left juniors early, two whose records hold a junior season
in a bracket below their age, and two who started at 28-29 with no age
division. From the scanned pages alone the misses are juniors at the very
edge of their bound; from the number alone, the oldest players and Lizotte.
On the roster: 219 rest on a whole history with an age division (hi-lo median
3), 266 on a whole history without one (17), 85 on the scanned pages (6) and
214 on the number alone (20). The known players are the Pro Worlds field, a
keener, younger-starting group than the rest of the roster, so expect the
roster's coverage to be somewhat lower than these.

Files
-----
  data/player_age_evidence.csv   one row per player, season and division,
                                 with the PDGA results page of its first event
                                 and where it was read (`via`)
  data/player_age_estimates.csv  one row per rostered player (and published age)
  data/player_age_overrides.csv  by hand: `hide` removes a player's age from the
                                 site; `set` replaces it with lo-hi, true on the
                                 row's as_of date (blank: always)

An override wins, then a published age, then the estimate.

No estimate is kept or shown for a player who is probably under 18 (ADULT):
their junior seasons are public, but a guess at a named child's age is not
something to publish. A build leaves them out of both files, and the export
hook would skip them anyway. A published age is shown whatever it is. The
forecast still has to know they are young, so data/player_age_withheld.csv lists
their PDGA numbers and nothing else, and the model counts each as ADULT years
old (`model_age`): it goes no lower than that for anybody (signals.RANGE).

    python -m dgpt.ageest build --bundle-dir docs/data   # by hand; ~1 request a second
    python -m dgpt.ageest add --bundle-dir docs/data     # the same for the pool (dgpt/pool.py) alone
    python -m dgpt.ageest validate                        # offline

`annotate(bundle)` is the export hook (players[].age) and never raises.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import html
import json
import math
import re
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import ages, config

EVIDENCE = config.DATA_DIR / "player_age_evidence.csv"
ESTIMATES = config.DATA_DIR / "player_age_estimates.csv"
OVERRIDES = config.DATA_DIR / "player_age_overrides.csv"
KNOWN = ages.PATH
WITHHELD = config.DATA_DIR / "player_age_withheld.csv"     # numbers alone: see `model_age`
CACHE = config.CACHE_DIR / "ageest"

EVIDENCE_FIELDS = ["pdga_number", "year", "division", "events", "tournament_id", "source_url", "via"]
VIA_PROFILE, VIA_SCAN = "statmando", "pdga"   # a whole history / a scan of some events
VIA_API = "pdga-api"     # a whole history from the PDGA REST API (build --pdga-api, needs .env)
WHOLE = (VIA_PROFILE, VIA_API)
PDGA_STATS = "https://www.pdga.com/player/{pdga}/stats/{year}"   # where an API row can be checked
ESTIMATE_FIELDS = ["pdga_number", "name", "lo", "hi", "mid", "known", "rests_on", "basis", "as_of",
                   "birth_years", "profile"]
# what an estimate rests on: a published age, a whole history, the scanned
# results pages, or the PDGA number alone
RESTS_ON = ("published", "history", "scan", "number")
OVERRIDE_FIELDS = ["pdga_number", "action", "lo", "hi", "as_of", "note"]

STATMANDO_SEARCH = "https://www.statmando.com/players/search?s={pdga}"
STATMANDO_PROFILE = "https://www.statmando.com/player/{slug}/profile"
PDGA_EVENT = "https://www.pdga.com/tour/event/{tid}"
ADULT = 18                   # no estimate is kept or shown for a likelier-than-not younger player
PAUSE = 1.0                  # seconds between requests to the same site
REFUSED = (403, 429, 503)    # a site saying stop: the build stops

# ------------------------------------------------------------ the rules
#
# Division codes since 2018 carry their age: MJ18/FJ18 ... MJ06 (juniors,
# "<= N on birthday in calendar year") and MP40/FP40/MA40/FA40 ... (masters,
# "N+ on birthday in calendar year").
NEW_JUNIOR = re.compile(r"[MF]J(\d\d)")
NEW_MASTERS = re.compile(r"[MF][PA](\d\d)")
NEW_RULES_FROM = 2018
# The codes before 2018, by the names PDGA results pages give them
# ("MJ1 · Junior I Boys", "MPM · Masters", "MG1 · Advanced Grandmasters").
# Juniors then were eligible one year past the limit (see the docstring).
OLD_JUNIOR = {"MJ1": 18, "MJ2": 15, "MJ3": 12, "MJ4": 10, "MJ5": 8, "MJ6": 6,
              "FJ1": 18, "FJ2": 15, "FJ3": 12, "FJ4": 10, "FJ5": 8, "FJ6": 6}
OLD_JUNIOR_EXTRA_YEAR = 1
OLD_MASTERS = {"MPM": 40, "MPG": 50, "MPS": 60, "MPL": 70, "FPM": 40, "FPG": 50, "FPS": 60,
               "MM1": 40, "MG1": 50, "MS1": 60, "ML1": 70,
               "FM1": 40, "FG1": 50, "FS1": 60, "FL1": 70,
               # "Senior Legends" and "Grand Legends" are no longer in the
               # PDGA's table; taken at the youngest age their players' later
               # records allow
               "MPE": 70, "MPR": 75}
MASTERS_FROM_AGE = 40

# ------------------------------------------------------------ the model's constants

LEVEL = 0.80          # the published range is the central 80% of the estimate
NUMBER_ALONE_LOW_TAIL = 0.05   # ... but for the number alone only 5% is cut off the young
                               # end: some players were given a number as small children
NEVER_ENTERS = 0.25   # share assumed to skip a division they could enter, whatever their age
UNCONTESTED_MASTERS = 1e-6     # contradicting a masters season no junior season disputes
START_AGES = range(0, 61)       # possible ages at a first PDGA event
START_FLAT_SHARE = 0.15         # of the start-age prior spread evenly over START_AGES
START_SMOOTHING = 2             # years either side the measured start ages are spread
MAX_GAP = 15                    # longest measured gap before aging out / after aging in
GAP_TAIL = 0.5                  # past MAX_GAP, each further year halves the chance
GAP_SMOOTHING = 0.5             # added to every gap's count before normalising
NEIGHBOURS = 15                 # players whose start dates a number with no record


# ------------------------------------------------------------ one player's record

@dataclass
class Record:
    """What the evidence file holds for one player.

    A complete record is the player's whole event history (StatMando). A
    partial one holds only what PDGA results pages of the scanned events show
    (see SCAN_FILTERS): its divisions are still hard bounds, but its seasons
    are not every season played, so it says nothing about a last junior
    season, a first masters season or a division never entered, and its first
    season is not the career start.
    """
    pdga: int
    seasons: set[int] = field(default_factory=set)              # years with any event
    divisions: list[tuple[int, str]] = field(default_factory=list)   # (year, code), every one
    first: int | None = None        # first season on record (or from the number)
    complete: bool = True           # the whole history, not a scan of some events
    from_number: bool = False       # True: `first` came from the number, not a record

    @property
    def entries(self) -> list[tuple[int, str]]:
        """(year, code) for the age-protected divisions only."""
        return [(y, c) for y, c in self.divisions if rule(c)]


def rule(code: str) -> tuple[str, int] | None:
    """("junior", N) or ("masters", N) for an age-protected division, else None."""
    code = (code or "").strip().upper()
    if code in OLD_JUNIOR:
        return "junior", OLD_JUNIOR[code]
    if code in OLD_MASTERS:
        return "masters", OLD_MASTERS[code]
    if m := NEW_JUNIOR.fullmatch(code):
        return "junior", int(m.group(1))
    if m := NEW_MASTERS.fullmatch(code):
        return "masters", int(m.group(1))
    return None


def bound(code: str, year: int) -> tuple[str, int] | None:
    """What one season in a division says about the birth year.

    ("after", B): born in B or later (a junior division); ("before", B): born
    in B or earlier (masters). None for a division open to every age.
    """
    r = rule(code)
    if r is None:
        return None
    kind, limit = r
    if kind == "masters":
        return "before", year - limit
    extra = OLD_JUNIOR_EXTRA_YEAR if code.strip().upper() in OLD_JUNIOR else 0
    return "after", year - limit - extra


def season_bounds(rec: Record) -> dict[tuple[str, int], int]:
    """The tightest bound each season gives, per side: {(side, year): birth year}.

    A season counts once however many events it holds, so a record error
    repeated at three events of one season is still one error.
    """
    out: dict[tuple[str, int], int] = {}
    for year, code in rec.entries:
        side, b = bound(code, year)
        key = (side, year)
        if key not in out:
            out[key] = b
        out[key] = max(out[key], b) if side == "after" else min(out[key], b)
    return out


def fits(born: int, side: str, b: int) -> bool:
    return born >= b if side == "after" else born <= b


def junior_anchor(rec: Record) -> tuple[int, int, str] | None:
    """(year, birth-year bound, code) of the player's last junior season: the
    tightest junior bound that season. A junior who plays on after it has
    usually just aged out of that division."""
    js = [(y, bound(c, y)[1], c) for y, c in rec.entries if rule(c)[0] == "junior"]
    if not js:
        return None
    year = max(y for y, _, _ in js)
    return max(((y, b, c) for y, b, c in js if y == year), key=lambda t: t[1])


def tightest(rec: Record, kind: str) -> tuple[int, int, str] | None:
    """(year, birth-year bound, code) of the tightest junior or masters bound."""
    xs = [(y, bound(c, y)[1], c) for y, c in rec.entries if rule(c)[0] == kind]
    if not xs:
        return None
    if kind == "junior":
        return max(xs, key=lambda t: (t[1], -t[0]))
    return min(xs, key=lambda t: (t[1], t[0]))


def masters_anchor(rec: Record) -> tuple[int, int, str] | None:
    """The tightest masters bound on record: the first season in the oldest
    bracket played (MP50 after years of MP40). A player already playing the
    season before has usually just become eligible for it."""
    return tightest(rec, "masters")


def aged_out(rec: Record, anchor) -> bool:
    """The junior anchor tells us something only if the player played on."""
    return anchor is not None and (anchor[0] + 1) in rec.seasons


def aged_in(rec: Record, anchor) -> bool:
    """The masters anchor tells us something only if they were playing already."""
    return anchor is not None and (anchor[0] - 1) in rec.seasons


def junior_seasons(rec: Record, born: int) -> int:
    """Seasons played while junior-aged, had the player been born in `born`."""
    def limit(y):
        return 18 + (OLD_JUNIOR_EXTRA_YEAR if y < NEW_RULES_FROM else 0)
    return sum(1 for y in rec.seasons if y - born <= limit(y))


def masters_seasons(rec: Record, born: int) -> int:
    """Seasons played while 40 or older, had the player been born in `born`."""
    return sum(1 for y in rec.seasons if y - born >= MASTERS_FROM_AGE)


def has(rec: Record, kind: str) -> bool:
    return any(rule(c)[0] == kind for _, c in rec.entries)


# ------------------------------------------------------------ calibration

@dataclass
class Calibration:
    """Everything the model measures on the published ages."""
    start_age: dict[int, float]        # P(age at first PDGA event)
    junior_gap: dict[int, float]       # P(years short of aging out, at the last junior season)
    masters_gap: dict[int, float]      # P(years past eligibility, at the masters anchor)
    junior_rate: float                 # P(a junior season), per junior-aged season played
    masters_rate: float                # P(a masters season), per 40+ season played
    error_rate: float = 0.02           # P(a season's division contradicts the true age)
    n_players: int = 0


def published_birth_years(age: int, as_of: dt.date) -> dict[int, float]:
    """The two birth years a whole-year age on a date allows, weighted by how
    much of that year had passed (birthdays taken as spread evenly)."""
    f = year_fraction(as_of)
    return {as_of.year - age: f, as_of.year - age - 1: 1 - f}


def true_birth_years(rec: Record, age: int, as_of: dt.date) -> dict[int, float]:
    """A known player's birth years, keeping only those their record allows
    (when it allows either)."""
    cands = published_birth_years(age, as_of)
    bounds = season_bounds(rec)
    ok = {b: w for b, w in cands.items() if all(fits(b, s, v) for (s, _), v in bounds.items())}
    keep = ok or cands
    z = sum(keep.values())
    return {b: w / z for b, w in keep.items()}


def _histogram(samples: list[tuple[int, float]], support: range, smoothing: float) -> dict[int, float]:
    counts = Counter()
    for k, w in samples:
        if k in support:
            counts[k] += w
    total = sum(counts.values()) + smoothing * len(support)
    return {k: (counts[k] + smoothing) / total for k in support}


def fit_start_age(samples: list[tuple[int, float]]) -> dict[int, float]:
    """The measured start ages, spread over START_SMOOTHING years either side
    (a triangle), mixed with an even share over every possible start age."""
    spread = Counter()
    for age, w in samples:
        for d in range(-START_SMOOTHING, START_SMOOTHING + 1):
            spread[age + d] += w * (START_SMOOTHING + 1 - abs(d))
    total = sum(spread[a] for a in START_AGES) or 1.0
    even = 1.0 / len(START_AGES)
    return {a: (1 - START_FLAT_SHARE) * spread[a] / total + START_FLAT_SHARE * even
            for a in START_AGES}


def fit_rate(samples: list[tuple[float, bool]]) -> float:
    """Per-season chance of entering a division, given the NEVER_ENTERS floor:
    P(never, over n seasons) = NEVER_ENTERS + (1 - NEVER_ENTERS)(1 - rate)^n.
    The most likely rate on a 1% grid."""
    def loglik(rate):
        ll = 0.0
        for n, entered in samples:
            never = NEVER_ENTERS + (1 - NEVER_ENTERS) * (1 - rate) ** n
            ll += math.log(max(1 - never, 1e-12)) if entered else math.log(never)
        return ll
    return max((k / 100 for k in range(1, 100)), key=loglik)


def calibrate(known: list[tuple[Record, dict[int, float]]]) -> Calibration:
    """Measure the model on players whose birth years are known.

    `known` is [(record, {birth year: weight})] from `true_birth_years`.
    """
    starts, jgaps, mgaps, jrate, mrate = [], [], [], [], []
    seasons = contradicted = 0
    for rec, born in known:
        if not rec.complete:
            continue
        for (side, _), b in season_bounds(rec).items():
            seasons += 1
            contradicted += not any(fits(true, side, b) for true in born)
        starts += [(rec.first - b, w) for b, w in born.items()]
        ja, ma = junior_anchor(rec), masters_anchor(rec)
        if aged_out(rec, ja):
            jgaps += [(b - ja[1], w) for b, w in born.items()]
        if aged_in(rec, ma):
            mgaps += [(ma[1] - b, w) for b, w in born.items()]
        n = sum(w * junior_seasons(rec, b) for b, w in born.items())
        if n > 0.5:
            jrate.append((n, has(rec, "junior")))
        n = sum(w * masters_seasons(rec, b) for b, w in born.items())
        if n > 0.5:
            mrate.append((n, has(rec, "masters")))
    gaps = range(0, MAX_GAP + 1)
    return Calibration(
        start_age=fit_start_age(starts),
        junior_gap=_histogram(jgaps, gaps, GAP_SMOOTHING),
        masters_gap=_histogram(mgaps, gaps, GAP_SMOOTHING),
        junior_rate=fit_rate(jrate),
        masters_rate=fit_rate(mrate),
        error_rate=(contradicted + 1) / (seasons + 2),
        n_players=len(known),
    )


# ------------------------------------------------------------ the estimate

def _gap(table: dict[int, float], gap: int) -> float:
    """P(gap). A gap below 0 contradicts the season, which is then a record
    error (already charged its cost) and says nothing about the gap: every
    gap as likely as any other. Past MAX_GAP the chance keeps halving."""
    if gap < 0:
        return 1 / len(table)
    if gap <= MAX_GAP:
        return table[gap]
    return table[MAX_GAP] * GAP_TAIL ** (gap - MAX_GAP)


def contradiction_costs(rec: Record, cal: Calibration) -> dict[tuple[str, int], float]:
    """{(side, year): what contradicting that season's bound costs a birth year}.

    The error rate, measured on the known ages - except for a masters season
    that none of the player's junior seasons contradicts, which is taken as
    fact (UNCONTESTED_MASTERS). The one masters error among the known ages, a
    ten-year-old's card filed under MM1, sat beside junior seasons it could
    not fit; and a player who first plays at 40 is exactly who the start-age
    prior, measured on the Pro Worlds field, finds unlikely.
    """
    bounds = season_bounds(rec)
    juniors = [b for (side, _), b in bounds.items() if side == "after"]
    costs = {}
    for (side, year), b in bounds.items():
        contested = side == "after" or any(j > b for j in juniors)
        costs[(side, year)] = cal.error_rate if contested else UNCONTESTED_MASTERS
    return costs


def birth_years(rec: Record, cal: Calibration) -> dict[int, float]:
    """{birth year: probability} for one player. See the module docstring."""
    bounds = season_bounds(rec)
    costs = contradiction_costs(rec, cal)
    ja, ma = junior_anchor(rec), masters_anchor(rec)
    use_ja, use_ma = rec.complete and aged_out(rec, ja), rec.complete and aged_in(rec, ma)
    weights: dict[int, float] = {}
    for start_age, prior in cal.start_age.items():
        born = rec.first - start_age
        w = prior
        for key, b in bounds.items():
            if not fits(born, key[0], b):
                w *= costs[key]
        if use_ja:
            w *= _gap(cal.junior_gap, born - ja[1])
        if use_ma:
            w *= _gap(cal.masters_gap, ma[1] - born)
        if rec.complete and not has(rec, "junior"):
            n = junior_seasons(rec, born)
            w *= NEVER_ENTERS + (1 - NEVER_ENTERS) * (1 - cal.junior_rate) ** n
        if rec.complete and not has(rec, "masters"):
            n = masters_seasons(rec, born)
            w *= NEVER_ENTERS + (1 - NEVER_ENTERS) * (1 - cal.masters_rate) ** n
        weights[born] = w
    total = sum(weights.values())
    return {b: w / total for b, w in sorted(weights.items())}


def year_fraction(when: dt.date) -> float:
    start = dt.date(when.year, 1, 1)
    return (when - start).days / (dt.date(when.year + 1, 1, 1) - start).days


def rests_on(rec: Record) -> str:
    """"history", "scan" or "number" (see RESTS_ON)."""
    if rec.complete:
        return "history"
    return "scan" if rec.entries else "number"


def age_range(born: dict[int, float], when: dt.date, rests: str = "history"
              ) -> tuple[int, int, float]:
    """(lo, hi, mid) on `when`: whole-year ages covering the central LEVEL of
    the estimate (less cut off the young end when it `rests` on the number
    alone), and the expected age to one decimal.

    Birthdays are taken as spread evenly through the year, so a player born
    in year b is when.year - b on `when` with the share of the year that has
    passed, and one less otherwise.
    """
    f = year_fraction(when)
    dist: Counter = Counter()
    for b, p in born.items():
        dist[when.year - b] += p * f
        dist[when.year - b - 1] += p * (1 - f)
    tail = (1 - LEVEL) / 2
    lo = _quantile(sorted(dist), dist, NUMBER_ALONE_LOW_TAIL if rests == "number" else tail)
    hi = _quantile(sorted(dist, reverse=True), dist, tail)
    mid = sum(p * (when.year + f - b - 0.5) for b, p in born.items())
    return lo, hi, round(mid, 1)


def _quantile(order: list[int], dist: Counter, tail: float) -> int:
    """The first age in `order` past `tail` of the probability."""
    seen = 0.0
    for age in order:
        seen += dist[age]
        if seen > tail + 1e-9:
            return age
    return order[-1]


def basis(rec: Record, born: dict[int, float]) -> str:
    """The short sentence the site shows in the Age column's tooltip: the
    seasons the range rests on (those that fit its likeliest birth year)."""
    likeliest = max(born, key=born.get)
    if not rec.complete:
        seen = []
        tj, tm = tightest(rec, "junior"), tightest(rec, "masters")
        if tj and fits(likeliest, "after", tj[1]):
            seen.append(f"played {tj[2]} in {tj[0]}")
        if tm and fits(likeliest, "before", tm[1]):
            seen.append(f"played {tm[2]} in {tm[0]}")
        if not seen:
            return ("rests on the PDGA number alone: players numbered near it started "
                    f"about {rec.first}")
        return (" and ".join(seen) + " (PDGA results); career start from the PDGA number, "
                f"about {rec.first}")
    parts = []
    ja, ma = junior_anchor(rec), masters_anchor(rec)
    if ja and fits(likeliest, "after", ja[1]):
        parts.append(f"last played {ja[2]} in {ja[0]}")
    if ma and fits(likeliest, "before", ma[1]):
        parts.append(f"first played {ma[2]} in {ma[0]}")
    if parts:
        return " and ".join(parts) + f"; first PDGA event {rec.first}"
    if rec.entries:
        return f"first PDGA event {rec.first}; its junior and masters seasons disagree"
    return f"first PDGA event {rec.first}, no junior or masters division: the career start alone"


# ------------------------------------------------------------ records from the evidence file

def read_evidence(path: Path | None = None, via: tuple[str, ...] = WHOLE) -> dict[int, Record]:
    """{pdga: Record} from data/player_age_evidence.csv, from the rows of the
    sources named: WHOLE (whole histories) or (VIA_SCAN,) (partial records).
    The build asks the API only for players StatMando lacks, so a player's
    whole history comes from one source."""
    return records_of(_rows(path or EVIDENCE), via)


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def records_of(rows: list[dict], via: tuple[str, ...] = WHOLE) -> dict[int, Record]:
    out: dict[int, Record] = {}
    for r in rows:
        if r["via"] not in via:
            continue
        pdga, year = int(r["pdga_number"]), int(r["year"])
        rec = out.setdefault(pdga, Record(pdga, complete=r["via"] in WHOLE))
        rec.seasons.add(year)
        if r["division"]:
            rec.divisions.append((year, r["division"]))
    for rec in out.values():
        rec.first = min(rec.seasons)
    return out


def load_records(path: Path | None = None) -> tuple[dict[int, Record], dict[int, Record]]:
    """(whole histories, scanned records) from the evidence file. A whole
    history also takes in what the scanned pages add to it: StatMando misses
    the odd event (12 of the 2,764 season-divisions the scan found for players
    it has, all junior seasons of 2021-22)."""
    full, scanned = read_evidence(path, WHOLE), read_evidence(path, (VIA_SCAN,))
    for pdga, rec in full.items():
        extra = scanned.get(pdga)
        if extra:
            rec.seasons |= extra.seasons
            rec.divisions += [d for d in extra.divisions if d not in rec.divisions]
            rec.first = min(rec.seasons)
    return full, scanned


def start_from_number(pdga: int, records: dict[int, Record]) -> int | None:
    """A first season for a number with no record: the median first season of
    the NEIGHBOURS players with records whose numbers are nearest it."""
    have = sorted((abs(p - pdga), r.first) for p, r in records.items()
                  if r.complete and r.first is not None and p != pdga)
    if not have:
        return None
    return int(statistics.median(first for _, first in have[:NEIGHBOURS]))


def number_only(pdga: int, records: dict[int, Record]) -> Record | None:
    """A record with nothing in it but a start taken from the number."""
    first = start_from_number(pdga, records)
    if first is None:
        return None
    return Record(pdga, first=first, complete=False, from_number=True)


def scanned_record(pdga: int, scanned: dict[int, Record], full: dict[int, Record]) -> Record | None:
    """A partial record from the PDGA results pages, its start from the number
    (or the first season seen, if earlier); the number alone if the pages
    have nothing."""
    rec = scanned.get(pdga)
    start = start_from_number(pdga, full)
    if rec is None or not rec.seasons:
        return number_only(pdga, full)
    first = min(rec.seasons) if start is None else min(start, min(rec.seasons))
    return Record(pdga, set(rec.seasons), list(rec.divisions), first=first, complete=False,
                  from_number=True)


# ------------------------------------------------------------ fetching (build only)

_last_fetch: dict[str, float] = {}


class _StayOnSite(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only within the site asked: the build reads two sites
    and must not wander to a third (a cancelled event's PDGA page redirects
    to a news site). A redirect away reads as 404, no page."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            raise urllib.error.HTTPError(req.full_url, 404, f"redirects off site to {newurl}",
                                         headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_page(url: str) -> str:
    """The one network call (the tests replace it)."""
    req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT})
    with urllib.request.build_opener(_StayOnSite).open(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def _page(url: str) -> str:
    """A page, from data/cache/ageest/ when it has been read before; at most
    one request every PAUSE seconds to a site otherwise."""
    path = CACHE / "pages" / (hashlib.sha1(url.encode()).hexdigest() + ".html.gz")
    if path.exists():
        return gzip.decompress(path.read_bytes()).decode("utf-8")
    host = url.split("/")[2]
    wait = PAUSE - (time.time() - _last_fetch.get(host, 0.0))
    if wait > 0:
        time.sleep(wait)
    try:
        body = _fetch_page(url)
    except urllib.error.HTTPError as e:
        if e.code in REFUSED:
            raise Refused(f"{host} answered {e.code}") from e
        raise
    except (urllib.error.URLError, TimeoutError) as e:
        raise Refused(f"{host} stopped answering ({e})") from e
    finally:
        _last_fetch[host] = time.time()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(body.encode("utf-8")))
    return body


class Refused(RuntimeError):
    """A site refused or stopped answering: the build stops rather than push on."""


def statmando_slug(pdga: int) -> str | None:
    """The player's StatMando profile slug, from its search by PDGA number."""
    try:
        hits = json.loads(_page(STATMANDO_SEARCH.format(pdga=pdga)))
    except json.JSONDecodeError as e:
        raise Refused("StatMando search did not answer with JSON (a challenge page?)") from e
    return next((h["u"] for h in hits if int(h.get("p") or 0) == pdga and h.get("u")), None)


_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_EVENT_LINK = re.compile(r'href="https://www\.pdga\.com/tour/event/(\d+)"')
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _cell(row: str, cls: str) -> str:
    m = re.search(rf'<td class="{cls}[ "][^>]*>(.*?)</td>', row, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""


def parse_profile(page: str) -> list[dict]:
    """[{tournament_id, year, division, date}] from a StatMando profile's
    event table: one row per PDGA event the player entered."""
    out = []
    for row in _ROW.findall(page):
        link = _EVENT_LINK.search(row)
        year = _cell(row, "year")
        if not link or not year.isdigit():
            continue
        dates = _DATE.findall(row)
        out.append({"tournament_id": int(link.group(1)), "year": int(year),
                    "division": _cell(row, "division").upper(),
                    "date": dates[-1] if dates else ""})
    return out


def history(slug: str) -> list[dict]:
    """Every PDGA event on the player's StatMando profile (none if it has gone)."""
    try:
        return parse_profile(_page(STATMANDO_PROFILE.format(slug=slug)))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return []
        raise


# For players StatMando does not index, the PDGA results pages of the events
# where age divisions gather: every major (Junior Worlds, Amateur Worlds, Pro
# Masters Worlds, the US Masters ...) and every event the PDGA's event search
# types "Junior" or "Masters/Senior" (types it gives from 2017). Each page
# lists every division with its players' numbers.
PDGA_SEARCH = ("https://www.pdga.com/tour/search?date_filter%5Bmin%5D%5Bdate%5D={year}-01-01"
               "&date_filter%5Bmax%5D%5Bdate%5D={year}-12-31&{filter}&page={page}")
SCAN_FILTERS = ("Tier%5B%5D=M", "EventType%5B%5D=J", "EventType%5B%5D=S")
SCAN_FROM = 1998
SEARCH_PAGES = 200      # a stop for a pager that never ends; no year lists this many
_SEARCH_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_SEARCH_EVENT = re.compile(r'href="/tour/event/(\d+)">')
_DIVISION = re.compile(r'<h3 class="division" id="([^"]+)">')
_PDGA_NUMBER = re.compile(r'<td class="pdga-number">(\d+)</td>')


def search_events(year: int, filter_: str) -> list[int]:
    """Tournament ids the PDGA's event search lists for one year and filter."""
    out: list[int] = []
    for page in range(SEARCH_PAGES):
        raw = _page(PDGA_SEARCH.format(year=year, filter=filter_, page=page))
        new = []
        for row in _SEARCH_ROW.findall(raw):
            m = _SEARCH_EVENT.search(row)
            if m and int(m.group(1)) not in out and int(m.group(1)) not in new:
                new.append(int(m.group(1)))
        out += new
        if not new or "pager-next" not in raw:
            break
    return out


def results_divisions(page: str) -> dict[str, list[int]]:
    """{division code: [PDGA numbers]} from an event's PDGA results page."""
    heads = list(_DIVISION.finditer(page))
    out: dict[str, list[int]] = {}
    for k, m in enumerate(heads):
        end = heads[k + 1].start() if k + 1 < len(heads) else len(page)
        nums = _PDGA_NUMBER.findall(page, m.end(), end)
        out.setdefault(m.group(1).upper(), []).extend(int(n) for n in nums)
    return out


def scan(players: set[int], first_year: int, last_year: int) -> list[dict]:
    """Evidence rows (VIA_SCAN) for `players`, from the scanned events' results pages."""
    found: dict[int, list[dict]] = {}
    done: set[int] = set()
    for year in range(first_year, last_year + 1):
        for filter_ in SCAN_FILTERS:
            for tid in search_events(year, filter_):
                if tid in done:
                    continue
                done.add(tid)
                try:
                    page = _page(PDGA_EVENT.format(tid=tid))
                except urllib.error.HTTPError as e:
                    if e.code == 404:          # listed, but no results page
                        continue
                    raise
                for code, nums in results_divisions(page).items():
                    for n in players.intersection(nums):
                        found.setdefault(n, []).append(
                            {"tournament_id": tid, "year": year, "division": code, "date": ""})
        print(f"  PDGA results pages: {year} scanned ({len(done)} events so far)")
    return [row for n in sorted(found) for row in evidence_rows(n, found[n], VIA_SCAN)]


def api_rows(client, pdga: int) -> list[dict]:
    """Evidence rows (VIA_API) from the PDGA REST API's season statistics for
    one player: a record per year and division. Only with credentials (.env),
    so never run here; records without a year or division are skipped."""
    rows = []
    for r in client.player_history(pdga):
        year, code = str(r.get("year") or ""), str(r.get("division_code") or "").strip().upper()
        if year.isdigit() and code:
            rows.append({"pdga_number": pdga, "year": int(year), "division": code,
                         "events": r.get("tournaments") or "", "tournament_id": "",
                         "source_url": PDGA_STATS.format(pdga=pdga, year=year), "via": VIA_API})
    return sorted(rows, key=lambda r: (r["year"], r["division"]))


def evidence_rows(pdga: int, events: list[dict], via: str = VIA_PROFILE) -> list[dict]:
    """One evidence row per (season, division), naming its first event."""
    groups: dict[tuple[int, str], list[dict]] = {}
    for e in events:
        groups.setdefault((e["year"], e["division"]), []).append(e)
    rows = []
    for (year, div), evs in sorted(groups.items()):
        first = min(evs, key=lambda e: (e["date"] or "9999", e["tournament_id"]))
        rows.append({"pdga_number": pdga, "year": year, "division": div, "events": len(evs),
                     "tournament_id": first["tournament_id"],
                     "source_url": PDGA_EVENT.format(tid=first["tournament_id"]), "via": via})
    return rows


# ------------------------------------------------------------ building the files

def roster(bundle_dir: Path) -> dict[int, str]:
    """{pdga: name} of every player in the live forecast's bundles."""
    out: dict[int, str] = {}
    for div in ("mpo", "fpo"):
        path = Path(bundle_dir) / f"{div}.json"
        for p in json.loads(path.read_text(encoding="utf-8"))["players"]:
            if p.get("pdga"):
                out.setdefault(int(p["pdga"]), p.get("name") or "")
    return out


def known_records(records: dict[int, Record], known: dict[int, dict]
                  ) -> list[tuple[Record, dict[int, float]]]:
    """[(record, true birth years)] for the published ages with a whole history."""
    return [(records[p], true_birth_years(records[p], k["age"], k["as_of"]))
            for p, k in sorted(known.items()) if p in records]


def player_record(pdga: int, full: dict[int, Record], scanned: dict[int, Record]) -> Record | None:
    """The best record there is: the whole history, else the scanned pages,
    else the number alone."""
    return full.get(pdga) or scanned_record(pdga, scanned, full)


def estimate_rows(players: dict[int, str], full: dict[int, Record], scanned: dict[int, Record],
                  known: dict[int, dict], profiles: dict[int, str], today: dt.date) -> list[dict]:
    """One estimates-file row per player: a published age where there is one."""
    cal = calibrate(known_records(full, known))
    rows = []
    for pdga, name in sorted(players.items()):
        row = {"pdga_number": pdga, "name": name, "as_of": today.isoformat(),
               "profile": profiles.get(pdga, "")}
        if pdga in known:
            k = known[pdga]
            born = published_birth_years(k["age"], k["as_of"])
            age = known_age(k, today)
            row.update(lo=age, hi=age, mid=round(ages.age_on(pdga, today, known), 1),
                       known="true", rests_on="published", basis=known_basis(k))
        else:
            rec = player_record(pdga, full, scanned)
            if rec is None:
                continue
            born = birth_years(rec, cal)
            lo, hi, mid = age_range(born, today, rests_on(rec))
            row.update(lo=lo, hi=hi, mid=mid, known="false", rests_on=rests_on(rec),
                       basis=basis(rec, born))
        row["birth_years"] = " ".join(f"{b}:{p:.3f}" for b, p in sorted(born.items()) if p >= 0.0005)
        rows.append(row)
    return rows


def _write(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows({k: r.get(k, "") for k in fields} for r in rows)


def build(bundle_dir: Path, today: dt.date | None = None, limit: int | None = None,
          client=None) -> str:
    """Fetch the record of every rostered player, and of every player with a
    published age (the calibration), write the evidence and estimates files;
    a summary line. Stops, writing nothing, if a site refuses.

    With a PDGA API `client` (build --pdga-api), players StatMando lacks get
    their whole history from the API's season statistics instead of the scan.
    """
    today = today or dt.date.today()
    known = ages.load(KNOWN)
    players = roster(bundle_dir)
    for r in ages._read_rows(KNOWN):
        if r["pdga_number"]:
            players.setdefault(int(r["pdga_number"]), r["name"])
    todo = sorted(players)[:limit] if limit else sorted(players)
    evidence, profiles = [], {}
    for i, pdga in enumerate(todo, 1):
        slug = statmando_slug(pdga)
        if slug is not None:
            profiles[pdga] = STATMANDO_PROFILE.format(slug=slug)
            evidence += evidence_rows(pdga, history(slug), VIA_PROFILE)
        if i % 50 == 0:
            print(f"  StatMando: {i}/{len(todo)} players looked up")
    if client is not None:
        for pdga in (p for p in todo if p not in profiles):
            evidence += api_rows(client, pdga)
            time.sleep(PAUSE)
    evidence += scan(set(todo), SCAN_FROM, today.year)
    _write(EVIDENCE, EVIDENCE_FIELDS, evidence)
    full, scanned = load_records()
    rows = estimate_rows({p: players[p] for p in todo}, full, scanned, known, profiles, today)
    every = rows
    rows, evidence = without_minors(rows, evidence)
    _withhold(every, rows)
    _write(EVIDENCE, EVIDENCE_FIELDS, evidence)
    _write(ESTIMATES, ESTIMATE_FIELDS, rows)
    kinds = Counter(r["rests_on"] for r in rows)
    with_division = sum(1 for r in rows if r["rests_on"] == "history" and "played" in r["basis"])
    return (f"ages: {len(rows)} of {len(todo)} players - {kinds['published']} published, "
            f"{kinds['history']} from a whole history ({with_division} with a junior or masters "
            f"season), {kinds['scan']} from PDGA results pages, {kinds['number']} from the number "
            f"alone ({len(evidence)} evidence rows)")


def add(players: dict[int, str], today: dt.date | None = None) -> str:
    """Give those of `players` we hold nothing on an estimate, as `build` does
    but without the scan of PDGA results pages, and leave everybody else's rows
    as they are. Two requests each; nothing is written if a site refuses."""
    today = today or dt.date.today()
    evidence, rows = _rows(EVIDENCE), _rows(ESTIMATES)
    held = {int(r["pdga_number"]) for r in rows}
    todo = {p: n for p, n in players.items() if p not in held}
    found, profiles = [], {}
    for i, pdga in enumerate(sorted(todo), 1):
        slug = statmando_slug(pdga)
        if slug is not None:
            profiles[pdga] = STATMANDO_PROFILE.format(slug=slug)
            found += evidence_rows(pdga, history(slug), VIA_PROFILE)
        if i % 50 == 0:
            print(f"  StatMando: {i}/{len(todo)} players looked up")
    full, scanned = load_records()
    full.update(records_of(found))
    every = estimate_rows(todo, full, scanned, ages.load(KNOWN), profiles, today)
    new, found = without_minors(every, found)
    _withhold(every, rows + new, load_withheld())
    _write(EVIDENCE, EVIDENCE_FIELDS, evidence + found)
    _write(ESTIMATES, ESTIMATE_FIELDS, sorted(rows + new, key=lambda r: int(r["pdga_number"])))
    kinds = Counter(r["rests_on"] for r in new)
    return (f"ages: {len(new)} of {len(todo)} added ({kinds['history']} from a whole history, "
            f"{kinds['number']} from the number alone, {len(every) - len(new)} withheld)")


def in_the_pool(bundle_dir: Path, least: float) -> dict[int, str]:
    """{pdga: name} of those dgpt/pool.py adds to the forecasts who have at least
    a `least` chance of the Cup, or ten times that of a Tour Card."""
    out = {}
    for div in ("mpo", "fpo"):
        for name, worth in ((div, lambda p: p.get("pool") and p["p_champ"] >= least),
                            (f"et_{div}", lambda p: not p.get("rank26") and p["p_any"] >= 10 * least)):
            path = bundle_dir / f"{name}.json"
            if path.exists():
                out.update((int(p["pdga"]), p["name"]) for p in json.loads(path.read_text(encoding="utf-8"))["players"]
                           if worth(p))
    return out


# ------------------------------------------------------------ validation

def validate(full: dict[int, Record] | None = None, scanned: dict[int, Record] | None = None,
             known: dict[int, dict] | None = None) -> list[dict]:
    """Leave-one-out on the published ages: each player is estimated on the
    list's date by a model calibrated without them, three ways - from their
    whole history, from the scanned PDGA results pages alone, and from their
    number alone, as if StatMando did not have them. One dict per player."""
    if full is None or scanned is None:
        full, scanned = load_records()
    known = ages.load(KNOWN) if known is None else known
    pairs = known_records(full, known)
    out = []
    for i, (rec, _) in enumerate(pairs):
        cal = calibrate(pairs[:i] + pairs[i + 1:])
        k = known[rec.pdga]
        others = {p: r for p, r in full.items() if p != rec.pdga}
        result = {"pdga": rec.pdga, "age": k["age"]}
        for way, r in (("history", rec), ("scan", scanned_record(rec.pdga, scanned, others)),
                       ("number", number_only(rec.pdga, others))):
            born = birth_years(r, cal)
            lo, hi, mid = age_range(born, k["as_of"], rests_on(r))
            result[way] = {"lo": lo, "hi": hi, "mid": mid, "divisions": bool(r.entries),
                           "basis": basis(r, born)}
        out.append(result)
    return out


def summarise(results: list[dict]) -> list[str]:
    """The validation table: coverage, median range width (hi - lo), and the
    median distance of the point estimate from the true age."""
    def line(label, way, keep=lambda e: True):
        rows = [(r["age"], r[way]) for r in results if keep(r[way])]
        if not rows:
            return f"  {label:46s}    0 players"
        cover = sum(e["lo"] <= age <= e["hi"] for age, e in rows) / len(rows)
        width = statistics.median(e["hi"] - e["lo"] for _, e in rows)
        off = statistics.median(abs(e["mid"] - (age + 0.5)) for age, e in rows)
        return (f"  {label:46s} {len(rows):4d} players  coverage {cover:4.0%}  "
                f"hi-lo median {width:4g}  off by {off:.1f}")
    return [line("whole history, a junior or masters season", "history", lambda e: e["divisions"]),
            line("whole history, no age division", "history", lambda e: not e["divisions"]),
            line("whole history, everyone", "history"),
            line("PDGA results pages only, an age division seen", "scan", lambda e: e["divisions"]),
            line("PDGA number alone", "number")]


# ------------------------------------------------------------ the export hook

def known_age(k: dict, when: dt.date) -> int:
    """A published age moved on by the whole years since it was published."""
    a = k["as_of"]
    years = when.year - a.year - ((when.month, when.day) < (a.month, a.day))
    return k["age"] + max(years, 0)


def known_basis(k: dict) -> str:
    return f"published age {k['age']} on {k['as_of'].isoformat()}"


def load_estimates(path: Path | None = None) -> dict[int, dict]:
    """{pdga: {birth_years, rests_on, basis}} for every estimated (not published) player."""
    path = path or ESTIMATES
    out = {}
    if not path.exists():
        return out
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["known"] == "true":
                continue   # published ages are read fresh from ages.load
            born = {int(b): float(p) for b, p in (x.split(":") for x in r["birth_years"].split())}
            total = sum(born.values())
            if total > 0:
                out[int(r["pdga_number"])] = {"birth_years": {b: p / total for b, p in born.items()},
                                              "rests_on": r.get("rests_on") or "history",
                                              "basis": r["basis"]}
    return out


def load_overrides(path: Path | None = None) -> dict[int, dict]:
    """{pdga: {action, lo, hi, as_of, note}}; the last row for a player wins."""
    path = path or OVERRIDES
    out = {}
    if not path.exists():
        return out
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            action = (r.get("action") or "").strip().lower()
            if action not in ("hide", "set"):
                raise ValueError(f"player_age_overrides.csv: unknown action {action!r}")
            row = {"action": action, "note": (r.get("note") or "").strip()}
            if action == "set":
                row.update(lo=int(r["lo"]), hi=int(r["hi"]),
                           as_of=dt.date.fromisoformat(r["as_of"]) if r.get("as_of") else None)
            out[int(r["pdga_number"])] = row
    return out


def player_age(pdga: int, when: dt.date, estimates: dict, overrides: dict, known: dict
               ) -> dict | None:
    """players[].age for one player on `when`, or None when nothing is known.

    An override wins, then a published age, then the estimate.
    """
    o = overrides.get(pdga)
    if o and o["action"] == "hide":
        return None
    if o:
        moved = known_age({"age": 0, "as_of": o["as_of"]}, when) if o["as_of"] else 0
        lo, hi = o["lo"] + moved, o["hi"] + moved
        return {"lo": lo, "hi": hi, "mid": round((lo + hi) / 2 + 0.5, 1), "known": lo == hi,
                "basis": o["note"] or "set by hand"}
    if pdga in known:
        k = known[pdga]
        a = known_age(k, when)
        return {"lo": a, "hi": a, "mid": round(ages.age_on(pdga, when, known), 1), "known": True,
                "basis": known_basis(k)}
    e = estimates.get(pdga)
    if e is None:
        return None
    lo, hi, mid = age_range(e["birth_years"], when, e["rests_on"])
    if mid < ADULT:
        return None
    return {"lo": lo, "hi": hi, "mid": mid, "known": False, "basis": e["basis"]}


def load_withheld(path: Path | None = None) -> set[int]:
    return {int(r["pdga_number"]) for r in _rows(path or WITHHELD)}


def model_age(pdga: int, when: dt.date, estimates: dict, overrides: dict, known: dict,
              withheld: set[int] = frozenset()) -> float | None:
    """The age the forecast draws a player at: what the site shows, but ADULT
    for one whose age it withholds. None when we know nothing."""
    age = player_age(pdga, when, estimates, overrides, known)
    if age is not None:
        return age["mid"]
    e = estimates.get(pdga)
    return float(ADULT) if pdga in withheld or (e and pdga not in overrides) else None


def _withhold(rows: list[dict], kept: list[dict], also: set[int] = frozenset()) -> None:
    """Write WITHHELD: the players in `rows` who are not in `kept`, and `also`."""
    keep = {int(r["pdga_number"]) for r in kept}
    _write(WITHHELD, ["pdga_number"], [{"pdga_number": n} for n in
                                       sorted({int(r["pdga_number"]) for r in rows} | set(also)) if n not in keep])


def without_minors(rows: list[dict], evidence: list[dict]) -> tuple[list[dict], list[dict]]:
    """The estimate and evidence rows to keep: none for a player whose age is
    only estimated and probably under ADULT."""
    minors = {int(r["pdga_number"]) for r in rows
              if str(r["known"]).lower() != "true" and float(r["mid"]) < ADULT}
    return ([r for r in rows if int(r["pdga_number"]) not in minors],
            [r for r in evidence if int(r["pdga_number"]) not in minors])


def _bundle_date(bundle: dict) -> dt.date:
    return dt.datetime.fromisoformat(bundle["meta"]["generated"]).date()


def annotate(bundle: dict) -> str:
    """Add players[].age in place. Never raises: a side panel must not cost the
    forecast a publish. On any failure no player carries the field and the
    returned log line says why."""
    players = bundle.get("players") or []
    try:
        when = _bundle_date(bundle)
        estimates, overrides, known = load_estimates(), load_overrides(), ages.load(KNOWN)
        counts = Counter()
        for p in players:
            p.pop("age", None)
            age = player_age(int(p["pdga"]), when, estimates, overrides, known) if p.get("pdga") else None
            if age:
                p["age"] = age
                counts["published" if age["known"] else "estimated"] += 1
        return (f"ages: {counts['published']} published, {counts['estimated']} estimated, "
                f"{len(players) - sum(counts.values())} unknown")
    except Exception as e:  # noqa: BLE001 - see docstring
        for p in players:
            p.pop("age", None)
        return f"ages: skipped ({type(e).__name__}: {e})"


# ------------------------------------------------------------ CLI

def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="fetch every rostered player's record; write the files")
    b.add_argument("--bundle-dir", type=Path, default=config.REPO_ROOT / "docs" / "data",
                   help="where mpo.json and fpo.json are (the roster)")
    b.add_argument("--max", type=int, default=None, help="only the first N players (a trial)")
    b.add_argument("--pdga-api", action="store_true",
                   help="also ask the PDGA REST API (credentials in .env) for players StatMando lacks")
    a = sub.add_parser("add", help="look up the pool (dgpt/pool.py), leaving everyone else's alone")
    a.add_argument("--bundle-dir", type=Path, default=config.REPO_ROOT / "docs" / "data")
    a.add_argument("--least", type=float, default=0.0001,
                   help="only those with this chance of the Cup, or ten times it of a Tour Card")
    sub.add_parser("validate", help="leave-one-out on the published ages (offline)")
    args = ap.parse_args(argv)
    if args.cmd == "build":
        client = None
        if args.pdga_api:
            from .pdga_api import PDGAClient
            client = PDGAClient()
        try:
            print(build(args.bundle_dir, limit=args.max, client=client))
        except Refused as e:
            raise SystemExit(f"ages: stopped, nothing written - {e}")
    if args.cmd == "add":
        try:
            print(add(in_the_pool(args.bundle_dir, args.least)))
        except Refused as e:
            raise SystemExit(f"ages: stopped, nothing written - {e}")
        return
    results = validate()
    print("leave-one-out on the published ages (as if StatMando had not got the player, for")
    print("the last two lines):")
    print("\n".join(summarise(results)))


if __name__ == "__main__":
    main()
