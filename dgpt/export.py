"""Emit the JSON bundle the web app (docs/) reads.

One bundle per division. Contains current standings with event breakdowns,
projection odds + per-position histograms, and everything the client-side
cutline-replay what-if needs: per-sim cutlines, per-event score-distribution
stats, per-place points curves, and each player's banked results.

Each bundle is written three ways (see `write_bundle`): whole, as
`<div>.json`, and split into the `<div>.core.json` the page paints from and
the `<div>.detail.json` it fetches on demand.
"""
from __future__ import annotations

import datetime as dt
import json

import numpy as np

from . import ageest, config, fields, points, pool, rookies, sponsors, schedule, scoremodel, simulate, tourcards

DOCS_DATA = config.REPO_ROOT / "docs" / "data"
CUTLINE_SAMPLE = 25_000
# Places covered by each event's exported points curve. The client what-if
# reads a drawn place straight off it and scores anything past the end as
# zero, so this has to outrun the deepest field on the calendar — Pro Worlds
# runs ~200 — and it carries the curve's floor past place 144 for the same
# reason simulate._curve_vector does.
CURVE_DEPTH = 250


def curve_vector(division: str, cls: str) -> list[float]:
    """Points by place, 1..CURVE_DEPTH, for the client-side what-if.

    Doubles is TEAM-place indexed: the sim runs it at team level and exports
    field_size as the team count, so client draws index it directly like any
    other event.

    Past the published table's last place the floor keeps being paid, matching
    points.assign_points and simulate._curve_vector — all three have to agree
    or a deep finish is worth one number in the forecast and another in the
    standings.
    """
    if cls == "jomez":
        return [points.jomez_bonus(p) for p in range(1, CURVE_DEPTH + 1)]
    curve = points.event_curve(division, cls)
    deepest = max(curve)
    return [curve.get(p, curve[deepest] if p > deepest else 0.0)
            for p in range(1, CURVE_DEPTH + 1)]


def export(res: simulate.SimResult, seed: int = 7, ctx=None) -> None:
    """Write one division's bundle; `ctx` is the refresh's shared schedule."""
    from .context import Context
    ctx = ctx or Context.from_disk()
    division = res.division
    sched = ctx.schedule
    sched_by_tid = {row["tournament_id"]: row for row in sched}
    live_tids = ctx.live_tids
    n = len(res.names)

    # per-place points curves for remaining events (index 0 = 1st)
    curves = {ev["tid"]: curve_vector(division, ev["cls"]) for ev in res.events_meta}

    rng = np.random.default_rng(seed)
    if len(res.cutline) > CUTLINE_SAMPLE:
        ix = rng.choice(len(res.cutline), CUTLINE_SAMPLE, replace=False)
        cutline, cutline2 = res.cutline[ix], res.cutline2[ix]
    else:
        cutline, cutline2 = res.cutline, res.cutline2

    hist_frac = res.rank_hist / res.n_sims
    strokes_frac = res.strokes_hist / res.n_sims
    countries = pool.countries()  # pdga -> ISO-3166 alpha-2 (blank if unknown)
    deals = sponsors.current(config.SEASON)  # pdga -> disc sponsor, where one was reported

    as_is_players = res.as_is["players"] if res.as_is else {}

    players = []
    for i in range(n):
        players.append(
            {
                "name": res.names[i],
                "pdga": res.pdga_numbers[i],
                "country": countries.get(res.pdga_numbers[i], ""),
                **({"sponsor": deals[res.pdga_numbers[i]]} if res.pdga_numbers[i] in deals else {}),
                "rating": res.ratings[i],
                "rank": res.current_rank[i],
                "points": res.current_points[i],
                "banked": [
                    {
                        "tid": tid,
                        "pts": pts,
                        "major": major,
                        "place": place,
                        "p_drop": p_drop,
                        "cls": sched_by_tid[tid]["cls"] if tid in sched_by_tid else "",
                        "event": sched_by_tid[tid]["name"] if tid in sched_by_tid else str(tid),
                    }
                    for tid, pts, major, place, p_drop in res.banked[i]
                ],
                # 5 decimals so a true lock (exactly 1.0 / 0 failures) stays
                # distinct from 0.99999 — the app shows "100%" only for the former
                "p_cut": round(float(res.p_cut[i]), 5),
                "p_gmc": round(float(res.p_gmc_field[i]), 5),      # P(in the GMC field)
                "p_mvp": round(float(res.p_mvp_field[i]), 5),      # P(in the MVP field)
                "p_gmc_cut": round(float(res.p_gmc[i]), 5),        # P(makes the points cut)
                "p_mvp_cut": round(float(res.p_mvp[i]), 5),
                "p_mvp_qual": round(float(res.p_mvp_qual[i]), 5),
                "p_champ": round(float(res.p_champ[i]), 5),
                # 1 = on the published playoff signup list, so in that field
                # whatever the standings do. 0 covers both "not signed up" and
                # "no list published yet"; meta.gmc_signups says which.
                "reg_gmc": int(bool(res.reg_gmc[i])),
                "reg_mvp": int(bool(res.reg_mvp[i])),
                # P(plays their way into Worlds through the play-in). Present
                # only for entrants — everyone else is a flat 0.
                "p_playin": round(float(res.p_playin[i]), 5),
                "p_first": round(float(res.p_first[i]), 5),
                # P(wins the Cup itself): the four-round championship played
                # out from the seed ladder, not a share of p_champ
                "p_cup_win": round(float(res.p_cup_win[i]), 5),
                "mean_pts": round(float(res.mean_points[i]), 1),
                "mean_rank": round(float(res.mean_rank[i]), 1),
                # projected remaining starts + expected banked points that get dropped
                "exp_starts": round(float(res.att_probs[:, i].sum()), 1),
                "proj_dropped": round(sum(pts * pd for _, pts, _, _, pd in res.banked[i]), 1),
                "hist": [round(float(x), 4) for x in hist_frac[i]],
                # P(they start the Cup on each score in meta.start_strokes),
                # last bucket = P(they aren't in the field at all)
                "strokes": [round(float(x), 4) for x in strokes_frac[i]],
                # realized attendance per remaining event (playoffs reflect gating)
                "att": [round(float(res.att_probs[e, i]), 3) for e in range(len(res.events_meta))],
                # the events whose published list they are on: `att` alone cannot
                # say, since a listed player can still be injured by then
                "reg": [ev["tid"] for e, ev in enumerate(res.events_meta) if res.registered[e, i]],
                # live-event projections (current position + projected finish), if any;
                # place_q is for dgpt.oddslog, and no view reads it
                "live": {
                    tid: {k: v for k, v in stats[res.pdga_numbers[i]].items() if k != "place_q"}
                    for tid, stats in res.live_stats.items()
                    if res.pdga_numbers[i] in stats
                },
                # doubles championship pairing (None partner = solo, avg-partner model)
                "dbl": res.dbl_info.get(res.pdga_numbers[i]),
                # the standings if the live event ended now (meta.as_is says
                # on what basis); absent when there is no such scenario
                **({"as_is": as_is_players[res.pdga_numbers[i]]}
                   if res.pdga_numbers[i] in as_is_players else {}),
                # the rating the score model drew this player at, only while
                # the score model moves it (scoremodel.ratings); sim.js
                # replays with it so the row what-if matches the forecast
                **({"model_rating": round(float(res.model_ratings[i]), 1)}
                   if res.model_ratings is not None else {}),
                # and how much further it moves at each remaining event's
                # course, in att's order; absent when it moves at none
                **({"course_shift": [round(float(x), 1) for x in res.course_shift[:, i]]}
                   if res.course_shift is not None and np.any(np.abs(res.course_shift[:, i]) >= 0.05) else {}),
                **_season_player_fields(res, i),
            }
        )
    players.sort(key=lambda p: (-p["points"], p["rank"]))

    bundle = {
        "meta": {
            "division": division,
            "season": config.SEASON,
            # Written only after a refresh completed, so this is the age of the
            # numbers themselves — the site reports it as "last update". Stamped
            # UTC-aware: it used to be a naive now(), which is UTC on the runner
            # but which a browser reads as the VIEWER's local time, shifting the
            # reported age by their offset.
            "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "n_sims": res.n_sims,
            "cut": simulate.STANDINGS_CUT[division],
            "field_size": simulate.FIELD_SIZE[division],
            "max_hist_rank": simulate.MAX_HIST_RANK,
            "top_n_finishes": config.TOP_N_FINISHES,
            "majors_counted": config.MAJORS_COUNTED,
            "count_dgpt": config.COUNT_DGPT,
            "count_playoff": config.COUNT_PLAYOFF,
            # the score model, for the browser's what-ifs (docs/js/sim.js):
            # rating points a stroke, the spread and how it varies with rating
            **scoremodel.LIVE.bundle(division),
            # {component: share that carries} of each player's tour premium and
            # rating lag (dgpt/record.py); absent when the model has none
            **({"rating_record": scoremodel.LIVE.lag[division]}
               if scoremodel.LIVE.lag is not None else {}),
            # The gmc_* / mvp_* names are the schema's slots for the first
            # and second playoff BY ROLE (2027: Ivy Hill and Kansas City), kept
            # populated while the site reads them; meta.playoffs is the
            # generic form and what they retire into.
            "gmc_tid": _legacy(res, "gmc", "tid"),
            "mvp_tid": _legacy(res, "mvp", "tid"),
            "dbl_tid": next((r["tournament_id"] for r in sched if r["cls"] == "doubles"), None),
            "gmc_cut": config.PLAYOFF_QUAL["gmc"]["cut"][division],
            "gmc_fill": config.PLAYOFF_QUAL["gmc"]["fill"][division],
            "mvp_cut": config.PLAYOFF_QUAL["mvp"]["cut"][division],
            "mvp_perf": config.PLAYOFF_QUAL["mvp"]["perf"][division],
            # How many players are on each published playoff signup list. 0
            # means no list yet, which is what the page says instead of
            # implying nobody entered.
            "gmc_signups": int(res.reg_gmc.sum()),
            "mvp_signups": int(res.reg_mvp.sum()),
            # true once the list is the field rather than a floor: nobody else
            # gets in on points any more
            "gmc_field_set": bool(res.gmc_final),
            "mvp_field_set": bool(res.mvp_final),
            "reg_phases": {
                key: [
                    {"opens": ph["opens"], "label": ph["label"],
                     **({"top": ph["top"][division]} if "top" in ph else {}),
                     **({"perf": ph["perf"][division]} if "perf" in ph else {}),
                     **({"min_rating": ph["min_rating"][division]} if "min_rating" in ph else {})}
                    for ph in phases
                ]
                for key, phases in config.REG_PHASES.items()
            },
            # Pro Worlds play-in: a one-round qualifier for the spots Worlds
            # left open. Awards no points itself, so it has no schedule row —
            # players who can win through carry a p_playin instead.
            "worlds_tid": _worlds_tid(sched),
            "playin_tid": config.TID_WORLDS_PLAYIN,
            "playin_spots": config.WORLDS_PLAYIN_SPOTS.get(division, 0),
            "playin_entrants": int((res.p_playin > 0).sum()),
            # Cup starting strokes: the scores each `strokes` bucket means
            # (best first, one bucket per score, plus a trailing "missed the
            # field" bucket the app labels itself), and the seed bands they
            # come from, as [last rank in band, score].
            # 0 in a bundle published before the Cup was simulated, which is
            # how the app knows not to draw a Win Cup column of zeroes.
            "cup_rounds": config.CUP_ROUNDS,
            # "If it ended now": the live event scored on the holes every
            # player has completed, banked, and the season re-ranked (see
            # dgpt/asis.py). Absent unless an event is live and has counted
            # holes; per-player numbers are under players[].as_is.
            **({"as_is": res.as_is["meta"]} if res.as_is else {}),
            "start_strokes": {
                "values": list(res.stroke_values),
                "bands": [[rank, adv] for rank, adv in config.CUP_START_STROKES[division]],
            },
            **_season_meta_fields(res),
        },
        # `live` is schedule.live_events()' answer, shipped rather than
        # re-derived. It is the single definition of "in progress" for the
        # whole system: the front end used to compare start/end against a UTC
        # date, which has no grace day, so a US Sunday final round read as over
        # from midnight UTC while the pipeline was still tracking it. That was
        # the third copy of this window (schedule, livecheck, the page) and the
        # third place it was wrong.
        "schedule": [
            {
                "tid": row["tournament_id"], "name": row["name"], "cls": row["cls"],
                "start": row["start_date"], "end": row["end_date"],
                "completed": row["completed"],
                "live": row["tournament_id"] in live_tids,
                # calendar-built seasons: the calendar's short name, and a
                # flag for an event the PDGA has not created yet (its tid is
                # synthetic: never link it to pdga.com)
                **({"short": row["short_name"]} if row.get("short_name") else {}),
                **({"placeholder": True} if row.get("placeholder") else {}),
            }
            for row in sched
            if row[division.lower()] and (division == "MPO" or row["fpo_points"] or row["completed"])
        ],
        "events": [
            {**ev, "curve": curves[ev["tid"]]} for ev in res.events_meta
        ],
        "cutline": [round(float(x), 1) for x in cutline],
        "cutline2": [round(float(x), 1) for x in cutline2],
        "players": players,
    }

    # 2027 Tour Card dots (players[].tour_card, meta.tour_card). Never raises.
    print("  " + tourcards.annotate(bundle, division))
    # The Age column: players[].age = {lo, hi, mid, known, basis}, a published
    # age or an estimated range on meta.generated's date (dgpt/ageest.py);
    # absent when nothing is known. Never raises.
    print("  " + ageest.annotate(bundle))
    write_bundle(bundle, division.lower())


# ------------------------------------------------- season-generic fields
#
# Added for the season rollover (notes/SEASON_ROLLOVER.md §4.1, "export
# generic, keep legacy"). Everything above keeps its 2026 name and meaning,
# with the gmc_* / mvp_* slots now filled by role; these are the generic
# forms the site can move onto.
NEW_META_FIELDS = ("season_spec", "preseason", "playoffs", "championship", "invitationals",
                   "prior_season", "roy")
NEW_PLAYER_FIELDS = ("playoffs", "invites", "prior", "reg", "pool", "roy", "sponsor")


def _legacy(res, name: str, key: str):
    return next((p[key] for p in getattr(res, "playoffs", ()) if p.get("legacy") == name), None)


def _worlds_tid(sched: list[dict]):
    from . import season
    try:
        row = season.roles(sched).events.get("worlds")
    except Exception:  # noqa: BLE001 - a label, never worth the publish
        row = None
    return row["tournament_id"] if row else config.TID_WORLDS


def _season_meta_fields(res) -> dict:
    from . import season
    spec = season.current()
    return {
        # which season's rules these numbers rest on, and every rule that is
        # an assumption rather than published (2027: nearly all of them)
        "season_spec": {"season": spec.year, "status": spec.status,
                        "assumed": spec.assumptions()},
        # true before anything has been banked this season: every row's
        # points are 0 and the table order is last season's
        "preseason": bool(res.preseason),
        "playoffs": [
            {k: p[k] for k in ("role", "legacy", "tid", "name", "short", "start", "end",
                               "completed", "placeholder", "cut", "fill", "perf_from",
                               "perf_spots", "signups")}
            | {"field_set": bool(p["final"])}
            for p in res.playoffs
        ],
        "championship": dict(res.championship),
        "invitationals": {k: dict(v) for k, v in res.invite_meta.items()},
        "prior_season": (spec.raw.get("participation") or {}).get("prior_season"),
        # the Rookie of the Year rule, when the season has a forecast of it
        **({"roy": {"season_starts": rookies.SEASON_STARTS, "career_starts": rookies.CAREER_STARTS,
                    "source": rookies.SOURCE}} if res.p_roy is not None else {}),
    }


def _season_player_fields(res, i: int) -> dict:
    out: dict = {
        # per role: P(in the field), P(inside the points cut), on the list
        "playoffs": {
            p["role"]: {"p_field": round(float(p["p_field"][i]), 5),
                        "p_cut": round(float(p["p_cut"][i]), 5),
                        "reg": int(bool(p["reg"][i]))}
            for p in res.playoffs
        },
    }
    if res.invites:
        # P(invited) to each invitational (USDGC: in its field; Throw Pink)
        out["invites"] = {k: round(float(v[i]), 5) for k, v in res.invites.items()}
    if res.in_pool(i):
        out["pool"] = 1        # not on tour last season, and not yet this one
    prior = res.prior.get(res.pdga_numbers[i])
    if prior:
        out["prior"] = prior   # last season's final rank and points
    if res.p_roy is not None and res.p_rookie[i] >= 0.0005:
        # Rookie of the Year (dgpt/rookies.py): P(top rookie in the final
        # standings), P(this turns out to be their rookie year), and 1 when it
        # already is, on a first Tour Card. Absent: not a rookie
        out["roy"] = {"p": round(float(res.p_roy[i]), 5), "rookie": round(float(res.p_rookie[i]), 5),
                      "before": int(res.rookie_before[i]),     # points events before this season
                      **({"card": 1} if res.rookie_card[i] else {})}
    return out


# Per-player fields only the on-demand views read: the finish and
# starting-strokes distributions.
DETAIL_PLAYER_FIELDS = ("hist", "strokes")
# ... and, for the pool's hundreds of rows (dgpt/pool.py), the per-event numbers
# too: only an opened row and the simulations behind it read them.
DETAIL_POOL_FIELDS = ("att", "course_shift")


def _in_detail(p: dict) -> tuple[str, ...]:
    return DETAIL_PLAYER_FIELDS + (DETAIL_POOL_FIELDS if p.get("pool") else ())


def split_bundle(bundle: dict, div: str) -> tuple[dict, dict]:
    """Cut the bundle into a first-paint `core` and an on-demand `detail`.

    The standings table needs every player's headline numbers and banked
    results, and little else. Two blocks are read only once a reader asks for
    more: the per-simulation cutlines (the row expander's what-if and the
    "What's left" tab) and each player's finish / starting-strokes
    distributions (those panels, and the table's sparkline columns, which are
    hidden on phones). Together with the event name and class repeated on
    every banked result, they are well over half the bytes.

    `core` is the full bundle minus those blocks, with each banked result's
    `event` and `cls` moved into one `event_names` map (tid -> [name, cls])
    that the client folds back in. `detail` carries the blocks, keyed by PDGA
    number, and the same `generated` stamp, so the client can tell a core and
    a detail from two different refreshes apart (the edge caches each file
    separately). Merging the two gives back the full bundle exactly —
    tests/test_bundle_split.py holds that.
    """
    detail = {
        "division": bundle["meta"]["division"],
        "generated": bundle["meta"]["generated"],
        "cutline": bundle["cutline"],
        "cutline2": bundle["cutline2"],
        **{k: {str(p["pdga"]): p[k] for p in bundle["players"] if k in p}
           for k in DETAIL_PLAYER_FIELDS},
        **{k: rows for k in DETAIL_POOL_FIELDS
           if (rows := {str(p["pdga"]): p[k] for p in bundle["players"] if p.get("pool") and k in p})},
    }
    event_names: dict[str, list[str]] = {}
    players = []
    for p in bundle["players"]:
        banked = []
        for b in p["banked"]:
            event_names.setdefault(str(b["tid"]), [b["event"], b["cls"]])
            banked.append({k: v for k, v in b.items() if k not in ("event", "cls")})
        players.append({**{k: v for k, v in p.items() if k not in _in_detail(p)},
                        "banked": banked})
    core = {k: v for k, v in bundle.items() if k not in ("cutline", "cutline2", "players")}
    core["event_names"] = event_names
    core["detail"] = f"{div}.detail.json"
    core["players"] = players
    return core, detail


def write_bundle(bundle: dict, div: str) -> None:
    """Write the three files the site reads for one division.

    `<div>.json` stays the whole bundle, unchanged: movers.py and feed.py read
    it back, and a page still running the previous release's script (Pages
    caches JS for ten minutes too) keeps working against it. The site paints
    from `<div>.core.json` and fetches `<div>.detail.json` when a reader opens
    something that needs it, falling back to the whole bundle when either
    split file is missing or from a different refresh.
    """
    DOCS_DATA.mkdir(parents=True, exist_ok=True)
    core, detail = split_bundle(bundle, div)
    for name, body in ((f"{div}.core.json", core), (f"{div}.detail.json", detail),
                       (f"{div}.json", bundle)):
        out = DOCS_DATA / name
        out.write_text(json.dumps(body, separators=(",", ":")), encoding="utf-8")
        print(f"wrote {out} ({out.stat().st_size // 1024} KB)")
