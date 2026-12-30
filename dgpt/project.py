"""Forecast a season that has not started yet.

`simulate.py` forecasts 2026: it has banked results, live scores, published
registration lists and real qualification waves, and most of its complexity
exists to respect them. None of that exists for 2027. What is left when you
take it all away is the part that was always the model — ratings in, scores
out, points off a curve, caps applied, standings ranked — run over a schedule
instead of over the remainder of one.

So this is that part, and only that part: every player starts on zero, every
field is drawn from participation rates, and nothing is ever locked in. It is
deliberately a separate module rather than a mode of `simulate.run`. The 2026
forecast is the site's product and updates every fifteen minutes during play;
threading a "no results yet" flag through its live-scoring, doubles-pairing
and signup-list paths would put an experimental tab's bugs in its way.

What it does share is the parts that must not fork: the score model
(`scoremodel.LIVE`), the points curves
(`points.base_curves`), the participation model (`fields.participation_rates`)
and the ranking helpers. If the calibration moves, both forecasts move.

Two tours run through it, described by `season2027.TourSpec`:

    DGPT      a full season plus the postseason — playoff gates, the
              Cup field, the seed ladder, and the Cup itself played out
    EuroTour  a standings race whose prize is 2028 Tour Cards

The engine is the same for both; the spec says which pools count, whether
there is a postseason, and who is eligible to be in the table at all.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field

import numpy as np

from . import availability, config, fields, postseason, prizes, scoremodel, season2027, simulate, whatif

DEFAULT_SIMS = 20_000
MAX_HIST_RANK = simulate.MAX_HIST_RANK
DOCS_DATA = config.REPO_ROOT / "docs" / "data"


def _hist_depth(cut: int, n: int) -> int:
    """How deep the finishing-position histogram goes, per tour.

    The 2026 forecast fixes this at 50, which suits a 28-deep cut in a table
    of hundreds. The EuroTour is a different shape — a 10-card band in a table
    of ~60 — and 50 buckets there spend four fifths of the sparkline on
    positions nobody is racing for while squashing the ones they are. Scale it
    to the cut instead, floored so a race is never drawn on a dozen buckets
    and capped by both the 2026 depth and the size of the table itself.
    """
    return max(2, min(MAX_HIST_RANK, max(20, 2 * cut), n))

# How many players reach the published bundle. The full 2026 standings run to
# several hundred rows, and a forecast that starts everyone on zero gives the
# tail nothing to say: no banked points to show, no cut to be near. Keeping the
# top slice by projected points holds the file to a size a phone will fetch,
# and the union below makes sure nobody with a live path to the Cup is cut
# from it on a technicality.
EXPORT_LIMIT = 200

# Smallest country field the model will call a national championship. Below
# it, the players are pooled into a regional one — see _national_fields.
ET_NAT_MIN_FIELD = 4


@dataclass
class ProjResult:
    """A projected season. DGPT-only fields are zero-filled for the EuroTour."""
    spec: season2027.TourSpec
    division: str
    n_sims: int
    # roster
    names: list[str]
    pdga_numbers: list[int]
    countries: list[str]
    ratings: np.ndarray
    rank_2026: list[int]
    points_2026: list[float]
    # outcomes
    mean_points: np.ndarray
    mean_rank: np.ndarray
    p_first: np.ndarray
    rank_hist: np.ndarray          # (n, hist_depth); last bucket = that place or worse
    hist_depth: int
    att_probs: np.ndarray          # (n_events, n) realized P(plays)
    events_meta: list[dict]
    # DGPT postseason
    p_cut: np.ndarray              # P(top `standings_cut` = automatic Cup bid)
    p_perf: np.ndarray             # P(Cup spot via the second playoff event)
    p_champ: np.ndarray            # P(in the Cup field at all)
    p_play1: np.ndarray            # P(in the first playoff event's field)
    p_play2: np.ndarray            # P(in the second playoff event's field)
    p_cup_win: np.ndarray
    strokes_hist: np.ndarray
    stroke_values: tuple[int, ...]
    # EuroTour cards
    p_full: np.ndarray             # P(finishes inside the Full Tour Card band)
    p_card: np.ndarray             # P(finishes inside the EuroTour Card band)
    # The drop-in what-if's summary of this run (see whatif.py). None on a
    # tour with no postseason, which is the only shape that tab describes.
    kit: dict | None = None
    # the ratings drawn at, when the score model moves them; else None
    model_ratings: np.ndarray | None = None
    # What the EuroTour's row what-if plays a player's season against.
    lines: _Lines | None = None
    course_shift: np.ndarray | None = None   # (events, n) rating points more at each course
    groups: list[np.ndarray] | None = None   # who shares a national championship
    gone: np.ndarray | None = None           # P(out all season)


# ----------------------------------------------------------------- roster

def _roster(spec: season2027.TourSpec, table: list[dict],
            countries: dict[int, str]) -> list[dict]:
    """Who is in the table: last season's standings, with a rating.

    Nobody is added and nobody ages. A 2027 rookie, a 2026 also-ran who spends
    the winter getting good — neither exists here, which is the honest limit of
    forecasting a season from the one before it and is said as much on the page.
    Some of these players won't be back: availability.py draws that. First-timers
    are about a sixth of a real field, but filling fields with them moved nobody's
    odds, so they are left out (notes/MODEL_IDEAS.md §8).
    """
    rows = [r for r in table if r.get("rating")]
    if spec.european_only:
        rows = [r for r in rows
                if countries.get(r["pdga_number"], "") in fields.EU_COUNTRIES]
    return rows


# ------------------------------------------------------------- attendance

def _attendance(spec: season2027.TourSpec, evs: list[season2027.Event],
                roster: list[dict], rates: dict[int, dict[str, float]],
                countries: dict[int, str]) -> np.ndarray:
    """(n_events, n_players) P(plays), from this season's observed rates.

    The brief is "a similar share of events to this year", so a player's rate
    is carried across per event GROUP, not per event: their US rate applies to
    2027's US stops, their European rate to the European swing, their JomezPro
    rate to the JomezPro Series. That last one is where the schedule change
    bites — seven Jomez stops instead of three means someone who played one of
    three in 2026 is projected into roughly two of seven in 2027, and their
    bonus pool grows accordingly.
    """
    out = np.zeros((len(evs), len(roster)))
    for ei, ev in enumerate(evs):
        group = season2027.rate_group(ev)
        for i, r in enumerate(roster):
            p = rates.get(r["pdga_number"], {}).get(group, 0.0)
            if ev.cls == "et_nat":
                # home event, and only your own country's
                p = max(p, season2027.ET_NAT_FLOOR) if countries.get(r["pdga_number"]) else 0.0
            out[ei, i] = min(max(p, 0.0), 1.0)
    return out


def _national_fields(roster: list[dict], countries: dict[int, str]) -> list[np.ndarray]:
    """Split the table into the fields the championship weekend would play.

    One field per country, except that a federation with almost nobody in
    this table does not get one. Left alone, a country with a single known
    player hands them a national title in every simulated season — a
    guaranteed 75 points against a five-result counting rule, which would be
    the largest single artifact on the tab.

    Those players are pooled into one regional field instead, which is the
    announcement's own second category ("national and regional
    championships"): they still have a title to play for, and they have to
    beat somebody to get it.
    """
    by_country: dict[str, list[int]] = {}
    for i, r in enumerate(roster):
        cc = countries.get(r["pdga_number"])
        if cc:
            by_country.setdefault(cc, []).append(i)
    national = [v for v in by_country.values() if len(v) >= ET_NAT_MIN_FIELD]
    regional = [i for v in by_country.values() if len(v) < ET_NAT_MIN_FIELD for i in v]
    if len(regional) > 1:
        national.append(regional)
    return [np.array(sorted(v)) for v in national]


# ------------------------------------------------------------- the draw

def _curve_vector(division: str, ev: season2027.Event, tour: str, n: int) -> np.ndarray:
    """Points indexed by place 1..n, with the curve's floor paid past its end.

    Same shape and the same tail rule as simulate._curve_vector — a deep
    finish has to be worth the same number in both forecasts.
    """
    vec = np.zeros(n + 2)
    if ev.cls == "jomez":
        from . import points
        for place in range(1, n + 1):
            vec[place] = points.jomez_bonus(place)
        return vec
    curve = season2027.curve(division, ev, tour)
    for place, val in curve.items():
        if place <= n:
            vec[place] = val
    deepest = max(curve)
    if n > deepest:
        vec[deepest + 1 : n + 1] = curve[deepest]
    return vec


@dataclass
class _Outside:
    """Opponents without a row, and what they bring to each shared event.

    They are the same people the DGPT projection draws at those events, so they
    get what it gives them: a model rating, the course, a season of their own
    (`levels`) and absences (`out`), both set afresh for each chunk of sims.
    """
    pdga: list[int]
    rtg: np.ndarray                                # model ratings
    prob: np.ndarray                               # P(plays | not out)
    at: dict[int, np.ndarray]                      # event index -> ratings at its course
    levels: scoremodel.Levels | None = None
    out: dict[int, np.ndarray] = field(default_factory=dict)
    count: dict[int, np.ndarray] = field(default_factory=dict)   # event index -> starts so far


def _outside_fields(spec: season2027.TourSpec, evs: list[season2027.Event],
                    roster: list[dict], table: list[dict],
                    rates: dict[int, dict[str, float]], division: str,
                    ) -> _Outside | None:
    """Opponents who contest an event but have no row in this table.

    Only the EuroTour needs this, and only at its three DGPT-calendar stops:
    the European Open and both European Elite Series events are open to the
    whole tour. Everyone in the 2026 standings who is not already in the
    roster is drawn there at their own European-swing rate, purely to fill the
    places above and below. Nobody in this pool banks anything.

    The A-Tiers, the European Championships and the national championships get
    no pool: their fields are European too, so the players missing from them
    are the domestic-only Europeans nothing here can see — which is the tab's
    stated blind spot, not something an outside pool would honestly fix.
    """
    if not spec.european_only:
        return None
    listed = {r["pdga_number"] for r in roster}
    pool = [r for r in table if r.get("rating") and r["pdga_number"] not in listed]
    prob = np.array([min(max(rates.get(r["pdga_number"], {}).get("eu", 0.0), 0.0), 1.0) for r in pool])
    pool, prob = [r for r, p in zip(pool, prob) if p > 0.0], prob[prob > 0.0]
    if not pool:
        return None
    pdga = [r["pdga_number"] for r in pool]
    rtg = scoremodel.LIVE.ratings(division, pdga, [float(r["rating"]) for r in pool])
    return _Outside(pdga, rtg, prob, {
        i: scoremodel.LIVE.at_event(division, pdga, rtg, e.event_id)
        for i, e in enumerate(evs) if e.tour == "both"})


class _Drawer:
    """Draws one event's points and places for a chunk of sims.

    Some events are contested by players who are not in the table. The
    EuroTour's three DGPT-calendar stops — the European Open and both European
    Elite Series events — are open to the whole tour, and the table is
    European. Ranking the Europeans against each other there would hand the
    twentieth-best of them a twentieth-place finish at a major that the rest
    of the world also enters, and category 1 and 2 are precisely where the
    EuroTour's points are. So those events carry an `outside` field: unnamed
    opponents drawn from the rest of the 2026 standings, at their own European
    attendance rates, who set the bar and take no points. Same device the 2026
    model uses to race the Worlds play-in against its full entry list.
    """

    def __init__(self, division: str, evs: list[season2027.Event], tour: str,
                 ratings: np.ndarray, rng: np.random.Generator,
                 groups: list[np.ndarray] | None, meta: list[dict],
                 outside: _Outside | None = None,
                 pdga: list[int] | None = None):
        self.evs = evs
        self.rtg = ratings
        self.rng = rng
        self.model = scoremodel.LIVE
        self.division = division
        # each player's rating at each event's course
        self.pdga = pdga
        self.at = [self.rating_at(e.event_id) for e in evs]
        self.cup_id, self.cup_rtg = None, self.rtg
        self.levels = None            # each player's season in this chunk (scoremodel.Levels)
        self.groups = groups          # per-country index arrays, for et_nat
        self.meta = meta
        self.outside = outside
        n = ratings.shape[0]
        # Curves have to reach the deepest place anyone in the table can
        # finish, which is now the whole field rather than the table — score a
        # 90th-place finish off a 66-long vector and it silently pays zero.
        self.depth = n + (outside.rtg.size if outside else 0)
        self.curves = [_curve_vector(division, e, tour, self.depth) for e in evs]
        self.att_count = np.zeros((len(evs), n))

    def rating_at(self, event_id: int | None) -> np.ndarray:
        if self.pdga is None:
            return self.rtg
        return self.model.at_event(self.division, self.pdga, self.rtg, event_id)

    def playing_at(self, rtg: np.ndarray, c: int) -> np.ndarray:
        """(c, n) `rtg` moved by the season each player is having in each sim."""
        out = np.broadcast_to(rtg, (c, rtg.size))
        return out if self.levels is None else out - self.levels.draw * self.model.points_per_stroke[self.division]

    def draw(self, ei: int, plays: np.ndarray, rows_ix: np.ndarray,
             first_chunk: bool) -> tuple[np.ndarray, np.ndarray]:
        ev = self.evs[ei]
        c, n = plays.shape
        scores, ext = self._scores(ev, plays, c, n, ei)
        if ev.cls == "et_nat" and self.groups:
            place = self._place_by_country(scores, plays, n)
        else:
            # one ranking over everyone on the course; the table's places are
            # read back out of it, and the outside field simply occupies the
            # positions it earns
            full = scores if ext is None else np.concatenate([scores, ext], axis=1)
            order = np.argsort(full, axis=1)
            place_full = np.empty_like(order)
            place_full[rows_ix, order] = np.arange(1, full.shape[1] + 1)[None, :]
            place = place_full[:, :n]
        if ev.cls == "doubles":
            # Unpaired doubles: rank the entrants as singles, then read the
            # team place off that ranking. Exactly simulate._draw_singles'
            # fallback for a doubles event whose pairings aren't published —
            # and 2027's never will be this far out, so it is the only branch
            # this event can take.
            place = (place + 1) // 2
        if first_chunk:
            self._record_meta(ei, plays, ext)
        self.att_count[ei] += plays.sum(axis=0)
        pts = self.curves[ei][np.minimum(place, self.depth + 1)]
        pts[~plays] = 0.0
        return pts, place

    def _scores(self, ev: season2027.Event, plays: np.ndarray, c: int, n: int,
                ei: int) -> tuple[np.ndarray, np.ndarray | None]:
        """Event totals for the table, and for the outside field if there is one.

        The live forecast's score model exactly (dgpt/scoremodel.py). What "the field average" means is the only thing
        that varies — the whole course at an open event, your compatriots at a
        national championship.
        """
        rnds = ev.rounds
        rtg = self.at[ei]
        out = self.outside if self.outside and ei in self.outside.at else None
        expected, division = self.model.expected, self.division
        sd = self.model.spread(division, rtg, rnds)
        if ev.cls == "et_nat" and self.groups:
            # each country plays its own championship, so "the field" a player
            # is measured against is their compatriots, not the continent
            mu = np.zeros(n)
            for ix in self.groups:
                mu[ix] = expected(division, rtg[ix], rtg[ix].mean(), rnds)
            return np.where(plays, scoremodel.scores(self.rng, (c, n), mu, sd, self.levels, rnds), np.inf), None

        if out is None:
            fsum, fcnt = (plays * rtg).sum(axis=1), plays.sum(axis=1)
            ext = None
        else:
            rtg_o = out.at[ei]
            plays_o = self.rng.random((c, rtg_o.size)) < out.prob
            if ei in out.out:
                plays_o &= ~out.out[ei]
            out.count[ei] = out.count.get(ei, 0) + plays_o.sum(axis=0)
            fsum = (plays * rtg).sum(axis=1) + (plays_o * rtg_o).sum(axis=1)
            fcnt = plays.sum(axis=1) + plays_o.sum(axis=1)
        avg = np.where(fcnt > 0, fsum / np.maximum(fcnt, 1), 1000.0)
        mu = expected(division, rtg[None, :], avg[:, None], rnds)
        scores = np.where(plays, scoremodel.scores(self.rng, (c, n), mu, sd, self.levels, rnds), np.inf)
        if out is not None:
            mu_o = expected(division, rtg_o[None, :], avg[:, None], rnds)
            sd_o = self.model.spread(division, rtg_o, rnds)
            ext = np.where(plays_o, scoremodel.scores(self.rng, (c, rtg_o.size), mu_o, sd_o, out.levels, rnds), np.inf)
        return scores, ext

    def _place_by_country(self, scores: np.ndarray, plays: np.ndarray, n: int) -> np.ndarray:
        """Finishing place inside each country's own championship."""
        c = scores.shape[0]
        # past the end of the curve, which pays nothing: someone in no group
        # (the only player of a small country, with no regional field to join)
        nowhere = self.depth + 1
        place = np.full((c, n), nowhere, dtype=np.int64)
        rows = np.arange(c)[:, None]
        for ix in self.groups:
            sub = scores[:, ix]
            order = np.argsort(sub, axis=1)
            sub_place = np.empty_like(order)
            sub_place[rows, order] = np.arange(1, ix.size + 1)[None, :]
            place[:, ix] = sub_place
        return np.where(plays, place, nowhere)

    def _record_meta(self, ei: int, plays: np.ndarray, ext: np.ndarray | None) -> None:
        """Field size as modelled, and how much of it is in the table.

        The two differ only at an event with an outside field, and there the
        difference is the point: the page needs to be able to say that an
        entrant is competing against a hundred and fifty people while only
        forty of them have a row.
        """
        m = self.meta[ei]
        listed = float(plays.sum(axis=1).mean())
        outside = float(np.isfinite(ext).sum(axis=1).mean()) if ext is not None else 0.0
        m["field_size"] = round(listed + outside, 1)
        m["field_listed"] = round(listed, 1)
        played = plays[0]
        m["field_avg_rating"] = round(float(self.at[ei][played].mean()), 1) if played.any() else 0.0


# ------------------------------------------------------------ counting

def _pool_total(cols: dict[str, list[np.ndarray]], spec: season2027.TourSpec,
                c: int, n: int) -> np.ndarray:
    """Season points under the spec's per-pool counting caps."""
    total = np.zeros((c, n))
    for pool in spec.pools:
        pts = cols.get(pool.name)
        if not pts:
            continue
        if pool.keep is None or len(pts) <= pool.keep:
            total += sum(pts, np.zeros((c, n)))
        else:
            stack = np.stack(pts, axis=2)
            total += (-np.sort(-stack, axis=2))[:, :, : pool.keep].sum(axis=2)
    return total


def _pool_of(spec: season2027.TourSpec, ev: season2027.Event) -> str | None:
    for pool in spec.pools:
        if pool.holds(ev):
            return pool.name
    return None


# ---------------------------------------------------------------- the run

def run(spec: season2027.TourSpec, division: str, table: list[dict],
        sched_2026: list[dict], n_sims: int = DEFAULT_SIMS,
        seed: int | None = 2027, chunk: int = 500) -> ProjResult:
    countries = fields.load_countries()
    roster = _roster(spec, table, countries)
    n = len(roster)
    if n == 0:
        raise ValueError(f"{spec.label} {division}: nobody eligible for the table")

    rtg = np.array([float(r["rating"]) for r in roster])
    # the rating the score model draws each player at
    draw_rtg = scoremodel.LIVE.ratings(division, [r["pdga_number"] for r in roster], rtg)
    rng = np.random.default_rng(seed)

    # participation measured over the WHOLE 2026 table, then indexed — the
    # cohort priors fields.participation_rates shrinks toward should describe
    # the tour, not whichever slice of it this tab happens to show
    reading = availability.read(
        sched_2026,
        {r["pdga_number"]: {tid for tid, *_ in r["events"]} for r in table if r.get("rating")},
        division,
        {r["pdga_number"]: r["name"] for r in table},
        ratings={r["pdga_number"]: float(r["rating"]) for r in table if r.get("rating")},
    )
    rates = reading.rates

    all_evs = [e for e in season2027.load() if e.on(spec.tour) and e.plays(division)]
    evs = [e for e in all_evs if e.cls != "championship"]
    events_meta = [
        {"id": e.event_id, "name": e.name, "short": e.short_name, "loc": e.location,
         "cls": e.cls, "tour": e.tour, "start": e.start_date, "end": e.end_date,
         "rounds": e.rounds, "field_size": 0.0, "field_listed": 0.0,
         "field_avg_rating": 0.0, "pool": _pool_of(spec, e) or "", "et_cat": e.et_cat}
        for e in evs
    ]

    groups = _national_fields(roster, countries) if any(e.cls == "et_nat" for e in evs) else None

    att = _attendance(spec, evs, roster, rates, countries)
    outside = _outside_fields(spec, evs, roster, table, rates, division)
    drawer = _Drawer(division, evs, spec.tour, draw_rtg, rng, groups, events_meta, outside,
                      pdga=[r["pdga_number"] for r in roster])
    drawer.cup_id = next((e.event_id for e in all_evs if e.cls == "championship"), None)
    drawer.cup_rtg = drawer.rating_at(drawer.cup_id)

    post = _Postseason.build(spec, evs, division) if spec.championship else None
    cards = season2027.ET_CARDS.get(division, {"full": 0, "card_through": 0})
    cut = post.standings_cut if post else cards["card_through"]
    acc = _Accumulators(n, n_sims, post, _hist_depth(cut, n))
    # The drop-in kit summarises the postseason ladder, so it only exists for
    # a tour that has one. The EuroTour ships `_Lines` instead.
    kit = whatif.Kit(
        whatif.ladder_ranks(acc.depth, n), season2027.FIELD_SIZE[division],
        (post.fill1, post.cut2 + post.perf2),
    ) if post else None
    lines = _Lines({"first": 1, "full": cards["full"], "any": cards["card_through"]}, n) if spec.cards else None

    dates = [(i, e.start_date) for i, e in enumerate(evs)]
    dates += [(availability.CUP, e.start_date) for e in all_evs if e.cls == "championship"][:1]
    absences = availability.paths(reading, [r["pdga_number"] for r in roster], dates)
    # what lasts all season gets its own streams, as in the live forecast
    level_rng, out_rng, level_rng_o, out_rng_o = rng.spawn(4)
    absences_o = availability.paths(reading, outside.pdga,
                                    [(i, e.start_date) for i, e in enumerate(evs) if i in outside.at]
                                    ) if outside else None
    done = 0
    while done < n_sims:
        c = min(chunk, n_sims - done)
        rows_ix = np.arange(c)[:, None]
        first = done == 0
        drawer.levels = drawer.model.season_levels(level_rng, division, draw_rtg, c)
        out = absences.draw(out_rng, c) if absences else {}
        if outside:
            outside.levels = drawer.model.season_levels(level_rng_o, division, outside.rtg, c)
            outside.out = absences_o.draw(out_rng_o, c) if absences_o else {}
        _one_chunk(spec, drawer, att, post, acc, rng, c, n, rows_ix, first, kit, out, lines)
        done += c

    res = _finish(spec, division, roster, countries, rtg, n_sims, acc, post,
                  drawer, events_meta, kit, lines)
    if lines and absences:
        res.gone = absences.gone
    return res


# ------------------------------------------------------------ postseason

@dataclass
class _Postseason:
    """The DGPT ladder: two playoff events, then the Cup."""
    ei1: int
    ei2: int
    pre: list[int]
    cut1: int
    fill1: int
    cut2: int
    perf2: int
    perf_champ: int
    standings_cut: int
    stroke_values: tuple[int, ...]
    stroke_bucket: np.ndarray
    invite_classes: tuple[str, ...]

    @property
    def ladder(self) -> list[postseason.Playoff]:
        """The two playoffs as the shared engine takes them: no signup lists
        and nothing banked a season out, so the gates are the whole field."""
        return [postseason.Playoff("playoff1", self.ei1, cut=self.cut1, fill=self.fill1),
                postseason.Playoff("playoff2", self.ei2, cut=self.cut2,
                                   perf_from=0, perf_spots=self.perf2)]

    @classmethod
    def build(cls, spec: season2027.TourSpec, evs: list[season2027.Event],
              division: str) -> "_Postseason":
        def find(short: str) -> int:
            for i, e in enumerate(evs):
                if e.short_name == short:
                    return i
            raise ValueError(
                f"{spec.label} {division}: the schedule has no event named "
                f"{short!r} — TourSpec and data/schedule_2027.csv disagree"
            )

        ei1, ei2 = find(spec.playoff1), find(spec.playoff2)
        q1 = season2027.PLAYOFF_QUAL["playoff1"]
        q2 = season2027.PLAYOFF_QUAL["playoff2"]
        values, bucket = simulate._stroke_ladder(division)
        return cls(
            ei1=ei1, ei2=ei2,
            pre=[i for i in range(len(evs)) if i not in (ei1, ei2)],
            cut1=q1["cut"][division], fill1=q1["fill"][division],
            cut2=q2["cut"][division], perf2=q2["perf"][division],
            perf_champ=season2027.FIELD_SIZE[division] - season2027.STANDINGS_CUT[division],
            standings_cut=season2027.STANDINGS_CUT[division],
            stroke_values=values, stroke_bucket=bucket,
            invite_classes=spec.invite_classes,
        )


@dataclass
class _Accumulators:
    n: int
    n_sims: int
    post: _Postseason | None
    depth: int

    def __post_init__(self) -> None:
        n = self.n
        nb = len(self.post.stroke_values) + 1 if self.post else 1
        self.total_pts = np.zeros(n)
        self.total_rank = np.zeros(n)
        self.rank_hist = np.zeros((n, self.depth), dtype=np.int64)
        self.first = np.zeros(n)
        self.cut = np.zeros(n)
        self.perf = np.zeros(n)
        self.champ = np.zeros(n)
        self.play1 = np.zeros(n)
        self.play2 = np.zeros(n)
        self.cup_win = np.zeros(n, dtype=np.int64)
        self.strokes = np.zeros((n, nb), dtype=np.int64)


class _KitAdapter:
    """The what-if kit's names for the engine's gate / performance hooks."""

    def __init__(self, kit):
        self.kit = kit

    def gate(self, k: int, standing, size: int) -> None:
        self.kit.gate(f"play{k + 1}", standing, size)

    def perf(self, k: int, place, elig, chosen) -> None:
        self.kit.perf(f"play{k + 1}", place, elig, chosen)


class _Lines:
    """The points each card band took, season by season.

    Per band, the total at its last place and at the next one down, as the
    quantiles whatif.py ships: which of the two a player has to beat depends on
    whether they hold one of the places themselves (replay() in docs/js/sim.js
    has the same pair in `cutline` and `cutline2`).
    """

    def __init__(self, bands: dict[str, int], n: int) -> None:
        self.bands = bands
        self.n = n
        self._at: list[np.ndarray] = []

    def add(self, totals: np.ndarray) -> None:
        ranked = -np.sort(-totals, axis=1)
        ranked = np.concatenate([ranked, np.zeros((len(ranked), 1))], axis=1)   # past the table: no points
        at = [min(k - 1 + i, self.n) for k in self.bands.values() for i in (0, 1)]
        self._at.append(ranked[:, at])

    def build(self) -> dict[str, list[list[float]]]:
        at = np.concatenate(self._at)
        return {band: [whatif._quantiles(at[:, 2 * i + j]) for j in (0, 1)]
                for i, band in enumerate(self.bands)}


def _one_chunk(spec, drawer, att, post, acc, rng, c, n, rows_ix, first, kit=None, out=None,
               lines=None) -> None:
    out = out or {}
    pre = post.pre if post else list(range(len(drawer.evs)))
    cols: dict[str, list[np.ndarray]] = {}
    sim_win = np.zeros((c, n), dtype=bool)

    for ei in pre:
        plays = rng.random((c, n)) < att[ei]
        if out:
            plays &= ~out[ei]
        pts, place = drawer.draw(ei, plays, rows_ix, first)
        ev = drawer.evs[ei]
        pool = _pool_of(spec, ev)
        if pool:
            cols.setdefault(pool, []).append(pts)
        if post and ev.cls in post.invite_classes:
            sim_win |= (place == 1) & plays

    base = _pool_total(cols, spec, c, n)
    if post is None:
        _rank_and_record(base, acc, rows_ix, n)
        if lines:
            lines.add(base)
        return

    # -- the playoffs, on the engine the live forecast uses (dgpt.postseason):
    # playoff 1 is the top `fill1` in the standings as they stand; playoff 2
    # the top `cut2` after playoff 1, plus its top `perf2` from outside that
    def draw(ei, plays):
        if out:   # earned a place, and is not fit to take it
            plays = plays & ~out[ei]
        pts, place = drawer.draw(ei, plays, rows_ix, first)
        return pts, place, plays

    hits = postseason.Hits.zeros(2, n)
    ladder = postseason.run_ladder(post.ladder, base, draw, rows_ix, n, hits=hits,
                                   observer=_KitAdapter(kit) if kit else None)
    acc.play1 += hits.field[0]
    acc.play2 += hits.field[1]
    sim_win |= ladder.wins

    # Pools are capped independently, so the season total is the sum of their
    # totals — and `base` is already the non-playoff half. Re-running
    # _pool_total over everything would re-stack and re-sort a 14-deep pool a
    # second time per chunk for an answer it has.
    totals = base + _pool_total({"playoff": ladder.extra}, spec, c, n)
    ranks = _rank_and_record(totals, acc, rows_ix, n)

    # -- Cup field: automatic bids, the playoff-2 performance path, invites --
    auto = ranks <= post.standings_cut
    champ = auto.copy()
    perf, elig_champ = postseason.cup_perf(ladder, 1, auto, post.perf_champ, n)
    if kit:
        kit.final(totals)
        kit.perf("champ", ladder.place[1], elig_champ, perf)
    acc.perf += perf.sum(axis=0)
    champ |= perf
    champ |= sim_win
    acc.cut += auto.sum(axis=0)
    acc.champ += champ.sum(axis=0)

    # -- the seed ladder, and the Cup played out on it --
    nb = len(post.stroke_values) + 1
    depth = post.stroke_bucket.shape[0]
    seed = post.stroke_bucket[np.minimum(ranks, depth) - 1]
    bucket = np.where(champ, seed, nb - 1)
    flat = bucket + (np.arange(n) * nb)[None, :]
    acc.strokes += np.bincount(flat.ravel(), minlength=n * nb).reshape(n, nb)

    invited = champ
    if availability.CUP in out:   # the place stays earned; they do not tee off
        champ = champ & ~out[availability.CUP]
    rtg = drawer.cup_rtg
    if kit:
        kit.cup(ranks, invited, champ, drawer.playing_at(rtg, c))
    fcnt = champ.sum(axis=1)
    favg = np.where(fcnt > 0, (champ * rtg[None, :]).sum(axis=1) / np.maximum(fcnt, 1), 1000.0)
    rounds = season2027.CUP_ROUNDS
    total = scoremodel.scores(
        rng, (c, n), drawer.model.expected(drawer.division, rtg[None, :], favg[:, None], rounds),
        drawer.model.spread(drawer.division, rtg, rounds), drawer.levels, rounds)
    total = total + np.array(post.stroke_values, dtype=float)[seed]
    total = np.where(champ, total, np.inf)
    acc.cup_win += np.bincount(total.argmin(axis=1)[fcnt > 0], minlength=n)


def _rank_and_record(totals: np.ndarray, acc: _Accumulators, rows_ix: np.ndarray,
                     n: int) -> np.ndarray:
    ranks = simulate._rank_of(totals, rows_ix, n)
    acc.total_pts += totals.sum(axis=0)
    acc.total_rank += ranks.sum(axis=0)
    acc.first += (ranks == 1).sum(axis=0)
    capped = np.minimum(ranks, acc.depth)
    stride = acc.depth + 1
    flat = capped + (np.arange(n) * stride)[None, :]
    acc.rank_hist += np.bincount(flat.ravel(), minlength=n * stride).reshape(n, stride)[:, 1:]
    return ranks


def _drop_in_kit(kit, spec, division, drawer, att_probs, events_meta) -> dict:
    """Finish the drop-in summary: the run's ladder, plus the field's shape.

    The two tables the client needs to score a hypothetical entry are the
    projection's own and are read out of it here rather than rebuilt: the
    per-class points curve is `_curve_vector`, the same function that paid
    every simulated finish, and the seed ladder is `config.cup_start_strokes`,
    the same one the Cup was played out on. A second opinion about either
    would let the tab disagree with the table above it.
    """
    seen: dict[str, season2027.Event] = {}
    for ev in drawer.evs:
        seen.setdefault(ev.cls, ev)
    # `spec.tour`, not the event's own: an event can pay into both ledgers at
    # different values, and `season2027.curve` picks which by the tour being
    # scored. Reading it off the row would price a `tour == "both"` event on
    # the EuroTour's table inside a DGPT bundle.
    curves = {
        cls: [round(float(x), 2) for x in
              _curve_vector(division, ev, spec.tour, whatif.CURVE_DEPTH)[
                  1 : whatif.CURVE_DEPTH + 1]]
        for cls, ev in seen.items()
    }
    # Realized attendance, not the rate: at a playoff event the field is the
    # standings gate, and the rate says nothing about who cleared it.
    # Ratings as they play at that course, and what the course does to someone
    # with no record on it.
    knots = whatif.COURSE_RATINGS[division]

    def course(event_id):
        shift = drawer.model.course_shift(division, event_id, knots)
        return [round(float(x), 1) for x in shift] if np.any(np.abs(shift) >= 0.05) else None

    for ei, m in enumerate(events_meta):
        m["field_rq"] = whatif.field_bands(drawer.at[ei], att_probs[ei])
        m["course"] = course(m["id"])
    out = kit.build(curves, config.cup_start_strokes(division), spec.invite_classes)
    out["course_ratings"] = [float(r) for r in knots]
    out["cup_course"] = course(drawer.cup_id)
    # last season's prize money by place; left out when none is on file
    paid = {cls: prizes.curve(division, cls, whatif.CURVE_DEPTH) for cls in (*seen, "championship")}
    if any(paid.values()):
        out["prizes"] = {cls: pay for cls, pay in paid.items() if pay}
        out["prize_season"] = prizes.SEASON
    return out


def _finish(spec, division, roster, countries, rtg, n_sims, acc, post,
            drawer, events_meta, kit=None, lines=None) -> ProjResult:
    n = len(roster)
    zeros = np.zeros(n)
    att_probs = drawer.att_count / n_sims
    # Ahead of the constructor because it also writes each event's rating
    # bands onto events_meta, and that is easier to follow as a statement.
    kit_out = _drop_in_kit(kit, spec, division, drawer, att_probs, events_meta) if kit else None
    if lines and drawer.outside:
        for ei, starts in drawer.outside.count.items():
            events_meta[ei]["outside"] = {
                "n": round(float(starts.sum()) / n_sims, 1),
                "rq": whatif.field_bands(drawer.outside.at[ei], starts)}
    cards = season2027.ET_CARDS.get(division, {"full": 0, "card_through": 0})
    full_to = cards["full"]
    card_to = cards["card_through"]

    # P(finish inside the top k) is the finishing histogram read cumulatively —
    # the histogram already counts every season, so there is nothing to
    # accumulate separately and no way for the two to disagree.
    cum = np.cumsum(acc.rank_hist, axis=1) / n_sims

    def le(k: int) -> np.ndarray:
        if k <= 0:
            return zeros
        return cum[:, min(k, acc.depth) - 1]

    # Both published bands are cumulative ranks, and the Full Tour Card band
    # sits inside the EuroTour Card one — so a player holds exactly one of the
    # two, and P(EuroTour Card) is what is left of the wider band once the Full
    # cards are dealt. Displacement would push that band deeper; see ET_CARDS.
    p_full = le(full_to) if spec.cards else zeros
    p_card = (le(card_to) - p_full) if spec.cards else zeros

    return ProjResult(
        spec=spec, division=division, n_sims=n_sims,
        names=[r["name"] for r in roster],
        pdga_numbers=[r["pdga_number"] for r in roster],
        countries=[countries.get(r["pdga_number"], "") for r in roster],
        ratings=rtg,
        model_ratings=drawer.rtg if drawer.model.moves_ratings else None,
        rank_2026=[r["rank"] for r in roster],
        points_2026=[r["points"] for r in roster],
        mean_points=acc.total_pts / n_sims,
        mean_rank=acc.total_rank / n_sims,
        p_first=acc.first / n_sims,
        rank_hist=acc.rank_hist,
        hist_depth=acc.depth,
        att_probs=att_probs,
        events_meta=events_meta,
        p_cut=acc.cut / n_sims,
        p_perf=acc.perf / n_sims,
        p_champ=acc.champ / n_sims,
        p_play1=acc.play1 / n_sims,
        p_play2=acc.play2 / n_sims,
        p_cup_win=acc.cup_win / n_sims,
        strokes_hist=acc.strokes,
        stroke_values=post.stroke_values if post else (),
        p_full=p_full, p_card=p_card,
        kit=kit_out,
        lines=lines,
        course_shift=np.array([at - drawer.rtg for at in drawer.at]) if lines else None,
        groups=drawer.groups if lines else None,
    )


# ------------------------------------------------------------------ export

def _base_season() -> int:
    from . import season
    return (season.current().raw.get("projection") or {}).get("base_season") or config.SEASON


def export(res: ProjResult) -> None:
    """Write the bundle the experimental tabs read."""
    spec = res.spec
    n_sims = res.n_sims
    hist = res.rank_hist / n_sims
    strokes = res.strokes_hist / n_sims if len(res.stroke_values) else None
    cards = season2027.ET_CARDS.get(res.division, {"full": 0, "card_through": 0})

    players = []
    for i in range(len(res.names)):
        p = {
            "name": res.names[i], "pdga": res.pdga_numbers[i],
            "country": res.countries[i], "rating": int(res.ratings[i]),
            "rank26": res.rank_2026[i], "pts26": res.points_2026[i],
            "mean_pts": round(float(res.mean_points[i]), 1),
            "mean_rank": round(float(res.mean_rank[i]), 1),
            "p_first": round(float(res.p_first[i]), 5),
            "exp_starts": round(float(res.att_probs[:, i].sum()), 1),
            "hist": [round(float(x), 4) for x in hist[i]],
            "att": [round(float(res.att_probs[e, i]), 3) for e in range(len(res.events_meta))],
        }
        if spec.championship:
            p.update({
                "p_champ": round(float(res.p_champ[i]), 5),
                "p_cut": round(float(res.p_cut[i]), 5),
                "p_perf": round(float(res.p_perf[i]), 5),
                "p_play1": round(float(res.p_play1[i]), 5),
                "p_play2": round(float(res.p_play2[i]), 5),
                "p_cup_win": round(float(res.p_cup_win[i]), 5),
                "strokes": [round(float(x), 4) for x in strokes[i]],
            })
        if spec.cards:
            p.update({
                "p_full": round(float(res.p_full[i]), 5),
                "p_card": round(float(res.p_card[i]), 5),
                "p_any": round(float(res.p_full[i] + res.p_card[i]), 5),
            })
        if res.model_ratings is not None:
            p["model_rating"] = round(float(res.model_ratings[i]), 1)
        if res.course_shift is not None and np.any(np.abs(res.course_shift[:, i]) >= 0.05):
            p["course_shift"] = [round(float(x), 1) for x in res.course_shift[:, i]]
        if (nat := next((g for g, ix in enumerate(res.groups or ()) if i in ix), None)) is not None:
            p["nat"] = nat
        if res.gone is not None and res.gone[i] >= 0.0005:
            p["p_gone"] = round(float(res.gone[i]), 3)
        players.append(p)

    key = "p_champ" if spec.championship else "p_any" if spec.cards else "mean_pts"
    players.sort(key=lambda q: (-q.get(key, 0), -q["mean_pts"]))
    keep = players[:EXPORT_LIMIT]
    if spec.championship:
        seen = {q["pdga"] for q in keep}
        keep += [q for q in players[EXPORT_LIMIT:] if q["p_champ"] >= 0.0005 and q["pdga"] not in seen]

    meta = {
        "tour": spec.key,
        "label": spec.label,
        "division": res.division,
        "season": season2027.SEASON,
        # the season the projection is measured on: the live one through
        # 2026, the frozen 2026 table after the rollover (refresh.projection_base)
        "base_season": _base_season(),
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "n_sims": n_sims,
        "max_hist_rank": res.hist_depth,
        "roster_size": len(res.names),
        "shown": len(keep),
        "notes": list(spec.notes) + scoremodel.LIVE.notes() + availability.notes(),
        "pools": [{"name": p.name, "keep": p.keep, "label": p.label,
                   "classes": list(p.classes), "cats": list(p.cats)}
                  for p in spec.pools],
        **scoremodel.LIVE.bundle(res.division),   # for the What-if tab's drop-in (sim.js)
    }
    if spec.championship:
        meta.update({
            "cut": season2027.STANDINGS_CUT[res.division],
            "field_size": season2027.FIELD_SIZE[res.division],
            "perf_spots": season2027.FIELD_SIZE[res.division] - season2027.STANDINGS_CUT[res.division],
            "playoff1": spec.playoff1, "playoff2": spec.playoff2,
            "championship": spec.championship,
            "play1_cut": season2027.PLAYOFF_QUAL["playoff1"]["cut"][res.division],
            "play1_fill": season2027.PLAYOFF_QUAL["playoff1"]["fill"][res.division],
            "play2_cut": season2027.PLAYOFF_QUAL["playoff2"]["cut"][res.division],
            "play2_perf": season2027.PLAYOFF_QUAL["playoff2"]["perf"][res.division],
            "cup_rounds": season2027.CUP_ROUNDS,
            "start_strokes": {
                "values": list(res.stroke_values),
                "bands": [[rank, adv] for rank, adv in config.CUP_START_STROKES[res.division]],
            },
        })
    # Everything the drop-in what-if tab needs to add a player to this field
    # and rank them against it. Absent on a tour with no postseason, and
    # absent from any bundle published before the tab existed — the page
    # treats a missing block as "not generated yet" rather than as an error.
    if res.kit:
        meta["whatif"] = res.kit
    if spec.cards:
        meta.update({
            "cut": cards["card_through"],   # what the sparkline greens
            "full_cards": cards["full"],
            "card_through": cards["card_through"],
            "et_count": sum(p.keep for p in spec.pools),
            "max_points": season2027.max_points(),
            "categories": {
                str(cat): {"win": c["win"], "keep": c["keep"], "label": c["label"],
                           "mult": round(season2027.et_multiplier(res.division, cat), 4)}
                for cat, c in season2027.ET_CATEGORY.items()
            },
            # for the row what-if (sim.js cardSeason): points by place in each
            # category, and what each card band took
            "curves": {
                str(e.et_cat): [round(float(x), 2) for x in
                                _curve_vector(res.division, e, spec.tour, whatif.CURVE_DEPTH)[1:-1]]
                for e in season2027.load() if e.on(spec.tour) and e.plays(res.division)
            },
            "lines": res.lines.build(),
        })

    bundle = {
        "meta": meta,
        # `ei` indexes a player's `att` array. The Cup has no entry there — it
        # is not drawn as a points event — so it carries a null instead, and
        # the page reads attendance off `ei` rather than off row order.
        "schedule": [
            {**m, "ei": i, "counts": bool(m["pool"])}
            for i, m in enumerate(res.events_meta)
        ] + [
            {"id": e.event_id, "name": e.name, "short": e.short_name, "loc": e.location,
             "cls": e.cls, "tour": e.tour, "start": e.start_date, "end": e.end_date,
             "rounds": e.rounds, "field_size": 0.0, "field_listed": 0.0,
             "field_avg_rating": 0.0, "pool": "", "et_cat": e.et_cat,
             "ei": None, "counts": False}
            for e in season2027.load()
            if e.cls == "championship" and e.on(spec.tour) and e.plays(res.division)
        ],
        "players": keep,
    }
    DOCS_DATA.mkdir(parents=True, exist_ok=True)
    out = DOCS_DATA / f"{spec.key}_{res.division.lower()}.json"
    out.write_text(json.dumps(bundle, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size // 1024} KB)")
