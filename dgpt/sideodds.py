"""Live win odds for events that award no points (config.SIDE_EVENTS).

The USDGC and Throw Pink are worth watching and worth nothing to the World
Standings. Win odds at an event normally come out of the season simulation
(`SimResult.live_stats`), but that is built on the points schedule, and
putting a no-points event on it would put the event in the standings, the
participation model, the movers panel and the scorecard too. So these get a
path of their own, and it shares only the score model:

- `build` keeps data/side_events_2026.csv: the points schedule's columns plus a
  `key` naming the config entry. It runs inside schedule.build, so the dates
  and the completed flag follow the same rules (grace night included), and an
  entry named only by its title is looked up in the PDGA listing there.
- `live_events` / `any_live` answer "is anything on?" for the live loop's
  gates, which used to ask the points schedule alone.
- `run` is the remaining-holes model on one event's live field — the same
  formula simulate._draw_singles uses for an event in progress, with no
  points, no attendance and no season around it.
- `record` is the refresh hook. It hands `run`'s result to liveodds.record,
  which already accepts anything shaped like a SimResult, and it never raises:
  a no-points event is a side panel and must not cost the forecast a publish.

Nothing here touches standings, points or the season bundle, so
`python -m dgpt.validate` cannot move because of it.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field

from . import config, live_api, ratings, schedule

SIDE_CSV = config.DATA_DIR / f"side_events_{config.SEASON}.csv"


def _paths() -> None:
    from . import season
    global SIDE_CSV
    SIDE_CSV = config.DATA_DIR / (season.current().schedule.get("side_csv")
                                  or f"side_events_{config.SEASON}.csv")


_paths()
config.on_season_change(_paths)
FIELDS = ["key", *schedule.FIELDS]
CLS = "odds_only"

# Sims per refresh when the caller does not say. The refresh passes its own
# count (20,000 in the live loop), which on a 150-player field is well under a
# second; the default is only for ad-hoc runs.
DEFAULT_SIMS = 20_000
CHUNK = 5_000


# ------------------------------------------------------------------- rows

def load(path=None) -> list[dict]:
    """The odds-only events on disk (empty before the first build): the live
    season's, or the file at `path`."""
    path = path or SIDE_CSV
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        out = []
        for r in csv.DictReader(f):
            r["tournament_id"] = int(r["tournament_id"])
            for k in ("mpo", "fpo", "fpo_points", "completed"):
                r[k] = r[k] == "True"
            out.append(r)
        return out


def _save(rows: list[dict]) -> None:
    SIDE_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(SIDE_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def _from_live(tid: int) -> dict:
    """A listing-shaped record from public live scoring (no auth needed)."""
    ev = live_api.fetch_event(tid)
    if not (ev.get("StartDate") and ev.get("EndDate")):
        raise ValueError(f"live scoring for {tid} carries no dates yet")
    return {"tournament_id": tid, "tournament_name": ev.get("Name") or str(tid),
            "start_date": ev["StartDate"], "end_date": ev["EndDate"]}


def _by_name(spec: dict, listed: list[dict], client) -> dict | None:
    """The one listing whose title contains the entry's name, or None.

    None on no match (not listed yet) and on several: picking one of several
    would put somebody's club event on the tab. The warning names each
    candidate's id so the entry can be pinned in config.
    """
    want = spec["name"].lower()
    seen: dict[int, dict] = {}
    dates = spec.get("dates")   # [start, end] where the season spec knows them

    def near(e: dict) -> bool:
        if not dates:
            return True
        import datetime as dt
        try:
            d = dt.date.fromisoformat(e["start_date"])
        except (KeyError, ValueError):
            return False
        return abs((d - dt.date.fromisoformat(dates[0])).days) <= 4

    def scan(events: list[dict]) -> None:
        for e in events:
            if want in (e.get("tournament_name") or "").lower() and near(e):
                seen.setdefault(int(e["tournament_id"]), e)

    scan(listed)
    if not seen and client is not None:
        season = config.SEASON
        for tier in config.SIDE_SEARCH_TIERS:
            scan(client.events(tier=tier, start_date=f"{season}-01-01",
                               end_date=f"{season}-12-31"))
    if len(seen) == 1:
        return next(iter(seen.values()))
    if seen:
        found = ", ".join(f"{t} {e.get('tournament_name')}" for t, e in sorted(seen.items()))
        print(f"::warning::odds-only entry {spec['key']!r}: {len(seen)} listings match "
              f"{spec['name']!r} ({found}) — pin its tid in config.SIDE_EVENTS")
    else:
        print(f"  odds-only entry {spec['key']!r}: no listing matches {spec['name']!r} yet")
    return None


def _row(spec: dict, e: dict) -> dict:
    divs = spec["divisions"]
    row = schedule._row(e, CLS, mpo="MPO" in divs, fpo="FPO" in divs, fpo_points=False)
    return {"key": spec["key"], **row}


def _locate(spec: dict, listed: list[dict], prior: dict | None, client) -> dict | None:
    tid = spec.get("tid") or (prior or {}).get("tournament_id")
    if tid:
        return next((e for e in listed if int(e["tournament_id"]) == int(tid)), None) \
            or _from_live(int(tid))
    return _by_name(spec, listed, client)


def build(listed: list[dict], client=None) -> list[dict]:
    """Refresh the odds-only rows. Called from schedule.build with every event
    it already fetched, so an entry in those listings costs no extra request.

    Never raises: an entry that cannot be refreshed keeps its last row, and one
    that never had a row is left out. The points schedule must not fail
    because a no-points event's listing did.
    """
    prior = {r["key"]: r for r in load()}
    out = []
    for spec in config.SIDE_EVENTS:
        try:
            e = _locate(spec, listed, prior.get(spec["key"]), client)
            if e is not None:
                out.append(_row(spec, e))
                continue
        except Exception as exc:  # noqa: BLE001 - a side panel never fails the build
            print(f"::warning::odds-only entry {spec['key']!r} not refreshed "
                  f"({type(exc).__name__}: {exc})")
        if spec["key"] in prior:
            out.append(prior[spec["key"]])
    _save(out)
    return out


def _heal(rows: list[dict]) -> list[dict]:
    """Add any id-pinned entry the file does not have yet, from live scoring.

    The live loop's gate reads the file before anything has built it — the
    first time an entry is added, the event may already be under way — and the
    loop only starts once the gate says something is on. An id-pinned entry
    needs no authenticated listing, so it can be filled in right here. Entries
    known only by name still wait for schedule.build.
    """
    have = {r["key"] for r in rows}
    missing = [s for s in config.SIDE_EVENTS if s.get("tid") and s["key"] not in have]
    if not missing:
        return rows
    added = []
    for spec in missing:
        try:
            added.append(_row(spec, _from_live(int(spec["tid"]))))
        except Exception as exc:  # noqa: BLE001 - unstaged is a normal state
            print(f"  odds-only entry {spec['key']!r} not on live scoring yet ({exc})")
    if added:
        rows = rows + added
        _save(rows)
    return rows


def load_healed() -> list[dict]:
    """load(), plus any id-pinned entry live scoring can supply (see _heal)."""
    return _heal(load())


def live_events(rows: list[dict] | None = None) -> list[dict]:
    """Odds-only events in progress, by the points schedule's own window."""
    rows = rows if rows is not None else load_healed()
    return schedule.live_events(rows)


def any_live() -> list[dict]:
    """Every event the live loop should be running for, points or not."""
    return schedule.live_events() + live_events()


def any_soon() -> list[dict]:
    """Every event the live loop should already be waiting for."""
    return schedule.starting_soon() + schedule.starting_soon(load_healed())


# ---------------------------------------------------------- the simulation

@dataclass
class SideResult:
    """The part of a SimResult liveodds.record reads, for odds-only events."""
    division: str
    pdga_numbers: list[int] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    live_stats: dict = field(default_factory=dict)   # {tid: {pdga: {cur, rem, thru, place, win, mean_place}}}
    unrated: dict = field(default_factory=dict)      # {tid: [names played at the field's floor]}


def _event_stats(tid: int, division: str, n_sims: int, rng, *, state: dict | None = None,
                 head: dict[int, float] | None = None) -> tuple[dict, dict, list[str]]:
    """({pdga: stats}, {pdga: name}, unrated names) for one live event.

    `head` is a head start in strokes added to each player's score — the
    Powerball Cup's seed advantage, where it is not already in the sheet's
    scores (see start_strokes). The reported `cur` includes it, which is the
    total the sheet itself ranks on.
    """
    import numpy as np

    from . import lies, scoremodel, simulate

    state = state if state is not None else live_api.live_field(tid, division)
    if not state:
        return {}, {}, []
    head = head or {}
    official = ratings.current(division)
    pdga = sorted(state)
    rated = {p: official.get(p) or state[p].get("rating") for p in pdga}
    known = [float(r) for r in rated.values() if r]
    # A player with no rating is still on the board with a real score, and
    # dropping them would hand their share to everyone else — a leader among
    # them most of all. They play at the weakest rated player's level, which
    # is what an unrated entrant at an elite event usually is.
    floor = min(known) if known else 1000.0
    unrated = [state[p].get("name") or str(p) for p in pdga if not rated[p]]
    model = scoremodel.LIVE
    rtg = model.ratings(division, pdga, [float(rated[p] or floor) for p in pdga])
    rtg = model.at_event(division, pdga, rtg, tid)
    cur = np.array([float(state[p]["cur"]) + head.get(p, 0.0) for p in pdga])
    rem = np.array([float(state[p]["rem"]) for p in pdga])
    tie = np.array([simulate.TIE_EPS * (state[p].get("place") or 0) for p in pdga])

    standing = lies.standing(division, [state[p].get("lie") for p in pdga]) if model.lies else None
    left, sd = model.remaining(division, rtg, rtg.mean(), rem, standing)
    mu = cur + left + tie
    n = len(pdga)
    wins = np.zeros(n, dtype=np.int64)
    place_hist = np.zeros((n, n), dtype=np.int64)   # [player, place - 1]
    done = 0
    while done < n_sims:
        c = min(CHUNK, n_sims - done)
        scores = scoremodel.scores(rng, (c, n), mu, sd, skew=model.lean(division))
        order = np.argsort(scores, axis=1)
        wins += np.bincount(order[:, 0], minlength=n)
        place = np.empty_like(order)
        place[np.arange(c)[:, None], order] = np.arange(1, n + 1)[None, :]
        place_hist += np.bincount((np.arange(n)[None, :] * n + place - 1).ravel(),
                                  minlength=n * n).reshape(n, n)
        done += c

    stats = {
        p: {
            "cur": round(float(cur[j]), 1),
            "rem": round(float(rem[j]), 2),
            "thru": int(state[p].get("thru") or 0),
            "place": state[p].get("place"),
            "win": round(float(wins[j] / n_sims), 4),
            "mean_place": round(float((place_hist[j] * np.arange(1, n + 1)).sum() / n_sims), 1),
            "place_q": simulate.place_quantiles(place_hist[j]),
        }
        for j, p in enumerate(pdga)
    }
    names = {p: state[p].get("name") or str(p) for p in pdga}
    return stats, names, unrated


# ------------------------------------------------------- the Powerball Cup

def _misplaced(totals: dict[int, float], place: dict[int, int]) -> int:
    """How far the sheet's places are from the ones `totals` would give.

    A place is one plus the number of players strictly ahead, so ties share
    it — which is what lets a tie tell the two readings apart: two players
    level on the sheet are only level on one of them. (Counting pairs ranked
    the wrong way round cannot see that; it scores a tie as no evidence.)
    """
    ps = [p for p in place if p in totals]
    return sum(abs(place[p] - (1 + sum(totals[q] < totals[p] - 1e-9 for q in ps))) for p in ps)


def start_strokes(state: dict[int, dict], seeds: dict[int, float]) -> tuple[dict[int, float], str]:
    """The head start to add to each player's `cur`, and how that was decided.

    The Cup is stroke play from a seeded start (-7 for the MPO No. 1 seed down
    to even), and whether live_field's `cur` already carries it depends on how
    PDGA publishes it — so it is detected, not assumed, in this order:

    1. The sheet's "* adv" pseudo-round (live_field `adv`, how PDGA shows it in
       2026). live_field keeps those strokes out of `cur`, so add them back.
    2. The sheet's own RunningPlace, which ranks on the real total. Whichever
       of `cur` and `cur + seed` reproduces its places more closely is the score.
    3. Before any place is published: players yet to tee off either already
       read their seed or read even.

    A wrong answer here moves the No. 1 seed seven strokes, so the decision is
    returned for the log rather than made silently.
    """
    adv = {p: float(r.get("adv") or 0.0) for p, r in state.items()}
    if any(adv.values()):
        return adv, "from the sheet's starting-strokes round"
    cur = {p: float(r["cur"]) for p, r in state.items()}
    place = {p: r["place"] for p, r in state.items() if r.get("place")}
    if len(place) >= 2:
        bare = _misplaced(cur, place)
        seeded = _misplaced({p: cur[p] + seeds.get(p, 0.0) for p in cur}, place)
        if seeded < bare:
            return dict(seeds), f"added from the seed table (sheet places off by {seeded}, vs {bare} without)"
        if bare < seeded:
            return {}, f"already in the sheet's scores (sheet places off by {bare}, vs {seeded} with them added)"
    waiting = [p for p, r in state.items() if not r.get("thru") and seeds.get(p)]
    if waiting and all(abs(cur[p] - seeds[p]) < 1e-9 for p in waiting):
        return {}, "already in the sheet's scores (players yet to tee off read their seed)"
    return dict(seeds), "added from the seed table"


@dataclass
class CupLive:
    stats: dict            # {pdga: {cur, rem, thru, place, win, mean_place}}
    names: dict            # {pdga: name}
    unrated: list
    how: str               # where the starting strokes came from (start_strokes)


def cup_stats(division: str, ranks: dict[int, int], n_sims: int = DEFAULT_SIMS,
              seed: int | None = 2026, tid: int | None = None) -> CupLive | None:
    """Live win odds for the Powerball Cup, starting strokes included.

    `ranks` is the final World Standings rank by PDGA number, which sets each
    player's seed (config.cup_start_strokes; past the ladder, even). None
    before the Cup has a readable live field.
    """
    import numpy as np

    if tid is None:   # the Cup by role, from the schedule on disk
        from . import season
        cup = season.schedule_roles().championship
        tid = cup["tournament_id"] if cup else None
    if tid is None:
        return None
    state = live_api.live_field(tid, division)
    if not state:
        return None
    ladder = config.cup_start_strokes(division)
    seeds = {p: float(ladder[ranks[p] - 1]) if 0 < ranks.get(p, 0) <= len(ladder) else 0.0
             for p in state}
    head, how = start_strokes(state, seeds)
    stats, names, unrated = _event_stats(tid, division, n_sims, np.random.default_rng(seed),
                                         state=state, head=head)
    return CupLive(stats=stats, names=names, unrated=unrated, how=how)


def run(division: str, rows: list[dict], n_sims: int = DEFAULT_SIMS,
        seed: int | None = 2026) -> SideResult:
    """Win odds for each live odds-only event in `rows` that plays `division`.

    Seeded, like simulate.run: unchanged scores give an unchanged block, which
    is what lets liveodds.record drop a refresh in which nothing moved.
    """
    import numpy as np

    rng = np.random.default_rng(seed)
    res = SideResult(division=division)
    names: dict[int, str] = {}
    for row in rows:
        if not row[division.lower()]:
            continue
        tid = row["tournament_id"]
        stats, who, unrated = _event_stats(tid, division, n_sims, rng)
        if stats:
            res.live_stats[tid] = stats
            names.update(who)
        if unrated:
            res.unrated[tid] = unrated
    res.pdga_numbers = sorted(names)
    res.names = [names[p] for p in res.pdga_numbers]
    return res


def record(division: str, n_sims: int = DEFAULT_SIMS, ctx=None) -> str:
    """Simulate and record every live odds-only event in `division`.

    Never raises — the failure is printed as a workflow warning, so it shows on
    the run without turning the forecast's publish red.
    """
    from . import liveodds, oddslog  # liveodds imports this module for write_json

    try:
        live = [r for r in (ctx.side_live if ctx else live_events()) if r[division.lower()]]
        if not live:
            return f"{division}: no odds-only event live"
        res = run(division, live, n_sims=n_sims)
        for tid, who in res.unrated.items():
            print(f"  odds-only {tid} {division}: {len(who)} unrated, played at the "
                  f"field's lowest rating: {', '.join(who)}")
        if not res.live_stats:
            return f"{division}: odds-only event live, no scores readable yet"
        return f"odds-only {liveodds.record(res, division)}; {oddslog.record(res, division)}"
    except Exception as exc:  # noqa: BLE001 - a side panel never fails the run
        print(f"::warning::{division} odds-only events skipped ({type(exc).__name__}: {exc})")
        return f"{division}: odds-only events skipped"
