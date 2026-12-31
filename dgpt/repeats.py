"""Likely repeats: events held two years running that aren't on the calendar yet.

Next season's calendar fills in slowly. In late December the PDGA had about
800 sanctioned 2027 events open to amateurs, against about 7,000 in 2026:
most B and C-tiers are sanctioned through the winter and spring. Most of what
is missing is predictable, because most events recur, at the same course on
much the same weekend. This module finds those events so both planners can
offer them as an alternate mode ("+ Likely repeats"), marked as such.

The rule, for a target year Y:

  * an event held in Y-2 AND in Y-1 (the same event in both: see `link`),
  * with no counterpart among Y's events yet (any status, so a cancelled
    or pending 2027 listing counts as "already decided"),
  * is predicted for Y on the weekend nearest its Y-1 date a year on, at the
    Y-1 venue, with the Y-1 name, tier and class,
  * unless it is too late for it to still be coming (below).

An absence from the calendar stops meaning "not yet" at two points:

  the top tiers lock  The PDGA publishes its Majors, Elite Series and A-tiers
            for the year in one go: "the complete 2027 PDGA Major, Elite, &
            US/Canada A-Tier Schedule" came out on 6 December 2026
            (pdga.com/news/2027schedule). From LOCK_MONTH_DAY of Y-1 none of
            those tiers is predicted for Y. That includes the split tiers
            ("B/A") and the X versions ("XA"). A-tiers outside the US and
            Canada are not in that list, but follow the same rule.
  LEAD_DAYS  An event still not listed this close to its projected start is
            taken as not happening: 28 days for a B-tier, 14 for a C-tier. A
            split tier goes by its later-listed part, so "C/B" gets 14.

LEAD_DAYS is measured on the 2026 editions of the events that had run two
years and were not yet listed for 2027 on 2026-12-31. PDGA ids are handed out
in order, so an event was listed no later than the earliest start of any event
with a higher id. The share listed later than this many days before the start
(at most: the bound can only make a listing look later than it was):

              7 days   14     21     28     42     56
  B    (537)    1%     2%     4%     6%    15%    27%
  C  (3,399)   13%    20%    27%    33%    46%    58%

At four weeks nearly every B-tier that is coming is listed, but a third of the
C-tiers are not; at two weeks a fifth are not. Among events due in the first
two weeks of January 2027, an unlisted C-tier had roughly a 40% chance of still
coming (19 events, so a rough figure). One that is listed later still comes
back, as a sanctioned event, the day it is.

"The same event" is decided per pair of consecutive years by `link`, a
one-to-one matching on three things:

  name      tokens with the yearly churn removed: years, edition numbers and
            ordinals ("22nd", "XV", "#144", "7.0"), sponsor clauses
            ("presented by ...", "X presents ..."). Tokens are weighted by
            rarity (IDF over the years being matched), so "open" and "flex"
            count for little and "chainwreck" for a lot.
  place     straight-line distance between the two events' coordinates.
  weekend   the shift, in weeks, from the earlier event's weekend a year on.

and accepts a pair in one of four bands, strongest first:

  strong    weighted Dice >= 0.6, within 40 km, shifted <= 5 weeks
  contained Dice >= 0.45 and one name >= 60% inside the other, within 25 km,
            shifted <= 4 weeks ("Mayhem Open" in "22nd Annual Mayhem Open A
            Tier Wisconsin Tour Stop")
  near      Dice >= 0.45, within 5 km, shifted <= 1 week (a renamed event
            at the same park on the same weekend)
  moved     Dice >= 0.8 within 5 km, shifted up to 26 weeks: the same name at
            the same park, on a new date (The Challenge @ Reidy Creek went
            from 19 June 2026 to 7 May 2027). Taken last, so a park's several
            same-named events pair with their nearest weekends first.

Measured on the 2026 -> 2027 events the Am planner had published on
2026-12-27: 574 of 834 sanctioned 2027 events link to a 2026 event, 527 of
them strong; the weekend shift is 0 for half of them and within +-2 for 87%.
The weakest accepted pairs are still mostly the same event; the false ones
are the "near" band at parks that run several small events.

The PDGA has no series id, so this is a heuristic, and the page says so.
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import math
import re
import unicodedata
from dataclasses import dataclass, field

from . import config

# Finished seasons are pulled once and kept here (data/cache is restored by
# the daily workflow); the season being played and the next one are pulled
# fresh every day into the Am planner's own cache.
CURRENT_CACHE = config.CACHE_DIR / "amplan_events.json"

# When a repeat that isn't listed stops being likely (see the docstring).
LEAD_DAYS = {"B": 28, "C": 14}       # any other tier goes by B's
LOCK_MONTH_DAY = (12, 6)             # of the year before
LOCKED_TIERS = {"A", "M", "ES", "NT"}


def history_path(year: int):
    return config.CACHE_DIR / f"events_{year}.json"


# What a history record keeps of the API's event record.
SLIM = ("tournament_id", "tournament_name", "tier", "class", "status", "country",
        "city", "state_prov", "latitude", "longitude", "start_date", "end_date")

RADIUS_KM = 40
MAX_SHIFT_WEEKS = 26
BANDS = (  # (name, min dice, min containment, max km, max |shift|)
    ("strong", 0.60, 0.0, 40, 5),
    ("contained", 0.45, 0.60, 25, 4),
    ("near", 0.45, 0.0, 5, 1),
    ("moved", 0.80, 0.0, 5, 26),
)

_SPONSOR = re.compile(r"\b(presented|powered|sponsored|hosted|brought to you|driven|fu?ell?ed|"
                      r"generated|supported|presentado|presentada)\s+(by|por)\b.*$")
_PRESENTS = re.compile(r"^.*?\bpresents?\b:?\s+")
_ROMAN = re.compile(r"^(?=[mdclxvi]{2,}$)m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$")
_STOP = {
    "the", "of", "at", "a", "an", "and", "annual", "edition", "by", "in", "on", "for", "with",
    "disc", "golf", "dg", "tournament", "event", "x", "vs", "pdga", "tier",
    # division codes, which come and go from event names year to year
    "mpo", "fpo", "mp40", "fp40", "ma1", "ma2", "ma3", "ma4", "ma40", "ma50", "fa1", "fa2", "fa3",
    "fa4", "fa40", "fa50", "mp50", "mp60", "all", "divisions",
}


def tokens(name: str) -> frozenset[str]:
    """A name's identity: what stays the same from one year's edition to the next."""
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    s = _SPONSOR.sub("", s)
    s = _PRESENTS.sub("", s)
    out = set()
    for t in re.findall(r"[a-z0-9]+", s):
        if (t in _STOP or t.isdigit() or re.fullmatch(r"\d+(st|nd|rd|th|er)", t)
                or _ROMAN.match(t)):
            continue
        out.add(t)
    return frozenset(out)


def nearest_sunday(d: dt.date) -> dt.date:
    """The Sunday nearest a date: both planners' weekend rule."""
    ahead = (6 - d.weekday()) % 7
    return d + dt.timedelta(days=ahead if ahead <= 3 else ahead - 7)


def _anniversary(d: dt.date, years: int = 1) -> dt.date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 February
        return d.replace(year=d.year + years, day=28)


def week_shift(earlier: dt.date, later: dt.date) -> int:
    """Weeks between `later`'s weekend and `earlier`'s weekend a year on."""
    return round((nearest_sunday(later) - _anniversary(nearest_sunday(earlier))).days / 7)


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v != 0.0 else None


@dataclass(eq=False)
class Ev:
    """One event, as much of it as matching needs. `raw` is the source record."""
    id: int
    name: str
    tier: str
    cls: str
    status: str
    country: str
    city: str
    region: str
    lat: float
    lon: float
    start: dt.date
    end: dt.date
    raw: dict = field(default_factory=dict, repr=False)
    tok: frozenset = field(default=frozenset(), repr=False)

    @property
    def held(self) -> bool:
        return self.status.lower() == "sanctioned"


def from_api(e: dict) -> Ev | None:
    """An API event record, or None if it has no place or no dates."""
    lat, lon = _num(e.get("latitude")), _num(e.get("longitude"))
    if lat is None or lon is None:
        return None
    try:
        start = dt.date.fromisoformat(str(e["start_date"])[:10])
        end = dt.date.fromisoformat(str(e.get("end_date") or e["start_date"])[:10])
        tid = int(e.get("tournament_id") or 0)
    except (KeyError, ValueError, TypeError):
        return None
    name = str(e.get("tournament_name") or "").strip()
    return Ev(id=tid, name=name, tier=str(e.get("tier") or ""), cls=str(e.get("class") or ""),
              status=str(e.get("status") or ""), country=str(e.get("country") or ""),
              city=str(e.get("city") or "").strip(), region=str(e.get("state_prov") or "").strip(),
              lat=lat, lon=lon, start=start, end=end, raw=e, tok=tokens(name))


def by_year(records: list[dict]) -> dict[int, list[Ev]]:
    """API records as events, grouped by the year they start in, de-duplicated."""
    seen, out = set(), collections.defaultdict(list)
    for r in records:
        e = from_api(r)
        if e is None or (e.id and e.id in seen):
            continue
        seen.add(e.id)
        out[e.start.year].append(e)
    return dict(out)


def km(a: Ev, b: Ev) -> float:
    r = math.pi / 180
    h = (math.sin((b.lat - a.lat) * r / 2) ** 2
         + math.cos(a.lat * r) * math.cos(b.lat * r) * math.sin((b.lon - a.lon) * r / 2) ** 2)
    return 12742 * math.asin(math.sqrt(h))


class Names:
    """Token weights over a corpus: a shared word is evidence only if it's rare."""

    def __init__(self, events):
        df = collections.Counter()
        n = 0
        for e in events:
            df.update(e.tok)
            n += 1
        self._w = {t: math.log((n + 1) / (c + 1)) + 1 for t, c in df.items()}
        self._default = math.log(n + 1) + 1

    def w(self, toks) -> float:
        return sum(self._w.get(t, self._default) for t in toks)

    def score(self, a: frozenset, b: frozenset) -> tuple[float, float]:
        """(weighted Dice, weighted containment of the smaller name)."""
        if not a or not b:
            return 0.0, 0.0
        common, wa, wb = self.w(a & b), self.w(a), self.w(b)
        return 2 * common / (wa + wb), common / min(wa, wb)


def link(prev: list[Ev], cur: list[Ev], names: Names) -> list[tuple[Ev, Ev, str]]:
    """One-to-one pairs (prev event, its next-year edition, band), best first.

    Candidates are pairs within RADIUS_KM and MAX_SHIFT_WEEKS; each is put in
    the strongest band it qualifies for, and pairs are taken greedily by band,
    then name score, then the smaller weekend shift, then distance — so of a
    park's two same-named events (a Saturday and a Sunday edition, a weekly
    flex series) each pairs with its own counterpart.
    """
    grid = collections.defaultdict(list)
    for p in prev:
        grid[(math.floor(p.lat), math.floor(p.lon))].append(p)
    cands = []
    for c in cur:
        cy, cx = math.floor(c.lat), math.floor(c.lon)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for p in grid.get((cy + dy, cx + dx), ()):
                    shift = week_shift(p.end, c.end)
                    if abs(shift) > MAX_SHIFT_WEEKS:
                        continue
                    d = km(p, c)
                    if d > RADIUS_KM:
                        continue
                    dice, contain = names.score(p.tok, c.tok)
                    for rank, (band, min_dice, min_contain, max_km, max_shift) in enumerate(BANDS):
                        if dice >= min_dice and contain >= min_contain and d <= max_km \
                                and abs(shift) <= max_shift:
                            cands.append((rank, -dice, abs(shift), d, p, c, band))
                            break
    cands.sort(key=lambda t: t[:4])
    used_p, used_c, out = set(), set(), []
    for *_, p, c, band in cands:
        if id(p) in used_p or id(c) in used_c:
            continue
        used_p.add(id(p))
        used_c.add(id(c))
        out.append((p, c, band))
    return out


@dataclass
class Likely:
    """A predicted event: `last` is the Y-1 edition it is projected from."""
    last: Ev
    first: Ev
    start: dt.date
    end: dt.date
    held: list[int]

    @property
    def name(self) -> str:
        """The last edition's name with its year moved on ("2026 Beaver State
        Fling" -> "2027 Beaver State Fling"). Edition numbers are left alone."""
        y = self.last.start.year
        return re.sub(rf"(?<![0-9]){y}(?![0-9])", str(self.start.year), self.last.name)


def project(e: Ev, year: int) -> tuple[dt.date, dt.date]:
    """`e`'s dates moved to `year`: same weekday pattern, on the weekend nearest
    a year on (so a Sat-Sun event stays a Sat-Sun event).

    Not "the same nth weekend of the month": of the 2026 -> 2027 pairs where
    the two rules disagree (180 of 564), the anniversary was right 83 times
    and the nth weekend 34 (and the last weekend of the month 15)."""
    sun = nearest_sunday(e.end)
    off = nearest_sunday(_anniversary(sun, year - e.start.year)) - sun
    return e.start + off, e.end + off


def _parts(tier: str) -> list[str]:
    """The tiers a tier code names: "C/B" is C and B, "XA" counts as A."""
    return [t.strip().upper().removeprefix("X") for t in tier.split("/")]


def lead_days(tier: str) -> int:
    """How close to its start an unlisted event of this tier is still likely."""
    return min(LEAD_DAYS.get(t, LEAD_DAYS["B"]) for t in _parts(tier))


def locked(tier: str, target: int, today: dt.date) -> bool:
    """Whether `target`'s schedule for this tier is already final. A split tier
    ("B/A") is locked if any part is."""
    return (today >= dt.date(target - 1, *LOCK_MONTH_DAY)
            and any(t in LOCKED_TIERS for t in _parts(tier)))


def predict(years: dict[int, list[Ev]], target: int, *, today: dt.date | None = None,
            eligible=None, decided: list[Ev] = ()) -> list[Likely]:
    """The events likely to repeat in `target` and not on its calendar yet.

    `years` must hold target-2 and target-1 (else nothing is predicted) and
    whatever of `target` exists; `decided` adds events that count as the
    target year's calendar without being API records (the Tour planner's
    PDGA table). `eligible(ev)` filters on the Y-1 edition — the planner's own
    rules, applied after matching so the matching sees every event. Tiers
    whose schedule is final (`locked`) are dropped, and so is an event that
    would start within its tier's LEAD_DAYS: it would probably be listed by now.
    """
    today = today or dt.date.today()
    two, one = years.get(target - 2) or [], years.get(target - 1) or []
    if not two or not one:
        return []
    two = [e for e in two if e.held]
    one = [e for e in one if e.held]
    cur = list(years.get(target) or []) + list(decided)
    names = Names([*two, *one, *cur])
    first = {id(p1): p2 for p2, p1, _ in link(two, one, names)}
    taken = {id(p1) for p1, _, _ in link(one, cur, names)}
    out = []
    for e in one:
        if id(e) not in first or id(e) in taken:
            continue
        if locked(e.tier, target, today) or (eligible is not None and not eligible(e)):
            continue
        start, end = project(e, target)
        if start < today + dt.timedelta(days=lead_days(e.tier)):
            continue
        out.append(Likely(last=e, first=first[id(e)], start=start, end=end,
                          held=[target - 2, target - 1]))
    out.sort(key=lambda x: (x.start, x.last.name))
    return out


def targets(years: list[int], today: dt.date | None = None) -> list[int]:
    """The planned years worth predicting: not a season with under two months left."""
    today = today or dt.date.today()
    return [y for y in years if dt.date(y, 12, 31) - today > dt.timedelta(days=60)]


def history_years(years: list[int], today: dt.date | None = None) -> list[int]:
    """The finished years predictions for `years` need that aren't pulled daily."""
    need = {t - k for t in targets(years, today) for k in (1, 2)}
    return sorted(need - set(years))


def load_cached(years: list[int]) -> dict[int, list[Ev]]:
    """Whatever of `years` data/cache holds: finished years from their history
    files, current ones from the Am planner's last pull. Missing is empty."""
    records: list[dict] = []
    for y in years:
        p = history_path(y)
        if p.exists():
            records += json.loads(p.read_text())
    if CURRENT_CACHE.exists():
        records += json.loads(CURRENT_CACHE.read_text())
    got = by_year(records)
    return {y: got[y] for y in years if y in got}


def ensure_history(years: list[int], pull) -> list[str]:
    """Pull and cache each finished year not cached yet; return the years that failed."""
    failed = []
    for y in years:
        p = history_path(y)
        if p.exists():
            continue
        try:
            recs = [{k: r.get(k) for k in SLIM} for r in pull([y])]
            if not recs:
                raise ValueError("no events")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(recs, separators=(",", ":")))
        except Exception as e:  # noqa: BLE001 - a missing year just means no predictions
            failed.append(f"{y} ({type(e).__name__}: {e})")
    return failed
