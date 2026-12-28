"""The round archive as the lab reads it: one Event per (tournament, division).

Built from data/archive/<season>/ (dgpt/archive.py). Doubles are left out,
since a row there is a team. An event is graded on its *common rounds*: the
rounds nearly the whole field played, which drops a finals round only the top
half reached, and the rest of a round weather cut short for some cards. Each
Event keeps the players who scored in every common round.

Features are computed here, from events that ended before this one began, so
a candidate model cannot see the future by construction:

    form      a player's last 8 round ratings, averaged, minus their rating
              (0 with fewer than 4, flagged by `form_n`)
    age       ages.age_on at the start date (None for most players)
    rest      days since the player's previous archived event (None for a
              first event)
    travel    1 if that previous event was on another continent
    course    the common rounds' scratch scoring average (SSA), and the
              layouts' par and length per hole, which are known in advance
"""
from __future__ import annotations

import csv
import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

from .. import ages, archive

COMMON_SHARE = 0.9   # a round is common when at least this share of the field scored in it
# Where a player's rating comes from. "event": the rating the PDGA rated the
# event with (archive event_ratings.csv), the honest input. "capture": the
# rating live scoring showed when the sheets were read, which for a season
# backfilled later is a rating from after the event: look-ahead. Kept only to
# measure how much that look-ahead flattered a result.
RATINGS = "event"
FORM_ROUNDS, FORM_MIN = 8, 4
FEET_PER = {"Meters": 3.28084}   # archived lengths are in each layout's own `units`


@dataclass
class Event:
    tid: int
    division: str
    name: str
    cls: str
    start: dt.date
    end: dt.date
    continent: str              # "Europe", "America", ... from the time zone
    rounds: int                 # common rounds
    ssa: float | None           # mean SSA over the common rounds' layouts
    par_per_hole: float
    feet_per_hole: float | None
    pdga: np.ndarray            # (n,) the players graded here
    names: list[str]
    rating: np.ndarray          # the rating each held at the event (see RATINGS)
    score: np.ndarray           # strokes to par over the common rounds
    place: np.ndarray           # final place, finals included (large for a missed cut)
    # features, known before the event (filled by add_features)
    form: np.ndarray = field(default=None, repr=False)
    form_n: np.ndarray = field(default=None, repr=False)
    age: np.ndarray = field(default=None, repr=False)       # NaN where unknown
    rest: np.ndarray = field(default=None, repr=False)      # NaN for a first event
    travel: np.ndarray = field(default=None, repr=False)
    # every round rating each player posted here, finals included (for later form)
    round_ratings: dict[int, list[float]] = field(default_factory=dict, repr=False)
    # hole rows: one per hole each graded player played in the common rounds.
    # h_i indexes the player arrays above; the rest describe the hole.
    h_i: np.ndarray = field(default=None, repr=False)
    h_seq: np.ndarray = field(default=None, repr=False)      # round, in order
    h_layout: np.ndarray = field(default=None, repr=False)
    h_course: np.ndarray = field(default=None, repr=False)
    h_no: np.ndarray = field(default=None, repr=False)       # hole number on the layout
    h_score: np.ndarray = field(default=None, repr=False)
    h_par: np.ndarray = field(default=None, repr=False)
    h_len: np.ndarray = field(default=None, repr=False)      # feet; NaN where unknown
    ids: tuple = field(default=None, repr=False)             # holes.hole_ids, once asked for
    # hole-type skills (holes.add_skills): name -> (n,) arrays
    skill: dict = field(default_factory=dict, repr=False)
    exposure: dict = field(default_factory=dict, repr=False)
    evidence: dict = field(default_factory=dict, repr=False)
    # tour premium and rating lag (lag.add_record): name -> (n,) arrays
    record: dict = field(default_factory=dict, repr=False)
    # the score model's small signals (lab/signals.py): name -> (n,) arrays
    signals: dict = field(default_factory=dict, repr=False)

    @property
    def n(self) -> int:
        return len(self.pdga)


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _ssa_of(layout: dict, rnd: int) -> float | None:
    vals = dict(x.split("=") for x in (layout.get("ssa") or "").split(";") if "=" in x)
    return _num(vals.get(f"Rd{rnd}") if rnd < 11 else vals.get("Finals"))


def _to_feet(layout: dict) -> float:
    """What to multiply a layout's lengths by to get feet."""
    return FEET_PER.get(layout.get("units") or "", 1.0)


def seasons() -> list[int]:
    """Every season the archive holds, oldest first."""
    if not archive.ROOT.exists():
        return []
    return sorted(int(p.name) for p in archive.ROOT.iterdir()
                  if p.name.isdigit() and (p / "events.csv").exists())


# The live model (dgpt/record.py, dgpt/signals.py) reads this season on. Its
# weights were fitted on features built from 2025 and 2026; the older seasons
# move some players by 3 to 5 rating points through them and double the time a
# refresh spends here. Bring it back when the weights are refitted on them.
LIVE_SINCE = 2025


def live_seasons() -> list[int]:
    """The archived seasons the live model reads. The lab reads them all."""
    return [y for y in seasons() if y >= LIVE_SINCE]


def load(years: int | list[int] | None = None, features: bool = True,
         ratings: str | None = None) -> list[Event]:
    """Every singles event-division of the given seasons (default: every
    archived one), in start order, with features from everything before.

    features=False skips the features: just the events and their holes, which
    is all dgpt/record.py needs. `ratings` overrides RATINGS."""
    years = seasons() if years is None else [years] if isinstance(years, int) else list(years)
    out = [e for y in years for e in _load_season(y, ratings or RATINGS)]
    out.sort(key=lambda e: (e.start, e.tid, e.division))
    if not features:
        return out
    add_features(out)
    from . import holes, lag, signals
    holes.add_skills(out)
    lag.add_record(out)
    signals.add_known(out)
    return out


def _load_season(year: int, ratings: str = "event") -> list[Event]:
    """One season's events. With ratings="event", an event-division with no
    at-event ratings yet is left out, and so is a player the results page
    does not name."""
    folder = archive.season_dir(year)
    at_event = archive.ratings_at_events(year) if ratings == "event" else {}
    events = {(int(e["tournament_id"]), e["division"]): e
              for e in archive._read(folder / "events.csv") if e["sheets"]}
    layouts = {(int(x["tournament_id"]), int(x["layout_id"])): x
               for x in archive._read(folder / "layouts.csv")}
    cards: dict[tuple[int, str], list[dict]] = defaultdict(list)
    for r in archive._read(folder / "rounds.csv"):
        cards[(int(r["tournament_id"]), r["division"])].append(r)

    out = []
    for key, ev in events.items():
        if ev["cls"] == "doubles":
            continue
        rows = cards.get(key) or []
        scored = [r for r in rows if r["status"] == "scored"]
        by_seq: dict[int, list[dict]] = defaultdict(list)
        for r in scored:
            by_seq[int(r["seq"])].append(r)
        if not by_seq:
            continue
        top = max(len(v) for v in by_seq.values())
        common = sorted(s for s, v in by_seq.items() if len(v) >= COMMON_SHARE * top)
        per_player: dict[int, dict[int, dict]] = defaultdict(dict)
        for r in scored:
            per_player[int(r["pdga_number"])][int(r["seq"])] = r
        if ratings == "event":
            held = at_event.get(key)
            if not held:
                continue
            rating_of = {p: float(held[p]) for p in per_player if p in held}
        else:
            rating_of = {p: _num(by[common[0]]["rating"]) for p, by in per_player.items()
                         if common[0] in by and _num(by[common[0]]["rating"])}
        keep = [p for p, by in per_player.items()
                if all(s in by for s in common) and rating_of.get(p)]
        if len(keep) < 8:
            continue
        keep.sort()
        last_place = {}
        for p, by in per_player.items():
            last = by[max(by)]
            last_place[p] = _num(last["place"]) or 9999
        ssa, pars, feet = [], [], []
        for p in keep:
            for s in common:
                r = per_player[p][s]
                lay = layouts.get((key[0], int(r["layout_id"]))) or {}
                v = _ssa_of(lay, int(r["round"]))
                if v is not None:
                    ssa.append(v)
                holes = _num(lay.get("holes")) or 18
                pars.append((_num(lay.get("par")) or 54) / holes)
                if _num(lay.get("length")):
                    feet.append(_num(lay["length"]) * _to_feet(lay) / holes)
        e = Event(
            tid=key[0], division=key[1], name=ev["name"], cls=ev["cls"],
            start=dt.date.fromisoformat(ev["start_date"]), end=dt.date.fromisoformat(ev["end_date"]),
            continent=archive.continent(ev),
            rounds=len(common), ssa=float(np.mean(ssa)) if ssa else None,
            par_per_hole=float(np.mean(pars)), feet_per_hole=float(np.mean(feet)) if feet else None,
            pdga=np.array(keep), names=[per_player[p][common[0]]["name"] for p in keep],
            rating=np.array([rating_of[p] for p in keep]),
            score=np.array([sum(_num(per_player[p][s]["to_par"]) for s in common) for p in keep]),
            place=np.array([last_place[p] for p in keep]),
        )
        e.round_ratings = {p: [_num(r["round_rating"]) for _, r in sorted(by.items())
                               if _num(r["round_rating"])]
                           for p, by in per_player.items()}
        _add_holes(e, keep, common, per_player, layouts)
        out.append(e)
    return out


def _add_holes(e: Event, keep, common, per_player, layouts) -> None:
    """The event's hole rows, from each graded card and its layout."""
    rows = []
    for i, p in enumerate(keep):
        for s in common:
            r = per_player[p][s]
            lay = layouts.get((e.tid, int(r["layout_id"]))) or {}
            pars = (lay.get("hole_pars") or "").split(",")
            feet = (lay.get("hole_lengths") or "").split(",")
            course = int(_num(lay.get("course_id")) or 0)
            for h, strokes in enumerate((r["hole_scores"] or "").split(","), 1):
                par = _num(pars[h - 1]) if h <= len(pars) else None
                if not strokes.isdigit() or not par:
                    continue
                length = _num(feet[h - 1]) if h <= len(feet) else None
                rows.append((i, s, int(r["layout_id"]), course, h, int(strokes), par,
                             length * _to_feet(lay) if length else np.nan))
    cols = list(zip(*rows)) if rows else [()] * 8
    e.h_i, e.h_seq, e.h_layout, e.h_course, e.h_no, e.h_score = (
        np.array(c, dtype=int) for c in cols[:6])
    e.h_par, e.h_len = (np.array(c, dtype=float) for c in cols[6:])


def add_features(events: list[Event]) -> None:
    """Fill each event's pre-event features from the events that ended before it."""
    age_table = ages.load()
    for e in events:
        before = [b for b in events if b.end < e.start and b.division == e.division]
        recent: dict[int, list[float]] = defaultdict(list)
        last: dict[int, Event] = {}
        for b in before:                      # in start order, so later overwrites earlier
            for p, rr in b.round_ratings.items():
                recent[p].extend(rr)
            for p in b.pdga:
                last[int(p)] = b
        form, form_n, age, rest, travel = [], [], [], [], []
        for p, rating in zip(e.pdga, e.rating):
            p = int(p)
            rr = recent.get(p, [])[-FORM_ROUNDS:]
            form_n.append(len(rr))
            form.append(float(np.mean(rr)) - rating if len(rr) >= FORM_MIN else 0.0)
            a = ages.age_on(p, e.start, age_table)
            age.append(np.nan if a is None else a)
            prev = last.get(p)
            rest.append(np.nan if prev is None else float((e.start - prev.end).days))
            travel.append(1.0 if prev is not None and prev.continent and e.continent
                          and prev.continent != e.continent else 0.0)
        e.form, e.form_n = np.array(form), np.array(form_n)
        e.age, e.rest, e.travel = np.array(age), np.array(rest), np.array(travel)
