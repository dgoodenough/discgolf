"""Project who plays each remaining event.

Priority order:
1. Manual overrides (data/overrides/fields.csv: tournament_id,pdga_number,plays)
2. The real registered field from PDGA Live, once the event is loaded there
   (usually a few days out): round 1 exists with the full player list.
3. Participation rates from this season's actual starts, shrunk toward a
   cohort prior. Cohorts are (2026 tour-card qualified x European), per
   event group (US stops / European swing / JomezPro Series) — card holders
   play nearly everything stateside; only some Europeans cross the pond.

The qualification-gated events (the two playoffs, the Worlds play-in) take
none of that: they are invited in waves off the standings, so simulate.py
builds their fields from the published signup list (`signed_up`) unioned with
the standings gate for players whose window has not opened yet.
"""
from __future__ import annotations

import csv
import datetime as dt
import unicodedata
from collections import defaultdict
from typing import NamedTuple

import numpy as np

from . import config, live_api

OVERRIDES_CSV = config.DATA_DIR / "overrides" / "fields.csv"

# The European swing. Grouping completed EU events separately keeps a
# European player's EU starts from inflating their projected participation at
# US fall events. A calendar-built schedule (2027 on) carries each row's group
# in its own `group` column, from the calendar's tour; the 2026 schedule has
# no such column and names its four European stops in the season spec
# (European Open, Swedish, Ale, Heinola).
def eu_tids(season: int | None = None) -> set[int]:
    from . import season as _season
    spec = _season.load(season or config.SEASON)
    return set(spec.schedule.get("eu_tids") or ())

EU_COUNTRIES = {
    "FI", "SE", "EE", "NO", "DK", "LV", "LT", "CZ", "IS", "GB", "DE", "NL",
    "BE", "FR", "AT", "CH", "PL", "ES", "PT", "IT", "IE", "SK", "HU", "SI", "RS",
    "HR", "LU", "UA", "AX",
}

NEARBY = {"MPO": 8.0, "FPO": 20.0}     # rating points: how local the cohort prior is, where ratings are given
SHRINKAGE = 3.0  # pseudo-events pulling a player's observed rate toward the cohort prior


def _norm_name(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    return " ".join(s.lower().split())


def _event_group(row: dict) -> str:
    if row["cls"] == "jomez":
        return "jomez"
    if row.get("group"):
        return row["group"]
    return "eu" if row["tournament_id"] in eu_tids(row.get("season")) else "us"


def load_tour_card_names(division: str) -> set[str]:
    """Normalized names of 2026 tour-card *qualified* players (StatMando).

    Qualification, not purchase — the purchase list isn't public — but it is
    the population eligible for guaranteed entry to every Elite event.
    """
    from . import season
    cards = season.current().raw.get("tour_cards") or {}
    path = config.DATA_DIR / cards.get(division, f"tourcard_{config.SEASON}_{division.lower()}.csv")
    if not path.exists():
        return set()
    with open(path, newline="", encoding="utf-8") as f:
        return {_norm_name(r["name"]) for r in csv.DictReader(f)}


def load_countries() -> dict[int, str]:
    path = config.DATA_DIR / "player_countries.csv"
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        # a blank country is a lookup that came back empty (dgpt/countries.py)
        return {int(r["pdga_number"]): r["country"] for r in csv.DictReader(f) if r.get("country")}


def _near(player_events, cohort, ratings: dict[int, float], width: float):
    """A function giving {pdga: attendance of cohort members rated near them}
    from {pdga: starts share} and {pdga: share of events available for}."""
    groups: dict[tuple, list[int]] = defaultdict(list)
    for p in player_events:
        if ratings.get(p):
            groups[cohort(p)].append(p)
    kernels = {}
    for c, who in groups.items():
        r = np.array([float(ratings[p]) for p in who])
        kernels[c] = who, np.exp(-0.5 * ((r[:, None] - r[None, :]) / width) ** 2)

    def average(starts: dict[int, float], available: dict[int, float]) -> dict[int, float]:
        out = {}
        for who, k in kernels.values():
            top, base = (k @ np.array([x[p] for p in who]) for x in (starts, available))
            out.update(zip(who, (top / np.maximum(base, 1e-9)).tolist()))
        return out
    return average


def participation_rates(sched: list[dict], player_events: dict[int, set[int]], division: str,
                        player_names: dict[int, str] | None = None,
                        weight: dict[int, dict[int, float]] | None = None,
                        ratings: dict[int, float] | None = None,
                        cards: set[str] | None = None) -> dict[int, dict[str, float]]:
    """Per-player P(plays) by event group: observed rate shrunk to cohort prior.

    `weight` ({pdga: {tid: 0..1}}) is how much each event counts for a player:
    dgpt/availability.py gives the chance they were available for it, so months
    lost to an injury do not read as choosing to stay home.

    `ratings` makes the cohort prior local: the players of the cohort count by
    how close their rating is (NEARBY). Without it a 1040 player is pulled
    toward the average of everyone who entered one event near home. `cards`
    stands in for the live season's tour-card names: the lab passes none for a
    season they were not the cards of."""
    completed_by_group: dict[str, set[int]] = defaultdict(set)
    for row in sched:
        if row["completed"] and row[division.lower()] and row["cls"] != "championship":
            completed_by_group[_event_group(row)].add(row["tournament_id"])

    card_names = load_tour_card_names(division) if cards is None else cards
    countries = load_countries()
    player_names = player_names or {}

    def cohort(pdga: int) -> tuple[bool, bool]:
        has_card = _norm_name(player_names.get(pdga, "")) in card_names
        is_euro = countries.get(pdga, "US") in EU_COUNTRIES
        return has_card, is_euro

    def counted(pdga: int, group_tids: set[int]) -> float:
        if weight is None:
            return len(group_tids)
        w = weight.get(pdga, {})
        return sum(w.get(t, 1.0) for t in group_tids)

    # cohort priors: average starts per event across the cohort, per group
    starts_sum: dict[tuple, float] = defaultdict(float)
    available: dict[tuple, float] = defaultdict(float)
    members: dict[tuple, int] = defaultdict(int)
    for pdga, tids in player_events.items():
        c = cohort(pdga)
        for group, group_tids in completed_by_group.items():
            starts_sum[(c, group)] += len(tids & group_tids) / max(len(group_tids), 1)
            available[(c, group)] += counted(pdga, group_tids) / max(len(group_tids), 1)
        members[c] += 1
    prior = {
        (c, g): starts_sum[(c, g)] / (members[c] if weight is None else max(available[(c, g)], 1e-9))
        for c in {cohort(p) for p in player_events}
        for g in completed_by_group
    }

    near = _near(player_events, cohort, ratings, NEARBY[division]) if ratings else None
    if near:
        share = {g: {p: (len(t & tids) / max(len(tids), 1), counted(p, tids) / max(len(tids), 1))
                     for p, t in player_events.items()} for g, tids in completed_by_group.items()}
        local = {g: near({p: v[0] for p, v in s.items()}, {p: v[1] for p, v in s.items()}) for g, s in share.items()}

    rates: dict[int, dict[str, float]] = {}
    for pdga, tids in player_events.items():
        c = cohort(pdga)
        rates[pdga] = {}
        for group, group_tids in completed_by_group.items():
            n = counted(pdga, group_tids)
            observed = len(tids & group_tids)
            p0 = local[group].get(pdga, prior.get((c, group), 0.0)) if near else prior.get((c, group), 0.0)
            rates[pdga][group] = (observed + SHRINKAGE * p0) / (n + SHRINKAGE)
        for group in ("us", "eu", "jomez"):
            rates[pdga].setdefault(group, rates[pdga].get("us", 0.0))
    return rates


def registered_field(tournament_id: int, division: str) -> set[int] | None:
    """Who is registered for an event, or None if no list exists yet.

    Delegates to live_api.registered_roster so attendance and the roster rows
    the app renders read the same list from the same two sources — they used
    to duplicate the PDGA Live call, and only one of them gained the event-page
    fallback.
    """
    return set(live_api.registered_roster(tournament_id, division)) or None


def _playoff_role(tid: int, sched: list[dict] | None = None) -> tuple[str | None, list[dict]]:
    """(role, schedule) for a tid: which playoff it is, by the schedule's
    classes and dates (season.roles), never by a hardcoded id. Raises if the
    schedule cannot be read or does not fit the spec."""
    from . import schedule, season
    sched = sched if sched is not None else schedule.load()
    return season.roles(sched).role_of(tid), sched


def _completed_tids(sched: list[dict] | None = None) -> set[int]:
    """Tournament ids the schedule marks banked ({} if unreadable).

    Unreadable reads as "nothing completed", which holds a result-gated phase
    shut: the conservative direction, since an open phase is what lets a
    staged roster read as final.
    """
    try:
        if sched is None:
            from . import schedule  # local: schedule imports the PDGA client
            sched = schedule.load()
        return {r["tournament_id"] for r in sched if r["completed"]}
    except Exception:  # noqa: BLE001
        return set()


def _phase_open(ph: dict, now: dt.datetime, completed: set[int],
                role_tids: dict[str, int] | None = None) -> bool:
    """A dated phase opens on its date; a result-gated one ("after_role", or
    the older "after_event" id) opens only once that event is banked,
    whatever the calendar says."""
    if "after_role" in ph:
        tid = (role_tids or {}).get(ph["after_role"])
        return tid is not None and tid in completed
    if "after_event" in ph:
        return ph["after_event"] in completed
    return dt.datetime.fromisoformat(ph["opens"].replace("Z", "+00:00")) <= now


def _previous_event_done(tid: int, sched: list[dict], division: str | None,
                         completed: set[int]) -> bool:
    """The 2027 rule (owner, notes/SEASON_ROLLOVER.md §5b): a playoff field is
    decided by the standings after the most recent points event before it, so
    no list is final until that event is banked. Per division where one is
    given (the USDGC precedes Ivy Hill for MPO only)."""
    row = next((r for r in sched if r["tournament_id"] == tid), None)
    if row is None:
        return False
    before = [r for r in sched
              if r["end_date"] <= row["start_date"] and r["tournament_id"] != tid
              and r["cls"] != "championship"
              and (division is None or r.get(division.lower()))
              and not (division == "FPO" and not r.get("fpo_points", True))]
    if not before:
        return True
    last = max(before, key=lambda r: (r["end_date"], r["start_date"]))
    return last["tournament_id"] in completed


def _waves_all_open(tid: int, now: dt.datetime | None = None,
                    completed: set[int] | None = None, division: str | None = None,
                    sched: list[dict] | None = None) -> bool:
    """Has every registration window for this event opened yet?

    A staged PDGA Live roster is normally the final field — but the DGPT
    stages an event well before it is played (Idlewild, Sep 4, was live on
    PDGA Live by Aug 18), and GMC's last wave does not open until Sep 1. Stage
    GMC on Aug 31 and its roster is a real, authoritative-looking list that is
    still missing everyone wave 2 will admit: exactly the rank 61-100 bubble.
    Treating that as final would zero out their playoff points three weeks
    early, which is worse than the over-admission the union risks.

    So a roster only becomes final once nobody else can still enter. Events
    with no wave schedule (the Worlds play-in) have nothing to wait for.

    The two playoffs come out differently, and deliberately. GMC's last wave
    opens Sep 1 and nothing decides its field afterwards, so once that wave is
    open the list is the field: entries close, and drops are backfilled off a
    waitlist that is already standing by, which changes who plays but not how
    many. Players inside the fill line who never entered stay out, and that is
    the right answer rather than a gap to patch.

    The MVP Open cannot close the same way, because its last spots are won at
    GMC rather than invited (config.REG_PHASES carries that as a phase of its
    own). Holding it open is not the general case leaking back in — it is the
    one event whose field genuinely is not knowable yet. That phase is gated on
    GMC's schedule row being `completed`, not on a date (`completed` overrides
    the schedule read, for tests).
    """
    from . import season
    try:
        role, sched = _playoff_role(tid, sched)
    except Exception:  # noqa: BLE001 - unreadable schedule: hold every gate shut
        return False
    if role is None:
        return True
    now = now or dt.datetime.now(dt.timezone.utc)
    spec = season.current().playoff(role)
    phases = config.REG_PHASES_BY_ROLE.get(role) or []
    roles = season.roles(sched)
    role_tids = {p["role"]: r["tournament_id"] for p, r in zip(season.current().playoffs, roles.playoffs)}
    gated = spec.get("final_after") == "previous_event"
    if completed is None and (gated or any("after_role" in ph or "after_event" in ph for ph in phases)):
        completed = _completed_tids(sched)
    completed = completed or set()
    if gated and not _previous_event_done(tid, sched, division, completed):
        return False
    return all(_phase_open(ph, now, completed, role_tids) for ph in phases)


class Signups(NamedTuple):
    """Who has entered a qualification-gated event, and how done that list is.

    `final` is the difference between "these players are in, and others may
    still join" and "this is the field". Callers union a non-final list with
    whatever other route into the field they model; a final one replaces it.
    """
    players: set[int]
    final: bool


def signed_up(tournament_id: int, division: str, players: list[int],
              sched: list[dict] | None = None) -> Signups | None:
    """Which of `players` have actually signed up for a qualification-gated event.

    The playoffs and the Worlds play-in do not take open registration: the
    DGPT and the PDGA invite in waves, and the list is public on the event
    page long before PDGA Live knows the event exists. Once a list exists we
    take it literally — a player on it plays, whatever the standings say, and
    a tour-card holder who entered GMC in March needs no separate model.

    Returns None when no list has been published, which is the signal to keep
    the pre-signup assumption (a pure standings gate) rather than to read an
    empty list as "nobody is playing". Manual overrides in
    data/overrides/fields.csv win over the published list, in both directions
    — and an override makes the list non-final, since the reason to write one
    is that the published list is wrong or incomplete.
    """
    listed = live_api.registration_list(tournament_id, division)
    ov = {pdga: plays for (tid, pdga), plays in load_overrides().items()
          if tid == tournament_id}
    if listed is None and not ov:
        return None
    entries, staged = listed if listed is not None else ({}, False)
    seen = set(entries)
    final = staged and not ov and _waves_all_open(tournament_id, division=division, sched=sched)
    return Signups({p for p in players if ov.get(p, p in seen)}, final)


def load_overrides() -> dict[tuple[int, int], bool]:
    out: dict[tuple[int, int], bool] = {}
    if OVERRIDES_CSV.exists():
        with open(OVERRIDES_CSV, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                out[(int(r["tournament_id"]), int(r["pdga_number"]))] = r["plays"].strip() in ("1", "true", "True")
    return out


def play_probabilities(row: dict, division: str, players: list[int],
                       rates: dict[int, dict[str, float]],
                       overrides: dict[tuple[int, int], bool]) -> dict[int, float]:
    """P(plays) for each player at one remaining event."""
    # Trust the PDGA Live registration list whenever it exists. Large fields
    # (e.g. Ledgestone ~150, Pro Worlds ~200) are real: those events split
    # MPO/FPO across separate courses, so the field runs bigger than a normal
    # Elite stop. Only the playoffs + Powerball Cup lack one here (they are
    # qualification-based), where we fall back to participation rates — and
    # for the playoffs that answer is discarded anyway: simulate.py rebuilds
    # their fields from signups + the standings gate, which it can only do
    # once the standings for that sim exist.
    known = registered_field(row["tournament_id"], division)
    group = _event_group(row)
    probs: dict[int, float] = {}
    for pdga in players:
        if (row["tournament_id"], pdga) in overrides:
            probs[pdga] = 1.0 if overrides[(row["tournament_id"], pdga)] else 0.0
        elif known is not None:
            probs[pdga] = 1.0 if pdga in known else 0.0
        else:
            probs[pdga] = rates.get(pdga, {}).get(group, 0.0)
    return probs
