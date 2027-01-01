"""Monte Carlo season simulation.

Carries over the original model's core: a player's expected round score
relative to the field average and its noise come from the score model
(dgpt/scoremodel.py). Each sim draws fields for the
remaining events from participation probabilities, ranks the finishers, and
awards 2026 points; banked points from completed events are fixed.

Shape of a run (`run` is the orchestration; everything else is a phase):

    _build_roster        who is in the table, and their ratings
    _split_banked        completed-event points, routed to counting pools
    _remaining_events    what is left to simulate
    _attendance_probs    P(plays) per event per player
    _build_doubles       team pairings for the doubles championship
    _build_qual          playoff qualification: signup lists + standings gates
    _build_playin        the Worlds play-in field, and who it can promote
    _load_live_state     current scores for an event in progress
    _Drawer              draws one event's points + places for a chunk of sims
    _simulate            the chunk loop: draws events, applies the caps, ranks
    _live_projections    per-player finish distribution for a live event
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field, replace

import numpy as np

from . import (asis, availability, config, context, fields, guests, lies, live_api, points, pool, postseason, priorseason, ratings,
               rookies, schedule, scoremodel, season, sideodds, standings)

ROUNDS = {"major": 4}         # 2026's defaults; the live season's come from its spec (config.DEFAULT_ROUNDS)
DEFAULT_SIMS = 10_000

class _CupView(dict):
    """{division: n} read from the live season spec on every lookup, so a
    season switch (config.use_season) needs no re-import."""

    def __init__(self, key: str):
        super().__init__()
        self._key = key

    def __getitem__(self, division: str) -> int:
        return int(season.current().championship[self._key][division])

    def get(self, division, default=None):
        try:
            return self[division]
        except KeyError:
            return default

    def __repr__(self) -> str:
        return repr({d: self[d] for d in ("MPO", "FPO")})


# Powerball Cup qualification: the standings cut and the field size
# (2026: 28 / 18 and 32 / 20, dgpt.com playoff-qualification-update)
STANDINGS_CUT = _CupView("standings_cut")
FIELD_SIZE = _CupView("field_size")


MAX_HIST_RANK = 50   # per-position histogram depth for the app
# Place-histogram depth for a live event's projection. It has to cover the
# whole field: every place past it collapses into the last bucket, so a player
# the model has finishing 170th of 200 reads back as 220th-capped — a
# mean_place pinned to the cap and a mean_pts read off the curve at the wrong
# depth. At 130 that was already short of Ledgestone's 156 MPO; Pro Worlds
# runs ~200 across two courses.
LIVE_CAP = 230
# Quantiles of a live player's simulated finishing place, kept by dgpt.oddslog
# to grade the live model on every player rather than on one winner an event.
PLACE_Q = (0.10, 0.25, 0.50, 0.75, 0.90)


def place_quantiles(hist: np.ndarray) -> list[int]:
    """The place at each of PLACE_Q, from one player's counts by place (1st
    first): the best place that at least that share of the sims reached."""
    cum = np.cumsum(hist)
    return [int(np.searchsorted(cum, f * cum[-1])) + 1 for f in PLACE_Q]


@dataclass
class SimResult:
    division: str
    n_sims: int
    names: list[str]
    pdga_numbers: list[int]
    ratings: list[float]
    current_points: list[float]
    current_rank: list[int]
    mean_points: np.ndarray
    mean_rank: np.ndarray
    p_cut: np.ndarray        # P(final standings rank <= cut) = automatic bid
    p_field: np.ndarray      # P(rank <= championship field size)
    p_first: np.ndarray
    p_gmc: np.ndarray        # P(top gmc_cut in standings before GMC — the points cut)
    p_mvp: np.ndarray        # P(top mvp_cut in standings before MVP — the points cut)
    p_gmc_field: np.ndarray  # P(actually in the GMC field, incl. fill)
    p_mvp_field: np.ndarray  # P(actually in the MVP field, incl. GMC-performance path)
    p_mvp_qual: np.ndarray   # P(earns a championship spot via MVP-performance path)
    p_champ: np.ndarray      # P(in the championship field) = p_cut + p_mvp_qual
    p_playin: np.ndarray     # P(wins a Worlds spot out of the play-in); 0 if not entered
    reg_gmc: np.ndarray      # already signed up for GMC (all False if no list yet)
    reg_mvp: np.ndarray      # already signed up for the MVP Open
    gmc_final: bool          # the GMC list is the field, not a floor
    mvp_final: bool
    # extras for the web app / what-if replay
    rank_hist: np.ndarray    # (n_players, MAX_HIST_RANK) counts of final rank
    # (n_players, len(stroke_values) + 1) counts of the Cup starting score a
    # player tees off on; the last bucket is the seasons they miss the field,
    # and stroke_values labels the rest (best first).
    strokes_hist: np.ndarray
    stroke_values: tuple[int, ...]
    p_cup_win: np.ndarray    # P(wins the Powerball Cup itself)
    cutline: np.ndarray      # per sim: points of the last direct-qualification spot
    cutline2: np.ndarray     # per sim: points of the first spot outside the cut
    att_probs: np.ndarray    # (n_events, n_players) realized P(plays) incl. playoff gating
    registered: np.ndarray   # (n_events, n_players) on the event's published list
    events_meta: list[dict]  # remaining events: id/name/cls/rounds/major + score stats
    banked: list[list]       # per player: [(tid, points, is_major, place), ...]
    live_stats: dict         # {tid: {pdga: {cur, rem, win, mean_place, p10/p50/p90, mean_pts}}}
    dbl_info: dict           # {pdga: {partner_name, team_rating}} for the doubles championship
    # the standings if the live event were called off now (asis.compute), or None
    as_is: dict | None = None
    # The postseason by ROLE (season spec order): one dict per playoff with
    # role/tid/short/name/cut/fill/perf_spots/completed and (n,) arrays
    # p_cut / p_field / reg plus `final`. The p_gmc* / p_mvp* fields above are
    # roles playoff1 / playoff2 under their 2026 names, kept for the schema.
    playoffs: list = field(default_factory=list)
    championship: dict = field(default_factory=dict)   # tid/short/perf_from
    invites: dict = field(default_factory=dict)        # key -> (n,) P(invited), invitationals
    invite_meta: dict = field(default_factory=dict)    # key -> {label, tid, unmodelled, ...}
    preseason: bool = False                            # nothing banked yet this season
    prior: dict = field(default_factory=dict)          # pdga -> {rank, points} last season
    model_ratings: list | None = None                  # drawn-at ratings, when not the official ones
    course_shift: np.ndarray | None = None             # (events, n) rating points more at each event's course
    n0: int | None = None                              # where the pool starts (dgpt/pool.py); None: nobody
    # Rookie of the Year (dgpt/rookies.py): (n,) P(top rookie in the final
    # standings), (n,) P(this is their rookie year), and who begins the season
    # with a first Tour Card. None: no rookie file for the season
    p_roy: np.ndarray | None = None
    p_rookie: np.ndarray | None = None
    rookie_card: np.ndarray | None = None
    rookie_before: np.ndarray | None = None            # points events before this season

    def in_pool(self, i: int) -> bool:
        return self.n0 is not None and i >= self.n0


def _curve_vector(division: str, cls: str, size: int) -> np.ndarray:
    """Points indexed by place 1..size (0 index unused).

    Past the published curve's last place the floor keeps being paid, exactly
    as points.assign_points does when an event banks. Ledgestone 2026 was the
    first field deep enough to prove that is the official behaviour (156 MPO;
    StatMando paid 1.33 where the curve table stops at 144) and the banking
    side was fixed then — but the simulation kept paying zero, so the model
    predicts one number for a deep finish and the standings then record
    another. Pro Worlds is the deepest field of the season by some way.
    """
    vec = np.zeros(size + 2)
    if cls == "jomez":
        for place in range(1, size + 1):
            vec[place] = points.jomez_bonus(place)
        return vec
    curve = points.event_curve(division, cls)
    for place, val in curve.items():
        if place <= size:
            vec[place] = val
    deepest = max(curve)
    if size > deepest:
        vec[deepest + 1 : size + 1] = curve[deepest]
    return vec


# ------------------------------------------------------------------ roster

@dataclass
class _Roster:
    """The player set for a run, fixed once and read everywhere after."""
    table: list[dict]
    pdga_numbers: list[int]
    player_ratings: np.ndarray     # (n,) official rating per table position
    idx: dict[int, int]            # pdga number -> table position
    # (n,) the rating each player is drawn at: player_ratings, or the model
    # rating the score model moves it to (scoremodel.ratings)
    draw_ratings: np.ndarray | None = None
    # where the pool starts: players who weren't on tour last season and have
    # not started this one (dgpt/pool.py). None: nobody
    n0: int | None = None

    def __post_init__(self):
        if self.n0 is None:
            self.n0 = len(self.table)
        if self.draw_ratings is None:
            self.draw_ratings = self.player_ratings

    @property
    def n(self) -> int:
        return len(self.table)


def _build_roster(division: str, sched: list[dict], prior: list[dict] | None = None,
                  table: list[dict] | None = None) -> _Roster:
    """Standings rows with a known rating, plus last season's table, plus
    registered first-timers, plus the pool (dgpt/pool.py) in a season that has
    a last one: `n0` is where it starts.

    Players with no standings row yet but a spot on a remaining event's
    roster (or in a live field) get a zero-points row so the app can show
    them. So does everyone in the previous season's final standings when the
    season spec carries one (`participation.prior_season`): that is the
    whole preseason table, and it keeps a player who has not started yet
    this season in the forecast. Those rows follow the current table in last
    season's order.
    """
    if table is None:
        table = standings.compute(division, sched)
    table = [r for r in table if r["rating"]]

    have = {r["pdga_number"] for r in table}
    max_rank = max((r["rank"] for r in table), default=0)
    for r in prior or ():
        if r["pdga_number"] in have or not r.get("rating"):
            continue
        have.add(r["pdga_number"])
        max_rank += 1
        table.append({"pdga_number": r["pdga_number"], "name": r["name"],
                      "rating": r["rating"], "rank": max_rank, "points": 0.0, "events": []})
    upcoming_rows = [
        r for r in sched
        if not r["completed"] and r[division.lower()] and r["cls"] not in ("championship", "playoff")
    ]
    official = ratings.current(division)  # standings rows already overlaid
    for ev in upcoming_rows:
        roster = live_api.registered_roster(ev["tournament_id"], division)
        for pdga, info in roster.items():
            if pdga in have or not (official.get(pdga) or info.get("rating")):
                continue
            have.add(pdga)
            max_rank += 1
            table.append({
                "pdga_number": pdga, "name": info["name"],
                "rating": official.get(pdga) or info["rating"],
                "rank": max_rank, "points": 0.0, "events": [],
            })
    n0 = len(table)
    if prior:
        table += [{**r, "rank": max_rank + i} for i, r in enumerate(pool.roster(division, have), 1)]

    pdga_numbers = [r["pdga_number"] for r in table]
    player_ratings = np.array([float(r["rating"]) for r in table])
    return _Roster(
        table=table,
        pdga_numbers=pdga_numbers,
        player_ratings=player_ratings,
        n0=n0,
        idx={p: i for i, p in enumerate(pdga_numbers)},
        draw_ratings=scoremodel.LIVE.ratings(division, pdga_numbers, player_ratings),
    )


# ------------------------------------------------------------------ banked

@dataclass
class _Banked:
    """Completed-event points, split by 2026 counting pool."""
    majors: np.ndarray             # (n, n_major_tids) one column per major slot
    dgpt: np.ndarray               # (n, max_slots) padded with zeros
    jomez_sum: np.ndarray          # (n,) all Jomez bonus points count
    playoff_sum: np.ndarray        # (n,) both playoffs count
    dgpt_tids: list[list[int]]     # which event fills each DGPT slot
    major_tids: list[list[int]]    # which event fills each major slot
    has_win: np.ndarray            # (n,) already earned the Cup winner invite
    player_events: dict[int, set]  # pdga -> tids started (for participation rates)

    @property
    def max_slots(self) -> int:
        return self.dgpt.shape[1]

    def head(self, n0: int) -> "_Banked":
        """The first `n0` players' points."""
        return replace(self, majors=self.majors[:n0], dgpt=self.dgpt[:n0], jomez_sum=self.jomez_sum[:n0],
                       playoff_sum=self.playoff_sum[:n0])


def _split_banked(roster: _Roster, division: str, major_tids: set[int],
                  cls_by_tid: dict[int, str] | None = None) -> _Banked:
    """Completed-event points routed to their counting pools.

    `major_tids` sizes the major slots: the season's majors for this
    division. A player cannot have banked more majors than that, but the
    width also covers the most any player HAS banked, so a schedule that
    grows a major the spec did not foresee (2027's USDGC) widens the array
    rather than overflowing it (audit #32).
    """
    n = roster.n
    cls_by_tid = cls_by_tid or {}
    width = max([len(major_tids)] + [
        sum(1 for tid, *_ in r["events"] if points.event_pool(tid, division) == "major")
        for r in roster.table])
    majors = np.zeros((n, width))
    dgpt_lists: list[list[float]] = [[] for _ in range(n)]
    jomez_sum = np.zeros(n)
    playoff_sum = np.zeros(n)
    dgpt_tids: list[list[int]] = [[] for _ in range(n)]
    major_slot_tids: list[list[int]] = [[] for _ in range(n)]
    for i, r in enumerate(roster.table):
        m = 0
        for tid, pts, _, _ in r["events"]:
            pool = points.event_pool(tid, division)
            if pool == "major":
                majors[i, m] = pts
                major_slot_tids[i].append(tid)
                m += 1
            elif pool == "jomez":
                jomez_sum[i] += pts
            elif pool == "playoff":
                playoff_sum[i] += pts
            else:  # dgpt / dgpt+ / doubles
                dgpt_lists[i].append(pts)
                dgpt_tids[i].append(tid)
    max_slots = max((len(b) for b in dgpt_lists), default=1)
    dgpt = np.zeros((n, max_slots))
    for i, b in enumerate(dgpt_lists):
        dgpt[i, : len(b)] = b

    # already-won a DGPT/Major singles event -> guaranteed Cup special invite.
    # Jomez Series and the doubles championship do NOT grant the invite. By
    # the banked event's CLASS (the season spec's invite_exclude_classes),
    # never by id: 2026 keyed this on TID_DOUBLES, which would have handed
    # every 2027 doubles winner a Cup invite (audit #33).
    excluded = set(season.current().postseason.get("invite_exclude_classes") or ())
    excluded.add("championship")
    has_win = np.array([
        any(place == 1 and cls_by_tid.get(tid, "elite") not in excluded
            for tid, _, place, _ in r["events"])
        for r in roster.table
    ], dtype=bool)
    return _Banked(
        majors=majors, dgpt=dgpt, jomez_sum=jomez_sum, playoff_sum=playoff_sum,
        dgpt_tids=dgpt_tids, major_tids=major_slot_tids, has_win=has_win,
        player_events={r["pdga_number"]: {tid for tid, *_ in r["events"]} for r in roster.table[:roster.n0]},
    )


# ------------------------------------------------------- remaining schedule

def _remaining_events(sched: list[dict], division: str) -> list[dict]:
    return [
        row for row in sched
        if not row["completed"]
        and row[division.lower()]
        and row["cls"] != "championship"
        and (division == "MPO" or row["fpo_points"])
    ]


def _prior_rows(prior_season: int | None) -> list[dict]:
    """Last season's points schedule, each row tagged with its season (so
    fields._event_group reads that season's European swing)."""
    if not prior_season:
        return []
    path = config.DATA_DIR / season.load(prior_season).schedule["live_csv"]
    if not path.exists():
        return []
    rows = schedule.load(path)
    for r in rows:
        r["season"] = prior_season
    return rows


def _attendance_probs(sched: list[dict], roster: _Roster, remaining: list[dict],
                      division: str, player_events: dict[int, set],
                      prior: list[dict] | None = None,
                      prior_sched: list[dict] | None = None) -> tuple[list[np.ndarray], availability.Paths | None]:
    """P(plays | not out injured) per remaining event, aligned to
    roster.pdga_numbers, and the long absences to draw on top (None with
    dgpt/availability.py switched off).

    With a prior season (the season spec's `participation.prior_season`),
    rates are measured over that season's schedule and starts as well as this
    one's: preseason that is all there is, and through the season it keeps a
    single start from reading as a 100% attendance rate.
    """
    who = roster.pdga_numbers[:roster.n0]        # the pool's chances are its own (pool.guests)
    player_names = {r["pdga_number"]: r["name"] for r in roster.table}
    if prior:
        player_events = {p: set(t) for p, t in player_events.items()}
        for r in prior:
            if r["pdga_number"] in player_events:
                player_events[r["pdga_number"]] |= {tid for tid, *_ in r["events"]}
        sched = list(prior_sched or ()) + list(sched)
    ratings = dict(zip(roster.pdga_numbers, roster.player_ratings.tolist()))
    reading = availability.read(sched, player_events, division, player_names, ratings=ratings)
    overrides = fields.load_overrides()
    out, listed = [], {}
    for ei, row in enumerate(remaining):
        probs = fields.play_probabilities(row, division, who, reading.rates, overrides)
        out.append(np.array([probs[p] for p in who]))
        # Certain to play is a published list (or an override), never a rate.
        # A live event is drawn from its scoreboard and only read here for who
        # is evidently back.
        if (known := out[-1] >= 1.0).any():
            listed[ei] = known
    events = [(ei, row["start_date"]) for ei, row in enumerate(remaining)]
    cup = next((r for r in sched if r["cls"] == "championship" and not r["completed"] and r[division.lower()]), None)
    if cup is not None:
        events.append((availability.CUP, cup["start_date"]))
    return ([np.concatenate([p, np.zeros(roster.n - roster.n0)]) for p in out],
            availability.paths(reading, who, events, listed))


def _pool_guests(roster: _Roster, division: str, sched: list[dict], remaining: list[dict],
                 prior_season: int) -> guests.Guests | None:
    """How often the pool plays what is left. Anyone on an entry list is in the
    table proper, so an event with a list has nobody from the pool."""
    if roster.n0 == roster.n:
        return None
    from . import season2027
    country = {e.event_id: e.country for e in season2027.load()}
    host = {r["tournament_id"]: country.get(r.get("calendar_id")) or pool.EUROPE
            for r in sched if fields._event_group(r) == "eu"}
    counts = [r for r in sched if r[division.lower()] and r["cls"] not in ("championship", "playoff")]
    return pool.guests(
        roster.table[roster.n0:], division,
        [(i, r["cls"], host.get(r["tournament_id"], "")) for i, r in enumerate(remaining)], prior_season,
        missed=[(r["cls"], host.get(r["tournament_id"], "")) for r in counts if r["completed"]],
        closed=tuple(i for i, r in enumerate(remaining) if fields.registered_field(r["tournament_id"], division)))


# ----------------------------------------------------------------- doubles

@dataclass
class _Doubles:
    """Team pairings for the doubles championship (absent = ei is None)."""
    ei: int | None = None                              # index into `remaining`
    pairs: list[tuple[int, int]] = field(default_factory=list)
    solos: list[int] = field(default_factory=list)
    team_ratings: np.ndarray | None = None
    info: dict[int, dict] = field(default_factory=dict)  # pdga -> partner/team rating
    # roster indices per team, in team_ratings order (pairs, then solos), and
    # the reverse lookup. The draw and the live projection both work in teams;
    # pairs/solos stay because the info block is built per pairing.
    teams: list[list[int]] = field(default_factory=list)
    team_of: dict[int, int] = field(default_factory=dict)

    @property
    def staged(self) -> bool:
        return self.ei is not None and self.team_ratings is not None


def _build_doubles(remaining: list[dict], roster: _Roster,
                   event_probs: list[np.ndarray], division: str) -> _Doubles:
    """Pair the doubles field; team rating = mean of the two players' ratings.

    Pairings come from live_api.doubles_teams (PDGA Live once staged, DGS
    registration until then — re-fetched every refresh so new teams appear
    automatically). Registered players without a listed partner get a
    field-average partner.
    """
    # the doubles championship by class (season.roles allows one), not by
    # 2026's id (audit #34)
    ei = next((i for i, r in enumerate(remaining) if r["cls"] == "doubles"), None)
    if ei is None:
        return _Doubles()

    pairing = live_api.doubles_teams(remaining[ei]["tournament_id"], division)
    registered = [i for i in range(roster.n) if event_probs[ei][i] >= 0.999]
    seen: set[int] = set()
    pairs: list[tuple[int, int]] = []
    solos: list[int] = []
    for i in registered:
        if i in seen:
            continue
        partner = pairing.get(roster.pdga_numbers[i], {}).get("partner")
        j = roster.idx.get(partner) if partner else None
        # Pair on the roster's own Teammates data alone. Do NOT also
        # require the partner to appear in the registered list: PDGA Live
        # lists ONE row per team (the entrant of record), so the partner
        # is usually absent from it — requiring both collapsed every team
        # into a "solo" with a phantom field-average partner and halved
        # the field. A partner with no row in our table (unrated/am) still
        # falls through to the solo model, which is what it's for.
        if j is not None and j != i and j not in seen:
            pairs.append((i, j))
            seen.update((i, j))
        else:
            solos.append(i)
            seen.add(i)

    # field average over everyone actually playing (both team members),
    # not just the entrants of record — it stands in for a solo's partner
    if not pairs and not solos:
        # Nobody registered yet (a preseason, or before the list opens): no
        # teams to draw, so the event falls back to the singles field on the
        # doubles curve, team place read off it — the documented pre-pairing
        # model. A team draw over zero teams put nobody in the field and paid
        # the doubles points to no one.
        return _Doubles(ei=ei)
    rtg = roster.draw_ratings
    involved = sorted({i for pr in pairs for i in pr} | set(solos))
    favg_players = float(rtg[involved].mean()) if involved else 1000.0
    team_ratings = np.array(
        [(rtg[i] + rtg[j]) / 2 for i, j in pairs]
        + [(rtg[i] + favg_players) / 2 for i in solos]
    )

    names_by_i = {i: r["name"] for i, r in enumerate(roster.table)}
    info: dict[int, dict] = {}
    for t, (i, j) in enumerate(pairs):
        info[roster.pdga_numbers[i]] = {"partner_name": names_by_i.get(j), "team_rating": round(float(team_ratings[t]), 1)}
        info[roster.pdga_numbers[j]] = {"partner_name": names_by_i.get(i), "team_rating": round(float(team_ratings[t]), 1)}
    for t2, i in enumerate(solos):
        info[roster.pdga_numbers[i]] = {"partner_name": None, "team_rating": round(float(team_ratings[len(pairs) + t2]), 1)}

    teams = [[i, j] for i, j in pairs] + [[i] for i in solos]
    team_of = {i: t for t, members in enumerate(teams) for i in members}
    return _Doubles(ei=ei, pairs=pairs, solos=solos, team_ratings=team_ratings,
                    info=info, teams=teams, team_of=team_of)


# -------------------------------------------------------------- live state

@dataclass
class _LiveState:
    """Current scores for events in progress, keyed by index into `remaining`."""
    data: dict[int, tuple] = field(default_factory=dict)   # ev_i -> (cur, rem, in_field, favg)
    place: dict[int, dict[int, int]] = field(default_factory=dict)  # ev_i -> {i: standing}
    thru: dict[int, dict[int, int]] = field(default_factory=dict)   # ev_i -> {i: holes played}
    tie: dict[int, np.ndarray] = field(default_factory=dict)        # ev_i -> (n,) tie-break
    standing: dict[int, scoremodel.Standing] = field(default_factory=dict)  # ev_i -> lies on the hole in play


# A nudge, in strokes, applied per unit of the sheet's own RunningPlace, so
# that players level on score are ranked the way PDGA ranks them.
#
# It exists for the end of an event: a sudden-death PLAYOFF is scored on its
# own sheet and its strokes are never folded into anyone's total, so the
# players who went to it stay tied on score forever. Ranking them on score
# alone therefore left the result a coin flip after it had been decided — the
# 2026 doubles championship published Saarinen/Allen, who won the playoff and
# hold RunningPlace 1, at 49.78% with the team they beat at 50.22%
# (2026-08-16). The sheet's RunningPlace is the resolved answer, which is why
# live_field already prefers it for the standing it displays; this carries the
# same ordering into the ranking.
#
# Small enough to change nothing else: one stroke is 10,000 of these, and even
# a 130-deep field moves the last row by 0.013 against a per-round SD of 4.2.
# It decides an exact tie and nothing more.
TIE_EPS = 1e-4


def _share_team_state(cur: np.ndarray, rem: np.ndarray, in_field: np.ndarray,
                      place_now: dict[int, int], thru_now: dict[int, int],
                      pairs: list[tuple[int, int]]) -> None:
    """Copy a doubles team's live position onto both of its members.

    A team throws one scorecard, and PDGA Live carries it on the entrant of
    record's row alone — the partner has no row on the sheet at all (the same
    one-row-per-team shape `_build_doubles` pairs against). So live_field
    returns half the players actually on the course, and without this the
    partner reads as not-in-the-field: no locked-in score, no row in the day
    tracker, and no points from a team the model has finishing first.
    """
    for i, j in pairs:
        for a, b in ((i, j), (j, i)):
            if not in_field[a] or in_field[b]:
                continue
            cur[b], rem[b], in_field[b] = cur[a], rem[a], True
            thru_now[b] = thru_now.get(a, 0)
            if a in place_now:
                place_now[b] = place_now[a]


def _load_live_state(remaining: list[dict], roster: _Roster, live_tids: set[int],
                     division: str, doubles: _Doubles) -> _LiveState:
    """Lock in the score so far so only the holes left get simulated."""
    live = _LiveState()
    n = roster.n
    for ev_i, row in enumerate(remaining):
        if row["tournament_id"] not in live_tids:
            continue
        state = live_api.live_field(row["tournament_id"], division)
        if not state:
            continue
        cur = np.zeros(n)
        rem = np.zeros(n)
        in_field = np.zeros(n, dtype=bool)
        place_now: dict[int, int] = {}
        thru_now: dict[int, int] = {}
        lie_now: list = [None] * n
        for pdga, info in state.items():
            if pdga in roster.idx:
                j = roster.idx[pdga]
                cur[j], rem[j], in_field[j] = info["cur"], info["rem"], True
                if info.get("place"):
                    place_now[j] = info["place"]
                thru_now[j] = int(info.get("thru") or 0)
                lie_now[j] = info.get("lie")
        if ev_i == doubles.ei and doubles.staged:
            _share_team_state(cur, rem, in_field, place_now, thru_now, doubles.pairs)
        rtg = roster.draw_ratings
        if row["cls"] != "doubles":
            rtg = scoremodel.LIVE.at_event(division, roster.pdga_numbers, rtg, row["tournament_id"])
        favg = float(rtg[in_field].mean()) if in_field.any() else 1000.0
        tie = np.zeros(n)
        for j, standing in place_now.items():
            tie[j] = TIE_EPS * standing
        live.data[ev_i] = (cur, rem, in_field, favg)
        live.place[ev_i] = place_now
        live.thru[ev_i] = thru_now
        live.tie[ev_i] = tie
        if scoremodel.LIVE.lies and (standing := lies.standing(division, lie_now)) is not None:
            live.standing[ev_i] = standing
    return live


# ---------------------------------------------------------- the event draw

class _Drawer:
    """Draws one event's points and finishing places for a chunk of sims.

    Built once per run from inputs that never change, and it owns the
    accumulators it writes: per-event attendance counts, the score-model
    stats reported to the app, and the place histogram for a live event.
    Chunk-varying values (`c`, `rows_ix`, `first_chunk`) are explicit
    arguments — this used to be a closure nested in the chunk loop, capturing
    twenty locals implicitly and being rebuilt on every iteration.
    """

    def __init__(self, division: str, roster: _Roster, remaining: list[dict],
                 curves: dict[int, np.ndarray], doubles: _Doubles,
                 live: _LiveState, rng: np.random.Generator, events_meta: list[dict]):
        self.roster = roster
        self.remaining = remaining
        self.curves = curves
        self.doubles = doubles
        self.live = live
        self.rng = rng
        self.division = division
        self.model = scoremodel.LIVE
        self.events_meta = events_meta
        # each player's rating at each event's course (the doubles is a partner's too)
        self.ratings = [roster.draw_ratings if row["cls"] == "doubles" else
                        self.model.at_event(division, roster.pdga_numbers, roster.draw_ratings, row["tournament_id"])
                        for row in remaining]
        self.att_count = np.zeros((len(remaining), roster.n))
        self.place_hist = {ev_i: np.zeros((roster.n, LIVE_CAP), dtype=np.int64) for ev_i in live.data}

    def draw(self, ev_i: int, plays: np.ndarray, c: int, rows_ix: np.ndarray,
             first_chunk: bool, levels: scoremodel.Levels | None = None
             ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(points, place, plays) for `c` sims. `levels` is each player's season
        in them; doubles teams are drawn without it.

        The returned `plays` is the participation actually used: the doubles
        championship derives its own from the team pairings and ignores the
        drawn one, so callers must use what comes back rather than what they
        passed in.
        """
        if ev_i == self.doubles.ei and self.doubles.staged:
            return self._draw_doubles(ev_i, c, rows_ix, first_chunk)
        return self._draw_singles(ev_i, plays, c, rows_ix, first_chunk, levels)

    def _draw_doubles(self, ev_i: int, c: int, rows_ix: np.ndarray,
                      first_chunk: bool) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Team-level draw: one score per team, both members share it.

        Live-aware, exactly as _draw_singles is. This branch used to draw the
        whole event from team ratings whatever the scoreboard said, because it
        is chosen ahead of the live path in `draw` — so the one event with a
        team draw was the one event whose live scores were ignored. The
        doubles championship then sat frozen at its pre-event odds for three
        days, and (since nothing filled place_hist) shipped no live projection
        at all: `live_stats` for it was an empty dict, which the app reads as
        "no event in progress" and hides the day tracker (2026-08-14).
        """
        n = self.roster.n
        row = self.remaining[ev_i]
        teams = self.doubles.teams
        team_ratings = self.doubles.team_ratings
        T = len(team_ratings)
        live = self.live.data.get(ev_i)
        if live is not None:
            # in progress: lock in the team's card, project the holes left.
            # Both members carry the team's state (see _share_team_state), so
            # either member's entry describes the team.
            cur, rem, in_field, _ = live
            t_in = np.array([any(in_field[i] for i in m) for m in teams], dtype=bool)
            t_cur = np.array([next((cur[i] for i in m if in_field[i]), 0.0) for m in teams])
            t_rem = np.array([next((rem[i] for i in m if in_field[i]), 0.0) for m in teams])
            # field average over the teams actually playing, mirroring the
            # singles live path (a registered team that never teed off is out)
            tavg = float(team_ratings[t_in].mean()) if t_in.any() else 1000.0
            # the team's standing, off either member (see _share_team_state)
            tie = self.live.tie[ev_i]
            t_tie = np.array([next((tie[i] for i in m if in_field[i]), 0.0) for m in teams])
            mu_t = t_cur + self.model.expected(self.division, team_ratings, tavg, t_rem) + t_tie
            tscores = scoremodel.scores(self.rng, (c, T), mu_t, self.model.flat_spread(t_rem))
            tscores = np.where(t_in[None, :], tscores, np.inf)
        else:
            n_rounds = self.events_meta[ev_i]["rounds"]
            t_in = np.ones(T, dtype=bool)
            tavg = team_ratings.mean() if T else 1000.0
            mu_t = self.model.expected(self.division, team_ratings, tavg, n_rounds)
            tscores = scoremodel.scores(self.rng, (c, T), mu_t, self.model.flat_spread(n_rounds))
        torder = np.argsort(tscores, axis=1)
        tplace = np.empty_like(torder)
        tplace[rows_ix, torder] = np.arange(1, T + 1)[None, :]
        place = np.full((c, n), n + 1, dtype=np.int64)
        plays = np.zeros((c, n), dtype=bool)
        for t, members in enumerate(teams):
            if not t_in[t]:
                continue
            for i2 in members:
                place[:, i2] = tplace[:, t]
                plays[:, i2] = True
        if first_chunk:
            meta = self.events_meta[ev_i]
            meta["field_avg_rating"] = round(float(tavg), 1)
            # std of an empty slice is NaN, which json.dump emits bare and
            # JSON.parse rejects — see the note in _draw_singles. Teams out of
            # the field hold inf scores, so the spread is over the field only.
            meta["opp_score_sd"] = round(float(np.std(tscores[:, t_in])), 2) if t_in.any() else 0.0
            meta["field_size"] = float(int(t_in.sum()))
        self.att_count[ev_i] += plays.sum(axis=0)
        self._record_live_places(ev_i, place)
        pts = self.curves[row["tournament_id"]][np.minimum(place, n + 1)]
        pts[~plays] = 0.0
        return pts, place, plays

    def _record_live_places(self, ev_i: int, place: np.ndarray) -> None:
        """Accumulate the projected finish distribution for an event in
        progress — what _live_projections turns into the day tracker."""
        hist = self.place_hist.get(ev_i)
        if hist is None:
            return
        n = self.roster.n
        in_field = self.live.data[ev_i][2]
        cp = np.where(in_field[None, :], np.minimum(place, LIVE_CAP), 0)
        stride = LIVE_CAP + 1
        flat = (np.arange(n) * stride)[None, :] + cp
        hist += np.bincount(flat.ravel(), minlength=n * stride).reshape(n, stride)[:, 1:]

    def _draw_singles(self, ev_i: int, plays: np.ndarray, c: int, rows_ix: np.ndarray,
                      first_chunk: bool, levels: scoremodel.Levels | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        n = self.roster.n
        rtg = self.ratings[ev_i]
        row = self.remaining[ev_i]
        if ev_i in self.live.data:
            # in progress: lock in the score so far, project the holes left
            cur, rem, in_field, favg = self.live.data[ev_i]
            plays = np.broadcast_to(in_field, (c, n))
            left, sd = self.model.remaining(self.division, rtg, favg, rem, self.live.standing.get(ev_i))
            mu = cur + left + self.live.tie[ev_i]
            scores = scoremodel.scores(self.rng, (c, n), mu, sd, levels, rem, self.model.lean(self.division, row["cls"]))
            scores = np.where(in_field[None, :], scores, np.inf)
        else:
            n_rounds = self.events_meta[ev_i]["rounds"]
            fsum = (plays * rtg).sum(axis=1)
            fcnt = plays.sum(axis=1)
            avg = np.where(fcnt > 0, fsum / np.maximum(fcnt, 1), 1000.0)
            scores = guests.scores(self.model, self.rng, self.division, rtg, plays, avg, n_rounds, levels,
                                   self.roster.n0, row["cls"])
        if first_chunk:
            played = np.where(plays, scores, np.nan)
            meta = self.events_meta[ev_i]
            meta["field_avg_rating"] = round(float((rtg[plays[0]].mean()) if plays[0].any() else 1000.0), 1)
            # nanstd over an all-NaN slice is NaN, and json.dump writes that as
            # a bare NaN: valid to Python, a SyntaxError to JSON.parse, so the
            # browser drops the whole bundle and the page renders nothing. An
            # event nobody is projected to play has no spread to report; the
            # app only reads opp_score_sd when field_size is 0 too, and that
            # path clamps to first place regardless.
            meta["opp_score_sd"] = round(float(np.nanstd(played)), 2) if plays.any() else 0.0
            meta["field_size"] = round(float(plays.sum(axis=1).mean()), 1)
        place = guests.places(scores, plays, rows_ix, self.roster.n0)
        if row["cls"] == "doubles":
            place = (place + 1) // 2
        self.att_count[ev_i] += plays.sum(axis=0)
        self._record_live_places(ev_i, place)
        pts = self.curves[row["tournament_id"]][np.minimum(place, n + 1)]
        pts[~plays] = 0.0
        return pts, place, plays


# The ranking and performance-path helpers live in dgpt.postseason, shared
# with the projection; these names stay for their callers.
_rank_of = postseason.rank_of
_top_k_by_place = postseason.top_k_by_place
_playoff_field = postseason.playoff_field


# ------------------------------------------------------- playoff structure

@dataclass
class _Qual:
    """The postseason for one run: the playoff ladder, by role, and the Cup.

    `playoffs` is in season-spec order (playoff1, playoff2, ...). Each one's
    `ei` is its index into `remaining`, or None once it is banked — and
    "banked" is read off the schedule row (`completed`), never inferred from
    an id that failed to match (the 2026 code's silent None, audit #35). A
    banked playoff carries its real finishing order (`banked_place`) for
    whatever reads its result next: the following playoff's performance path
    and the Cup's.
    """
    playoffs: list[postseason.Playoff]
    rows: list[dict]           # the schedule row behind each playoff
    pre_eis: list[int]         # every non-playoff remaining event, drawn first
    perf_champ: int            # Cup spots earned on the final playoff's result
    perf_src: int | None       # which playoff (index into `playoffs`) feeds them
    standings_cut: int
    # Cup starting strokes, as bucket indices: stroke_bucket[rank - 1] is the
    # bucket a player finishing at that rank tees off in. Ranks past the end
    # are bottom seeds (even), which the ladder's last entry already is.
    stroke_values: tuple[int, ...]
    stroke_bucket: np.ndarray

    def role(self, name: str) -> int | None:
        return next((k for k, p in enumerate(self.playoffs) if p.role == name), None)


def _signup_mask(tid: int, division: str, roster: _Roster,
                 sched: list[dict] | None = None) -> tuple[np.ndarray | None, bool]:
    signed = fields.signed_up(tid, division, roster.pdga_numbers, sched)
    if signed is None:
        return None, False
    mask = np.array([p in signed.players for p in roster.pdga_numbers], dtype=bool)
    return mask, signed.final


def _stroke_ladder(division: str) -> tuple[tuple[int, ...], np.ndarray]:
    """Cup starting scores as (bucket labels, bucket index by rank - 1).

    Labels run best-first (-7 .. even), so bucket 0 is the No. 1 seed's score
    and the app can draw the buckets left to right as an advantage scale.
    """
    ladder = config.cup_start_strokes(division)
    values = tuple(sorted(set(ladder)))
    return values, np.array([values.index(v) for v in ladder], dtype=np.int64)


def _build_qual(remaining: list[dict], division: str, roster: _Roster,
                roles: season.Roles | None = None, sched: list[dict] | None = None) -> _Qual:
    """The ladder from the season spec, matched to the schedule by role.

    Raises (season.SeasonError) when the schedule does not fit: a playoff row
    that is neither banked nor in `remaining`, or a non-playoff event still
    to play after the first playoff — the engine draws every other event
    before the ladder, so such an event would bank its points in the wrong
    order.
    """
    spec = season.current()
    roles = roles or season.schedule_roles()
    index = {r["tournament_id"]: i for i, r in enumerate(remaining)}
    playoffs: list[postseason.Playoff] = []
    rows: list[dict] = []
    order = {p["role"]: k for k, p in enumerate(spec.playoffs)}
    for ps, row in zip(spec.playoffs, roles.playoffs):
        tid = row["tournament_id"]
        ei = index.get(tid)
        plays_here = row.get(division.lower()) and (division == "MPO" or row.get("fpo_points", True))
        if ei is None and not row["completed"] and plays_here:
            raise season.SeasonError(
                f"{division}: {ps['role']} ({row['name']}) is neither banked nor still to play")
        reg, final = _signup_mask(tid, division, roster, sched) if ei is not None else (None, False)
        perf = ps.get("perf") or {}
        # the numbers through config.PLAYOFF_QUAL (the spec's, re-exported),
        # under the role's 2026 slot name where it has one
        q = config.PLAYOFF_QUAL.get(ps.get("legacy")) or config.PLAYOFF_QUAL[ps["role"]]
        playoffs.append(postseason.Playoff(
            role=ps["role"], ei=ei,
            cut=int(q["cut"][division]),
            fill=int(q["fill"][division]) if "fill" in q else None,
            perf_from=order[perf["from"]] if perf else None,
            perf_spots=int(q["perf"][division]) if perf else 0,
            reg=reg, final=final,
            banked_place=_banked_place(roster, tid) if ei is None else None,
        ))
        rows.append(row)
    playoff_eis = {p.ei for p in playoffs} - {None}
    pre_eis = [i for i in range(len(remaining)) if i not in playoff_eis]
    first = min((remaining[p.ei]["start_date"] for p in playoffs if p.ei is not None), default=None)
    if first:
        late = [remaining[i]["name"] for i in pre_eis if remaining[i]["start_date"] > first]
        if late:
            raise season.SeasonError(
                f"{division}: {', '.join(late)} would be played after the first playoff; "
                "the postseason engine draws every regular-season event before the ladder")
    cup = spec.championship
    src = cup.get("perf_from")
    stroke_values, stroke_bucket = _stroke_ladder(division)
    return _Qual(
        playoffs=playoffs, rows=rows, pre_eis=pre_eis,
        perf_champ=FIELD_SIZE[division] - STANDINGS_CUT[division],
        perf_src=order.get(src) if src else None,
        standings_cut=STANDINGS_CUT[division],
        stroke_values=stroke_values, stroke_bucket=stroke_bucket,
    )


def _banked_place(roster: _Roster, tid: int) -> np.ndarray | None:
    """(n,) finishing place at a banked event, 0 for non-finishers; None if
    nobody on the roster has it banked (not played yet, or not a points
    event in this division)."""
    place = np.array([
        next((pl for t, _, pl, _ in r["events"] if t == tid and pl), 0)
        for r in roster.table
    ], dtype=np.int64)
    if not place.any():
        return None
    # As an ORDER among the roster's finishers, not the raw sheet place:
    # _top_k_by_place pads the ineligible with n + 1, and a real field runs
    # deeper than the roster (an MVP Open place of 60 against a 40-player
    # FPO roster) — a raw place past n + 1 would lose to the padding. Ties
    # keep one shared value, so the order is exactly the sheet's.
    order = np.unique(place[place > 0], return_inverse=True)[1] + 1
    out = np.zeros_like(place)
    out[place > 0] = order
    return out


# ------------------------------------------------------- Worlds play-in

@dataclass
class _Playin:
    """The single-round qualifier into the spots Pro Worlds left open.

    It awards no World Standings points itself, but it is a door into a major
    that does, so it has to be drawn: a player who wins through can bank major
    points that change the Cup race. Everything else about it is invisible to
    the model — no schedule row, no points curve, no what-if toggle.

    Entrants without a standings row are not added to the roster (which is
    what the app renders): they have no realistic path to the Cup, and 2026's
    MPO list alone would have added 44 of them. They still have to be *raced*,
    or the rostered entrants would be competing for six spots among
    themselves — `other_ratings` is the rest of the field, drawn as unnamed
    opponents purely to set the bar.

    The two divisions are shaped nothing alike, which is why neither the
    field size nor the outside pool is assumed anywhere: 2026 MPO drew 53
    entrants for 6 spots, 9 of them rostered and none near the Cup, while FPO
    drew 5 for 2 spots — all rostered, no outside field at all, and one of
    them (29th in the standings) at 77% to play their way in.

    Once it has actually been played, `decided` replaces the race with the
    result (see _playin_result) — the spots are won on the course, and after
    that a probability is just a wrong answer that looks like a forecast.
    """
    ei: int                       # index of Worlds in `remaining`
    entered: np.ndarray           # (n,) rostered players in the play-in
    other_ratings: np.ndarray     # ratings of entrants without a roster row
    spots: int
    division: str
    hits: np.ndarray              # (n,) sims in which the player advanced
    decided: np.ndarray | None = None   # (n,) who actually won, once it's played

    def advance(self, ratings_arr: np.ndarray, c: int, rng: np.random.Generator) -> np.ndarray:
        """(c, n) mask of rostered entrants who win a Worlds spot."""
        n = ratings_arr.shape[0]
        ix = np.flatnonzero(self.entered)
        out = np.zeros((c, n), dtype=bool)
        if self.decided is not None:
            # Played: the result is a fact, not a race. Racing it anyway is
            # not merely imprecise, it double-counts — the winners are already
            # in the Worlds roster and drop out of `entered`, so the six spots
            # get handed out a second time, to the players who just lost them.
            out[:] = self.decided[None, :]
            self.hits += self.decided * c
            return out
        if ix.size == 0 or self.spots <= 0:
            return out
        field_rtg = np.concatenate([ratings_arr[ix], self.other_ratings])
        favg = float(field_rtg.mean())
        model = scoremodel.LIVE
        scores = scoremodel.scores(
            rng, (c, field_rtg.size),
            model.expected(self.division, field_rtg, favg, config.PLAYIN_ROUNDS),
            model.flat_spread(config.PLAYIN_ROUNDS))
        order = np.argsort(scores, axis=1)
        place = np.empty_like(order)
        place[np.arange(c)[:, None], order] = np.arange(1, field_rtg.size + 1)[None, :]
        out[:, ix] = place[:, : ix.size] <= self.spots
        self.hits[ix] += out[:, ix].sum(axis=0)
        return out


def _build_playin(remaining: list[dict], roster: _Roster, division: str,
                  event_probs: list[np.ndarray], worlds_tid: int | None = None) -> _Playin | None:
    """Read the play-in entry list, split it into rostered and everyone else.

    Pro Worlds is the `worlds` role (season.roles); the play-in exists only
    where the season spec pins its id (2027: not listed yet — play-ins are
    created late, notes/SEASON_ROLLOVER.md §5b item 18).
    """
    if not config.TID_WORLDS_PLAYIN:
        return None
    worlds_tid = worlds_tid or config.TID_WORLDS
    ei = next((i for i, r in enumerate(remaining)
               if r["tournament_id"] == worlds_tid), None)
    if ei is None:
        return None
    listed = live_api.registration_list(config.TID_WORLDS_PLAYIN, division)
    if listed is None:
        return None
    entries, _final = listed

    # Division scoping for the opponent pool. A staged PDGA Live roster is
    # already one division; the event page is not, and carries no ratings at
    # all — so the only rating an unrostered page entrant can pick up is the
    # official one, and ratings.current() is per-division. An entrant from
    # the other division simply finds nothing and drops out of the race,
    # which is what should happen. The cost is that a page entrant this
    # season's ratings sweep has never seen drops out too, shrinking the
    # modelled field slightly; PDGA Live carries the real roster by event
    # week, which is when these odds start to matter.
    official = ratings.current(division)
    already_in = event_probs[ei] >= 0.999   # qualified for Worlds directly
    entered = np.zeros(roster.n, dtype=bool)
    others: list[float] = []
    others_pdga: list[int] = []
    for pdga, info in entries.items():
        i = roster.idx.get(pdga)
        if i is not None:
            # Registered for Worlds itself as well: the direct spot is the one
            # they use, and letting them also take a play-in spot would hand
            # the field a free qualifier.
            if not already_in[i]:
                entered[i] = True
            continue
        rtg = official.get(pdga) or info.get("rating")
        if rtg:
            others.append(float(rtg))
            others_pdga.append(pdga)
    if not entered.any():
        return None
    return _Playin(
        ei=ei, entered=entered,
        other_ratings=scoremodel.LIVE.ratings(division, others_pdga, others),
        spots=config.WORLDS_PLAYIN_SPOTS[division],
        division=division, hits=np.zeros(roster.n),
        decided=_playin_result(division, roster, entered),
    )


def _playin_result(division: str, roster: _Roster, entered: np.ndarray) -> np.ndarray | None:
    """Who won a Worlds spot, or None while the play-in is still to be decided.

    The play-in is played the day before Worlds, and nothing else in the
    pipeline notices when it ends: the entry list it is built from stays
    published, so the race would be re-run on every refresh for the rest of
    the week. PDGA then updates the Worlds roster with the qualifiers, which
    moves them out of `entered` (they read as directly qualified) and leaves
    the LOSERS racing each other for six spots that no longer exist — the
    model would put six eliminated players in the Worlds field and bank major
    points for them.

    Gated on event_complete rather than on the leaderboard, because
    final_results happily returns a partial order mid-round and freezing the
    overnight leaders as winners would be its own wrong answer. Anything
    unconfirmed — no event payload, no rows, a fetch that failed — keeps the
    race, which is the correct answer right up until the moment it isn't.

    An all-False mask is a real result, not a failure: it means every winner
    was already in the Worlds roster (or was never on ours), so the play-in
    has nobody left to promote.
    """
    try:
        if not live_api.event_complete(config.TID_WORLDS_PLAYIN, (division,)):
            return None
        results = live_api.final_results(config.TID_WORLDS_PLAYIN, division)
    except Exception:  # noqa: BLE001 - unconfirmed is "keep racing", never a crash
        return None
    if not results:
        return None
    spots = config.WORLDS_PLAYIN_SPOTS[division]
    won = np.zeros(roster.n, dtype=bool)
    for r in results:
        if 0 < int(r.get("place") or 0) <= spots:
            i = roster.idx.get(r["pdga_number"])
            if i is not None and entered[i]:
                won[i] = True
    return won


# ---------------------------------------------------- invitational fields

@dataclass
class _Invitational:
    """An event whose field is invited, not rate-drawn (season spec
    `invitationals`): the USDGC (an MPO points major from 2027) and Throw
    Pink (FPO, no points; only P(invited) is published).

    A player is in by any route: exempt by name (past champions, last year's
    top finishers), the winner of a listed event (Throw Pink: the USWDGC
    champion — an invite that does not pass down), or the top non-exempt
    finishers at each listed qualifier, in date order, once per player
    ("competitors already eligible are excluded", so spots pass down the
    results). Banked qualifiers are settled once from their real results;
    drawn ones are settled per sim inside the event loop, which is the same
    shape as a playoff's performance path run over a list of events. Every
    qualified player is assumed to play. Entrants from routes the model does
    not simulate (other A-tiers, Monday qualifying, non-pro champions) are a
    count in `unmodelled`, not drawn.
    """
    key: str
    label: str
    points: bool
    tid: int | None
    ei: int | None                    # index into `remaining` (points event still to play)
    exempt: np.ndarray                # (n,)
    banked: np.ndarray                # (n,) qualified or invited off banked events
    quals: dict[int, int]             # ei -> spots, remaining qualifiers before the event
    winner_eis: set[int]              # remaining events whose winner is invited
    unmodelled: int
    reg: np.ndarray | None = None
    final: bool = False
    hits: np.ndarray | None = None

    def field_now(self, q: np.ndarray) -> np.ndarray:
        """The invited field in each sim, given the per-sim qualified mask."""
        invited = q | self.exempt[None, :]
        return postseason.playoff_field(self.reg, self.final, invited)


def _norm(name: str) -> str:
    return fields._norm_name(name)


def _build_invitationals(spec: season.Spec, sched: list[dict], remaining: list[dict],
                         roster: _Roster, division: str,
                         roles: season.Roles) -> list[_Invitational]:
    out: list[_Invitational] = []
    index = {r["tournament_id"]: i for i, r in enumerate(remaining)}
    by_short = {r.get("short_name"): r for r in sched if r.get("short_name")}
    names = {_norm(r["name"] or ""): i for i, r in enumerate(roster.table)}
    for inv in spec.invitationals:
        if inv.get("division", division) != division:
            continue
        row = roles.events.get(inv["key"]) if inv.get("points_event") else None
        if inv.get("points_event") and row is None:
            continue   # not in this schedule (a test world, or not created)
        if row is not None:
            start = row["start_date"]
        else:
            side = next((s for s in spec.raw.get("side_events") or () if s["key"] == inv["key"]), {})
            start = (side.get("dates") or ["9999-12-31"])[0]
        exempt = np.zeros(roster.n, dtype=bool)
        for e in inv.get("exempt") or ():
            i = roster.idx.get(e.get("pdga")) if e.get("pdga") else None
            i = i if i is not None else names.get(_norm(e["name"]))
            if i is not None:
                exempt[i] = True
        banked = np.zeros(roster.n, dtype=bool)
        quals: dict[int, int] = {}
        spots = {q["short"]: int(q["spots"]) for q in inv.get("qualifiers") or ()}
        winners = {w["short"] for w in inv.get("winner_of") or ()}
        winner_eis: set[int] = set()
        # walk the season in date order so a banked spot passes down past
        # everyone already in, exactly as the TDs award them
        for r in sorted(sched, key=lambda r: (r["start_date"], r["tournament_id"])):
            short = r.get("short_name")
            if short not in spots and short not in winners:
                continue
            if r["start_date"] >= start or not r.get(division.lower()):
                continue
            if r["tournament_id"] in index:
                if short in spots:
                    quals[index[r["tournament_id"]]] = spots[short]
                if short in winners:
                    winner_eis.add(index[r["tournament_id"]])
                continue
            if not r["completed"]:
                continue
            place = _banked_place(roster, r["tournament_id"])
            if place is None:
                continue
            if short in winners:
                banked |= place == 1
            if short in spots:
                elig = (place > 0) & ~exempt & ~banked
                banked |= postseason.top_k_by_place(place[None, :], elig[None, :],
                                                    spots[short], roster.n)[0]
        ei = index.get(row["tournament_id"]) if row is not None else None
        reg, final = (_signup_mask(row["tournament_id"], division, roster, sched)
                      if ei is not None else (None, False))
        out.append(_Invitational(
            key=inv["key"], label=inv.get("label") or inv["key"], points=bool(inv.get("points_event")),
            tid=row["tournament_id"] if row is not None else None, ei=ei,
            exempt=exempt, banked=banked, quals=quals, winner_eis=winner_eis,
            unmodelled=sum(int(v) for v in (inv.get("unmodelled") or {}).values()),
            reg=reg, final=final, hits=np.zeros(roster.n)))
    return out


# --------------------------------------------------------- the chunk loop

@dataclass
class _Totals:
    """Everything the chunk loop accumulates across all sims."""
    total_pts: np.ndarray         # (n,) summed over sims, as is everything down to `first`
    total_rank: np.ndarray
    in_cut: np.ndarray
    in_field: np.ndarray
    first: np.ndarray
    rank_hist: np.ndarray
    strokes_hist: np.ndarray
    cup_win_hits: np.ndarray
    cutline: np.ndarray
    cutline2: np.ndarray
    playoff_hits: postseason.Hits  # per playoff role: inside its points cut / in its field
    p_mvp_qual_hits: np.ndarray   # earns a Cup spot on the final playoff's result
    p_champ_hits: np.ndarray      # in the championship field (auto bid, perf path or invite)
    drop_dgpt_hits: np.ndarray    # banked DGPT slot fell outside the counted best-N
    drop_major_hits: np.ndarray   # banked major slot fell outside the counted best-N
    roy_hits: np.ndarray          # the top rookie in the final standings
    rookie_hits: np.ndarray       # in their rookie year, by the DGPT's rule


def _apply_caps(banked: _Banked, sim_major: np.ndarray, dgpt_cols: list[np.ndarray],
                jomez_cols: list[np.ndarray], c: int, n: int, t: _Totals, n0: int) -> np.ndarray:
    """Pre-playoff season points under the 2026 per-class caps.

    Best COUNT_DGPT of the DGPT pool, best COUNT_MAJOR majors, all Jomez
    bonus, plus banked playoff points. Also accumulates per-banked-event drop
    odds into `t`: a banked event is dropped when it lands strictly below the
    pool's k-th largest value (one holding the k-th slot still counts). From
    `n0` on nobody has banked anything.
    """
    if n0 < n:
        head = slice(0, n0)
        total = np.zeros((c, n))
        tail = [np.stack([x[:, n0:] for x in cols], axis=2) if cols else np.zeros((c, n - n0, 1)) for cols in
                (dgpt_cols, [sim_major[:, :, m] for m in range(sim_major.shape[2])])]
        total[:, n0:] = (guests.best(tail[0], config.COUNT_DGPT, 0) + guests.best(tail[1], config.COUNT_MAJOR, 0)
                         + sum((x[:, n0:] for x in jomez_cols), np.zeros((c, n - n0))))
        total[:, :n0] = _apply_caps(banked.head(n0), sim_major[:, head], [x[:, head] for x in dgpt_cols],
                                    [x[:, head] for x in jomez_cols], c, n0, t, n0)
        return total
    majors_all = np.concatenate(
        [np.broadcast_to(banked.majors, (c, n, banked.majors.shape[1])), sim_major], axis=2
    )
    sorted_major = -np.sort(-majors_all, axis=2)
    best_major = sorted_major[:, :, : config.COUNT_MAJOR].sum(axis=2)
    dgpt_all = np.concatenate(
        [np.broadcast_to(banked.dgpt, (c, n, banked.max_slots))] + [x[:, :, None] for x in dgpt_cols], axis=2
    )
    sorted_dgpt = -np.sort(-dgpt_all, axis=2)
    best_dgpt = sorted_dgpt[:, :, : config.COUNT_DGPT].sum(axis=2)

    if dgpt_all.shape[2] > config.COUNT_DGPT:
        thr_d = sorted_dgpt[:, :, config.COUNT_DGPT - 1]
        for j in range(banked.max_slots):
            t.drop_dgpt_hits[:n, j] += (banked.dgpt[None, :, j] < thr_d).sum(axis=0)
    if majors_all.shape[2] > config.COUNT_MAJOR:
        thr_m = sorted_major[:, :, config.COUNT_MAJOR - 1]
        for j in range(banked.majors.shape[1]):
            t.drop_major_hits[:n, j] += (banked.majors[None, :, j] < thr_m).sum(axis=0)

    jomez_total = banked.jomez_sum[None, :] + sum(jomez_cols, np.zeros((c, n)))
    return best_dgpt + best_major + jomez_total + banked.playoff_sum[None, :]


def _simulate(n_sims: int, chunk: int, roster: _Roster, banked: _Banked,
              drawer: _Drawer, event_probs: list[np.ndarray], live: _LiveState,
              qual: _Qual, rng: np.random.Generator,
              playin: _Playin | None = None,
              invitationals: list[_Invitational] | None = None, cup_tid: int | None = None,
              absences: availability.Paths | None = None, pool_in: guests.Guests | None = None,
              rookie: rookies.Candidates | None = None) -> _Totals:
    """Draw every remaining event, apply the counting caps, rank the season."""
    n, n0 = roster.n, roster.n0
    k = n - n0
    rtg = drawer.model.at_event(drawer.division, roster.pdga_numbers, roster.draw_ratings, cup_tid)
    invitationals = invitationals or []
    t = _Totals(
        total_pts=np.zeros(n), total_rank=np.zeros(n), in_cut=np.zeros(n), in_field=np.zeros(n), first=np.zeros(n),
        rank_hist=np.zeros((n, MAX_HIST_RANK), dtype=np.int64),
        strokes_hist=np.zeros((n, len(qual.stroke_values) + 1), dtype=np.int64),
        cup_win_hits=np.zeros(n, dtype=np.int64),
        cutline=np.zeros(n_sims),
        cutline2=np.zeros(n_sims),
        playoff_hits=postseason.Hits.zeros(len(qual.playoffs), n),
        p_mvp_qual_hits=np.zeros(n),
        p_champ_hits=np.zeros(n),
        drop_dgpt_hits=np.zeros((n, banked.max_slots)),
        drop_major_hits=np.zeros((n, banked.majors.shape[1])),
        roy_hits=np.zeros(n, dtype=np.int64),
        rookie_hits=np.zeros(n, dtype=np.int64),
    )
    banked_starts = np.array([len(banked.player_events.get(p, ())) for p in roster.pdga_numbers])
    n_sim_majors = sum(1 for i in qual.pre_eis if drawer.remaining[i]["cls"] == "major")
    # The Cup is drawn from its own stream. Taking it off `rng` would shift
    # every later event draw in the chunk and move every published number in
    # the bundle by MC noise; spawning leaves the parent sequence untouched,
    # so adding this column changes nothing that was already on the site.
    cup_rng = rng.spawn(1)[0]
    # And so are the two things that last a season: how good each player really
    # is this year, and when they are out.
    level_rng, out_rng = rng.spawn(2)
    pool_rng = rng.spawn(1)[0]
    stroke_vals = np.array(qual.stroke_values, dtype=float)
    cup_sd = drawer.model.spread(drawer.division, rtg, config.CUP_ROUNDS)
    excluded = set(season.current().postseason.get("invite_exclude_classes") or ())

    def draw(ev_i, plays):
        # a playoff: whoever earned a place and is fit to take it
        return drawer.draw(ev_i, plays & ~out[ev_i] if out else plays, c, rows_ix, first_chunk, levels)

    done = 0
    while done < n_sims:
        c = min(chunk, n_sims - done)
        rows_ix = np.arange(c)[:, None]
        first_chunk = done == 0
        levels = drawer.model.season_levels(level_rng, drawer.division, roster.draw_ratings, c)
        out = {key: guests.widen(o, None, k) for key, o in absences.draw(out_rng, c).items()} if absences else {}
        came = pool_in.draw(pool_rng, c) if pool_in else {}

        # -- every non-playoff event, routed to its counting pool --
        sim_major = np.zeros((c, n, n_sim_majors))
        dgpt_cols, jomez_cols = [], []
        mi = 0
        sim_win = np.zeros((c, n), dtype=bool)  # won a DGPT/Major event this sim
        inv_q = {inv.key: np.broadcast_to(inv.banked, (c, n)).copy() for inv in invitationals}
        played = np.broadcast_to(banked_starts, (c, n)).copy() if rookie else None   # points events
        for ev_i in qual.pre_eis:
            if ev_i in live.data:
                drawn = invited = np.broadcast_to(live.data[ev_i][2], (c, n))
            else:
                drawn = guests.widen(rng.random((c, n0)) < event_probs[ev_i][:n0], came.get(ev_i), k)
                for inv in invitationals:
                    if inv.points and ev_i == inv.ei:
                        # an invited field: everyone qualified plays, nobody else
                        drawn = inv.field_now(inv_q[inv.key])
                invited = drawn
                if out:
                    drawn = drawn & ~out[ev_i]
            if playin is not None and ev_i == playin.ei:
                # the play-in is decided immediately before Worlds and adds
                # its winners to that field (they are drawn with everyone else)
                drawn = drawn | playin.advance(roster.draw_ratings, c, rng)
            pts, place, plays = drawer.draw(ev_i, drawn, c, rows_ix, first_chunk, levels)
            if rookie:
                played += plays
            for inv in invitationals:
                q = inv_q[inv.key]
                if ev_i in inv.winner_eis:
                    q |= (place == 1) & plays
                if ev_i in inv.quals:
                    elig = plays & ~q & ~inv.exempt[None, :]
                    q |= postseason.top_k_by_place(place, elig, inv.quals[ev_i], n)
                if inv.points and ev_i == inv.ei:
                    inv.hits += invited.sum(axis=0)
            cls = drawer.remaining[ev_i]["cls"]
            # a singles DGPT/Major win earns the Cup special invite; Jomez and
            # the doubles championship do not (season spec invite_exclude_classes)
            if cls not in excluded:
                sim_win |= (place == 1) & plays
            # by counting pool, never by an `else` (audit #36): a class this
            # loop does not expect is an error, not DGPT points
            pool = points.POOL_BY_CLS.get(cls)
            if pool == "major":
                sim_major[:, :, mi] = pts
                mi += 1
            elif pool == "jomez":
                jomez_cols.append(pts)
            elif pool == "dgpt":
                dgpt_cols.append(pts)
            else:
                raise season.SeasonError(
                    f"{drawer.remaining[ev_i]['name']}: class {cls!r} drawn outside the playoff ladder")
        for inv in invitationals:
            if not inv.points:
                inv.hits += inv.field_now(inv_q[inv.key]).sum(axis=0)

        base_total = _apply_caps(banked, sim_major, dgpt_cols, jomez_cols, c, n, t, n0)

        # -- the playoffs, in order, each gated on the standings as they stand --
        ladder = postseason.run_ladder(qual.playoffs, base_total, draw, rows_ix, n,
                                       hits=t.playoff_hits)
        sim_win |= ladder.wins

        cut_n = qual.standings_cut
        totals = base_total + sum(ladder.extra, np.zeros((c, n)))
        ranks = _rank_of(totals, rows_ix, n)
        t.total_pts += totals.sum(axis=0)
        t.total_rank += postseason.rank_sum(ranks, totals)
        t.in_cut += (ranks <= cut_n).sum(axis=0)
        t.in_field += (ranks <= FIELD_SIZE[drawer.division]).sum(axis=0)
        t.first += (ranks == 1).sum(axis=0)

        # -- Championship field: auto bid + final-playoff performance + invites --
        auto_bid = ranks <= cut_n
        champ_field = auto_bid.copy()
        perf, _ = postseason.cup_perf(ladder, qual.perf_src, auto_bid, qual.perf_champ, n)
        if perf is not None:
            t.p_mvp_qual_hits += perf.sum(axis=0)
            champ_field |= perf
        # DGPT/Major winners get a special invite (bottom seed) if not already in
        champ_field |= banked.has_win[None, :] | sim_win
        t.p_champ_hits += champ_field.sum(axis=0)

        # -- Rookie of the Year: whoever this season makes a rookie, the one
        # highest in the final table. Counted, never drawn: it cannot move
        # any other number --
        if rookie:
            for k_po, po in enumerate(qual.playoffs):
                if po.ei is not None:      # a banked playoff is in banked_starts
                    played += ladder.plays[k_po]
            elig = rookie.eligible(played, champ_field)
            t.rookie_hits += elig.sum(axis=0)
            race = np.where(elig & (totals > 0), ranks, n + 1)
            top = race.argmin(axis=1)
            t.roy_hits += np.bincount(top[race[np.arange(c), top] <= n], minlength=n)

        # -- Cup starting strokes: the seed ladder applied to the final table --
        # Everyone in the field tees off on a score set by their World
        # Standings position; past the ladder they are a bottom seed at even,
        # which is where the wildcards and the winner's invites sit. The last
        # bucket is "not in the field at all", so each player's row sums to
        # n_sims and the app can draw missing the Cup next to starting in it.
        nb = len(qual.stroke_values) + 1
        depth = qual.stroke_bucket.shape[0]
        seed_bucket = qual.stroke_bucket[np.minimum(ranks, depth) - 1]
        bucket = np.where(champ_field, seed_bucket, nb - 1)
        flat_s = bucket + (np.arange(n) * nb)[None, :]
        t.strokes_hist += np.bincount(flat_s.ravel(), minlength=n * nb).reshape(n, nb)

        # -- and the Cup itself: four rounds, started on those strokes --
        # The only event the model plays out purely to see who wins it, since
        # it awards no points. Same score model as every other event (ratings
        # against the field average, event-level noise over four rounds), with
        # the seed advantage added to the total: a stroke of head start is
        # exactly a stroke, which is what makes the ladder worth simulating
        # rather than assuming the best player wins.
        # Someone out injured keeps the place they earned (p_champ, the seed)
        # and does not tee off.
        if availability.CUP in out:
            champ_field = champ_field & ~out[availability.CUP]
        fcnt = champ_field.sum(axis=1)
        favg = np.where(fcnt > 0, (champ_field * rtg[None, :]).sum(axis=1) / np.maximum(fcnt, 1), 1000.0)
        cup_mu = drawer.model.expected(drawer.division, rtg[None, :], favg[:, None], config.CUP_ROUNDS)
        cup_total = scoremodel.scores(cup_rng, (c, n), cup_mu, cup_sd, levels, config.CUP_ROUNDS,
                                      drawer.model.lean(drawer.division)) + stroke_vals[seed_bucket]
        cup_total = np.where(champ_field, cup_total, np.inf)
        # A sim with nobody in the field has no winner to credit; argmin would
        # hand it to row 0 on an all-inf row.
        held = fcnt > 0
        t.cup_win_hits += np.bincount(cup_total.argmin(axis=1)[held], minlength=n)

        sorted_totals = -np.sort(-totals, axis=1)
        # A division can hold fewer players than there are qualifying spots
        # (a small early-season FPO field). Then everyone is in: the last
        # filled spot is the lowest-ranked player, and there is no first spot
        # outside the cut for cutline2 to report.
        t.cutline[done : done + c] = sorted_totals[:, min(cut_n, n) - 1]
        t.cutline2[done : done + c] = sorted_totals[:, cut_n] if n > cut_n else 0.0
        capped = np.minimum(ranks, MAX_HIST_RANK)  # one bincount for all players
        stride = MAX_HIST_RANK + 1
        flat = capped + (np.arange(n) * stride)[None, :]
        t.rank_hist += np.bincount(flat.ravel(), minlength=n * stride).reshape(n, stride)[:, 1:]
        done += c

    return t


# ------------------------------------------------------ live projections

def _live_projections(drawer: _Drawer, roster: _Roster, live: _LiveState,
                      remaining: list[dict], curves: dict[int, np.ndarray],
                      division: str, doubles: _Doubles) -> dict[int, dict]:
    """Per-player finish + points distribution for each event in progress."""
    model = drawer.model
    live_stats: dict[int, dict] = {}
    places = np.arange(1, LIVE_CAP + 1)
    PRE_DRAWS = 4000
    rng_pre = np.random.default_rng(11)
    for ev_i, hist in drawer.place_hist.items():
        tid = remaining[ev_i]["tournament_id"]
        rtg = drawer.ratings[ev_i]
        cur, rem, in_field, favg_live = live.data[ev_i]
        cv = curves[tid]
        pts_by_place = np.zeros(LIVE_CAP)
        m = min(LIVE_CAP, len(cv) - 1)
        pts_by_place[:m] = cv[1 : 1 + m]
        v_asc = pts_by_place[::-1]
        # One shared draw of the field's pre-event scores, reused for every
        # player's "what did we expect of them here?" baseline. Whole rounds,
        # not remaining holes: this is the projection as it stood at tee-off.
        #
        # The unit of competition, at the doubles championship, is the TEAM:
        # the place histogram holds team places and the points curve is
        # indexed by them, so a baseline drawn player-against-player would be
        # compared against twice as many opponents as there are teams and land
        # at roughly double the place — reading the pre-event expectation off
        # the team curve at the wrong depth.
        ev_rounds = drawer.events_meta[ev_i]["rounds"]
        unit_rtg, opp_r = rtg, rtg[in_field]
        if ev_i == doubles.ei and doubles.staged:
            t_in = np.array([any(in_field[i] for i in m) for m in doubles.teams], dtype=bool)
            opp_r = doubles.team_ratings[t_in]
            unit_rtg = np.array([
                doubles.team_ratings[doubles.team_of[j]] if j in doubles.team_of else rtg[j]
                for j in range(roster.n)
            ])
        # for singles this is exactly favg_live; for doubles, the team average
        favg_unit = float(opp_r.mean()) if len(opp_r) else favg_live
        pre_sd, lean = model.flat_spread(ev_rounds), model.lean(division, remaining[ev_i]["cls"])
        opp_draws = scoremodel.scores(rng_pre, (PRE_DRAWS, len(opp_r)),
                                      model.expected(division, opp_r, favg_unit, ev_rounds), pre_sd, skew=lean)
        per: dict[int, dict] = {}
        for j in range(roster.n):
            if not in_field[j]:
                continue
            w = hist[j]
            tot = int(w.sum())
            if tot == 0:
                continue
            cum = np.cumsum(w[::-1])

            def q(f: float, cum=cum, tot=tot) -> float:
                return float(v_asc[min(int(np.searchsorted(cum, f * tot)), LIVE_CAP - 1)])

            # pre-event expectation: what this player's rating alone projected
            # against this field, ignoring the score so far. Comparing it to
            # mean_pts is the over/under-performing story the day tracker tells.
            pre_mu = model.expected(division, unit_rtg[j], favg_unit, ev_rounds)
            pre_scores = scoremodel.scores(rng_pre, (PRE_DRAWS,), pre_mu, pre_sd, skew=lean)
            beat = (opp_draws < pre_scores[:, None]).sum(axis=1)
            pre_place = np.clip(beat + 1, 1, LIVE_CAP)
            per[roster.pdga_numbers[j]] = {
                "cur": round(float(cur[j]), 1),
                "rem": round(float(rem[j]), 2),
                "thru": live.thru.get(ev_i, {}).get(j, 0),  # holes played
                "place": live.place.get(ev_i, {}).get(j),   # current standing
                "win": round(float(w[0] / tot), 4),
                "mean_place": round(float((places * w).sum() / tot), 1),
                "place_q": place_quantiles(w),   # not exported (export.py)
                "mean_pts": round(float((pts_by_place * w).sum() / tot), 1),
                "pre_place": int(np.median(pre_place)),
                "pre_pts": round(float(np.median(pts_by_place[pre_place - 1])), 1),
                "p10": q(0.10), "p50": q(0.50), "p90": q(0.90),
            }
        live_stats[tid] = per
    return live_stats


# ------------------------------------------------------------------- run

def _live_cup(division: str, roster: _Roster, sched: list[dict],
              n_sims: int, cup_tid: int | None = None) -> "sideodds.CupLive | None":
    """The Powerball Cup in progress, from its real scores.

    `_simulate` plays the Cup from scratch at the end of every simulated
    season, which is the right answer until it tees off and the wrong one
    after: it never reads the scoreboard, so through all four rounds the Win
    Cup column sat on its pre-event number and the Event odds tab, which only
    hears about events in `remaining`, had nothing to draw (2026-10-15). Once
    it is live, the field is set and only the tournament is left, so it is the
    remaining-holes model over the live field with each seed's head start
    (sideodds.cup_stats) — and that replaces the season draw's answer.

    A side panel like asis.run: a failure here keeps the season draw's Cup
    odds and is printed as a warning, never raised.
    """
    # Live, or finished: once it is over the scoreboard is the result, and
    # handing the column back to the season draw would republish pre-event
    # odds for a Cup somebody has already won.
    # The Cup is the `championship` role (season.roles), not 2026's id: keyed
    # on the id, the 2027 Cup would never have gone live (audit #39).
    live = {r["tournament_id"] for r in schedule.live_events(sched)}
    if cup_tid is None or not any(
            r["tournament_id"] == cup_tid and r[division.lower()]
            and (r["tournament_id"] in live or r["completed"]) for r in sched):
        return None
    try:
        ranks = {r["pdga_number"]: r["rank"] for r in roster.table if r.get("points")}
        cup = sideodds.cup_stats(division, ranks, n_sims=n_sims, tid=cup_tid)
    except Exception as e:  # noqa: BLE001 - see docstring
        print(f"::warning::{division} live Cup odds skipped ({type(e).__name__}: {e})")
        return None
    if cup is None:
        return None
    print(f"  {division} Cup live: {len(cup.stats)} players; starting strokes {cup.how}")
    if cup.unrated:
        print(f"  {division} Cup: unrated, played at the field's lowest rating: {', '.join(cup.unrated)}")
    return cup


def _major_tids(spec: season.Spec, sched: list[dict], division: str) -> set[int]:
    """The division's majors: the 2026 allowlist, or (calendar-built seasons)
    every `major`-class row the division plays — four MPO in 2027 with the
    USDGC, four FPO with the USWDGC."""
    if spec.mode == "pdga_listing":
        return config.MAJOR_TIDS_MPO if division == "MPO" else config.MAJOR_TIDS_FPO
    return {r["tournament_id"] for r in sched
            if r["cls"] == "major" and r[division.lower()]
            and (division == "MPO" or r.get("fpo_points", True))}


def run(division: str, n_sims: int = DEFAULT_SIMS, seed: int | None = 2026,
        chunk: int = 500, ctx: context.Context | None = None) -> SimResult:
    """Simulate the rest of the season for one division.

    `ctx` is the refresh's shared view of the schedule and standings; without
    one, they are read from disk.
    """
    rng = np.random.default_rng(seed)
    spec = season.current()
    ctx = ctx or context.Context.from_disk()
    sched = ctx.schedule
    roles = ctx.roles   # raises if the schedule does not fit the spec
    major_tids = _major_tids(spec, sched, division)
    prior_season = (spec.raw.get("participation") or {}).get("prior_season")
    prior = priorseason.load(prior_season, division) if prior_season else []

    roster = _build_roster(division, sched, prior, ctx.standings(division))
    if roster.n == 0:
        # Distinct from a small division, which simulates fine. Zero means
        # standings.compute returned nothing AND every remaining event's
        # registration roster was empty (AND there is no prior season to
        # start from) — every source dark at once, which is an outage rather
        # than a season state. Fail loudly here: the alternative is publishing
        # an empty division to a live page, and a blank forecast that looks
        # deliberate is worse than a red run.
        raise ValueError(
            f"{division}: no players with a known rating — standings are empty "
            "and no remaining event returned a registration roster"
        )
    cls_by_tid = {r["tournament_id"]: r["cls"] for r in sched}
    banked = _split_banked(roster, division, major_tids, cls_by_tid)
    remaining = _remaining_events(sched, division)
    event_probs, absences = _attendance_probs(sched, roster, remaining, division, banked.player_events,
                                              prior, _prior_rows(prior_season))
    curves = {row["tournament_id"]: _curve_vector(division, row["cls"], roster.n) for row in remaining}
    doubles = _build_doubles(remaining, roster, event_probs, division)
    live = _load_live_state(
        remaining, roster, ctx.live_tids, division, doubles,
    )
    qual = _build_qual(remaining, division, roster, roles, sched)
    worlds = roles.events.get("worlds")
    playin = _build_playin(remaining, roster, division, event_probs,
                           worlds["tournament_id"] if worlds else None)
    invitationals = _build_invitationals(spec, sched, remaining, roster, division, roles)

    events_meta = [
        {
            "tid": row["tournament_id"], "name": row["name"], "cls": row["cls"],
            "start_date": row["start_date"],
            # PDGA's own round count where it has staged the event, the
            # per-class constant where it has not. These used to be able to
            # disagree: live_field derives `rem` from the event's real round
            # plan while everything else assumed the constant, so at Pro Worlds
            # the remaining-holes model measured a five-round event and the
            # projection beside it measured a four-round one.
            "rounds": live_api.event_rounds(row["tournament_id"]) or getattr(config, "DEFAULT_ROUNDS", ROUNDS).get(row["cls"], 3),
            "is_major": row["tournament_id"] in major_tids,
            "field_avg_rating": 0.0, "opp_score_sd": 0.0, "field_size": 0.0,
            # calendar-built seasons only: the calendar's short name, and
            # whether the PDGA has created the event yet
            **({"short": row["short_name"]} if row.get("short_name") else {}),
            **({"placeholder": True} if row.get("placeholder") else {}),
        }
        for row in remaining
    ]
    drawer = _Drawer(division, roster, remaining, curves, doubles, live, rng, events_meta)

    cup_tid = roles.championship["tournament_id"] if roles.championship else None
    rookie = rookies.candidates(division, roster.table)
    t = _simulate(n_sims, chunk, roster, banked, drawer, event_probs, live, qual, rng, playin,
                  invitationals, cup_tid, absences,
                  _pool_guests(roster, division, sched, remaining, prior_season) if prior else None, rookie)

    # per-banked-event P(dropped by season end); playoff/jomez never drop
    p_drop: list[dict[int, float]] = [{} for _ in range(roster.n)]
    for i in range(roster.n):
        for j, tid in enumerate(banked.dgpt_tids[i]):
            p_drop[i][tid] = round(float(t.drop_dgpt_hits[i, j] / n_sims), 4)
        for j, tid in enumerate(banked.major_tids[i]):
            p_drop[i][tid] = round(float(t.drop_major_hits[i, j] / n_sims), 4)

    live_stats = _live_projections(drawer, roster, live, remaining, curves, division, doubles)
    p_cup_win = t.cup_win_hits / n_sims
    cup = _live_cup(division, roster, sched, n_sims, cup_tid)
    if cup is not None:
        live_stats[cup_tid] = cup.stats
        p_cup_win = np.array([cup.stats.get(p, {}).get("win", 0.0) for p in roster.pdga_numbers])

    cut = STANDINGS_CUT[division]
    fsz = FIELD_SIZE[division]
    zeros = np.zeros(roster.n)
    no_list = np.zeros(roster.n, dtype=bool)
    playoffs = []
    for k, (po, row, ps) in enumerate(zip(qual.playoffs, qual.rows, spec.playoffs)):
        playoffs.append({
            "role": po.role, "legacy": ps.get("legacy"), "tid": row["tournament_id"],
            "name": row["name"], "short": ps.get("short") or row.get("short_name") or row["name"],
            "start": row["start_date"], "end": row["end_date"],
            "completed": bool(row["completed"]), "placeholder": bool(row.get("placeholder")),
            "cut": po.cut, "fill": po.fill,
            "perf_from": spec.playoffs[po.perf_from]["role"] if po.perf_from is not None else None,
            "perf_spots": po.perf_spots,
            "p_cut": t.playoff_hits.cut[k] / n_sims,
            "p_field": t.playoff_hits.field[k] / n_sims,
            "reg": po.reg if po.reg is not None else no_list,
            "signups": int(po.reg.sum()) if po.reg is not None else 0,
            "final": po.final,
        })
    by_legacy = {p["legacy"]: p for p in playoffs if p.get("legacy")}

    def legacy(name: str, key: str, default):
        p = by_legacy.get(name)
        return p[key] if p is not None else default

    championship = {
        "tid": cup_tid, "name": roles.championship["name"] if roles.championship else None,
        "short": spec.championship.get("short"),
        "perf_from": spec.championship.get("perf_from"),
        "cut": cut, "field_size": fsz, "rounds": config.CUP_ROUNDS,
    }
    return SimResult(
        division=division,
        n_sims=n_sims,
        names=[r["name"] for r in roster.table],
        pdga_numbers=roster.pdga_numbers,
        ratings=list(roster.player_ratings),
        current_points=[r["points"] for r in roster.table],
        current_rank=[r["rank"] for r in roster.table],
        mean_points=t.total_pts / n_sims,
        mean_rank=t.total_rank / n_sims,
        p_cut=t.in_cut / n_sims,
        p_field=t.in_field / n_sims,
        p_first=t.first / n_sims,
        p_gmc=legacy("gmc", "p_cut", zeros),
        p_mvp=legacy("mvp", "p_cut", zeros),
        p_gmc_field=legacy("gmc", "p_field", zeros),
        p_mvp_field=legacy("mvp", "p_field", zeros),
        p_mvp_qual=t.p_mvp_qual_hits / n_sims,
        p_champ=t.p_champ_hits / n_sims,
        p_playin=(playin.hits / n_sims) if playin else np.zeros(roster.n),
        reg_gmc=legacy("gmc", "reg", no_list),
        reg_mvp=legacy("mvp", "reg", no_list),
        gmc_final=legacy("gmc", "final", False),
        mvp_final=legacy("mvp", "final", False),
        rank_hist=t.rank_hist,
        strokes_hist=t.strokes_hist,
        stroke_values=qual.stroke_values,
        p_cup_win=p_cup_win,
        cutline=t.cutline,
        cutline2=t.cutline2,
        att_probs=(att := drawer.att_count / n_sims),
        # certain to play, or listed and only an injury away from it
        registered=(att >= 0.999) | (np.array(event_probs).reshape(att.shape) >= 0.999) & (att > 0.5),
        events_meta=events_meta,
        banked=[
            [(tid, pts, tid in major_tids, place, p_drop[i].get(tid, 0.0)) for tid, pts, place, _ in r["events"]]
            for i, r in enumerate(roster.table)
        ],
        live_stats=live_stats,
        dbl_info=doubles.info,
        as_is=asis.run(division, roster.table, sched, cut, fsz),
        playoffs=playoffs,
        championship=championship,
        invites={inv.key: inv.hits / n_sims for inv in invitationals},
        invite_meta={inv.key: {"label": inv.label, "tid": inv.tid, "points": inv.points,
                               "unmodelled": inv.unmodelled,
                               "exempt": int(inv.exempt.sum()), "signups": int(inv.reg.sum())
                               if inv.reg is not None else 0, "field_set": inv.final}
                     for inv in invitationals},
        preseason=not any(r["completed"] for r in sched if r[division.lower()]),
        prior={r["pdga_number"]: {"rank": r["rank"], "points": r["points"]} for r in prior},
        model_ratings=list(roster.draw_ratings) if scoremodel.LIVE.moves_ratings else None,
        course_shift=np.array([r - roster.draw_ratings for r in drawer.ratings]).reshape(-1, roster.n)
        if scoremodel.LIVE.signals is not None else None,
        n0=roster.n0,
        p_roy=t.roy_hits / n_sims if rookie else None,
        p_rookie=t.rookie_hits / n_sims if rookie else None,
        rookie_card=rookie.card if rookie else None,
        rookie_before=rookie.starts if rookie else None,
    )


def write_csv(res: SimResult) -> None:
    out_dir = config.REPO_ROOT / "results" / str(config.SEASON)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"projections_{res.division.lower()}.csv"
    order = np.argsort(-res.p_cut, kind="stable")
    cut = STANDINGS_CUT[res.division]
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "name", "pdga_number", "rating", "current_rank", "current_points",
            "mean_final_points", "mean_final_rank", f"p_top{cut}_standings",
            f"p_top{FIELD_SIZE[res.division]}", "p_no1_seed",
        ])
        for i in order:
            w.writerow([
                res.names[i], res.pdga_numbers[i], res.ratings[i],
                res.current_rank[i], res.current_points[i],
                round(float(res.mean_points[i]), 1), round(float(res.mean_rank[i]), 1),
                round(float(res.p_cut[i]), 4), round(float(res.p_field[i]), 4),
                round(float(res.p_first[i]), 4),
            ])
    print(f"wrote {out}")
