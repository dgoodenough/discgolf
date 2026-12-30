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

This module plays the DGPT's. The EuroTour's is dgpt/eurotour.py, played on the
same simulated seasons; the result, its export and the counting are shared, and
the spec says which pools count and what the season is for.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field

import numpy as np

from . import availability, config, fields, guests, pool, postseason, prizes, scoremodel, season2027, simulate, whatif

DEFAULT_SIMS = 20_000
MAX_HIST_RANK = simulate.MAX_HIST_RANK
DOCS_DATA = config.REPO_ROOT / "docs" / "data"


def _hist_depth(cut: int, n: int) -> int:
    """How deep the finishing-position histogram goes, per tour.

    The 2026 forecast fixes this at 50, which suits a 28-deep cut in a table
    of hundreds. A race for fewer places than that is drawn at its own scale
    instead, floored so it never gets a dozen buckets and capped by both the
    2026 depth and the size of the table itself.
    """
    return max(2, min(MAX_HIST_RANK, max(20, 2 * cut), n))

# How many players reach the published bundle. The full 2026 standings run to
# several hundred rows, and a forecast that starts everyone on zero gives the
# tail nothing to say: no banked points to show, no cut to be near. Keeping the
# top slice by projected points holds the file to a size a phone will fetch,
# and the union below makes sure nobody with a live path to the Cup is cut
# from it on a technicality.
EXPORT_LIMIT = 200
EXPORT_MIN = 0.0001           # ... and anyone with this chance of the Cup, or of a card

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
    p_full: np.ndarray             # P(a Full Tour Card, by either road)
    p_card: np.ndarray             # P(a EuroTour Card)
    # The drop-in what-if's summary of this run (see whatif.py). None on a
    # tour with no postseason, which is the only shape that tab describes.
    kit: dict | None = None
    # the ratings drawn at, when the score model moves them; else None
    model_ratings: np.ndarray | None = None
    # the EuroTour's (dgpt/eurotour.py)
    p_dgpt: np.ndarray | None = None        # P(a Full Tour Card from the DGPT)
    p_dgpt_else: np.ndarray | None = None   # ... without a finish at a shared event
    p_dgpt_apart: np.ndarray | None = None  # ... or any points from one
    card_depth: tuple[float, float] | None = None   # the place the last Full and last EuroTour Card went to
    lines: dict | None = None               # what each band took (eurotour.Bands.lines)
    course_shift: np.ndarray | None = None  # (events, n) rating points more at each course
    groups: list[np.ndarray] | None = None  # who shares a national championship
    # shared event -> (ratings, P(plays)) of the opponents with no row in the table
    outside: dict[int, tuple[np.ndarray, np.ndarray]] | None = None
    gone: np.ndarray | None = None          # P(out all season)
    # the DGPT's: its seasons, for the EuroTour to be played on
    feed: object | None = None


# ----------------------------------------------------------------- roster

def _roster(table: list[dict]) -> list[dict]:
    """Who is in the table: last season's standings, with a rating.

    Nobody ages: an also-ran who spends the winter getting good isn't one here,
    which is the honest limit of forecasting a season from the one before it.
    Some of these players won't be back: availability.py draws that. Who might
    turn up that wasn't there is dgpt/pool.py's, and comes after them.
    """
    return [r for r in table if r.get("rating")]


# ------------------------------------------------------------- attendance

def _attendance(evs: list[season2027.Event], roster: list[dict],
                rates: dict[int, dict[str, float]]) -> np.ndarray:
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
            out[ei, i] = min(max(p, 0.0), 1.0)
    return out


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


class _Drawer:
    """Draws one event's points and places for a chunk of sims."""

    def __init__(self, division: str, evs: list[season2027.Event], tour: str,
                 ratings: np.ndarray, rng: np.random.Generator, meta: list[dict],
                 pdga: list[int] | None = None, n0: int | None = None):
        self.evs = evs
        self.rtg = ratings
        self.rng = rng
        self.model = scoremodel.LIVE
        self.division = division
        self.n0 = ratings.shape[0] if n0 is None else n0      # where the pool starts (dgpt/guests.py)
        # each player's rating at each event's course
        self.pdga = pdga
        self.at = [self.rating_at(e.event_id) for e in evs]
        self.cup_id, self.cup_rtg = None, self.rtg
        self.levels = None            # each player's season in this chunk (scoremodel.Levels)
        self.meta = meta
        self.feed = None              # eurotour.Feed, when the EuroTour is to follow
        n = ratings.shape[0]
        self.depth = n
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
        scores = self._scores(ev, plays, c, n, ei)
        place = guests.places(scores, plays, rows_ix, self.n0)
        if ev.cls == "doubles":
            # Unpaired doubles: rank the entrants as singles, then read the
            # team place off that ranking. Exactly simulate._draw_singles'
            # fallback for a doubles event whose pairings aren't published —
            # and 2027's never will be this far out, so it is the only branch
            # this event can take.
            place = (place + 1) // 2
        if first_chunk:
            self._record_meta(ei, plays)
        self.att_count[ei] += plays.sum(axis=0)
        if self.feed:
            self.feed.event(ei, plays, place, scores)
        pts = self.curves[ei][np.minimum(place, self.depth + 1)]
        pts[~plays] = 0.0
        return pts, place

    def _scores(self, ev: season2027.Event, plays: np.ndarray, c: int, n: int, ei: int) -> np.ndarray:
        """Event totals: the live forecast's score model exactly (dgpt/scoremodel.py)."""
        rnds = ev.rounds
        rtg = self.at[ei]
        fsum, fcnt = (plays * rtg).sum(axis=1), plays.sum(axis=1)
        avg = np.where(fcnt > 0, fsum / np.maximum(fcnt, 1), 1000.0)
        return guests.scores(self.model, self.rng, self.division, rtg, plays, avg, rnds, self.levels, self.n0, ev.cls)

    def _record_meta(self, ei: int, plays: np.ndarray) -> None:
        m = self.meta[ei]
        m["field_size"] = m["field_listed"] = round(float(plays.sum(axis=1).mean()), 1)
        played = plays[0]
        m["field_avg_rating"] = round(float(self.at[ei][played].mean()), 1) if played.any() else 0.0


# ------------------------------------------------------------ counting

def _pool_total(cols: dict[str, list[np.ndarray]], spec: season2027.TourSpec,
                c: int, n: int, n0: int | None = None) -> np.ndarray:
    """Season points under the spec's per-pool counting caps."""
    total = np.zeros((c, n))
    for pool in spec.pools:
        pts = cols.get(pool.name)
        if not pts:
            continue
        if pool.keep is None or len(pts) <= pool.keep:
            total += sum(pts, np.zeros((c, n)))
        else:
            total += guests.best(np.stack(pts, axis=2), pool.keep, n if n0 is None else n0)
    return total


def _pool_of(spec: season2027.TourSpec, ev: season2027.Event) -> str | None:
    for pool in spec.pools:
        if pool.holds(ev):
            return pool.name
    return None


# ---------------------------------------------------------------- the run

def run(spec: season2027.TourSpec, division: str, table: list[dict],
        sched_2026: list[dict], n_sims: int = DEFAULT_SIMS,
        seed: int | None = 2027, chunk: int = 500, feed=None) -> ProjResult:
    """One tour's season. The DGPT's result carries a `feed`, its seasons, which
    the EuroTour's is played on; without one the EuroTour plays the DGPT's first.
    """
    from . import eurotour
    if spec.cards:
        feed = feed or run(season2027.DGPT, division, table, sched_2026, n_sims, seed, chunk).feed
        return eurotour.run(division, feed, seed)
    countries = pool.countries()
    roster = _roster(table)
    n0 = len(roster)
    roster += pool.roster(division, {r["pdga_number"] for r in roster})      # who else could turn up
    n = len(roster)
    if n0 == 0:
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

    att = _attendance(evs, roster, rates)
    drawer = _Drawer(division, evs, spec.tour, draw_rtg, rng, events_meta,
                     pdga=[r["pdga_number"] for r in roster], n0=n0)
    drawer.feed = eurotour.Feed(division, evs, roster, drawer)
    drawer.cup_id = next((e.event_id for e in all_evs if e.cls == "championship"), None)
    drawer.cup_rtg = drawer.rating_at(drawer.cup_id)

    post = _Postseason.build(spec, evs, division)
    acc = _Accumulators(n, n_sims, post, _hist_depth(post.standings_cut, n))
    # the drop-in what-if's summary of the postseason ladder
    kit = whatif.Kit(
        whatif.ladder_ranks(acc.depth, n), season2027.FIELD_SIZE[division],
        (post.fill1, post.cut2 + post.perf2),
    )

    dates = [(i, e.start_date) for i, e in enumerate(evs)]
    dates += [(availability.CUP, e.start_date) for e in all_evs if e.cls == "championship"][:1]
    absences = availability.paths(reading, [r["pdga_number"] for r in roster[:n0]], dates)
    pool_in = pool.guests(roster[n0:], division, [(i, e.cls, e.country) for i, e in enumerate(evs)],
                          season2027.SEASON - 1)
    # what lasts all season gets its own streams, as in the live forecast
    level_rng, out_rng, pool_rng = rng.spawn(3)
    done = 0
    while done < n_sims:
        c = min(chunk, n_sims - done)
        rows_ix = np.arange(c)[:, None]
        first = done == 0
        drawer.levels = drawer.model.season_levels(level_rng, division, draw_rtg, c)
        out = {key: guests.widen(o, None, n - n0) for key, o in absences.draw(out_rng, c).items()} if absences else {}
        _one_chunk(spec, drawer, att, post, acc, rng, c, n, rows_ix, first, kit, out,
                   pool_in.draw(pool_rng, c) if pool_in else {})
        done += c

    drawer.feed.gone = np.concatenate([absences.gone if absences else np.zeros(n0), np.zeros(n - n0)])
    return _finish(spec, division, roster, countries, rtg, n_sims, acc, post, drawer, events_meta, kit)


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


def _one_chunk(spec, drawer, att, post, acc, rng, c, n, rows_ix, first, kit=None, out=None, came=None) -> None:
    out, came, n0 = out or {}, came or {}, drawer.n0
    cols: dict[str, list[np.ndarray]] = {}
    apart: dict[str, list[np.ndarray]] = {}      # the same, for the EuroTour's players without the shared events
    sim_win = np.zeros((c, n), dtype=bool)

    for ei in post.pre:
        plays = guests.widen(rng.random((c, n0)) < att[ei][:n0], came.get(ei), n - n0)
        if out:
            plays &= ~out[ei]
        pts, place = drawer.draw(ei, plays, rows_ix, first)
        ev = drawer.evs[ei]
        pool = _pool_of(spec, ev)
        if pool:
            cols.setdefault(pool, []).append(pts)
            if ev.tour != "both":
                apart.setdefault(pool, []).append(pts[:, drawer.feed.eu])
        if ev.cls in post.invite_classes:
            sim_win |= (place == 1) & plays

    base = _pool_total(cols, spec, c, n, n0)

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
    eu = drawer.feed.eu
    drawer.feed.season(ranks, champ, out, drawer.levels, totals,
                       _pool_total(apart, spec, c, eu.size) + (totals - base)[:, eu])
    rtg = drawer.cup_rtg
    if kit:
        kit.cup(ranks, invited, champ, drawer.playing_at(rtg, c))
    fcnt = champ.sum(axis=1)
    favg = np.where(fcnt > 0, (champ * rtg[None, :]).sum(axis=1) / np.maximum(fcnt, 1), 1000.0)
    rounds = season2027.CUP_ROUNDS
    total = scoremodel.scores(
        rng, (c, n), drawer.model.expected(drawer.division, rtg[None, :], favg[:, None], rounds),
        drawer.model.spread(drawer.division, rtg, rounds), drawer.levels, rounds, drawer.model.lean(drawer.division))
    total = total + np.array(post.stroke_values, dtype=float)[seed]
    total = np.where(champ, total, np.inf)
    acc.cup_win += np.bincount(total.argmin(axis=1)[fcnt > 0], minlength=n)


def _rank_and_record(totals: np.ndarray, acc: _Accumulators, rows_ix: np.ndarray,
                     n: int) -> np.ndarray:
    ranks = simulate._rank_of(totals, rows_ix, n)
    acc.total_pts += totals.sum(axis=0)
    acc.total_rank += postseason.rank_sum(ranks, totals)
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
            drawer, events_meta, kit) -> ProjResult:
    n = len(roster)
    zeros = np.zeros(n)
    att_probs = drawer.att_count / n_sims
    # Ahead of the constructor because it also writes each event's rating
    # bands onto events_meta, and that is easier to follow as a statement.
    kit_out = _drop_in_kit(kit, spec, division, drawer, att_probs, events_meta)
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
        stroke_values=post.stroke_values,
        p_full=zeros, p_card=zeros,
        kit=kit_out,
        feed=drawer.feed,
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
    groups = {i: g for g, ix in enumerate(res.groups or ()) for i in ix}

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
                "p_dgpt": round(float(res.p_dgpt[i]), 5),
                "p_dgpt_else": round(float(res.p_dgpt_else[i]), 5),
                "p_dgpt_apart": round(float(res.p_dgpt_apart[i]), 5),
            })
        if res.model_ratings is not None:
            p["model_rating"] = round(float(res.model_ratings[i]), 1)
        if res.course_shift is not None and np.any(np.abs(res.course_shift[:, i]) >= 0.05):
            p["course_shift"] = [round(float(x), 1) for x in res.course_shift[:, i]]
        if i in groups:
            p["nat"] = groups[i]
        if res.gone is not None and res.gone[i] >= 0.0005:
            p["p_gone"] = round(float(res.gone[i]), 3)
        players.append(p)

    key = "p_champ" if spec.championship else "p_any" if spec.cards else "mean_pts"
    players.sort(key=lambda q: (-q.get(key, 0), -q["mean_pts"]))
    keep = players[:EXPORT_LIMIT]
    keep += [q for q in players[EXPORT_LIMIT:] if q.get(key, 0) >= EXPORT_MIN and key != "mean_pts"]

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
        cards = season2027.ET_CARDS[res.division]
        meta.update({
            "cut": round(res.card_depth[1]),   # what the sparkline greens
            "full_cards": cards["full"],
            "euro_cards": cards["card"],
            "card_depth": [round(x, 1) for x in res.card_depth],
            "world_cut": season2027.CARD_RULES["world_standings"][res.division],
            "finish_cards": {k: v[res.division] for k, v in season2027.CARD_RULES["finish"].items()},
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
            "lines": res.lines,
        })

    shown = {q["pdga"] for q in keep}
    rest = np.array([n not in shown for n in res.pdga_numbers])

    def unlisted(ei: int) -> dict:
        """Opponents the page has no row for, for the EuroTour's row what-if:
        how many, and their ratings in equal bands. Per country at the national
        championships."""
        if not spec.cards:
            return {}
        at = (res.model_ratings if res.model_ratings is not None else res.ratings) + res.course_shift[ei]
        far, there = (res.outside or {}).get(ei, (np.zeros(0), np.zeros(0)))

        def bands(who, more=(far[:0], there[:0])):
            r, w = np.concatenate([at[who], more[0]]), np.concatenate([res.att_probs[ei][who], more[1]])
            return {"n": round(float(w.sum()), 1), "rq": whatif.field_bands(r, w)} if w.sum() >= 0.05 else None

        if res.events_meta[ei]["cls"] == "et_nat":
            by = {str(g): bands(ix[rest[ix]]) for g, ix in enumerate(res.groups)}
            return {"outside_nat": {g: b for g, b in by.items() if b}}
        got = bands(np.flatnonzero(rest), (far, there))
        return {"outside": got} if got else {}

    bundle = {
        "meta": meta,
        # `ei` indexes a player's `att` array. The Cup has no entry there — it
        # is not drawn as a points event — so it carries a null instead, and
        # the page reads attendance off `ei` rather than off row order.
        "schedule": [
            {**m, "ei": i, "counts": bool(m["pool"]), **unlisted(i)}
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
