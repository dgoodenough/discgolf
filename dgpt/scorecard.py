"""The public scorecard: how good were the published odds?

`python -m dgpt.evaluate` has always been able to grade the prediction
snapshots — Brier by snapshot date, a calibration table — but only locally,
and only against an actuals CSV built by hand. This module is the same grading
run on every refresh, against outcomes the pipeline records itself, written as
`docs/data/scorecard.json` for the Scorecard tab.

Three pieces:

1. **Outcomes, recorded once and kept.** `predictions/outcomes.json` (tracked
   cross-run state, next to the snapshot history it grades) holds, per season,
   division and market, the players for whom it happened and the last snapshot
   date that counts as a forecast of it. A market is written only once it has
   actually been decided:

   - auto bid, Cup field — every non-championship event is complete and the
     bundle's own column is all 0/1 (the standings are final);
   - Cup win — the Cup is complete and `p_cup_win` is all 0/1;
   - the playoff points cuts — the playoff is complete, and who was inside
     its cut is read back from the snapshot history. The history's
     `p_gmc`/`p_mvp` are P(inside that playoff's points cut), not P(in its
     field) as the bundle's columns of those names are: they lock to 0/1 once
     every event before the playoff is banked and fall to 0 once it is
     played, so the last all-0/1 block with anyone in it is who made the cut.

   Recording them is what lets the scorecard outlive the season: next year's
   bundle says nothing about 2026, and the history alone cannot say who won
   the Cup.

2. **Which snapshots are graded.** Only forecasts made while the outcome was
   still open: through the deciding event's end date for the standings
   markets (a snapshot is the first refresh of its day, so one dated on a
   Sunday predates Sunday's final round), and strictly before the field was
   set for the playoff fields. Anything after that is a record, not a
   forecast, and grading it would flatter the score.

3. **The comparison.** A Brier score on its own means little here — most of
   the field sits at an honest 0% and is trivially right, so the raw number
   is tiny whatever the model did. What it is measured against is the naive
   forecast anyone could make by reading the table: **"if the season ended
   today"** — 100% for every player currently inside the cut, 0% for everyone
   else. Brier skill is 1 - model/naive; above zero, the simulation earned its
   keep. The base rate (spots / players, the same for everyone) is reported
   too, because it is the textbook reference, but it is a far weaker one.

Sample size is stated, not hidden: the reliability curve pools every graded
snapshot, so one player sitting at 40% for thirty days is thirty forecasts and
one outcome. Each bin carries both counts, and the page leads with players.

Never fatal: `write_json` swallows its own failures, like `feed.write_feed`,
because a scorecard that cannot be built must never cost the forecast a
publish.
"""
from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict

from . import config, evaluate, racecal

APP_DATA = config.REPO_ROOT / "docs" / "data"
OUT = APP_DATA / "scorecard.json"
OUTCOMES = config.REPO_ROOT / "predictions" / "outcomes.json"
HISTORY_DIR = config.REPO_ROOT / "predictions"

# (prediction column, how it resolves, label, bundle meta key for the number
# of spots). The prediction -> actuals mapping itself is evaluate.OUTCOMES, so
# the CLI and the page can never grade different things.
MARKETS = (
    ("p_champ", "standings", "Powerball Cup field", "field_size"),
    ("p_cut", "standings", "Automatic Cup bid", "cut"),
    ("p_gmc", "field", "GMC points cut", "gmc_cut"),
    ("p_mvp", "field", "MVP Open points cut", "mvp_cut"),
    ("p_cup_win", "cup", "Win the Powerball Cup", None),
    ("p_first", "standings", "No. 1 seed", None),
)
# Graded for the reliability curve only. "If the season ended today" has no
# answer for a bid earned by a finish at one event, so there is no skill to
# report and it stays out of the market table.
CURVE_MARKETS = (
    ("p_mvp_qual", "standings", "MVP Bid", "mvp_perf"),
)
CURVE_FIELDS = ("through", "first", "outcome_players", "n_snapshots", "n_forecasts", "n_players",
                "bins", "zero", "one")
FIELD_TID = {"p_gmc": "gmc_tid", "p_mvp": "mvp_tid"}

BINS = 10


def _binary(v) -> bool:
    return v in (0, 1, 0.0, 1.0)


def _f(v):
    """A snapshot cell as a float, or None where the column was not yet kept."""
    if v is None or v == "":
        return None
    return float(v)


# ------------------------------------------------------------------ outcomes

def _resolve_standings(bundle: dict, col: str, final_cls: set[str] | None) -> dict | None:
    """Decided by the season's banked results: the bundle's own column, once
    every event that feeds it is complete and the column is all 0/1."""
    sched = bundle.get("schedule") or []
    needed = [r for r in sched if final_cls is None or r.get("cls") not in final_cls]
    if not needed or not all(r.get("completed") for r in needed):
        return None
    players = bundle.get("players") or []
    vals = [p.get(col) for p in players]
    if not players or any(v is None or not _binary(v) for v in vals):
        return None
    return {
        "yes": sorted(int(p["pdga"]) for p in players if p.get(col) == 1),
        "through": max(r["end"] for r in needed),
        "source": "final bundle",
    }


def _resolve_field(hist: list[dict], bundle: dict, col: str) -> dict | None:
    """Who was inside a playoff's points cut, read back from the snapshot
    history (module docstring)."""
    tid = (bundle.get("meta") or {}).get(FIELD_TID[col])
    ev = next((r for r in bundle.get("schedule") or [] if r.get("tid") == tid), None)
    if not ev or not ev.get("completed"):
        return None
    blocks: dict[str, dict[int, float]] = defaultdict(dict)
    for r in hist:
        v = _f(r.get(col))
        if v is not None:
            blocks[r["snapshot_date"]][int(r["pdga_number"])] = v
    dates = sorted(blocks)
    # the last block anyone was in the field: after the event it reads all 0
    with_field = [d for d in dates if any(v > 0 for v in blocks[d].values())]
    if not with_field:
        return None
    last = with_field[-1]
    if not all(_binary(v) for v in blocks[last].values()):
        return None
    yes = {p for p, v in blocks[last].items() if v == 1}
    # walk back to where that exact field was first published
    i = dates.index(last)
    while i > 0:
        prev = blocks[dates[i - 1]]
        if not all(_binary(v) for v in prev.values()) or {p for p, v in prev.items() if v == 1} != yes:
            break
        i -= 1
    if i == 0:
        return None   # the field was set before the first snapshot: nothing to grade
    return {"yes": sorted(yes), "through": dates[i - 1],
            "set": dates[i], "source": "snapshot history (points cut once settled)"}


def resolve(bundle: dict, hist: list[dict]) -> dict[str, dict]:
    """Every market that is decided in this bundle, keyed by actuals column."""
    meta = bundle.get("meta") or {}
    out = {}
    for col, kind, _label, kkey in MARKETS + CURVE_MARKETS:
        act = evaluate.OUTCOMES[col]
        if kind == "standings":
            r = _resolve_standings(bundle, col, {"championship"})
        elif kind == "cup":
            r = _resolve_standings(bundle, col, None)
        else:
            r = _resolve_field(hist, bundle, col)
        if r:
            r["k"] = int(meta.get(kkey, 1)) if kkey else 1
            out[act] = r
    return out


def load_outcomes() -> dict:
    if not OUTCOMES.exists():
        return {}
    return json.loads(OUTCOMES.read_text(encoding="utf-8"))


def record_outcomes(store: dict, season: int, division: str, found: dict) -> bool:
    """Merge newly decided markets in. A recorded market is never rewritten:
    once a season is over its outcomes are facts, and a later bundle that
    disagrees (a re-run against a cache with a hole in it) should not be able
    to quietly regrade the year."""
    div = store.setdefault(str(season), {}).setdefault(division.lower(), {})
    changed = False
    for act, r in found.items():
        if act not in div:
            div[act] = r
            changed = True
    return changed


def actuals_for(store: dict, season: int, division: str) -> dict[int, dict]:
    """The recorded outcomes in evaluate's actuals shape: pdga -> {col: 0/1}.

    Only the players named are listed; `grade` treats anyone else as a 0,
    which is what "not in the yes list of a decided market" means."""
    div = (store.get(str(season)) or {}).get(division.lower()) or {}
    out: dict[int, dict] = defaultdict(dict)
    for act, r in div.items():
        for p in r["yes"]:
            out[p][act] = 1
    return out


# ------------------------------------------------------------------ grading

def _season_rows(hist: list[dict], season: int) -> list[dict]:
    return [r for r in hist if r["snapshot_date"][:4] == str(season)]


def _trusted(hist: list[dict], division: str) -> tuple[list[dict], dict[str, str]]:
    """(rows to grade, {date: reason} left out): the days evaluate flags —
    publish-gate checks that could not run, and the hand-kept list of known-bad
    days in predictions/flagged_snapshots.csv — are not forecasts of record."""
    present = {r["snapshot_date"] for r in hist}
    flagged = {d: why for d, why in evaluate.flagged_dates(hist, division).items() if d in present}
    return [r for r in hist if r["snapshot_date"] not in flagged], flagged


def grade(hist: list[dict], col: str, res: dict) -> dict | None:
    """One market's scorecard from its graded snapshots."""
    act = evaluate.OUTCOMES[col]
    yes, k = set(res["yes"]), res["k"]
    rows = [r for r in hist
            if r["snapshot_date"] <= res["through"] and _f(r.get(col)) is not None]
    if not rows:
        return None
    # evaluate's own Brier-by-date, fed an actuals map covering every graded
    # player and two synthetic prediction columns for the reference forecasts
    actuals = {int(r["pdga_number"]): {act: 1.0 if int(r["pdga_number"]) in yes else 0.0}
               for r in rows}
    n_by_date: dict[str, int] = defaultdict(int)
    for r in rows:
        n_by_date[r["snapshot_date"]] += 1
    for r in rows:
        rank = r.get("cur_rank")
        r["_naive"] = 1.0 if rank not in (None, "") and int(float(rank)) <= k else 0.0
        r["_rate"] = k / n_by_date[r["snapshot_date"]]
    model = evaluate.brier_by_date(rows, actuals, col, act)
    naive = {d: s for d, _e, s, _n in evaluate.brier_by_date(rows, actuals, "_naive", act)}
    rate = {d: s for d, _e, s, _n in evaluate.brier_by_date(rows, actuals, "_rate", act)}

    def pooled(key):
        return sum((_f(r[key]) - actuals[int(r["pdga_number"])][act]) ** 2 for r in rows) / len(rows)
    b_model, b_naive, b_rate = pooled(col), pooled("_naive"), pooled("_rate")

    bins = []
    for lo, hi, n, mean_p, obs, players, hits in evaluate.reliability(rows, actuals, col, act, BINS):
        bins.append({"lo": lo, "hi": hi, "n": n, "players": players, "p": round(mean_p, 4),
                     "obs": round(obs, 4), "yes": hits})

    def certain(v):
        sel = [r for r in rows if _f(r[col]) == v]
        hit = [r for r in sel if int(r["pdga_number"]) in yes]
        return {"n": len(sel), "players": len({r["pdga_number"] for r in sel}),
                "yes": len(hit), "yes_players": len({r["pdga_number"] for r in hit})}

    for r in rows:
        r.pop("_naive", None)
        r.pop("_rate", None)
    return {
        "through": res["through"],
        "first": min(n_by_date),
        "k": k,
        "outcome_players": len(yes),
        "n_snapshots": len(n_by_date),
        "n_forecasts": len(rows),
        "n_players": len({r["pdga_number"] for r in rows}),
        "brier": round(b_model, 6),
        "brier_naive": round(b_naive, 6),
        "brier_rate": round(b_rate, 6),
        "skill": round(1 - b_model / b_naive, 4) if b_naive > 0 else None,
        "by_date": {
            "d": [d for d, *_ in model],
            "ev": [e for _d, e, _s, _n in model],
            "n": [n for *_, n in model],
            "m": [round(s, 6) for _d, _e, s, _n in model],
            "b": [round(naive[d], 6) for d, *_ in model],
            "r": [round(rate[d], 6) for d, *_ in model],
        },
        "bins": bins,
        "zero": certain(0.0),
        "one": certain(1.0),
        "source": res.get("source", ""),
        **({"set": res["set"]} if "set" in res else {}),
    }


def build(store: dict, season: int, histories: dict[str, list[dict]],
          races: list[dict] = ()) -> dict:
    """`races` is racecal's ledger: the in-play event-win odds, which are not
    in the snapshots and are graded on their own."""
    out = {"generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "season": season}
    for div, hist in histories.items():
        recorded = (store.get(str(season)) or {}).get(div) or {}
        rows, flagged = _trusted(_season_rows(hist, season), div)
        markets, pending = [], []
        for col, _kind, label, _k in MARKETS:
            label = _label(col, label, season)
            act = evaluate.OUTCOMES[col]
            g = grade(rows, col, recorded[act]) if act in recorded else None
            if g:
                markets.append({"key": col, "label": label, **g})
            else:
                pending.append(label)
        curves = []
        race = racecal.curve(races, season, div)
        if race:
            curves.append({"key": "event_win", "label": "Win the event in progress", **race})
        for col, _kind, label, _k in CURVE_MARKETS:
            act = evaluate.OUTCOMES[col]
            g = grade(rows, col, recorded[act]) if act in recorded else None
            if g:
                curves.append({"key": col, "label": _label(col, label, season),
                               **{k: g[k] for k in CURVE_FIELDS}})
        out[div] = {"markets": markets, "pending": pending, "curves": curves,
                    "excluded": [{"date": d, "reason": why} for d, why in sorted(flagged.items())]}
    return out


def _label(col: str, label: str, season: int) -> str:
    """A playoff market's label is the season's own playoff (p_gmc / p_mvp
    are the first and second playoff's points cuts by role: 2027's Ivy Hill
    and KC), and so is the bid earned at the second one."""
    slot = {"p_gmc": "gmc", "p_mvp": "mvp", "p_mvp_qual": "mvp"}.get(col)
    if not slot:
        return label
    from . import season as _season
    try:
        spec = _season.load(season)
    except Exception:  # noqa: BLE001
        return label
    p = next((p for p in spec.playoffs if p.get("legacy") == slot), None)
    if not p or not p.get("short_name"):   # 2026: the labels above are its own
        return label
    return f"{p.get('short') or p['short_name']} {'bid' if col == 'p_mvp_qual' else 'points cut'}"


def _load_hist(division: str, season: int | None = None) -> list[dict]:
    from . import snapshot
    try:
        path = snapshot.history_path(division, season, HISTORY_DIR)
    except Exception:  # noqa: BLE001 - a season with no spec has no history
        return []
    if not path.exists():
        return []
    import csv
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_json() -> str:
    """Record any newly decided outcomes, then rebuild docs/data/scorecard.json.

    Never raises: the scorecard is a read-side page about past forecasts and
    must not be able to fail a publish of the current one."""
    try:
        store = load_outcomes()
        season, changed = config.SEASON, False
        bundles = {}
        for div in ("mpo", "fpo"):
            path = APP_DATA / f"{div}.json"
            if not path.exists():
                continue
            bundle = json.loads(path.read_text(encoding="utf-8"))
            bundles[div] = bundle
            season = int((bundle.get("meta") or {}).get("season", season))
            hist = _load_hist(div, season)   # the bundle's own season's snapshots
            found = resolve(bundle, _trusted(_season_rows(hist, season), div)[0])
            changed |= record_outcomes(store, season, div, found)
        if changed:
            OUTCOMES.write_text(json.dumps(store, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        # Grade the newest season that has anything decided: through the
        # offseason that is the one just finished, and it stays up until the
        # next season decides its first market — so in a 2027 preseason this
        # grades 2026, against 2026's history file.
        graded = [int(s) for s, divs in store.items() if any(divs.values())]
        season = max(graded) if graded else season
        histories = {div: _load_hist(div, season) for div in ("mpo", "fpo")}
        note = ""
        try:
            races = racecal.update(bundles)
        except Exception as e:  # noqa: BLE001 - one curve; the rest of the card stands
            races, note = [], f" (event-win curve skipped: {type(e).__name__}: {e})"
        card = build(store, season, histories, races)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(card, separators=(",", ":")), encoding="utf-8")
        n = sum(len(card[d]["markets"]) for d in ("mpo", "fpo"))
        return f"scorecard: {season}, {n} markets graded{' (new outcomes recorded)' if changed else ''}{note}"
    except Exception as e:  # noqa: BLE001 - never fails the publish
        return f"scorecard: skipped ({type(e).__name__}: {e})"


def _summary(card: dict) -> str:
    lines = [f"{card['season']} scorecard"]
    for div in ("mpo", "fpo"):
        for m in card.get(div, {}).get("markets", []):
            lines.append(
                f"  {div.upper()} {m['label']:<24} Brier {m['brier']:.4f}  "
                f"naive {m['brier_naive']:.4f}  rate {m['brier_rate']:.4f}  "
                f"skill {m['skill'] if m['skill'] is not None else '—'}  "
                f"({m['n_snapshots']} snapshots {m['first']}..{m['through']}, "
                f"{m['n_players']} players)")
        pend = card.get(div, {}).get("pending")
        if pend:
            lines.append(f"  {div.upper()} not yet decided: {', '.join(pend)}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(write_json())
    if OUT.exists():
        print(_summary(json.loads(OUT.read_text(encoding="utf-8"))))
