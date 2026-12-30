"""The 2027 EuroTour projection: a standings race for 2028 Tour Cards.

Played on the DGPT projection's own simulated seasons (project.run), one for
one. The two tours share three events and most of their best players, and the
cards depend on both: a European who earns a Full Tour Card on the DGPT passes
their place in the EuroTour standings down to the next player. So a `Feed`
carries over from each DGPT season, for everyone in it:

    the season they are having (scoremodel.Levels)
    whether they earned a Full Tour Card there
    the EuroTour weeks they were out, or at a US stop
    their scores at the three shared events

and only what is left is drawn here: the EuroTour's own events, and the
Europeans who are not in the DGPT standings at all (dgpt/eurofield.py).

Who gets a card is data/tourcards_2028/rules.json, as published:

    Full Tour Card   the first 6 MPO / 3 FPO in the standings without one
    EuroTour Card    the next 24 / 12
    neither          anyone who starts no EuroTour A-Tier
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np

from . import eurofield, fields, pool, postseason, project, scoremodel, season2027, tourcards, whatif

# Smallest country field the model will call a national championship. Below
# it, the players are pooled into a regional one — see national_fields.
MIN_NATIONAL = 4


# ------------------------------------------------ what a DGPT season hands over

@dataclass
class Chunk:
    """A batch of DGPT seasons. Players: `all` of that table, or `eu`, the
    Europeans in it."""
    level: np.ndarray | None               # (sims, eu) strokes a round
    card: np.ndarray                       # (sims, eu) earned a Full Tour Card
    card_else: np.ndarray                  # ... without a finish at a shared event
    card_apart: np.ndarray                 # ... or any points from one
    away: dict[int, np.ndarray]            # EuroTour event -> (sims, eu) out, or at a US stop
    scores: dict[int, np.ndarray]          # shared event -> (sims, all), inf for not playing


class Feed:
    """Collects the Chunks of one DGPT projection."""

    def __init__(self, division: str, evs: list[season2027.Event], roster: list[dict],
                 drawer: "project._Drawer") -> None:
        countries = pool.countries()
        self.division = division
        self.pdga = [r["pdga_number"] for r in roster]
        self.eu = np.array([i for i, n in enumerate(self.pdga)
                            if countries.get(n, "") in fields.EU_COUNTRIES], dtype=int)
        self.roster = [roster[i] for i in self.eu]
        self.rating = drawer.rtg
        self.at = {e.event_id: drawer.at[i] for i, e in enumerate(evs) if e.on("eurotour")}
        self.chunks: list[Chunk] = []
        self.gone = np.zeros(len(roster))       # P(out all season)

        self._evs = evs
        self._rules = season2027.CARD_RULES
        self._held = np.isin(self.pdga, list(tourcards.load_facts(division)["championship"][str(self._rules["championship_held"])]))
        # a EuroTour week: the DGPT stop nearest in time says who is out, and
        # one the same weekend keeps its players away
        self._near: dict[int, int] = {}
        self._clash: dict[int, list[int]] = {}
        for e in season2027.load():
            if e.tour != "eurotour" or not e.plays(division):
                continue
            day = dt.date.fromisoformat(e.start_date)
            self._near[e.event_id] = min(range(len(evs)), key=lambda i: abs(
                (dt.date.fromisoformat(evs[i].start_date) - day).days))
            self._clash[e.event_id] = [i for i, d in enumerate(evs)
                                       if d.start_date <= e.end_date and d.end_date >= e.start_date]
        self._watched = {i for v in self._clash.values() for i in v}
        self._start()

    def _start(self) -> None:
        self._card = self._shared = None
        self._plays: dict[int, np.ndarray] = {}
        self._scores: dict[int, np.ndarray] = {}

    def event(self, ei: int, plays: np.ndarray, place: np.ndarray, scores: np.ndarray) -> None:
        """One event of the batch being drawn."""
        ev = self._evs[ei]
        if self._card is None:
            self._card, self._shared = np.zeros(plays.shape, dtype=bool), np.zeros(plays.shape, dtype=bool)
        top = self._rules["finish"].get(ev.cls)
        if top:
            done = plays & (place <= top[self.division])
            if ev.tour == "both":
                self._shared |= done
            else:
                self._card |= done
        if ei in self._watched:
            self._plays[ei] = plays[:, self.eu]
        if ev.tour == "both":
            self._scores[ev.event_id] = np.where(plays, scores, np.inf).astype(np.float32)

    def season(self, ranks: np.ndarray, cup: np.ndarray, out: dict, levels,
               totals: np.ndarray, apart: np.ndarray) -> None:
        """The batch is played out: `ranks` and `totals` in the final World
        Standings, `cup` who teed off there, `apart` (sims, eu) the totals the
        Europeans would have without the shared events."""
        last = min(self._rules["world_standings"][self.division], totals.shape[1])
        finish = self._card | self._held
        card = finish | cup | ((ranks <= last) & (totals > 0))
        line = -np.partition(-totals, last - 1, axis=1)[:, last - 1, None]
        eu, none = self.eu, np.zeros((len(ranks), self.eu.size), dtype=bool)
        away = {}
        for tid, near in self._near.items():
            gone = out[near][:, eu].copy() if out else none.copy()
            for i in self._clash[tid]:
                gone |= self._plays[i]
            away[tid] = gone
        self.chunks.append(Chunk(None if levels is None else levels.draw[:, eu].astype(np.float32),
                                 (card | self._shared)[:, eu], card[:, eu],
                                 finish[:, eu] | ((apart >= line) & (apart > 0)), away, self._scores))
        self._start()


# ------------------------------------------------------------------ the field

def roster(feed: Feed) -> list[dict]:
    """The Europeans in last season's World Standings, then the ones who played
    in Europe without getting there. Each row has a `country`."""
    countries = pool.countries()
    known = [{**r, "country": countries[r["pdga_number"]]} for r in feed.roster]
    return known + eurofield.newcomers(season2027.SEASON - 1, feed.division, set(feed.pdga))


def national_fields(country: list[str]) -> list[np.ndarray]:
    """Split the table into the fields the championship weekend would play.

    One per country, except that a federation with almost nobody here does not
    get one: a lone player would win a national title in every simulated
    season. Those are pooled into one regional field, the announcement's own
    second category ("national and regional championships").
    """
    by: dict[str, list[int]] = {}
    for i, cc in enumerate(country):
        if cc:
            by.setdefault(cc, []).append(i)
    national = [v for v in by.values() if len(v) >= MIN_NATIONAL]
    regional = sorted(i for v in by.values() if len(v) < MIN_NATIONAL for i in v)
    if len(regional) > 1:
        national.append(regional)
    return [np.array(v) for v in national]


# ------------------------------------------------------------------ the cards

@dataclass
class Bands:
    """Who takes a card, season by season, and what each band took."""
    n: int
    full_n: int
    card_n: int
    full: np.ndarray = field(init=False)        # by either road
    dgpt: np.ndarray = field(init=False)        # by the DGPT's
    card: np.ndarray = field(init=False)
    depth: np.ndarray = field(init=False)       # places the last Full and last EuroTour Card went to, summed

    def __post_init__(self) -> None:
        self.full, self.dgpt, self.card = (np.zeros(self.n) for _ in range(3))
        self.depth = np.zeros(2)
        self._at: list[np.ndarray] = []

    def add(self, totals: np.ndarray, ranks: np.ndarray, eligible: np.ndarray,
            has_full: np.ndarray) -> None:
        """`eligible`: started an A-Tier. `has_full`: a Full Tour Card already."""
        n, last = self.n, self.full_n + self.card_n
        pool = eligible & ~has_full & (totals > 0)
        line = np.where(pool, totals, -1.0)
        order = np.argsort(-line, axis=1, kind="stable")
        place = np.empty_like(order)
        np.put_along_axis(place, order, np.arange(1, n + 1)[None, :], axis=1)
        won, second = pool & (place <= self.full_n), pool & (place > self.full_n) & (place <= last)
        self.full += (has_full | won).sum(axis=0)
        self.dgpt += has_full.sum(axis=0)
        self.card += second.sum(axis=0)
        for i, held in enumerate((won, second)):
            self.depth[i] += np.where(held, ranks, 0).max(axis=1).sum()
        top = np.concatenate([-np.sort(-totals, axis=1)[:, :2],
                              np.maximum(np.take_along_axis(line, order, axis=1), 0.0),
                              np.zeros((len(line), last + 1))], axis=1)     # past the table: no points
        self._at.append(top[:, [0, 1, self.full_n + 1, self.full_n + 2, last + 1, last + 2]])

    def lines(self) -> dict[str, list[list[float]]]:
        """Per band, the points at its last place and at the next one down, as
        the quantiles whatif.py ships: which of the two a player has to beat
        depends on whether they hold one of the places (docs/js/sim.js)."""
        at = np.concatenate(self._at)
        return {band: [whatif._quantiles(at[:, 2 * i + j]) for j in (0, 1)]
                for i, band in enumerate(("first", "full", "any"))}


# -------------------------------------------------------------------- the run

def run(division: str, feed: Feed, seed: int | None = 2027) -> "project.ProjResult":
    spec, model = season2027.EUROTOUR, scoremodel.LIVE
    rows = roster(feed)
    n, m = len(rows), feed.eu.size            # the first m are in the DGPT table
    if n == 0:
        raise ValueError(f"{spec.label} {division}: nobody eligible for the table")
    pdga, country = [r["pdga_number"] for r in rows], [r["country"] for r in rows]
    official = np.array([float(r["rating"]) for r in rows])
    rtg = np.concatenate([feed.rating[feed.eu], model.ratings(division, pdga[m:], official[m:])])
    new = slice(m, n)

    evs = [e for e in season2027.load() if e.on(spec.tour) and e.plays(division)]
    at = [model.at_event(division, pdga, rtg, e.event_id) for e in evs]
    n_all = len(feed.pdga)
    depth = n_all + n - m                     # the most people an event can have
    curves = [project._curve_vector(division, e, spec.tour, depth) for e in evs]
    groups = national_fields(country)
    in_group = np.zeros(n, dtype=bool)
    for ix in groups:
        in_group[ix] = True

    there = eurofield.seen(season2027.SEASON - 1, division)
    who = eurofield.Field(season2027.SEASON - 1, division, pdga, official, country,
                          new=np.array([bool(r.get("pool")) and r["pdga_number"] not in there for r in rows]))
    n_sims = sum(len(c.card) for c in feed.chunks)
    chance = []
    for e in evs:
        p = who.chance(e.cls, e.country)
        if e.tour != "both" and m:            # free that week, so likelier to come than overall
            away = sum(c.away[e.event_id].sum(axis=0) for c in feed.chunks) / n_sims
            p[:m] = np.minimum(p[:m] / np.maximum(1 - away, 1e-9), 1.0)
        chance.append(p)

    rules = season2027.CARD_RULES
    cards = season2027.ET_CARDS[division]
    bands = Bands(n, cards["full"], cards["card"])
    # the last card goes to about 56th MPO / 31st FPO, and the picture has to reach past it
    acc = project._Accumulators(n, n_sims, None, min(n, 5 * (cards["full"] + cards["card"]) // 2))
    att = np.zeros((len(evs), n))
    others = {i: np.zeros(n_all) for i, e in enumerate(evs) if e.tour == "both"}
    rng = np.random.default_rng(seed)
    level_rng = rng.spawn(1)[0]

    for was in feed.chunks:
        c = len(was.card)
        rows_ix = np.arange(c)[:, None]
        levels = None
        if was.level is not None:
            fresh = model.season_levels(level_rng, division, rtg, c)
            fresh.draw[:, :m] = was.level
            levels = fresh
        has_full = np.zeros((c, n), dtype=bool)
        has_full[:, :m] = was.card
        eligible = np.zeros((c, n), dtype=bool)
        cols: dict[str, list[np.ndarray]] = {}
        for ei, e in enumerate(evs):
            plays = rng.random((c, n)) < chance[ei]
            if e.tour == "both":
                there = was.scores[e.event_id]
                came = np.isfinite(there)
                plays[:, :m] = came[:, feed.eu]
                others[ei] += came.sum(axis=0)
                # measured against the field the DGPT season had
                field_avg = (came * feed.at[e.event_id]).sum(axis=1) / np.maximum(came.sum(axis=1), 1)
                ours = _scores(rng, division, at[ei], field_avg, e.rounds, levels, c, new)
                full = np.concatenate([there, np.where(plays[:, new], ours, np.inf)], axis=1)
                place = postseason.rank_of(-full, rows_ix, full.shape[1])[:, np.r_[feed.eu, n_all:depth]]
                top = rules["finish"].get(e.cls)
                if top:       # those in the DGPT table had this counted there
                    has_full[:, new] |= plays[:, new] & (place[:, new] <= top[division])
            else:
                plays[:, :m] &= ~was.away[e.event_id]
                if e.cls == "et_nat":
                    plays &= in_group
                field_avg = (plays * at[ei]).sum(axis=1) / np.maximum(plays.sum(axis=1), 1)
                scores = np.where(plays, _scores(rng, division, at[ei], field_avg, e.rounds, levels, c, slice(0, n)), np.inf)
                if e.cls == "et_nat":
                    place = np.full((c, n), depth + 1)
                    for ix in groups:         # a title in each
                        place[:, ix] = postseason.rank_of(-scores[:, ix], rows_ix, ix.size)
                else:
                    place = postseason.rank_of(-scores, rows_ix, n)
                    eligible |= plays & (e.cls == "et_a")
            att[ei] += plays.sum(axis=0)
            cols.setdefault(project._pool_of(spec, e), []).append(np.where(plays, curves[ei][place], 0.0))
        totals = project._pool_total(cols, spec, c, n)
        ranks = project._rank_and_record(totals, acc, rows_ix, n)
        bands.add(totals, ranks, eligible, has_full)

    att /= n_sims
    outside = {}
    for ei, starts in others.items():
        starts[feed.eu] = 0.0
        outside[ei] = (feed.at[evs[ei].event_id], starts / n_sims)
    meta = []
    for ei, e in enumerate(evs):
        listed = float(att[ei].sum())
        meta.append({
            "id": e.event_id, "name": e.name, "short": e.short_name, "loc": e.location,
            "cls": e.cls, "tour": e.tour, "start": e.start_date, "end": e.end_date, "rounds": e.rounds,
            "field_size": round(listed + (float(outside[ei][1].sum()) if ei in outside else 0.0), 1),
            "field_listed": round(listed, 1),
            "field_avg_rating": round(float(np.average(at[ei], weights=att[ei])), 1) if listed else 0.0,
            "pool": project._pool_of(spec, e) or "", "et_cat": e.et_cat})
    zeros = np.zeros(n)

    def over(name: str) -> np.ndarray:
        """A Chunk's share of seasons; nobody new to the DGPT has one."""
        return np.concatenate([sum(getattr(x, name).sum(axis=0) for x in feed.chunks) / n_sims, np.zeros(n - m)])

    return project.ProjResult(
        spec=spec, division=division, n_sims=n_sims,
        names=[r["name"] for r in rows], pdga_numbers=pdga, countries=country,
        ratings=official, model_ratings=rtg if model.moves_ratings else None,
        rank_2026=[r["rank"] for r in rows], points_2026=[r["points"] for r in rows],
        mean_points=acc.total_pts / n_sims, mean_rank=acc.total_rank / n_sims, p_first=acc.first / n_sims,
        rank_hist=acc.rank_hist, hist_depth=acc.depth, att_probs=att, events_meta=meta,
        p_cut=zeros, p_perf=zeros, p_champ=zeros, p_play1=zeros, p_play2=zeros, p_cup_win=zeros,
        strokes_hist=acc.strokes, stroke_values=(),
        p_full=bands.full / n_sims, p_card=bands.card / n_sims,
        p_dgpt=bands.dgpt / n_sims, p_dgpt_else=over("card_else"), p_dgpt_apart=over("card_apart"),
        card_depth=tuple(float(x) for x in bands.depth / n_sims),
        gone=np.concatenate([feed.gone[feed.eu], np.zeros(n - m)]),
        lines=bands.lines(), course_shift=np.array([a - rtg for a in at]), groups=groups, outside=outside,
    )


def _scores(rng, division, rtg, field_avg, rounds, levels, c, part: slice) -> np.ndarray:
    """(c, len(part)) event totals of a slice of the table."""
    model, r = scoremodel.LIVE, rtg[part]
    own = None if levels is None else scoremodel.Levels(levels.sd[part], levels.draw[:, part])
    return scoremodel.scores(rng, (c, r.size), model.expected(division, r[None, :], field_avg[:, None], rounds),
                             model.spread(division, r, rounds), own, rounds, model.lean(division))
